/* A presenter's pipelines (the stereo presenter's, host_stereo.m; the theater screen's, host_theater.m), built
without a frame waiting on Metal's compiler.

Each presenter draws into the Compositor's drawables, whose formats are the layer's and are not known until a
drawable exists. Building for them at the first present put two libraries and nine pipelines in the first frames of
play, or in the middle of it when the player enters VR there. So they are built at launch, on a worker, for the
formats the last launch's drawables had (the system's defaults on a first launch), and a present finds them made.
A drawable in other formats builds them again then, which the compile ledger shows.

One state machine for both presenters: what a present does (presenter_prepare_step), the worker
(presenter_prepare_start), and the formats to build at launch (presenter_formats_*). Apache-2.0. */
#pragma once
#include <stdatomic.h>
#include <stdint.h>

struct presenter_prepare
{
	/* a worker is building: nothing reads the presenter's pipelines while it is set, and the worker clears it
	last */
	_Atomic int building;
	/* the last build failed for these formats: it isn't tried again for them */
	int failed;
	uint32_t failed_color, failed_depth;
};

/* what a present does about its pipelines */
enum
{
	PRESENTER_PREPARE_FAILED,   /* nothing to draw with: end the frame */
	PRESENTER_PREPARE_READY,    /* built for these formats */
	PRESENTER_PREPARE_BUILDING, /* a worker is at it: present an empty frame */
	PRESENTER_PREPARE_INLINE,   /* build now, on this thread (compiles are synchronous: display.async_shaders off) */
	PRESENTER_PREPARE_START,    /* start a worker, and present an empty frame */
};

/* built: the pipelines exist for these formats. background: compiles may run off the calling thread
(gpu_metal_async_compiles). A build in progress is never joined or doubled, whatever it is for: its formats may be
the launch's, and the drawable's are asked for again when it ends. */
static inline int presenter_prepare_step(const struct presenter_prepare *state, int built, int background,
	uint32_t color, uint32_t depth)
{
	if (atomic_load(&state->building))
		return PRESENTER_PREPARE_BUILDING;
	if (built)
		return PRESENTER_PREPARE_READY;
	if (state->failed && state->failed_color == color && state->failed_depth == depth)
		return PRESENTER_PREPARE_FAILED;
	return background ? PRESENTER_PREPARE_START : PRESENTER_PREPARE_INLINE;
}

/* the worker's end: what it built for, and whether it did (called before building is cleared) */
static inline void presenter_prepare_built(struct presenter_prepare *state, int built, uint32_t color, uint32_t depth)
{
	state->failed = !built;
	state->failed_color = color;
	state->failed_depth = depth;
}

/* The formats to build for at launch: those the last drawables had, kept across launches, else the Compositor's
defaults. seen is what a present found; it returns nonzero when they are news, which the caller keeps. */
struct presenter_formats
{
	uint32_t color, depth;
};

static inline int presenter_formats_seen(struct presenter_formats *kept, uint32_t color, uint32_t depth)
{
	if (kept->color == color && kept->depth == depth)
		return 0;
	kept->color = color;
	kept->depth = depth;
	return 1;
}

/* kept as "color,depth" (MTLPixelFormat numbers); a missing or broken value leaves the defaults */
static inline void presenter_formats_parse(const char *text, struct presenter_formats *formats)
{
	unsigned long color = 0, depth = 0;
	const char *comma = text;

	if (!text)
		return;
	for (; *comma >= '0' && *comma <= '9' && color < 100000; comma++)
		color = color * 10 + (unsigned long)(*comma - '0');
	if (*comma != ',' || comma == text)
		return;
	text = ++comma;
	for (; *comma >= '0' && *comma <= '9' && depth < 100000; comma++)
		depth = depth * 10 + (unsigned long)(*comma - '0');
	if (*comma || comma == text || !color || !depth || color >= 100000 || depth >= 100000)
		return;
	formats->color = (uint32_t)color;
	formats->depth = (uint32_t)depth;
}

