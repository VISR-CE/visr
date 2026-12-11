/* A presenter's pipelines (the stereo presenter's, host_stereo.m; the theater screen's, host_theater.m), built
without a frame waiting on Metal's compiler.

Each presenter draws into the Compositor's drawables, whose formats are the layer's and are not known until a
drawable exists. Building for them at the first present put two libraries and nine pipelines in the first frames of
play, or in the middle of it when the player enters VR there. So the app asks the layer for two formats of its own
(PRESENTER_COLOR_FORMAT, PRESENTER_DEPTH_FORMAT), and the pipelines are built at launch, on a worker, for those, and
a present finds them made. A system that gives the layer other formats has them kept for the next launch, and the
space's opening builds for them before its first frame, which the compile ledger shows.

One state machine for both presenters: what a present does (presenter_prepare_step), the worker
(presenter_prepare_start), the launch's and a space opening's builds (presenter_prepare_warm), and the formats to build at launch (presenter_formats_*). Apache-2.0. */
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
#include "metal_compile_calls.h"
/* gpu_metal.m: 1 while shaders and pipelines compile off the game thread
(display.async_shaders), when the presenters build theirs on a worker too */
int gpu_metal_async_compiles(void);

/* The formats the app asks the Compositor's layer for (Theater.swift, through host_theater_layer_formats), and so
the ones the launch builds for. What was kept from the last layer is only for a system that does not offer these.
If HDR ever moves the Vision Pro's layer to a float format, the color format here changes with it: the launch builds
for these two, and a layer with another format is a build at the space's opening. */
#define PRESENTER_COLOR_FORMAT MTLPixelFormatBGRA8Unorm_sRGB
#define PRESENTER_DEPTH_FORMAT MTLPixelFormatDepth32Float

typedef BOOL (*presenter_prepare_build)(id<MTLDevice> device, MTLPixelFormat color, MTLPixelFormat depth);
/* the presenter's pipelines exist for these formats; asked only while nothing is building */
typedef BOOL (*presenter_prepare_built_for)(MTLPixelFormat color, MTLPixelFormat depth);

/* one presenter: its state, its two functions and its name in the log ("stereo: the presenter's pipelines") */
struct presenter
{
	struct presenter_prepare state;
	presenter_prepare_build build;
	presenter_prepare_built_for built;
	const char *name;
};

/* who asks for a build: a present, which is showing empty frames until it ends; a space's opening, before its first
frame; the launch, which nothing waits for and whose requests are the launch's in the compile ledger whenever they
end */
enum
{
	PRESENTER_BUILD_FOR_PRESENT,
	PRESENTER_BUILD_FOR_SPACE,
	PRESENTER_BUILD_FOR_LAUNCH,
};

/* the one place a presenter is built: under the building mark, which the caller took (atomic_exchange), on
whatever thread */
static inline BOOL presenter_prepare_build_marked(struct presenter *presenter, id<MTLDevice> device, MTLPixelFormat color,
	MTLPixelFormat depth, int asker)
{
	NSTimeInterval started = [NSProcessInfo processInfo].systemUptime;
	BOOL built;

	metal_compile_launch_work(asker == PRESENTER_BUILD_FOR_LAUNCH);
	built = presenter->build(device, color, depth);
	metal_compile_launch_work(0);
	presenter_prepare_built(&presenter->state, built, (uint32_t)color, (uint32_t)depth);
	host_logf(HOST_LOG_INFO, "%s %s after %.0f ms", presenter->name, built ? "are ready" : "failed",
		([NSProcessInfo processInfo].systemUptime - started) * 1e3);
	atomic_store(&presenter->state.building, 0);
	return built;
}

static inline void presenter_prepare_start(struct presenter *presenter, id<MTLDevice> device, MTLPixelFormat color,
	MTLPixelFormat depth, int asker)
{
	if (atomic_exchange(&presenter->state.building, 1))
		return;
	host_logf(HOST_LOG_INFO, "%s: building on a worker for formats %lu and %lu%s", presenter->name, (unsigned long)color,
		(unsigned long)depth, asker == PRESENTER_BUILD_FOR_LAUNCH ? " (the launch)" :
		asker == PRESENTER_BUILD_FOR_SPACE ? " (a space opening)" : "; empty frames until they're ready");
	/* (only a present has frames waiting; the launch's and an opening's builds stay out of the game's way) */
	dispatch_async(dispatch_get_global_queue(asker == PRESENTER_BUILD_FOR_PRESENT ? QOS_CLASS_USER_INTERACTIVE :
		QOS_CLASS_USER_INITIATED, 0), ^
	{
		@autoreleasepool
		{
			presenter_prepare_build_marked(presenter, device, color, depth, asker);
		}
	});
}

/* a present's pipelines: 1 ready, 0 failed (not tried again for the same formats), -1 building (present an empty
frame) */
static inline int presenter_prepare_ready(struct presenter *presenter, BOOL background, id<MTLDevice> device,
	MTLPixelFormat color, MTLPixelFormat depth)
{
	/* (before built: a build is writing what it reads) */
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
		/* (under the mark too: a space's opening on another thread must not build beside it) */
		if (atomic_exchange(&presenter->state.building, 1))
			return -1;
		return presenter_prepare_build_marked(presenter, device, color, depth, PRESENTER_BUILD_FOR_PRESENT) ? 1 : 0;
	case PRESENTER_PREPARE_START:
		presenter_prepare_start(presenter, device, color, depth, PRESENTER_BUILD_FOR_PRESENT);
		return -1;
	default:
		return -1;
	}
}

/* The launch's build and a space's opening (asker): always on a worker, whether or not the game's own compiles run
off its thread, since nothing waits for it. A present that comes before it ends shows empty frames. */
static inline void presenter_prepare_warm(struct presenter *presenter, id<MTLDevice> device, MTLPixelFormat color,
	MTLPixelFormat depth, int asker)
{
	if (atomic_load(&presenter->state.building))
		return;
	if (presenter_prepare_step(&presenter->state, presenter->built(color, depth), 1, (uint32_t)color, (uint32_t)depth) ==
		PRESENTER_PREPARE_START)
		presenter_prepare_start(presenter, device, color, depth, asker);
}

/* the launch's formats, and a layer's kept for the next launch */
#define PRESENTER_FORMATS_KEY @"presenter.drawable_formats"

static inline struct presenter_formats presenter_formats_at_launch(void)
{
	struct presenter_formats formats = { (uint32_t)PRESENTER_COLOR_FORMAT, (uint32_t)PRESENTER_DEPTH_FORMAT };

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