#ifdef __OBJC__
#import <Metal/Metal.h>
#include "host.h"

typedef BOOL (*presenter_prepare_build)(id<MTLDevice> device, MTLPixelFormat color, MTLPixelFormat depth);
/* the presenter's pipelines exist for these formats; asked only while no worker is building */
typedef BOOL (*presenter_prepare_built_for)(MTLPixelFormat color, MTLPixelFormat depth);

/* one presenter: its state, its two functions and its name in the log ("stereo: the presenter's pipelines") */
struct presenter
{
	struct presenter_prepare state;
	presenter_prepare_build build;
	presenter_prepare_built_for built;
	const char *name;
};

static inline void presenter_prepare_start(struct presenter *presenter, id<MTLDevice> device, MTLPixelFormat color,
	MTLPixelFormat depth)
{
	struct presenter_prepare *state = &presenter->state;
	presenter_prepare_build build = presenter->build;
	const char *name = presenter->name;

	if (atomic_exchange(&state->building, 1))
		return;
	host_logf(HOST_LOG_INFO, "%s: building on a worker for formats %lu and %lu", name, (unsigned long)color,
		(unsigned long)depth);
	dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0), ^
	{
		@autoreleasepool
		{
			NSTimeInterval started = [NSProcessInfo processInfo].systemUptime;
			BOOL built = build(device, color, depth);

			presenter_prepare_built(state, built, (uint32_t)color, (uint32_t)depth);
			host_logf(HOST_LOG_INFO, "%s %s after %.0f ms", name, built ? "are ready" : "failed",
				([NSProcessInfo processInfo].systemUptime - started) * 1e3);
			atomic_store(&state->building, 0);
		}
	});
}

/* a present's pipelines: 1 ready, 0 failed (not tried again for the same formats), -1 building (present an empty
frame). Also the launch's and the space's opening (presenter_warm), which ignore the answer. */
static inline int presenter_prepare_ready(struct presenter *presenter, BOOL background, id<MTLDevice> device,
	MTLPixelFormat color, MTLPixelFormat depth)
{
	/* (before built: a worker is writing what it reads) */
	if (atomic_load(&presenter->state.building))
		return -1;
	switch (presenter_prepare_step(&presenter->state, presenter->built(color, depth), background, (uint32_t)color,
		(uint32_t)depth))
	{
	case PRESENTER_PREPARE_READY:
		return 1;
	case PRESENTER_PREPARE_FAILED:
		return 0;
	case PRESENTER_PREPARE_INLINE:
		return presenter->build(device, color, depth) ? 1 : 0;
	case PRESENTER_PREPARE_START:
		presenter_prepare_start(presenter, device, color, depth);
		return -1;
	default:
		return -1;
	}
}

/* the launch's formats, and a present's kept for the next launch */
#define PRESENTER_FORMATS_KEY @"presenter.drawable_formats"

static inline struct presenter_formats presenter_formats_at_launch(void)
{
	struct presenter_formats formats = { (uint32_t)MTLPixelFormatBGRA8Unorm_sRGB, (uint32_t)MTLPixelFormatDepth32Float };

	presenter_formats_parse([NSUserDefaults.standardUserDefaults stringForKey:PRESENTER_FORMATS_KEY].UTF8String, &formats);
	return formats;
}

/* YES when they are news */
static inline BOOL presenter_formats_keep(struct presenter_formats *kept, MTLPixelFormat color, MTLPixelFormat depth)
{
	if (!presenter_formats_seen(kept, (uint32_t)color, (uint32_t)depth))
		return NO;
	[NSUserDefaults.standardUserDefaults setObject:[NSString stringWithFormat:@"%lu,%lu", (unsigned long)color,
		(unsigned long)depth] forKey:PRESENTER_FORMATS_KEY];
	return YES;
}
#endif
