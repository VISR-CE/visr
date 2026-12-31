#include "host_app_version.h"
#include "host_startup.h"
#include "host_main_thread.h"
#include "host_present_stall.h"
#include "astc_policy.h"
#include "host_perf_hooks.h"
#include "host_perf_metal.h"
#include "dynamic_resolution.h"
#include "host_development_env.h"
/*
GPU_METAL.M

The Metal backend of gpu.h (display.renderer = "metal"), in the iOS and tvOS
host. It reports the capabilities GL reports on Apple's OpenGL ES 3.0, so the
front end does exactly what it does under GL, and it reproduces GL's results
where Metal works differently:

- GL applies every upload in order with the draws around it; Metal runs a
  frame's commands after they are recorded. A CPU write into a buffer or
  texture that a recorded or running command buffer reads gets new storage
  instead ("renaming", buffer_write and texture_upload).
- Frames in flight are bounded by a semaphore with FRAMES slots, signaled when
  each frame's last command buffer completes; per-frame memory (streams,
  constant snapshots) has a slot per frame.
- Render passes begin at the first draw or clear for a pair of targets and end
  when the pair changes, at copies, mipmap generation, readback and Present.

Every entry point runs in an autorelease pool: the guest runs on the UI thread
but never returns to its run loop, which would otherwise drain them.
*/

#if HALO_NATIVE_MAC
#import <AppKit/AppKit.h>
#include "host_macos.h"
#else
#import <UIKit/UIKit.h>
#endif
#include "host_external.h"
#include "gpu.h"
#include "../../runtime/shader_record.h"
#include "hdr_light.h"
#include "scene_readback.h"
#include "generic_constants.h"
#include "../../runtime/generic_key_mark.h"
#include "ios_host.h"
#include "metal_state_cache.h"
#include "metal_scene_park.h"
#include "metal_compute_grid.h"
#include "metal_gate.h"
/* GPU_VALIDATION_REPORT: this backend's fallbacks and skips, by name, in a
build with render validation; nothing otherwise */
#include "gpu_validate.h"
#include "gpu_stream_ring.h"
#include "frame_waits.h"
#include "host_frame_timeline.h"
#include "metal_allocation.h"
#include "metal_compile_async.h"
#include "metal_compile_progress.h"
#include "metal_compile_calls.h"
#include "metal_utility_set.h"
#include "host.h"
#include "host_player_text.h"
#include "host_benchmark.h"
#include "host_benchmark_offscreen.h"
#import "host_data_updates.h"
#include "gpu_metal_presentation.h"
#include "../../linux/game/light_visibility.h" /* the light map's slot and values rows */
#include "blue_noise.h"
#include "halo_display.h"
#include "depth_decode.h"
#include "host_output_cap.h"
#include "host_output_sync.h"
#include "host_window_stats.h"
#include "host_game_thread.h"
#include "host_turn_warp.h"
#include "host_external.h"

#import <Metal/Metal.h>
#import <objc/runtime.h> /* a picture's HDR scale, carried by the texture (hdr_picture_scale) */
#import <QuartzCore/CAMetalLayer.h>
#import <QuartzCore/QuartzCore.h>
#include <TargetConditionals.h>
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV && !TARGET_OS_VISION
#define HALO_DUO_DUAL 1
#include "host_duo_dual.h"
#include "host_posture_layout.h"
#else
#define HALO_DUO_DUAL 0
#endif
#if __has_include(<MetalFX/MetalFX.h>) && !TARGET_OS_SIMULATOR
#import <MetalFX/MetalFX.h>
#define HAVE_METALFX 1
#endif
#include <math.h>
#include <os/lock.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/resource.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <os/workgroup.h>
#include <AudioToolbox/AudioWorkInterval.h>

/* the platform layer's (host_gpu.c) */
void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));

/* frames in flight, as gpu_gl.c's STREAM_BUFFER_RING */
#define FRAMES 3
/* the size of a stream or snapshot chunk: gpu_gl.c's STREAM_BUFFER_SIZE */
#define CHUNK_SIZE (16 * 1024 * 1024)
/* the size of a chunk of the encoder's own fan and loop indices: a few hundred KB a frame at most */
#define ENCODE_CHUNK_SIZE (2 * 1024 * 1024)
/* constant buffer offsets: Metal's strictest alignment on any family */
#define CONSTANT_ALIGNMENT 256

/* ---------- records

Handles index tables of these; 0 is none. */

@interface MetalTexture : NSObject
{
@public
	struct gpu_texture_description description;
	id<MTLTexture> texture;          /* nil until an upload texture's first upload */
	unsigned long levels;            /* description.levels, at most what the size allows */
	uint64_t used;                   /* the last command buffer serial that read or wrote it */
	/* gpu_texture_set_content: the picture's part of a render target
	allocated at dynamic resolution's ceiling, from the top left; 0 for the
	whole texture */
	uint32_t content_width, content_height;
	/* gpu_texture_set_content was called: dynamic resolution's pooled scene target, whatever its content now */
	BOOL pooled;
	/* a render target made linear for views of its rectangles (gpu_metal_texture_copy_rects): its buffer and row
	pitch */
	id<MTLBuffer> linear_buffer;
	unsigned long linear_pitch;
	/* a texture that is a view of another's rectangle: that texture (as it was when the view was made), and the
	view's offset in its buffer */
	id<MTLTexture> view_parent;
	unsigned long view_offset;
	/* and that texture's handle, so that using or checking the view uses or checks its parent too
	(native_side_allowed, the native_pass draw check) */
	gpu_texture view_parent_handle;
	/* multisampling (gpu_texture_multisample): the multisampled storage
	draws go to, which every pass resolves into texture as it ends; its
	samples a pixel (0: none); and whether it lacks texture's pixels (new, or
	its samples dropped at the end of a frame), so that a pass that loads it
	first draws texture into it (multisample_fill) */
	id<MTLTexture> multisample;
	uint32_t samples;
	BOOL multisample_stale;
	/* the samples live only in tile memory (memoryless, msaa_samples_kept
	NO): every pass resolves them and drops them, and a pass that loads them
	first draws the resolved texture back into them (multisample_fill) */
	BOOL multisample_memoryless;
	uint64_t written;                /* the write_epoch of the last pass or blit that wrote it */
}
@end
@implementation MetalTexture
@end

@interface MetalBuffer : NSObject
{
@public
	id<MTLBuffer> buffer;
	uint64_t used;
	BOOL transient;                  /* a stream chunk: never renamed */
}
@end
@implementation MetalBuffer
@end

@interface MetalShader : NSObject
{
@public
	id<MTLFunction> function;
	/* a pixel shader's text, and its compilations with exact border colors
	(exact_borders), compiled on first use: one for each EXACT_BORDERS mask,
	nil until tried, and a bit per mask tried */
	NSString *source;
	id<MTLFunction> exact[16];
	uint16_t exact_tried;
	/* a pixel shader lit per pixel (created with GPU_SHADER_READS_CONSTANTS):
	it reads the vertex constants at fragment buffer 4 (bind_constants) */
	BOOL reads_constants;
	/* a pixel shader that traces an object shadow (created with GPU_SHADER_TRACES_SHADOW): its draws bind the shadow's
	acceleration structure and basis (traced_draw_bind), and its pipelines keep the smallest penumbra radius in
	alpha (pipeline_descriptor) */
	BOOL traced_shadow;
	/* a pixel shader that traces a dynamic light (created with GPU_SHADER_TRACES_LIGHT): its draws bind the blockers
	and the light (traced_light_bind) */
	BOOL traced_light;
	/* a pixel shader that reads a flashlight shadow map (created with GPU_SHADER_READS_LIGHT_MAP) */
	BOOL reads_light_map;
	/* a pixel shader made from the generic shader library (display.shader_library; generic_function): its key,
	which its exact-border variants are specialized from instead of compiled from source */
	BOOL generic;
	uint8_t generic_key[GENERIC_PIXEL_KEY_SIZE];
	/* a vertex shader's library, and its function specialized for each set
	of attribute kinds it is drawn with (vertex_function) */
	id<MTLLibrary> library;
	NSMutableDictionary<NSData *, id<MTLFunction>> *specialized;
	/* entered while its library compiles on a worker thread (warming, or
	display.async_shaders): a pipeline that needs it is built once it's
	empty (pipeline_request). The worker writes the fields above before it
	leaves. Specializations and variants are made under @synchronized on
	the record, since workers make them too */
	dispatch_group_t compiled;
}
@end
@implementation MetalShader
@end

/* a handle table: index 0 holds NSNull. objects owns the records; lookup
mirrors them as plain pointers, which table_get reads: a draw looks up 20 or
more handles, and each was a message and an autoreleased return before */
@interface MetalTable : NSObject
{
@public
	NSMutableArray *objects;
	NSMutableIndexSet *free_handles;
	__unsafe_unretained id *lookup;
	NSUInteger lookup_capacity;
}
@end
@implementation MetalTable
- (instancetype)init
{
	if ((self = [super init]))
	{
		objects = [NSMutableArray arrayWithObject:[NSNull null]];
		free_handles = [NSMutableIndexSet indexSet];
	}
	return self;
}
- (void)mirror:(NSUInteger)handle object:(id)object
{
	if (handle >= lookup_capacity)
	{
		NSUInteger capacity = lookup_capacity ? lookup_capacity : 1024;

		while (capacity <= handle)
			capacity *= 2;
		lookup = (__unsafe_unretained id *)realloc((void *)lookup, capacity * sizeof(*lookup));
		memset((void *)(lookup + lookup_capacity), 0, (capacity - lookup_capacity) * sizeof(*lookup));
		lookup_capacity = capacity;
	}
	lookup[handle] = object;
}
- (uint32_t)add:(id)object
{
	NSUInteger handle = free_handles.firstIndex;

	if (handle == NSNotFound)
	{
		[objects addObject:object];
		handle = objects.count - 1;
	}
	else
	{
		[free_handles removeIndex:handle];
		objects[handle] = object;
	}
	[self mirror:handle object:object];
	return (uint32_t)handle;
}
- (void)remove:(uint32_t)handle
{
	if (!handle || handle >= objects.count || objects[handle] == [NSNull null])
		return;
	objects[handle] = [NSNull null];
	[self mirror:handle object:nil];
	[free_handles addIndex:handle];
}
@end

/* ---------- state */

static id<MTLDevice> device;
static id<MTLCommandQueue> queue;
static CAMetalLayer *layer;
static int perf_output = 1;
/* reversed-Z (see depth_compare_function) */
static float reversed_depth(float depth);
@class MetalTexture;
/* foveated eyes' targets (the foveation section) */
static BOOL foveation_sizes(MetalTexture *record, MTLSize *screen, MTLSize *physical);
static id<MTLTexture> foveation_resolve(MetalTexture *record, NSUInteger width, NSUInteger height);
#include "host_config.h"
#include "host_fixed_date.h"
#include "crt_shader.h"
#include "present_crop_shader.h"
#include "../../linux/src/port_graphics_modes.h"
#include "../../linux/include/halo_level_stencil.h"
#include "../../linux/src/traced_shadows_format.h"
#include <sys/stat.h>
#include "host_frame_pacer.h"
/* the pacer's rules and helpers are plain C, usable on every platform (host_frame_pacer.h turns the pacer itself off
for visionOS and keeps only its stubs) */
#include "frame_pacer.h"
#include "frame_deadline.h"
#include "visibility_history.h"
#include "visibility_ring.h"
#include "host_stereo.h"
#if TARGET_OS_VISION
#include "host_theater.h"
#include "host_stereo_hud.h"
#include "host_stereo_measure.h"
#include "host_stereo_cadence.h"
/* a Compositor-paced frame's measurements, from every present path that shows one (with the stereo frame times) */
static void stereo_pacing_count(int view, id<MTLTexture> picture);
/* the cut's fade through black (gpu_metal_present_stereo) */
static float stereo_cut_brightness(int view, int covered, int requested);
#endif
static MetalTable *textures, *buffers, *shaders;
static int metal_debug;
/* display.compressed_textures, where the GPU has BC formats: DXT textures
upload as they are, not decoded to BGRA8 (gpu_capabilities.s3tc) */
static BOOL compressed_textures;
static BOOL astc_textures;
/* gpu_capabilities.upscaled_format: the block format of the upscaled
textures' records (GPU_FORMAT_BC7 or GPU_FORMAT_ASTC4X4), or 0 */
static uint8_t upscaled_format;
/* debug.metal_specialize = false: vertex_function returns the unspecialized
function, its fallback when specializing fails */
static BOOL specialize_off;
/* gpu_capabilities.base_vertex: indexed draws pass their base vertex, which
needs GPU family Apple3 (an A9) or a Mac; an A8 (the Apple TV HD) has no
base vertex drawing, so there, and with debug.metal_base_vertex = false, the
front end rebases each draw's indices and the draws take none */
static BOOL base_vertex_draws;
/* debug.fixed_timestep: visibility answers wait for the GPU (visibility_result) */
static BOOL visibility_wait;
/* visibility tests count the samples that passed (MTLVisibilityResultModeCounting,
GPU_OCCLUSION_EXACT) where the GPU can: from the A9's family (Apple3) and on
every Mac. An A8 only says whether any passed (GPU_OCCLUSION_ANY_SAMPLE). */
static BOOL visibility_counts;
/* an answer: the serial of the command buffer that gave it over the count
(or the yes-or-no), which fits a 4K frame's pixels three times over */
#define VISIBILITY_COUNT_BITS 25
#define VISIBILITY_COUNT_MAXIMUM ((1ull << VISIBILITY_COUNT_BITS) - 1)

/* the open command buffer and render pass */
static id<MTLCommandBuffer> commands;
static id<MTLRenderCommandEncoder> encoder;
/* what encoder holds, to skip calls that set it again (metal_state_cache.h;
debug.metal_state_cache) */
static struct metal_state_cache state_cache;
/* the encoder's depth clip mode: 1 after setDepthClipMode:MTLDepthClipModeClamp
(only the first-person body's draws, gpu_raster_state.depth_clamp); outside
the state cache, so a frame with no such draw makes no call and counts none */
static int encoder_depth_clamp;
_Static_assert(GPU_STAGE_COUNT == 4 && GPU_ATTRIBUTE_COUNT == 16, "metal_state_cache.h's slots");
static gpu_texture pass_color, pass_depth;
static unsigned long pass_commands;
/* the open pass's samples a pixel (1 unless multisampled), and its color
target when that is multisampled, whose store is decided when the pass ends
(pass_finish_open) */
static uint32_t pass_samples = 1;
static __unsafe_unretained MetalTexture *pass_multisample_color;
/* the open pass's depth-stencil target is multisampled, resolved into its texture as the pass ends */
static BOOL pass_multisample_depth;
static __unsafe_unretained MetalTexture *pass_multisample_depth_record;

/* Multisampling's storage (display.anti_aliasing "msaa2x" to "msaa8x"). A multisampled color target's samples are
memoryless: each pass resolves them into the target's texture and drops them, and a later pass that loads the target
first draws the resolved picture back into every sample (multisample_fill) from a copy of it, so no pass reads a
texture it also resolves into. Depth and stencil keep their samples between the passes of a frame: drawn back from a
resolved depth, a sample would take its pixel's nearest depth rather than its own, and the game's later passes that
test depth for equality (multipass lighting) would miss most samples. At the end of a frame every target is resolved
(an eye's depth is what the Compositor reprojects with) and its samples dropped; a next frame's pass that loads them
rather than clearing draws them back. For measuring the earlier design: HALO_MSAA_KEEP_SAMPLES=1 stores color's
samples between passes too, and HALO_MSAA_FILL_DIRECT=1 fills from the resolved texture itself rather than a copy. */
static BOOL msaa_keep_samples, msaa_fill_direct, msaa_stencil_export;
static int msaa_options_read;

static void msaa_options(void)
{
	const char *keep, *direct;

	if (msaa_options_read)
		return;
	msaa_options_read = 1;
	keep = host_development_getenv("HALO_MSAA_KEEP_SAMPLES");
	direct = host_development_getenv("HALO_MSAA_FILL_DIRECT");
	msaa_keep_samples = keep && *keep == '1';
	msaa_fill_direct = direct && *direct == '1';
	msaa_stencil_export = metal_pass(METAL_PASS_MSAA_STENCIL_FILL);
	platform_log("Metal: multisampling keeps %s samples between passes and fills them from %s; stencil %s written by "
		"a fragment shader", msaa_keep_samples ? "every target's" : "depth's and stencil's",
		msaa_fill_direct ? "the resolved texture itself" : "a copy of it", msaa_stencil_export ? "can be" : "cannot be");
}
static uint32_t perf_pass_token;
/* the open command buffer's serial; every earlier one has been committed */
static uint64_t current_serial = 1;
static _Atomic uint64_t completed_serial;
/* the latest command buffer committed, which completes after every earlier one */
static id<MTLCommandBuffer> last_committed;

/* frames */
static dispatch_semaphore_t frame_slots;
static int frame_started;
static unsigned long frame_slot;
static unsigned long frames;
static unsigned long renames;

/* frame pacing (pacing_schedule): GPU time of completed command buffers, and
the time this frame's CPU spent waiting rather than working */
static _Atomic uint64_t pacing_gpu_nanoseconds;
/* The GPU runs consecutive frames' command buffers overlapped (the next one
starts while the last finishes), so their start-to-end spans overlap: adding
them up counted the shared time twice. pacing_gpu_nanoseconds counts only the
time some command buffer was running, from the spans' union. Completion
handlers can run on several threads, hence the lock. */
static os_unfair_lock gpu_busy_lock = OS_UNFAIR_LOCK_INIT;
static CFTimeInterval gpu_busy_until;
/* Spans the union can't use: a failed buffer's, no times (none, or an end before
the start), no length (start and end the same), an end after the
completion handler that reports it (a time on another clock), or longer than any
frame. One end in the future once raised gpu_busy_until past every later span,
and every frame after it had no GPU time: an Apple TV HD's reports lost it for
the rest of a launch from one moment in a run. The counts, and those of the
spans used, let pacing_schedule tell a frame with no measurement from one the
GPU was idle for (gpu_metal_gpu_spans). */
static _Atomic uint64_t gpu_spans_used, gpu_spans_refused;

/* the last refused span, for the benchmark's log (gpu_metal_gpu_spans_summary) */
static struct
{
	const char *why;
	CFTimeInterval start, end, now;
} gpu_refused_last;

static void gpu_busy_refused(const char *why, CFTimeInterval start, CFTimeInterval end, CFTimeInterval now)
{
	uint64_t refused = atomic_fetch_add(&gpu_spans_refused, 1) + 1;

	os_unfair_lock_lock(&gpu_busy_lock);
	gpu_refused_last.why = why;
	gpu_refused_last.start = start;
	gpu_refused_last.end = end;
	gpu_refused_last.now = now;
	os_unfair_lock_unlock(&gpu_busy_lock);

	/* (the first few, then now and then: enough to see which clock they're on) */
	if (refused <= 4 || refused % 10000 == 0)
		platform_log("Metal: GPU time of a command buffer not counted (%s): start %.6f, end %.6f, now %.6f; %llu so far",
			why, start, end, now, (unsigned long long)refused);
}

/* returns the time it counted (0 or more), or a negative number for a span it refused */
static CFTimeInterval gpu_busy_add(CFTimeInterval start, CFTimeInterval end)
{
	CFTimeInterval counted = 0.0, now = CACurrentMediaTime();

	if (!(start > 0.0) || !(end >= start))
	{
		gpu_busy_refused("no times", start, end, now);
		return -1.0;
	}
	if (end == start)
	{
		gpu_busy_refused("no length", start, end, now);
		return -1.0;
	}
	/* (a small allowance for the clocks' rounding) */
	if (end > now + 0.01)
	{
		gpu_busy_refused("ends after it was reported", start, end, now);
		return -1.0;
	}
	if (end - start > 10.0)
	{
		gpu_busy_refused("longer than any frame", start, end, now);
		return -1.0;
	}
	atomic_fetch_add(&gpu_spans_used, 1);
	os_unfair_lock_lock(&gpu_busy_lock);
	if (end > gpu_busy_until)
	{
		counted = end - (start > gpu_busy_until ? start : gpu_busy_until);
		gpu_busy_until = end;
	}
	os_unfair_lock_unlock(&gpu_busy_lock);
	if (counted > 0.0)
		atomic_fetch_add(&pacing_gpu_nanoseconds, (uint64_t)(counted * 1e9));
	return counted;
}

/* command buffers that failed (their status an error): how many, and the last
one's error, for the benchmark's log. A failed buffer drew nothing, and its
times are not the GPU's work. */
static uint64_t gpu_failed_buffers;
static char gpu_failed_first[200], gpu_failed_last[200];

/* a completed command buffer's GPU time, into the union: what it added there (gpu_busy_add) */
static CFTimeInterval gpu_busy_count(id<MTLCommandBuffer> completed)
{
	if (completed.status == MTLCommandBufferStatusError)
	{
		os_unfair_lock_lock(&gpu_busy_lock);
		snprintf(gpu_failed_last, sizeof(gpu_failed_last), "%s %ld: %s", completed.error.domain.UTF8String,
			(long)completed.error.code, completed.error.localizedDescription.UTF8String);
		/* (after one GPU error the system can refuse every later buffer, "Ignored (for causing prior/excessive
		GPU errors)": the first says what went wrong) */
		BOOL first = !gpu_failed_buffers++;

		if (first)
			snprintf(gpu_failed_first, sizeof(gpu_failed_first), "%s at %.6f", gpu_failed_last, CACurrentMediaTime());
		os_unfair_lock_unlock(&gpu_busy_lock);
		/* (in the host's log, which every device keeps) */
		if (first)
		{
			NSArray *encoders = completed.error.userInfo[MTLCommandBufferEncoderInfoErrorKey];

			host_logf(HOST_LOG_ERROR, "Metal: the first command buffer to fail: %s (%s, %lu encoders known)", gpu_failed_first,
				completed.label.UTF8String ?: "unlabeled", (unsigned long)encoders.count);
			/* (debug.gl_debug: each encoder's state, which names the one the GPU faulted or hung in) */
			for (id<MTLCommandBufferEncoderInfo> info in encoders)
			{
				static const char *const states[] = { "unknown", "completed", "affected", "pending", "faulted" };
				long state = (long)info.errorState;

				host_logf(HOST_LOG_ERROR, "Metal:   encoder %s: %s%s%s", info.label.UTF8String ?: "unlabeled",
					state >= 0 && state < 5 ? states[state] : "?", info.debugSignposts.count ? ", in " : "",
					info.debugSignposts.count ? [info.debugSignposts componentsJoinedByString:@" > "].UTF8String : "");
			}
		}
		gpu_busy_refused("failed", completed.GPUStartTime, completed.GPUEndTime, CACurrentMediaTime());
		return -1.0;
	}
	return gpu_busy_add(completed.GPUStartTime, completed.GPUEndTime);
}

/* Each frame's own GPU time, for the pacer's extended late start (frame_pacer_frame_finished): what its command
buffers added to the union, summed as they complete, by the frame's number. The frame's last buffer takes the sum.
frame_display_waited is the frame's wait for the display inside its Present, set there before that buffer is committed. */
static _Atomic uint64_t frame_gpu_nanoseconds[FRAME_PACER_EXTENDED_FRAMES];
static double frame_display_waited;

static void frame_gpu_count(unsigned long frame, id<MTLCommandBuffer> completed, BOOL frame_end, double waited)
{
	CFTimeInterval counted = gpu_busy_count(completed);

	if (counted > 0.0)
		frame_pacer_gpu_add(&frame_gpu_nanoseconds[frame % FRAME_PACER_EXTENDED_FRAMES], frame, (uint64_t)(counted * 1e9));
	if (frame_end)
	{
		uint64_t nanoseconds = frame_pacer_gpu_take(&frame_gpu_nanoseconds[frame % FRAME_PACER_EXTENDED_FRAMES], frame);

		frame_pacer_frame_finished(frame, counted >= 0.0 ? completed.GPUEndTime : 0.0, (double)nanoseconds / 1e9, waited);
	}
}

/* Both callers must agree: an import frame cannot wait for a display slot
   before gpu_metal_present selects its private target. */
static int render_offscreen_active(void)
{
    return host_render_offscreen_frame(host_benchmark_offscreen_active(),
        host_map_pictures_import_stage(), TARGET_OS_VISION);
}

/* host_benchmark.m: the spans used and refused since launch, and the last
refused one, as text for a run's log (platform_log's lines are not kept on
every device) */
void gpu_metal_gpu_spans_summary(char *text, size_t size)
{
	os_unfair_lock_lock(&gpu_busy_lock);
	if (gpu_refused_last.why)
		snprintf(text, size, "%llu command buffers' GPU times used and %llu not, the last (%s): start %.6f, end %.6f, "
			"now %.6f", (unsigned long long)atomic_load(&gpu_spans_used), (unsigned long long)atomic_load(&gpu_spans_refused),
			gpu_refused_last.why, gpu_refused_last.start, gpu_refused_last.end, gpu_refused_last.now);
	else
		snprintf(text, size, "%llu command buffers' GPU times used and none refused",
			(unsigned long long)atomic_load(&gpu_spans_used));
	if (gpu_failed_buffers)
	{
		size_t used = strlen(text);

		snprintf(text + used, size - used, "; %llu failed, the first with %s; the last with %s",
			(unsigned long long)gpu_failed_buffers, gpu_failed_first, gpu_failed_last);
	}
	os_unfair_lock_unlock(&gpu_busy_lock);
}

/* whether the GPU time since the last call (*used and *refused, the counts
then) is a measurement: no if every span that came in was refused */
static inline BOOL gpu_metal_gpu_spans(uint64_t *used, uint64_t *refused)
{
	uint64_t now_used = atomic_load(&gpu_spans_used), now_refused = atomic_load(&gpu_spans_refused);
	BOOL measured = now_used != *used || now_refused == *refused;

	*used = now_used;
	*refused = now_refused;
	return measured;
}
/* (a frame's waits, which are not its work, are frame_waits.h's: taken by every present, shown or not) */

#if TARGET_OS_VISION
/* the presenters' command buffers (host_stereo.m, host_theater.m): their GPU
time counts with the game's, so stereo's frame-time line has the whole
frame's */
void gpu_metal_count_gpu_time(id<MTLCommandBuffer> commands)
{
	[commands addCompletedHandler:^(id<MTLCommandBuffer> completed)
	{
		gpu_busy_count(completed);
	}];
}
#endif

/* ---------- visibility tests: state (the functions are after the draws)

A test counts into entries of a ring in a shared buffer, in Metal's boolean
mode, one entry for each render pass its draws reach: a pass writes its
entries when it ends, over what they held. When a test ends, its slot and
entries join the open command buffer's list, and that buffer's completion
handler ORs each test's entries into the slot's answer, so an answer read
frames later doesn't depend on a ring entry that has since been reused. An
entry is not handed out again until that handler has read it
(visibility_ring.h, with the ring's size). */

/* what a command buffer's completion handler resolves */
struct visibility_pending
{
	uint32_t slot, first, count;
	/* the test's entry in its slot's history (visibility_latency), or UINT32_MAX */
	uint32_t history;
};

/* answers by fixed latency (gpu_metal_visibility_latency_set; the rules: visibility_history.h) */
static struct visibility_history *visibility_histories;
static int visibility_latency;

static id<MTLBuffer> visibility_buffer;
/* each slot's answer as (serial << 1) | answer, written by completion
handlers before they store completed_serial. Metal doesn't promise handlers
run in commit order, so a handler keeps the answer from the latest serial */
static _Atomic uint64_t visibility_answers[GPU_VISIBILITY_SLOTS];
static struct visibility_ring visibility_ring;
static struct
{
	int active;
	unsigned long first, count;        /* the active test's entries */
	int entry_open;                    /* the open pass counts into entry first + count - 1 */
	NSMutableData *pending;            /* the open command buffer's struct visibility_pending list */
	struct
	{
		unsigned long first, count;
		uint64_t serial;
	} slots[GPU_VISIBILITY_SLOTS];
} visibility;

/* ---------- transient memory: a frame slot's constant snapshots and the
indices the encoder writes for fans and loops, in chunks that live until the
slot's frame comes around again. The front end's streams are the producer's
(producer_streams, below) */

struct transient
{
	/* chunk handles in the buffer table */
	gpu_buffer chunks[GPU_STREAM_RING_CHUNKS];
	unsigned long chunk_count, chunk, offset;
	/* the smallest chunk made */
	unsigned long chunk_size;
};

static struct transient encode_streams[FRAMES] = {
	[0 ... FRAMES - 1] = { .chunk_size = ENCODE_CHUNK_SIZE },
}, snapshots[FRAMES] = {
	[0 ... FRAMES - 1] = { .chunk_size = CHUNK_SIZE },
};

/* a handle's record, or nil: an array read, with no message. Macros, not functions: a function returning the
record makes ARC retain it for the return and release it after, even inlined (about a sixth of a draw's own
time in gpu_metal_draw went to retains and releases); read straight from lookup, a record assigned to an
__unsafe_unretained variable or passed on is not retained, and one assigned to a strong variable still is */
#define table_get(table, handle) ((uint32_t)(handle) < (table)->lookup_capacity ? (table)->lookup[(uint32_t)(handle)] : nil)
#define buffer_record(handle) ((MetalBuffer *)table_get(buffers, (handle)))
#define texture_record(handle) ((MetalTexture *)table_get(textures, (handle)))

/* ---------- buffers the device may have no memory for (metal_allocation.h): asked for again once the GPU has
finished what is committed, and nil only then. The first request is the plain one, so nothing here runs while
memory lasts */
static void *shared_buffer_make(void *context, unsigned long length)
{
	(void)context;
	return (__bridge_retained void *)[device newBufferWithLength:length options:MTLResourceStorageModeShared];
}

static void allocation_wait(void *context)
{
	(void)context;
	[last_committed waitUntilCompleted];
}

static id<MTLBuffer> shared_buffer(unsigned long length, const char *purpose)
{
	unsigned waits;
	id<MTLBuffer> made = (__bridge_transfer id<MTLBuffer>)metal_allocate_patiently(shared_buffer_make, allocation_wait,
		NULL, length, &waits);

	if (waits)
		platform_log("Metal: no memory for %s (%lu bytes); %s after waiting for the GPU", purpose, length,
			made ? "there was" : "still none");
	return made;
}

/* room for size bytes at alignment in the current chunk, moving to the next
(created as needed, never smaller than its chunk_size) when it doesn't fit; never
wraps, since recorded draws may still read what is behind */
static MetalBuffer *transient_room(struct transient *memory, uint32_t size, uint32_t alignment)
{
	MetalBuffer *record;

	for (;;)
	{
		if (memory->chunk < memory->chunk_count)
		{
			record = buffer_record(memory->chunks[memory->chunk]);
			memory->offset = (memory->offset + alignment - 1) & ~(unsigned long)(alignment - 1);
			if (memory->offset + size <= record->buffer.length)
				return record;
			memory->chunk++;
			memory->offset = 0;
			continue;
		}
		if (memory->chunk_count == sizeof(memory->chunks) / sizeof(memory->chunks[0]))
			host_crash("Metal: a frame streamed more than %lu chunks", memory->chunk_count);
		{
			/* (made before its record is filed: a record with no buffer would hold nothing, and take one of the
			set's chunks for the rest of the launch) */
			unsigned long length = metal_chunk_length(size, memory->chunk_size);
			id<MTLBuffer> made = shared_buffer(length, "a chunk of a frame's constants or indices");

			if (!made)
				host_crash("Metal: no memory for a %lu-byte chunk of a frame's constants or indices", length);
			record = [MetalBuffer new];
			record->buffer = made;
		}
		record->transient = YES;
		memory->chunks[memory->chunk_count++] = [buffers add:record];
	}
}

static void transient_reset(struct transient *memory)
{
	memory->chunk = 0;
	memory->offset = 0;
}

/* ---------- command buffers and frames */

static BOOL busy(uint64_t used)
{
	return used > atomic_load(&completed_serial);
}

static unsigned frame_upscale_paths;
static unsigned perf_group = HOST_PERF_SCENE;
/* the frame's command buffers are still the scene's (the timing fallback's check, host_perf_metal_command_span) */
static int perf_scene_open = 1;
static unsigned perf_scene_width, perf_scene_height, perf_scene_views;
/* the scene's lines this frame (its content), under its allocation's height */
static unsigned perf_scene_lines;
static CFTimeInterval perf_gpu_waited;
static uint64_t perf_presentation_budget;

/* development builds: the per-frame state (the frame slot, the open command buffer) is touched by one thread, the
one that began the first frame (the encode queue's consumer, gpu_owner_check.h, checks the operations; this checks
the backend's own paths into it, such as an output change run on another thread). Reported once */
#ifdef HALO_DEVELOPMENT_HOOKS
static pthread_t encode_owner;
static BOOL encode_owner_known, encode_owner_reported;

/* (frame_begin runs at the start of every command_buffer() call, so its check covers every path that encodes) */
static void encode_thread_check(const char *where)
{
	if (!encode_owner_known)
	{
		encode_owner = pthread_self();
		encode_owner_known = YES;
	}
	else if (!pthread_equal(encode_owner, pthread_self()) && !encode_owner_reported)
	{
		encode_owner_reported = YES;
		platform_log("Metal: %s ran on a thread other than the one encoding frames (reported once)", where);
	}
}

/* the encode thread was switched (host_gpu_dispatch.c): the next frame's thread is the owner from here */
void gpu_metal_encode_owner_reset(void)
{
	encode_owner_known = encode_owner_reported = NO;
}
#else
#define encode_thread_check(where) ((void)0)
void gpu_metal_encode_owner_reset(void)
{
}
#endif

/* waits for the frame slot about to be reused, once per frame, before
anything writes into its transient memory */

static void frame_begin(void)
{
	CFTimeInterval waited;

	encode_thread_check("frame_begin");
	if (frame_started)
		return;
	waited = CACurrentMediaTime();
	dispatch_semaphore_wait(frame_slots, DISPATCH_TIME_FOREVER);
	frame_waits_add_slot(waited, CACurrentMediaTime());
	transient_reset(&encode_streams[frame_slot]);
	transient_reset(&snapshots[frame_slot]);
	frame_upscale_paths = 0;
	perf_group = HOST_PERF_SCENE;
	perf_scene_open = 1;
	perf_scene_width = perf_scene_height = perf_scene_views = perf_scene_lines = 0;
	frame_started = 1;
}

static id<MTLCommandBuffer> command_buffer(void)
{
	frame_begin();
	if (!commands)
	{
		MTLCommandBufferDescriptor *descriptor = [MTLCommandBufferDescriptor new];

		/* each encoder's execution status in a failed buffer's error, only
		with debug.gl_debug: a debugging aid, for which the driver keeps
		track of every encoder of every frame. A failure is logged either
		way (commit). */
		if (metal_debug)
			descriptor.errorOptions = MTLCommandBufferErrorOptionEncoderExecutionStatus;
		commands = [queue commandBufferWithDescriptor:descriptor];
		if (metal_debug)
			commands.label = [NSString stringWithFormat:@"frame %lu", frames];
	}
	return commands;
}

/* the open pass's depth-stencil target, whose store is decided when the pass
ends (pass_finish) */
static id<MTLTexture> pass_depth_texture;
#if HALO_TURN_WARP_HOST
/* display.turn_warp: the depth texture last drawn with each color target, and that target: the scene's depth
for the re-aim when another target's pass came between the scene's last draw and its hand-over (a view that draws a
texture of its own late, as some of Blood Gulch's do, left the frame with no depth, so no gun mask and no mesh) */
static id<MTLTexture> warp_depth_texture;
static gpu_texture warp_depth_color;
#endif

/* (the open pass's limit, as pass_traffic_count saw it: zero for a pass that
covers its targets whole) */
static NSUInteger pass_traffic_width, pass_traffic_height;

static void pass_attachment_traffic(id<MTLTexture> texture, NSUInteger width, NSUInteger height, MTLLoadAction load,
	MTLStoreAction store, double bytes_per_pixel);

/* debug.gl_debug: one frame in every 600 has its render passes and blits
listed, in the order the GPU runs them, and logged at its Present, so a GPU
trace's encoders can be matched with their targets and load and store actions;
nil in every other frame */
static NSMutableString *pass_log;

static const char *load_name(MTLLoadAction load)
{
	return load == MTLLoadActionLoad ? "load" : load == MTLLoadActionClear ? "clear" : "dontcare";
}

static const char *store_name(MTLStoreAction store)
{
	return store == MTLStoreActionStore ? "store" : store == MTLStoreActionDontCare ? "dontcare" : "unknown";
}

/* display.native_hud: the pass on the display-sized back buffer, which
gpu_metal_upscale opens in a command buffer of its own (the frame's earlier
passes are committed first) and the HUD's draws continue. The HUD leaves it
for a moment to draw into a small target of its own (the motion tracker's
blips) and comes back to draw that target over the scene; ending the pass
there and opening it again would store the whole back buffer and load it
back, every frame. So a pass that interrupts it is encoded in another command
buffer, with the display-sized pass's encoder set aside still open (parked),
and that buffer is committed first when the draws come back: Metal runs
command buffers in the order they are committed, so the interrupting pass
runs after the scene and before the whole display-sized pass, the draws made
before it included. That is the order the game asked for only if the
interrupting pass neither reads what those earlier draws wrote nor writes
what they read, which is checked: it may not sample the back buffer
(gpu_metal_draw), and its targets may not have been used in the display-sized
pass's command buffer (native_side_allowed). Otherwise the pass ends and
reopens, in order.

The scene's own pass (debug.metal_scene_park) is parked the same way: a pass
with a depth target whose color target is screen-sized (scene_park_eligible),
which the game leaves to draw object shadows into the shadow maps and small
effect targets and then comes back to; at the display's size each return
otherwise loads and stores tens of megabytes of color and depth. Its
interrupting passes may also not sample its depth, nor anything a pass or blit
wrote earlier in its command buffer (write_epoch). */
static struct
{
	/* the back buffer whose pass is open or parked; 0: none */
	gpu_texture color;
	/* and its depth-stencil target (the scene's pass), or 0 (the HUD's) */
	gpu_texture depth;
	BOOL parked;
	/* parked: the write_epoch of the parked pass's command buffer */
	uint64_t epoch;
	id<MTLTexture> depth_texture;
	/* parked: the pass's command buffer, encoder and encoder state */
	id<MTLCommandBuffer> commands;
	id<MTLRenderCommandEncoder> encoder;
	struct metal_state_cache cache;
	int depth_clamp, entry_open;
	unsigned long pass_commands;
	uint32_t perf_token;
	uint32_t samples;
	__unsafe_unretained MetalTexture *multisample_color;
	BOOL multisample_depth;
	__unsafe_unretained MetalTexture *multisample_depth_record;
	/* since the last frame's log line */
	unsigned long parks, in_order;
} native_pass;

static void pass_finish_open(BOOL frame_end);

/* what passes and blits write is marked with the open command buffer's
epoch: a new one at every commit and park (from epochs), the parked buffer's
again at unpark; so a texture whose mark is native_pass.epoch was written in
the parked pass's command buffer */
static uint64_t write_epoch = 1, epochs = 1;

static void native_park(void)
{
	native_pass.epoch = write_epoch;
	write_epoch = ++epochs;
	native_pass.depth_texture = pass_depth_texture;
	pass_depth_texture = nil;
	native_pass.commands = commands;
	native_pass.encoder = encoder;
	native_pass.cache = state_cache;
	native_pass.depth_clamp = encoder_depth_clamp;
	native_pass.entry_open = visibility.entry_open;
	native_pass.pass_commands = pass_commands;
	native_pass.perf_token = perf_pass_token;
	native_pass.samples = pass_samples;
	native_pass.multisample_color = pass_multisample_color;
	native_pass.multisample_depth = pass_multisample_depth;
	native_pass.multisample_depth_record = pass_multisample_depth_record;
	pass_samples = 1;
	pass_multisample_color = nil;
	pass_multisample_depth = NO;
	pass_multisample_depth_record = nil;
	perf_pass_token = 0;
	native_pass.parked = YES;
	native_pass.parks++;
	commands = nil;
	encoder = nil;
	metal_state_reset(&state_cache);
	encoder_depth_clamp = 0;
	visibility.entry_open = 0;
	pass_color = pass_depth = 0;
	pass_commands = 0;
	if (pass_log)
		[pass_log appendString:@"; parked for"];
}

/* ends the interrupting pass, commits its command buffer ahead of the
display-sized pass's, and makes that pass the open one again */
static void native_unpark(void)
{
	pass_finish_open(NO);
	if (commands)
	{
		uint64_t perf_frame = host_perf_hooks_gpu_reserve();
		unsigned long gpu_frame = frames;
		[commands addCompletedHandler:^(id<MTLCommandBuffer> completed)
		{
			host_perf_metal_complete(completed);
			double duration = completed.GPUEndTime - completed.GPUStartTime;
			host_perf_hooks_gpu_complete(perf_frame, duration > 0.0 ? (uint64_t)(duration * 1e6) : 0,
				completed.status == MTLCommandBufferStatusCompleted && completed.GPUStartTime > 0.0 && duration > 0.0);
			if (completed.status == MTLCommandBufferStatusError)
				platform_log("Metal: a command buffer ahead of the HUD's or the scene's pass failed: %s", completed.error.description.UTF8String);
			frame_gpu_count(gpu_frame, completed, NO, 0.0);
		}];
		[commands commit];
	}
	commands = native_pass.commands;
	encoder = native_pass.encoder;
	state_cache = native_pass.cache;
	encoder_depth_clamp = native_pass.depth_clamp;
	visibility.entry_open = native_pass.entry_open;
	pass_commands = native_pass.pass_commands;
	perf_pass_token = native_pass.perf_token;
	pass_samples = native_pass.samples;
	pass_multisample_color = native_pass.multisample_color;
	pass_multisample_depth = native_pass.multisample_depth;
	pass_multisample_depth_record = native_pass.multisample_depth_record;
	pass_color = native_pass.color;
	pass_depth = native_pass.depth;
	pass_depth_texture = native_pass.depth_texture;
	native_pass.depth_texture = nil;
	write_epoch = native_pass.epoch;
	native_pass.commands = nil;
	native_pass.encoder = nil;
	native_pass.parked = NO;
	if (pass_log)
		[pass_log appendString:@"\n  the display-sized pass continues"];
}

/* ends the open pass. The depth-stencil target is stored, unless the pass
ends the frame (Present): nothing reads the screen's depth after it, and at
the display's size it's tens of megabytes of writes a frame */
static void pass_finish(BOOL frame_end)
{
	/* display.native_hud: with its pass parked, the pass that ends is that
	one, after the interrupting pass ahead of it */
	if (native_pass.parked)
		native_unpark();
	native_pass.color = native_pass.depth = 0;
	pass_finish_open(frame_end);
}

static void pass_finish_open(BOOL frame_end)
{
	/* a multisampled color target is resolved into its texture as every
	pass ends; its samples are kept for the next pass, except at the end
	of the frame, when the next frame's first pass on it draws the texture
	into them again if it loads them (multisample_fill), which is cheaper
	than storing them all every frame */
	if (encoder && pass_multisample_color)
	{
		BOOL drop = frame_end || pass_multisample_color->multisample_memoryless;
		MTLStoreAction store = drop ? MTLStoreActionMultisampleResolve : MTLStoreActionStoreAndMultisampleResolve;

		[encoder setColorStoreAction:store atIndex:0];
		pass_multisample_color->multisample_stale = drop;
		if (!drop)
			pass_attachment_traffic(pass_multisample_color->multisample, pass_traffic_width, pass_traffic_height,
				MTLLoadActionDontCare, MTLStoreActionStore, 4.0);
		pass_attachment_traffic(pass_multisample_color->texture, pass_traffic_width, pass_traffic_height,
			MTLLoadActionDontCare, MTLStoreActionStore, 4.0);
		if (pass_log)
			[pass_log appendFormat:@"; color %s", drop ? "resolve" : "store and resolve"];
	}
	pass_multisample_color = nil;
	pass_samples = 1;
	if (encoder && pass_depth_texture)
	{
		MTLStoreAction store = frame_end && !host_turn_warp_presenting() ? MTLStoreActionDontCare : MTLStoreActionStore;

		if (pass_multisample_depth)
		{
			BOOL drop = frame_end || (pass_multisample_depth_record && pass_multisample_depth_record->multisample_memoryless);

			store = drop ? MTLStoreActionMultisampleResolve : MTLStoreActionStoreAndMultisampleResolve;
			if (pass_multisample_depth_record)
				pass_multisample_depth_record->multisample_stale = drop;
		}

		[encoder setDepthStoreAction:store];
		[encoder setStencilStoreAction:store];
		pass_attachment_traffic(pass_depth_texture, pass_traffic_width, pass_traffic_height, MTLLoadActionDontCare, store, 5.0);
		if (pass_log)
			[pass_log appendFormat:@"; depth-stencil %s", store_name(store)];
	}
	if (encoder && pass_log)
		[pass_log appendFormat:@"; %lu draws and clears", pass_commands];
	pass_depth_texture = nil;
	pass_multisample_depth = NO;
	pass_multisample_depth_record = nil;
	host_perf_metal_end(perf_pass_token, encoder);
	perf_pass_token = 0;
	[encoder endEncoding];
	encoder = nil;
	metal_state_reset(&state_cache);
	encoder_depth_clamp = 0;
	visibility.entry_open = 0;
	pass_color = pass_depth = 0;
	pass_commands = 0;
}

static void pass_end(void)
{
	pass_finish(NO);
}

static void async_frame_end(void);
/* (the formats a map's listed pipelines are built for: the header at struct warm_formats) */
static void multisample_changed(uint32_t before, uint32_t after);
static void warm_formats_check(void);
static _Atomic(int) warm_formats_dirty;

/* commits the open command buffer; the frame's last one (at Present) also
frees its frame slot when it completes */
/* the serial of the command buffer that ended the last frame (commit(YES)): the frame's streams are free once it
completes */
static uint64_t frame_end_serial;

/* The queue gave no command buffer for this commit (commandBufferWithDescriptor: may return nil), so no completion
handler will run for it. What the handler owes the rest of the backend is done here, once the buffers before it have
completed: the tests in pending are answered 0 (nothing was drawn), their ring entries go back, the serial counts as
completed, and a frame's slot is returned. Without this the third such frame waited for a slot forever
(frame_begin), and a fixed-timestep run for an answer. The handler's two reports are made too, with no GPU time of
this buffer's: the reserved performance token is completed as not valid (a token left open holds its frame's GPU
sum back), and a frame end tells the pacer the frame finished, with what its earlier buffers added and no end time.
Returns the latest buffer that was committed. */
static id<MTLCommandBuffer> commit_nothing(uint64_t serial, NSData *pending, unsigned long ring_first,
	unsigned long ring_count, BOOL frame_end, uint64_t perf_frame, unsigned long gpu_frame, double gpu_frame_waited)
{
	static BOOL logged;
	const struct visibility_pending *tests = pending.bytes;
	unsigned long test;
	uint64_t value = serial << VISIBILITY_COUNT_BITS, seen;

	if (!logged)
		host_logf(HOST_LOG_ERROR, "Metal: the queue gave no command buffer for commit %llu; its commands were not "
			"encoded (reported once)", (unsigned long long)serial);
	logged = YES;
	/* (completed_serial says every buffer up to it is done) */
	[last_committed waitUntilCompleted];
	host_perf_hooks_gpu_complete(perf_frame, 0, 0);
	if (frame_end)
	{
		uint64_t nanoseconds = frame_pacer_gpu_take(&frame_gpu_nanoseconds[gpu_frame % FRAME_PACER_EXTENDED_FRAMES], gpu_frame);

		frame_pacer_frame_finished(gpu_frame, 0.0, (double)nanoseconds / 1e9, gpu_frame_waited);
	}
	for (test = 0; test < pending.length / sizeof(*tests); test++)
	{
		seen = atomic_load(&visibility_answers[tests[test].slot]);
		while (tests[test].count && seen >> VISIBILITY_COUNT_BITS <= serial &&
			!atomic_compare_exchange_weak(&visibility_answers[tests[test].slot], &seen, value))
			;
		if (tests[test].history != UINT32_MAX && visibility_histories)
		{
			struct visibility_history_entry *kept = &visibility_histories[tests[test].slot].entries[tests[test].history];

			if (atomic_load(&kept->serial) == serial)
				atomic_store(&kept->answer, value);
		}
	}
	visibility_ring_release(&visibility_ring, ring_first, ring_count);
	seen = atomic_load(&completed_serial);
	while (seen < serial && !atomic_compare_exchange_weak(&completed_serial, &seen, serial))
		;
	if (frame_end)
		dispatch_semaphore_signal(frame_slots);
	return last_committed;
}

static void commit(BOOL frame_end)
{
	id<MTLCommandBuffer> committed;
	uint64_t serial = current_serial;
	uint64_t perf_frame;

	encode_thread_check("commit");
	perf_frame = host_perf_hooks_gpu_reserve();

	NSData *pending = visibility.pending;
	id<MTLBuffer> results = visibility_buffer;
	/* the ring entries this buffer's handler frees: those of the tests in pending (visibility_ring.h) */
	unsigned long ring_first, ring_count;

	visibility_ring_hand(&visibility_ring, visibility.active ? visibility.count : 0, &ring_first, &ring_count);
	pass_end();
	committed = command_buffer();
	visibility.pending = [NSMutableData data];
	/* which part of the frame this buffer holds: the scene's until the upscale
	commits it, then MetalFX's own buffer, then the HUD's and the present's */
	unsigned span_class = perf_scene_open ? HOST_PERF_SCENE : perf_group == HOST_PERF_UPSCALE ? HOST_PERF_UPSCALE : HOST_PERF_HUD;
	uint64_t span_frame = host_perf_hooks_dynamic_enabled() ? host_perf_hooks_frame_id() : 0;
	host_perf_metal_frame_touch(span_frame);
	if (perf_scene_open && perf_group == HOST_PERF_UPSCALE)
		perf_scene_open = 0;
	/* (the pacer's cost of the frame: frame_gpu_count) */
	unsigned long gpu_frame = frames;
	double gpu_frame_waited = frame_end ? frame_display_waited : 0.0;
	if (frame_end)
		frame_display_waited = 0.0;
	[committed addCompletedHandler:^(id<MTLCommandBuffer> completed)
	{
		if (span_frame && completed.status == MTLCommandBufferStatusCompleted && completed.GPUStartTime > 0.0)
			host_perf_metal_command_span(span_frame, span_class, completed.GPUStartTime, completed.GPUEndTime);
		const struct visibility_pending *tests = pending.bytes;
		const uint64_t *entries = results.contents;
		unsigned long test, entry;

		if (completed.status == MTLCommandBufferStatusError)
		{
			platform_log("Metal: command buffer %llu failed: %s", (unsigned long long)serial,
				completed.error.description.UTF8String);
			GPU_VALIDATION_REPORT(GPU_VALIDATION_COMMAND_BUFFER_FAILED, 0, "command buffer %llu: %s", (unsigned long long)serial,
				completed.error.description.UTF8String);
		}
		host_perf_metal_complete(completed);
		double perf_duration = completed.GPUEndTime - completed.GPUStartTime;
		host_perf_hooks_gpu_complete(perf_frame, perf_duration > 0.0 ? (uint64_t)(perf_duration * 1e6) : 0,
			completed.status == MTLCommandBufferStatusCompleted && completed.GPUStartTime > 0.0 && perf_duration > 0.0);
		frame_gpu_count(gpu_frame, completed, frame_end, gpu_frame_waited);
		for (test = 0; test < pending.length / sizeof(*tests); test++)
		{
			/* the samples its draws passed, added up (a yes-or-no test's
			entries are 0 or not, and any that isn't makes the answer 1) */
			uint64_t answer = 0;

			for (entry = 0; entry < tests[test].count; entry++)
				answer += entries[(tests[test].first + entry) % VISIBILITY_ENTRIES];
			if (!visibility_counts)
				answer = answer != 0;
			else if (answer > VISIBILITY_COUNT_MAXIMUM)
				answer = VISIBILITY_COUNT_MAXIMUM;
			{
				uint64_t value = (serial << VISIBILITY_COUNT_BITS) | answer;
				uint64_t seen = atomic_load(&visibility_answers[tests[test].slot]);

				/* (a test with no entries is in the list only for its history: visibility_latency) */
				while (tests[test].count && seen >> VISIBILITY_COUNT_BITS <= serial &&
					!atomic_compare_exchange_weak(&visibility_answers[tests[test].slot], &seen, value))
					;
				/* (a later test of the slot in the same frame took the entry over: its own handler answers) */
				if (tests[test].history != UINT32_MAX && visibility_histories)
				{
					struct visibility_history_entry *kept =
						&visibility_histories[tests[test].slot].entries[tests[test].history];

					if (atomic_load(&kept->serial) == serial)
						atomic_store(&kept->answer, value);
				}
			}
		}
		visibility_ring_release(&visibility_ring, ring_first, ring_count);
		{
			uint64_t seen = atomic_load(&completed_serial);

			while (seen < serial && !atomic_compare_exchange_weak(&completed_serial, &seen, serial))
				;
		}
		if (frame_end)
			dispatch_semaphore_signal(frame_slots);
	}];
	[committed commit];
	if (!committed)
		committed = commit_nothing(serial, pending, ring_first, ring_count, frame_end, perf_frame, gpu_frame,
			gpu_frame_waited);
	last_committed = committed;
	commands = nil;
	if (frame_end)
		frame_end_serial = serial;
	current_serial++;
	write_epoch = ++epochs;
	if (frame_end)
	{
		frame_started = 0;
		frame_slot = (frame_slot + 1) % FRAMES;
		async_frame_end();
	}
}

/* a view's parent (gpu_metal_texture_copy_rects), while the view still is one of it; else nil */
static MetalTexture *texture_view_parent(MetalTexture *record)
{
	MetalTexture *parent;

	if (!record || !record->view_parent)
		return nil;
	parent = texture_record(record->view_parent_handle);
	return parent && parent->texture == record->view_parent ? parent : nil;
}

static void use_texture(MetalTexture *record)
{
	if (record)
	{
		record->used = current_serial;
		/* (a view shares its parent's memory: a pass that writes the parent
		is no longer independent of what used the view) */
		if (record->view_parent)
		{
			MetalTexture *parent = texture_view_parent(record);

			if (parent)
				parent->used = current_serial;
		}
	}
}

/* a pass, blit or draw wrote the texture in the open command buffer (native_pass's
checks); a view writes its parent's memory too */
static void texture_written(MetalTexture *record)
{
	MetalTexture *parent;

	if (!record)
		return;
	record->written = write_epoch;
	if (record->view_parent && (parent = texture_view_parent(record)))
		parent->written = write_epoch;
}

static void use_buffer(MetalBuffer *record)
{
	if (record)
		record->used = current_serial;
}

/* ---------- textures */

static unsigned long level_dimension(uint32_t size, unsigned long level)
{
	return size >> level ? size >> level : 1;
}

/* display.scene_precision: the pixel format of the targets with the scene-color role (GPU_FORMAT_SCENE_COLOR, which
the front end gives the back buffer's color when the setting is 16), and the layer's format that goes with them.
RGBA16Unorm, not float: it clamps at 1.0 after every blend as BGRA8 does, so the picture is today's with finer steps,
and it has the real alpha that the game's destination-alpha blends need. debug.scene_format and debug.output_format
name measurement formats in their place. */
static MTLPixelFormat scene_format = MTLPixelFormatRGBA16Unorm, output_format_override = MTLPixelFormatInvalid;
/* (MTLPixelFormatBGRA10_XR and BGR10_XR by value: the simulator's and Catalyst's headers mark them unavailable) */
#define FORMAT_BGRA10_XR ((MTLPixelFormat)552)
#define FORMAT_BGR10_XR ((MTLPixelFormat)554)

/* the scene-color targets alive now, by the format each was made in (scene_targets_count: texture creation and
destruction count them from the record's own format): while any float one is, the scene's draws are float (HDR light
sources), else while any 16-bit one is, 16-bit, otherwise BGRA8 (display.scene_precision 8). The front end makes the
role's targets in one format at a time (scene_precision_frame), so the two are alive together only across a switch. */
static _Atomic(int) scene_float_targets, scene_precise_targets;

static void scene_targets_count(MTLPixelFormat format, int change)
{
	if (format == MTLPixelFormatRGBA16Float)
		atomic_fetch_add(&scene_float_targets, change);
	else
		atomic_fetch_add(&scene_precise_targets, change);
}

static MTLPixelFormat scene_color_format(void)
{
	if (atomic_load(&scene_float_targets) > 0)
		return MTLPixelFormatRGBA16Float;
	/* (the 16-bit targets are made in scene_format, display.scene_precision's format) */
	return atomic_load(&scene_precise_targets) > 0 ? scene_format : MTLPixelFormatBGRA8Unorm;
}

/* debug.present_dither (auto: on where the frame has more bits than the layer; off), changed live by the knob chord
(host_present_dither_set); debug.precision_ramp draws the display-depth test ramp in place of the picture */
static _Atomic(int) present_dither_on = 1;
static BOOL precision_ramp;
/* debug.screenshot_raw: a read of a scene target in another format also saves its own values */
static BOOL screenshot_raw;

/* (a guest import: guest_host.h, declared in ios_host.h) */
void host_present_dither_set(int on)
{
	atomic_store(&present_dither_on, on != 0);
	platform_log("Metal: the present dither is %s", on ? "on where the frame has more bits than the layer" : "off");
}

static void scene_formats_read(void)
{
	char value[32];

	host_config_string("debug.present_dither", "auto", value, sizeof(value));
	atomic_store(&present_dither_on, strcmp(value, "off") != 0);
	precision_ramp = host_config_boolean("debug.precision_ramp", 0);
	screenshot_raw = host_config_boolean("debug.screenshot_raw", 0);

	host_config_string("debug.scene_format", "", value, sizeof(value));
	if (value[0] && strcmp(value, "bgra8") && strcmp(value, "rgba16") && strcmp(value, "rgba16f") && strcmp(value, "rgb10a2") &&
		strcmp(value, "bgra10_xr"))
		platform_log("Metal: debug.scene_format \"%s\" is not a scene format (bgra8, rgba16, rgba16f, rgb10a2, bgra10_xr): "
			"ignored", value);
	scene_format = !strcmp(value, "rgba16f") ? MTLPixelFormatRGBA16Float : !strcmp(value, "rgb10a2") ?
		MTLPixelFormatRGB10A2Unorm : !strcmp(value, "bgra10_xr") ? FORMAT_BGRA10_XR : MTLPixelFormatRGBA16Unorm;
	host_config_string("debug.output_format", "", value, sizeof(value));
	output_format_override = !strcmp(value, "bgra8") ? MTLPixelFormatBGRA8Unorm : !strcmp(value, "bgr10a2") ?
		MTLPixelFormatBGR10A2Unorm : !strcmp(value, "bgr10_xr") ? FORMAT_BGR10_XR : !strcmp(value, "bgra10_xr") ?
		FORMAT_BGRA10_XR : !strcmp(value, "rgba16f") ? MTLPixelFormatRGBA16Float : MTLPixelFormatInvalid;
	if (value[0] && output_format_override == MTLPixelFormatInvalid)
		platform_log("Metal: debug.output_format \"%s\" is not a layer format (bgra8, bgr10a2, bgr10_xr, bgra10_xr, "
			"rgba16f): ignored, the layer follows display.scene_precision", value);
	else if (output_format_override != MTLPixelFormatInvalid)
		platform_log("Metal: debug.output_format %s: the built-in layer asks for it in place of display.scene_precision's",
			value);
}

/* the built-in display's layer format for a frame whose back buffer is in format: 10 bits where the picture has
more than 8 and the platform's layer takes them (the Mac BGR10A2Unorm; iPhone and iPad BGR10_XR, which spends its
bits on an extended range: about 510 levels from black to white), else BGRA8Unorm. Apple TV, the Vision Pro and
external displays stay 8-bit in this version. */
static BOOL hdr_float_layer_refused(void);

static MTLPixelFormat output_format_for(MTLPixelFormat picture)
{
	if (output_format_override != MTLPixelFormatInvalid)
		return output_format_override;
	if (picture == MTLPixelFormatBGRA8Unorm)
		return MTLPixelFormatBGRA8Unorm;
#if (TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_SIMULATOR) || HALO_NATIVE_MAC
	/* HDR light sources: the float scene is shown on the float, extended-range layer (hdr_layer_configure) only while
	the gate is open (host_hdr_output, which also closes once the layer refused it): a float scene asked for any other
	way (debug.scene_format "rgba16f") goes to the 10-bit layer, whose present limit is 1.0 */
	if (picture == MTLPixelFormatRGBA16Float && host_hdr_output())
		return MTLPixelFormatRGBA16Float;
#endif
#if HALO_NATIVE_MAC || TARGET_OS_MACCATALYST
	return MTLPixelFormatBGR10A2Unorm;
#elif TARGET_OS_IOS && !TARGET_OS_SIMULATOR
	return FORMAT_BGR10_XR;
#else
	return MTLPixelFormatBGRA8Unorm;
#endif
}

/* ---------- HDR light sources: the host's half (hdr_light.h)

The host owns the present limit. The game makes the scene float (GPU_FORMAT_SCENE_HDR) only at a level load where
host_hdr_output answered yes; output_format_for then asks for the float layer, layer_format_follow gives it extended
range (hdr_layer_configure) or, if the layer refuses it, asks for the 10-bit layer next and host_hdr_output answers
no from then on. The display's headroom is read once a second on the main thread from the screen the built-in layer is
on (never UIScreen.mainScreen or NSScreen.mainScreen: the iPhone Duo has two panels, and a Mac window can be on any
screen). The present and upscale passes limit a float target to min(current headroom, ceiling); every other target
clamps at 1.0 as it is written. */
static _Atomic(float) hdr_current = 1.0f, hdr_potential = 1.0f;
static _Atomic(int) hdr_external_output, hdr_watching;
/* the built-in layer is the float, extended-range one (hdr_layer_configure, main thread), for readers on other
threads (host_hdr_limit, from the game) */
static _Atomic(int) hdr_layer_float;
static float hdr_ceiling = HDR_CEILING, hdr_forced_headroom;

static const char *pixel_format_name(MTLPixelFormat format);

#if (TARGET_OS_IOS && !TARGET_OS_MACCATALYST) || TARGET_OS_TV
/* The screen a layer is shown on: its view's window scene's screen (a backing layer's delegate is its view; a sublayer
walks up to one). nil when the layer is in no window yet. Main thread. */
static UIScreen *hdr_layer_screen(CALayer *shown)
{
	for (; shown; shown = shown.superlayer)
		if ([shown.delegate isKindOfClass:UIView.class])
			return ((UIView *)shown.delegate).window.windowScene.screen;
	return nil;
}
#elif HALO_NATIVE_MAC
/* the screen the layer's window is on; nil when it is in no window yet. Main thread. */
static NSScreen *hdr_layer_screen(CALayer *shown)
{
	for (; shown; shown = shown.superlayer)
		if ([shown.delegate isKindOfClass:NSView.class])
			return ((NSView *)shown.delegate).window.screen;
	return nil;
}
#endif

/* what a layer carries, for the log: wants EDR, preferredDynamicRange, pixel format and color space name */
static void hdr_layer_describe(CAMetalLayer *shown, char *out, size_t size)
{
	CFStringRef space_name = shown.colorspace ? CGColorSpaceCopyName(shown.colorspace) : NULL;
	int wants = -1;
	const char *dynamic_range = "n/a";

#if !TARGET_OS_TV
	if (@available(iOS 16.0, macOS 10.11, macCatalyst 16.0, *))
		wants = (int)shown.wantsExtendedDynamicRangeContent;
#endif
	if (@available(iOS 26.0, tvOS 26.0, macOS 26.0, macCatalyst 26.0, *))
		dynamic_range = shown.preferredDynamicRange.UTF8String;
	snprintf(out, size, "wants EDR %d, preferredDynamicRange %s, format %s, color space %s", wants, dynamic_range,
		pixel_format_name(shown.pixelFormat), space_name ? [(__bridge NSString *)space_name UTF8String] : "none");
	if (space_name)
		CFRelease(space_name);
}

/* the built-in layer's screen's headroom, now and potential, and whether the game is drawing to an external
output; logged when they change. debug.hdr_headroom, when above 0, stands in for both (a Mac runner capture with no
EDR screen). Main thread. */
static void hdr_headroom_poll(void)
{
	float now = 1.0f, potential = 1.0f;
	static float logged_now = -1.0f, logged_potential = -1.0f;
	static int logged_external = -1;
	int external = 0;

#if (TARGET_OS_IOS && !TARGET_OS_MACCATALYST) || TARGET_OS_TV
	external = host_external_active();
	if (@available(iOS 16.0, tvOS 16.0, *))
	{
		UIScreen *screen = hdr_layer_screen(layer);

		if (screen)
		{
			now = (float)screen.currentEDRHeadroom;
			potential = (float)screen.potentialEDRHeadroom;
		}
	}
#elif HALO_NATIVE_MAC
	{
		NSScreen *screen = hdr_layer_screen(layer);

		if (screen)
		{
			now = (float)screen.maximumExtendedDynamicRangeColorComponentValue;
			potential = (float)screen.maximumPotentialExtendedDynamicRangeColorComponentValue;
		}
	}
#endif
	if (hdr_forced_headroom > 0.0f)
		now = potential = hdr_forced_headroom;
	atomic_store(&hdr_current, now);
	atomic_store(&hdr_potential, potential);
	atomic_store(&hdr_external_output, external);
	/* (the gate reads a level's first answer once: closed until the first reading, not at a placeholder 1.0) */
	atomic_store(&hdr_watching, 1);
	if (fabsf(now - logged_now) >= 0.05f || potential != logged_potential || external != logged_external)
	{
		logged_now = now;
		logged_potential = potential;
		logged_external = external;
		platform_log("Metal: hdr: headroom %.2f, potential %.2f%s; the gate is %s", (double)now, (double)potential,
			external ? ", the game is drawing to an external output" : "", host_hdr_output() ? "open" : "closed");
	}
}

/* starts the once-a-second headroom poll (the first layer setup); debug.hdr_ceiling and debug.hdr_headroom are read
here once */
static void hdr_watch_start(void)
{
	static dispatch_source_t timer;
	static _Atomic(int) started;

	if (atomic_exchange(&started, 1))
		return;
	hdr_ceiling = (float)host_config_real("debug.hdr_ceiling", HDR_CEILING);
	if (hdr_ceiling < 1.0f || hdr_ceiling > HDR_RANGE)
		hdr_ceiling = HDR_CEILING;
	hdr_forced_headroom = (float)host_config_real("debug.hdr_headroom", 0.0);
	timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
	dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 0), NSEC_PER_SEC, NSEC_PER_SEC / 10);
	dispatch_source_set_event_handler(timer, ^{ hdr_headroom_poll(); });
	dispatch_resume(timer);
}

/* the layer's extended-range state follows its format: a float layer asks for extended-range content, is tagged extended
sRGB (the curve the game's pixels already use, so values to 1.0 are today's picture) and, on OS 26 and later, asks for
CADynamicRangeHigh (left at standard, an iPhone's OLED panel gave it no headroom); any other format has all three
undone. Main thread. */
static void hdr_layer_configure(CAMetalLayer *shown)
{
#if !TARGET_OS_VISION
	BOOL on = shown.pixelFormat == MTLPixelFormatRGBA16Float;
	char state[160];

	if (shown == layer)
		atomic_store(&hdr_layer_float, on);

#if !TARGET_OS_TV
	if (@available(iOS 16.0, macOS 10.11, macCatalyst 16.0, *))
	{
		if (shown.wantsExtendedDynamicRangeContent == on)
			return;
		shown.wantsExtendedDynamicRangeContent = on;
	}
#endif
	if (@available(iOS 26.0, tvOS 26.0, macOS 26.0, macCatalyst 26.0, *))
		shown.preferredDynamicRange = on ? CADynamicRangeHigh : CADynamicRangeStandard;
	if (on)
	{
		CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceExtendedSRGB);

		shown.colorspace = space;
		CGColorSpaceRelease(space);
	}
	else
		shown.colorspace = NULL;
	hdr_layer_describe(shown, state, sizeof(state));
	platform_log("Metal: hdr: layer %p extended range %s: %s", (__bridge void *)shown, on ? "on" : "off", state);
#else
	(void)shown;
#endif
}

/* the built-in layer's format as last asked (layer_format_follow), and the formats it refused */
static MTLPixelFormat layer_format_asked = MTLPixelFormatBGRA8Unorm;
/* layer_format_asked as other threads may read it (host_hdr_state, for performance reports) */
static _Atomic(uint32_t) layer_format_reported = MTLPixelFormatBGRA8Unorm;
static _Atomic(uint32_t) layer_formats_refused;

static uint32_t layer_format_bit(MTLPixelFormat format);

static BOOL hdr_float_layer_refused(void)
{
	return (atomic_load(&layer_formats_refused) & layer_format_bit(MTLPixelFormatRGBA16Float)) != 0;
}

/* HDR light sources' gate (hdr_light.h): the built-in output can show the float scene above white. Its screen's
potential headroom (read before any format change: an iPhone reports it without the layer opting in, a Mac window's
screen likewise) is at least HDR_GATE_POTENTIAL, the game is not drawing to an external output (mirroring the
built-in screen to another display leaves HDR on: the game's own layer decides), and the float layer has not been
refused. The game asks at each level load. Any thread. */
int host_hdr_output(void)
{
#if (TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_SIMULATOR) || HALO_NATIVE_MAC
	return atomic_load(&hdr_watching) && atomic_load(&hdr_potential) >= HDR_GATE_POTENTIAL &&
		!atomic_load(&hdr_external_output) && !hdr_float_layer_refused();
#else
	return 0;
#endif
}

static uint32_t layer_format_bit(MTLPixelFormat format)
{
	switch (format)
	{
	case MTLPixelFormatBGR10A2Unorm: return 1;
	case FORMAT_BGR10_XR: return 2;
	case FORMAT_BGRA10_XR: return 4;
	case MTLPixelFormatRGBA16Float: return 8;
	default: return 0;
	}
}

/* the levels from black to white a color channel of format holds (the present dither's step) */
static float format_levels(MTLPixelFormat format)
{
	switch (format)
	{
	case MTLPixelFormatBGR10A2Unorm: case MTLPixelFormatRGB10A2Unorm: return 1023.0f;
	case FORMAT_BGR10_XR: case FORMAT_BGRA10_XR: return 510.0f;
	case MTLPixelFormatRGBA16Unorm: return 65535.0f;
	case MTLPixelFormatRGBA16Float: return 2048.0f;
	default: return 255.0f;
	}
}

/* What the present pass does with the picture's bits (debug.present_dither, display.scene_precision): the one
decision the pass's pipeline choice and its log line both take, from the pass's real inputs (the picture after the
upscale, the drawable's format, whether the CRT effect draws this frame). */
enum present_dither_state
{
	PRESENT_DITHER_ON,			/* the picture has more bits than the drawable: dithered */
	PRESENT_DITHER_NOT_NEEDED,	/* the drawable holds the picture's bits */
	PRESENT_DITHER_OFF,			/* debug.present_dither off (the knob chord) */
	PRESENT_DITHER_RAMP,		/* debug.precision_ramp's test ramp in place of the picture */
	PRESENT_DITHER_CRT,			/* Hardcore's CRT effect draws the frame: no dither pass */
};

static enum present_dither_state present_dither_state(MTLPixelFormat picture, MTLPixelFormat drawable, BOOL crt)
{
	if (crt)
		return PRESENT_DITHER_CRT;
	if (precision_ramp)
		return PRESENT_DITHER_RAMP;
	if (!atomic_load(&present_dither_on))
		return PRESENT_DITHER_OFF;
	return format_levels(picture) > format_levels(drawable) ? PRESENT_DITHER_ON : PRESENT_DITHER_NOT_NEEDED;
}

static const char *present_dither_state_name(enum present_dither_state state)
{
	switch (state)
	{
	case PRESENT_DITHER_ON: return "on";
	case PRESENT_DITHER_NOT_NEEDED: return "not needed";
	case PRESENT_DITHER_OFF: return "off";
	case PRESENT_DITHER_RAMP: return "replaced by the precision ramp";
	case PRESENT_DITHER_CRT: return "replaced by the CRT effect";
	}
	return "unknown";
}

/* what a format test means, asked of the format: ClampToZero's border is transparent only with alpha
(zero_border_eligible). The color target formats only: BGRA8, and the scene-color role's */
static BOOL format_has_alpha(MTLPixelFormat format)
{
	return format == MTLPixelFormatBGRA8Unorm || format == MTLPixelFormatRGBA16Unorm ||
		format == MTLPixelFormatRGBA16Float || format == MTLPixelFormatRGB10A2Unorm ||
		format == (MTLPixelFormat)552 /* BGRA10_XR */;
}

static const char *pixel_format_name(MTLPixelFormat format)
{
	switch (format)
	{
	case MTLPixelFormatBGRA8Unorm: return "bgra8";
	case MTLPixelFormatRGBA16Unorm: return "rgba16";
	case MTLPixelFormatRGBA16Float: return "rgba16f";
	case MTLPixelFormatRGB10A2Unorm: return "rgb10a2";
	case MTLPixelFormatBGR10A2Unorm: return "bgr10a2";
	case FORMAT_BGRA10_XR: return "bgra10_xr";
	case FORMAT_BGR10_XR: return "bgr10_xr";
	default: return "other";
	}
}

/* Creation and upload must agree: an accepted format needs storage on its first upload. */
static BOOL format_supported(const struct gpu_texture_description *description)
{
	if (gpu_format_scene_role(description->format))
		return description->usage == GPU_USAGE_RENDER_TARGET;
	if (description->format == GPU_FORMAT_BGRA8 || description->format == GPU_FORMAT_DEPTH_STENCIL)
		return YES;
	if (description->usage != GPU_USAGE_UPLOAD)
		return NO;
	/* the upscaled textures' records are 2D; the ASTC rewrite also makes cube maps, which only astc_textures allows */
	if (description->format == upscaled_format && upscaled_format && description->type == GPU_TEXTURE_2D)
		return YES;
	if (description->format == GPU_FORMAT_ASTC4X4)
		return astc_textures && (description->type == GPU_TEXTURE_2D || description->type == GPU_TEXTURE_CUBE);
	return compressed_textures && (description->format == GPU_FORMAT_BC1 || description->format == GPU_FORMAT_BC2 ||
		description->format == GPU_FORMAT_BC3);
}

static MTLPixelFormat texture_format(const struct gpu_texture_description *description)
{
	if (description->format == GPU_FORMAT_DEPTH_STENCIL)
		return MTLPixelFormatDepth32Float_Stencil8;
	if (description->format == GPU_FORMAT_SCENE_COLOR)
		return scene_format;
	if (description->format == GPU_FORMAT_SCENE_HDR)
		return MTLPixelFormatRGBA16Float;
	if (description->format == GPU_FORMAT_ASTC4X4)
		return MTLPixelFormatASTC_4x4_LDR;
	/* compressed_textures and upscaled_format's BC7 are set only where these exist */
	if (@available(iOS 16.4, tvOS 16.4, visionOS 1.0, *))
	{
		if (description->format == GPU_FORMAT_BC7)
			return MTLPixelFormatBC7_RGBAUnorm;
		if (description->format == GPU_FORMAT_BC1)
			return MTLPixelFormatBC1_RGBA;
		if (description->format == GPU_FORMAT_BC2)
			return MTLPixelFormatBC2_RGBA;
		if (description->format == GPU_FORMAT_BC3)
			return MTLPixelFormatBC3_RGBA;
	}
	return MTLPixelFormatBGRA8Unorm;
}

/* a level's bytes per row and per image: 4x4 blocks of 8 bytes (BC1) or 16
(BC2, BC3, ASTC4X4, BC7) for the compressed formats, else 4 bytes
a texel */
static void level_layout(uint32_t format, unsigned long width, unsigned long height,
	unsigned long *row, unsigned long *image)
{
	if (format == GPU_FORMAT_BC1 || format == GPU_FORMAT_BC2 || format == GPU_FORMAT_BC3 ||
		format == GPU_FORMAT_ASTC4X4 || format == GPU_FORMAT_BC7)
	{
		*row = (width + 3) / 4 * (format == GPU_FORMAT_BC1 ? 8 : 16);
		*image = *row * ((height + 3) / 4);
	}
	else
	{
		*row = width * 4;
		*image = *row * height;
	}
}

/* SSAO (host_ssao_apply) and soft particle edges (host_soft_depth_prepare) read the level's stencil mark through an
X32_Stencil8 view, so every depth-stencil target is made able to give one: both can switch on mid-game (display.graphics,
display.ambient_occlusion, display.soft_particles) after the targets exist. debug.stencil_views = false leaves the flag
off, to measure what it costs (neither feature then runs). */
static BOOL stencil_view_flag(void)
{
	static int flag = -1;

	if (flag < 0)
	{

		flag = host_config_boolean("debug.stencil_views", 1);
		if (!flag)
			platform_log("stencil views: off (debug.stencil_views); SSAO and soft particle edges cannot run");
	}
	return flag != 0;
}

/* a depth-stencil state from state (its depth settings) that passes where the stencil, read through read_mask, equals
HALO_STENCIL_LEVEL (halo_level_stencil.h); draw with that as the reference. Writes no stencil */
static id<MTLDepthStencilState> level_stencil_state(id<MTLDevice> device, MTLDepthStencilDescriptor *state,
	uint32_t read_mask)
{
	MTLStencilDescriptor *stencil = [MTLStencilDescriptor new];

	stencil.stencilCompareFunction = MTLCompareFunctionEqual;
	stencil.stencilFailureOperation = stencil.depthFailureOperation = stencil.depthStencilPassOperation =
		MTLStencilOperationKeep;
	stencil.writeMask = 0;
	stencil.readMask = read_mask;
	state.frontFaceStencil = state.backFaceStencil = stencil;
	return [device newDepthStencilStateWithDescriptor:state];
}

/* the level's stencil mark (HALO_STENCIL_LEVEL, halo_level_pixels_mark) as one X32_Stencil8 view of
the depth target, which SSAO and soft particle edges share, kept until the target changes; nil when the target cannot
give one */
static id<MTLTexture> level_stencil_view(id<MTLTexture> depth)
{
	static id<MTLTexture> view;

	if (!depth || !(depth.usage & MTLTextureUsagePixelFormatView))
		return nil;
	if (!view || view.parentTexture != depth)
		view = [depth newTextureViewWithPixelFormat:MTLPixelFormatX32_Stencil8];
	return view;
}

/* the storage a texture's description asks for */
static id<MTLTexture> texture_storage(MetalTexture *record)
{
	const struct gpu_texture_description *description = &record->description;
	MTLTextureDescriptor *storage = [MTLTextureDescriptor new];

	storage.textureType = description->type == GPU_TEXTURE_CUBE ? MTLTextureTypeCube :
		description->type == GPU_TEXTURE_3D ? MTLTextureType3D : MTLTextureType2D;
	storage.pixelFormat = texture_format(description);
	storage.width = description->width ? description->width : 1;
	storage.height = description->height ? description->height : 1;
	storage.depth = description->type == GPU_TEXTURE_3D && description->depth ? description->depth : 1;
	storage.mipmapLevelCount = record->levels;
	if (description->usage == GPU_USAGE_RENDER_TARGET)
	{
		storage.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
		storage.storageMode = MTLStorageModePrivate;
		if (storage.pixelFormat == MTLPixelFormatDepth32Float_Stencil8 && stencil_view_flag())
			storage.usage |= MTLTextureUsagePixelFormatView;
	}
	else
	{
		/* the GPU only reads upload textures, so the CPU's copy is always current */
		storage.usage = MTLTextureUsageShaderRead;
		storage.storageMode = MTLStorageModeShared;
	}
	return [device newTextureWithDescriptor:storage];
}

/* a new render target's contents are undefined under Metal, and zero under
GL, which shows on a frame that presents a back buffer nothing drew. The
clear runs in a command buffer of its own, committed now, so the open pass
stays open: the queue runs it before anything that uses the target. */
static void target_zero(id<MTLTexture> texture)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLCommandBuffer> zero = [queue commandBuffer];

	if (texture.pixelFormat == MTLPixelFormatDepth32Float_Stencil8)
	{
		pass.depthAttachment.texture = texture;
		pass.depthAttachment.loadAction = MTLLoadActionClear;
		pass.depthAttachment.storeAction = MTLStoreActionStore;
		pass.depthAttachment.clearDepth = reversed_depth(0.0f);
		pass.stencilAttachment.texture = texture;
		pass.stencilAttachment.loadAction = MTLLoadActionClear;
		pass.stencilAttachment.storeAction = MTLStoreActionStore;
		pass.stencilAttachment.clearStencil = 0;
	}
	else
	{
		pass.colorAttachments[0].texture = texture;
		pass.colorAttachments[0].loadAction = MTLLoadActionClear;
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 0.0);
	}
	[[zero renderCommandEncoderWithDescriptor:pass] endEncoding];
	[zero commit];
}

static gpu_texture gpu_metal_texture_create(const struct gpu_texture_description *description)
{
	@autoreleasepool
	{
		MetalTexture *record = [MetalTexture new];
		uint32_t largest = description->width;
		unsigned long possible = 1;

		record->description = *description;
		if (description->height > largest)
			largest = description->height;
		if (description->type == GPU_TEXTURE_3D && description->depth > largest)
			largest = description->depth;
		while (largest >> possible)
			possible++;
		/* the D3D level count comes from the format word unchecked
		(xbox_textures.c); GL ignores levels past the smallest, Metal can't
		create them */
		record->levels = description->levels < 1 ? 1 : description->levels > possible ? possible : description->levels;
		if (!format_supported(description))
			platform_log("Metal: texture format %u is not supported; it samples black", description->format);
		/* render targets have storage at once; upload textures get theirs
		from their first upload, as under GL, and sample black until then */
		else if (description->usage == GPU_USAGE_RENDER_TARGET)
		{
			record->texture = texture_storage(record);
			target_zero(record->texture);
			if (gpu_format_scene_role(description->format))
			{
				scene_targets_count(record->texture.pixelFormat, 1);
				atomic_store(&warm_formats_dirty, 1);
			}
		}
		return [textures add:record];
	}
}

static void gpu_metal_texture_upload(gpu_texture texture, uint32_t face, uint32_t level, const void *data, uint32_t size)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(texture);
		const struct gpu_texture_description *description;
		unsigned long width, height, depth, row, image;

		if (!record || record->description.format == GPU_FORMAT_DEPTH_STENCIL || level >= record->levels ||
			!format_supported(&record->description))
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_UPLOAD_IGNORED, 1, "Metal: texture %u face %u level %u: no such texture or "
				"level, a depth target, or a format this GPU does not take", texture, face, level);
			return;
		}
		description = &record->description;
		host_perf_hooks_dynamic_ignore(DYNAMIC_RESOLUTION_TEXTURE);
		if (!record->texture || busy(record->used))
		{
			id<MTLTexture> previous = record->texture;

			record->texture = texture_storage(record);
			/* nothing has used the new version yet: the rest of this
			refresh's levels go into it instead of renaming it again */
			record->used = 0;
			/* a refresh starts at face 0, level 0 and uploads everything;
			anything else keeps the levels it doesn't replace */
			if (previous && (face || level))
			{
				unsigned long copy_face, copy_level, faces = description->type == GPU_TEXTURE_CUBE ? 6 : 1;

				platform_log("Metal: texture %u face %u level %u uploaded while in use", texture, face, level);
				for (copy_face = 0; copy_face < faces; copy_face++)
					for (copy_level = 0; copy_level < record->levels; copy_level++)
					{
						unsigned long w = level_dimension(description->width, copy_level);
						unsigned long h = level_dimension(description->height, copy_level);
						unsigned long d = description->type == GPU_TEXTURE_3D ? level_dimension(description->depth, copy_level) : 1;
						unsigned long copy_row, copy_image;
						NSMutableData *texels;

						level_layout(description->format, w, h, &copy_row, &copy_image);
						texels = [NSMutableData dataWithLength:copy_image * d];
						[previous getBytes:texels.mutableBytes bytesPerRow:copy_row bytesPerImage:copy_image
							fromRegion:MTLRegionMake3D(0, 0, 0, w, h, d) mipmapLevel:copy_level slice:copy_face];
						[record->texture replaceRegion:MTLRegionMake3D(0, 0, 0, w, h, d) mipmapLevel:copy_level
							slice:copy_face withBytes:texels.bytes bytesPerRow:copy_row bytesPerImage:copy_image];
					}
			}
			if (previous)
				renames++;
		}
		width = level_dimension(description->width, level);
		height = level_dimension(description->height, level);
		depth = description->type == GPU_TEXTURE_3D ? level_dimension(description->depth, level) : 1;
		level_layout(description->format, width, height, &row, &image);
		if (size < image * depth)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_UPLOAD_IGNORED, 2, "Metal: texture %u face %u level %u: %u bytes for a level "
				"of %lu", texture, face, level, size, image * depth);
			return;
		}
		[record->texture replaceRegion:MTLRegionMake3D(0, 0, 0, width, height, depth) mipmapLevel:level
			slice:description->type == GPU_TEXTURE_CUBE ? face : 0 withBytes:data bytesPerRow:row
			bytesPerImage:image];
	}
}

/* in place, never renamed: the caller fills only rows no earlier draw sampled
(gpu.h), so a command buffer still in flight with the texture reads the same
texels it was encoded against */
static void gpu_metal_texture_upload_rows(gpu_texture texture, uint32_t level, uint32_t y, uint32_t rows, const void *data,
	uint32_t size)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(texture);
		unsigned long width, height, row, image;

		if (!record || !record->texture || record->description.format != GPU_FORMAT_BGRA8 ||
			record->description.type != GPU_TEXTURE_2D || level >= record->levels)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_UPLOAD_IGNORED, 3, "Metal: texture %u level %u: rows of no such texture or "
				"level, one never uploaded whole, or not a 2D BGRA8 texture", texture, level);
			return;
		}
		width = level_dimension(record->description.width, level);
		height = level_dimension(record->description.height, level);
		level_layout(record->description.format, width, rows, &row, &image);
		if (!rows || y > height || rows > height - y || size < image)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_UPLOAD_IGNORED, 4, "Metal: texture %u level %u: rows %u+%u, %u bytes, of a "
				"level %lu high", texture, level, y, rows, size, height);
			return;
		}
		host_perf_hooks_dynamic_ignore(DYNAMIC_RESOLUTION_TEXTURE);
		[record->texture replaceRegion:MTLRegionMake2D(0, y, width, rows) mipmapLevel:level slice:0 withBytes:data
			bytesPerRow:row bytesPerImage:image];
	}
}

static void gpu_metal_texture_destroy(gpu_texture texture)
{
	@autoreleasepool
	{
		/* a committed command buffer keeps what it uses. The handle can be
		reused at once, so a pass still open on it ends first: a new target
		with the same handle would otherwise continue the old one's pass */
		if (texture && (texture == pass_color || texture == pass_depth || texture == native_pass.color ||
			texture == native_pass.depth))
			pass_end();
		{
			MetalTexture *record = texture_record(texture);

			if (record && record->texture && gpu_format_scene_role(record->description.format))
			{
				scene_targets_count(record->texture.pixelFormat, -1);
				atomic_store(&warm_formats_dirty, 1);
			}
			if (record)
				multisample_changed(record->samples, 0);
		}
		[textures remove:texture];
	}
}

static void gpu_metal_texture_set_content(gpu_texture texture, uint32_t width, uint32_t height)
{
	MetalTexture *record = texture_record(texture);

	if (!record)
		return;
	record->pooled = YES;
	/* (the whole texture, or nothing larger than it) */
	if (!width || !height || width > record->description.width || height > record->description.height ||
		(width == record->description.width && height == record->description.height))
		width = height = 0;
	record->content_width = width;
	record->content_height = height;
}

/* the picture's size in a texture: its content's, else the whole texture's */
static void texture_content(const MetalTexture *record, id<MTLTexture> texture, NSUInteger *width, NSUInteger *height)
{
	*width = record && record->content_width ? record->content_width : texture.width;
	*height = record && record->content_height ? record->content_height : texture.height;
}

/* reads a scene target that is not BGRA8 (RGBA16Unorm, RGBA16Float, RGB10A2Unorm, BGRA10_XR) into BGRA8
bytes, rounding to nearest, and with debug.screenshot_raw writes its own values to debug.screenshot_directory as
rawNNNNN.<format>: a 16-byte
header (the characters VSRF, width, height, 1 for rgba16f or 2 for rgba16 or 3 for rgb10a2 or 4 for bgra10_xr, each a
little-endian uint32) and then the texture's bytes, rows from the top. NNNNN counts these reads from 0. */
static uint32_t scene_read_converted(MetalTexture *record, void *pixels, unsigned long width, unsigned long height)
{
	MTLPixelFormat format = record->texture.pixelFormat;
	unsigned long bytes = format == MTLPixelFormatRGB10A2Unorm ? 4 : 8;
	id<MTLBuffer> staging = [device newBufferWithLength:width * height * bytes options:MTLResourceStorageModeShared];
	id<MTLBlitCommandEncoder> blit;
	unsigned char *out = pixels;
	uint32_t code = format == MTLPixelFormatRGBA16Float ? 1 : format == MTLPixelFormatRGBA16Unorm ? 2 :
		format == MTLPixelFormatRGB10A2Unorm ? 3 : 4;
	static unsigned sequence;
	char directory[1024];

	pass_end();
	blit = [command_buffer() blitCommandEncoder];
	[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
		sourceSize:MTLSizeMake(width, height, 1) toBuffer:staging destinationOffset:0
		destinationBytesPerRow:width * bytes destinationBytesPerImage:width * height * bytes];
	[blit endEncoding];
	use_texture(record);
	{
		id<MTLCommandBuffer> waited = commands;

		commit(NO);
		[waited waitUntilCompleted];
	}
	scene_readback_to_bgra8(code, staging.contents, out, width * height);
	if (screenshot_raw)
		host_config_string("debug.screenshot_directory", "", directory, sizeof(directory));
	if (screenshot_raw && *directory)
	{
		char path[1200];
		FILE *file;
		uint32_t header[4] = { 0x46525356u, (uint32_t)width, (uint32_t)height, code };

		snprintf(path, sizeof(path), "%s/raw%05u.%s", directory, sequence, pixel_format_name(format));
		file = fopen(path, "wb");
		if (file)
		{
			fwrite(header, sizeof(header), 1, file);
			fwrite(staging.contents, bytes, width * height, file);
			fclose(file);
		}
		platform_log("Metal: raw read %u (%s %lux%lu) %s " HOST_LOG_PRIVATE, sequence, pixel_format_name(format), width, height,
			file ? "saved to" : "could not be saved to", path);
	}
	sequence++;
	return 1;
}

static uint32_t gpu_metal_texture_read(gpu_texture texture, void *pixels, uint32_t size)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(texture);
		const struct gpu_texture_description *description = record ? &record->description : NULL;
		unsigned long width, height;
		id<MTLBuffer> staging;
		id<MTLBlitCommandEncoder> blit;

		if (!record || !record->texture || description->type != GPU_TEXTURE_2D ||
			(!gpu_format_color_target(description->format) && description->format != GPU_FORMAT_DEPTH_STENCIL) ||
			(description->format == GPU_FORMAT_DEPTH_STENCIL && description->usage != GPU_USAGE_RENDER_TARGET))
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_READ_UNSUPPORTED, 0, "Metal: texture %u cannot be read back", texture);
			return 0;
		}
		width = description->width;
		height = description->height;
		/* a foveated eye's target: resolved to its screen size first, so the
		picture has the view's shape and each pixel weighs its screen area
		(the depth's empty share), then read as an ordinary one */
		{
			MTLSize screen, physical;
			id<MTLTexture> resolved;

			if (foveation_sizes(record, &screen, &physical))
			{
				width = screen.width;
				height = screen.height;
				if (size < width * height * 4)
					return 0;
				resolved = foveation_resolve(record, width, height);
				if (!resolved)
					return 0;
				staging = [device newBufferWithLength:width * height * 4 options:MTLResourceStorageModeShared];
				blit = [command_buffer() blitCommandEncoder];
				[blit copyFromTexture:resolved sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
					sourceSize:MTLSizeMake(width, height, 1) toBuffer:staging destinationOffset:0
					destinationBytesPerRow:width * 4 destinationBytesPerImage:width * height * 4];
				[blit endEncoding];
				{
					id<MTLCommandBuffer> waited = commands;

					commit(NO);
					CFTimeInterval wait_started = CACurrentMediaTime();
				[waited waitUntilCompleted];
				perf_gpu_waited += CACurrentMediaTime() - wait_started;
				}
				memcpy(pixels, staging.contents, width * height * 4);
				if (description->format == GPU_FORMAT_DEPTH_STENCIL)
				{
					float *depth = pixels;
					unsigned long index;

					for (index = 0; index < width * height; index++)
						depth[index] = reversed_depth(depth[index]);
				}
				return 1;
			}
		}
		if (size < width * height * 4)
			return 0;
		/* a depth target's depth plane, which holds the reversed depth
		(reversed_depth): read back as the game's */
		if (description->format == GPU_FORMAT_DEPTH_STENCIL)
		{
			float *depth = pixels;
			unsigned long index;

			staging = [device newBufferWithLength:width * height * 4 options:MTLResourceStorageModeShared];
			pass_end();
			blit = [command_buffer() blitCommandEncoder];
			[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
				sourceSize:MTLSizeMake(width, height, 1) toBuffer:staging destinationOffset:0
				destinationBytesPerRow:width * 4 destinationBytesPerImage:width * height * 4
				options:MTLBlitOptionDepthFromDepthStencil];
			[blit endEncoding];
			use_texture(record);
			{
				id<MTLCommandBuffer> waited = commands;

				commit(NO);
				CFTimeInterval wait_started = CACurrentMediaTime();
				[waited waitUntilCompleted];
				perf_gpu_waited += CACurrentMediaTime() - wait_started;
			}
			memcpy(pixels, staging.contents, width * height * 4);
			for (index = 0; index < width * height; index++)
				depth[index] = reversed_depth(depth[index]);
			return 1;
		}
		/* a scene target in another format is converted to BGRA8 for the caller (debug.screenshot_raw: its own
		values are saved beside the screenshots) */
		if (record->texture.pixelFormat != MTLPixelFormatBGRA8Unorm)
			return scene_read_converted(record, pixels, width, height);
		/* BGRA8Unorm is already the BGRA byte order gpu.h reads back, and row
		0 is the top */
		if (description->usage != GPU_USAGE_RENDER_TARGET)
		{
			[record->texture getBytes:pixels bytesPerRow:width * 4 fromRegion:MTLRegionMake2D(0, 0, width, height)
				mipmapLevel:0];
			return 1;
		}
		staging = [device newBufferWithLength:width * height * 4 options:MTLResourceStorageModeShared];
		pass_end();
		blit = [command_buffer() blitCommandEncoder];
		[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
			sourceSize:MTLSizeMake(width, height, 1) toBuffer:staging destinationOffset:0
			destinationBytesPerRow:width * 4 destinationBytesPerImage:width * height * 4];
		[blit endEncoding];
		use_texture(record);
		{
			id<MTLCommandBuffer> waited = commands;

			commit(NO);
			CFTimeInterval wait_started = CACurrentMediaTime();
				[waited waitUntilCompleted];
				perf_gpu_waited += CACurrentMediaTime() - wait_started;
		}
		memcpy(pixels, staging.contents, width * height * 4);
		return 1;
	}
}

/* level 0 of source into level of destination (mip composites); the size is
the destination level's, as gpu_gl.c copies it */
/* gpu_texture_copy_rects' views: a render target whose rectangles become other textures is moved into a buffer
once, as a linear texture with its contents, and each destination then becomes a view of its rectangle there, so
nothing is copied and the destination samples (border addressing included) as its own texture would. A draw that
samples a view declares the source to its encoder (bind_stages), so Metal orders the draw after the source's
pass and the source's next pass after the draw. 0 if the source cannot be made linear here. */
static BOOL texture_make_linear(MetalTexture *record)
{
	const struct gpu_texture_description *description = &record->description;
	MTLTextureDescriptor *linear;
	id<MTLBuffer> buffer;
	id<MTLTexture> texture;
	id<MTLBlitCommandEncoder> blit;
	NSUInteger alignment, pitch;

	if (record->linear_buffer)
		return YES;
	if (!record->texture || description->type != GPU_TEXTURE_2D || description->format != GPU_FORMAT_BGRA8 ||
		description->usage != GPU_USAGE_RENDER_TARGET || description->foveated_eye || record->levels != 1 ||
		record->view_parent || host_development_getenv("HALO_METAL_NO_TILE_VIEWS"))
		return NO;
	alignment = [device minimumLinearTextureAlignmentForPixelFormat:MTLPixelFormatBGRA8Unorm];
	if (!alignment)
		return NO;
	pitch = ((NSUInteger)record->texture.width * 4 + alignment - 1) / alignment * alignment;
	buffer = [device newBufferWithLength:pitch * record->texture.height options:MTLResourceStorageModePrivate];
	linear = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
		width:record->texture.width height:record->texture.height mipmapped:NO];
	linear.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
	linear.storageMode = MTLStorageModePrivate;
	texture = buffer ? [buffer newTextureWithDescriptor:linear offset:0 bytesPerRow:pitch] : nil;
	if (!texture)
	{
		platform_log("Metal: no linear render target of %lux%lu here; shadow tiles are copied",
			(unsigned long)record->texture.width, (unsigned long)record->texture.height);
		return NO;
	}
	pass_end();
	blit = [command_buffer() blitCommandEncoder];
	if (metal_debug)
		blit.label = @"linear target";
	[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
		sourceSize:MTLSizeMake(record->texture.width, record->texture.height, 1) toTexture:texture destinationSlice:0
		destinationLevel:0 destinationOrigin:MTLOriginMake(0, 0, 0)];
	[blit endEncoding];
	use_texture(record);
	record->texture = texture;
	texture_written(record);
	record->linear_buffer = buffer;
	record->linear_pitch = pitch;
	return YES;
}

static id<MTLRenderPipelineState> quad_pipeline(id<MTLFunction> fragment, MTLPixelFormat format);
static id<MTLFunction> copy_function;

/* a copy between textures of unlike formats (a scene-color target and a BGRA8 one: Metal's blits need equal formats)
as a draw of the source's texels into the destination's rectangle, so a target the scene-color role missed still
copies rightly, only at the destination's precision */
static void copy_as_draw(MetalTexture *from, uint32_t x, uint32_t y, uint32_t width, uint32_t height, MetalTexture *to,
	uint32_t level, uint32_t to_x, uint32_t to_y)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLRenderCommandEncoder> encoder;
	int32_t offset[4] = { (int32_t)x - (int32_t)to_x, (int32_t)y - (int32_t)to_y, 0, 0 };
	static BOOL logged;

	if (!logged)
	{
		logged = YES;
		platform_log("Metal: a copy from %s into %s is drawn", pixel_format_name(from->texture.pixelFormat),
			pixel_format_name(to->texture.pixelFormat));
	}
	pass_end();
	pass.colorAttachments[0].texture = to->texture;
	pass.colorAttachments[0].level = level;
	pass.colorAttachments[0].loadAction = MTLLoadActionLoad;
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	encoder = [command_buffer() renderCommandEncoderWithDescriptor:pass];
	if (metal_debug)
		encoder.label = @"copy as a draw";
	[encoder setRenderPipelineState:quad_pipeline(copy_function, to->texture.pixelFormat)];
	[encoder setViewport:(MTLViewport){ (double)to_x, (double)to_y, (double)width, (double)height, 0.0, 1.0 }];
	[encoder setScissorRect:(MTLScissorRect){ to_x, to_y, width, height }];
	[encoder setFragmentTexture:from->texture atIndex:0];
	[encoder setFragmentBytes:offset length:sizeof(offset) atIndex:0];
	[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
	[encoder endEncoding];
	use_texture(from);
	use_texture(to);
	texture_written(to);
}

static void gpu_metal_texture_copy_rects(gpu_texture source, const struct gpu_texture_copy *copies, uint32_t count)
{
	@autoreleasepool
	{
		MetalTexture *from = texture_record(source);
		id<MTLBlitCommandEncoder> blit = nil;
		NSUInteger alignment = [device minimumLinearTextureAlignmentForPixelFormat:MTLPixelFormatBGRA8Unorm];
		BOOL views;
		uint32_t index;

		if (!from || !from->texture)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_COPY_IGNORED, 3, "Metal: rectangles of texture %u: a texture without "
				"storage", source);
			return;
		}
		if (source == pass_color)
			pass_end();
		views = texture_make_linear(from);
		for (index = 0; index < count; index++)
		{
			const struct gpu_texture_copy *copy = &copies[index];
			MetalTexture *to = texture_record(copy->destination);
			unsigned long offset = (unsigned long)copy->y * from->linear_pitch + (unsigned long)copy->x * 4;

			if (!to || !to->texture || (unsigned long)copy->x + copy->width > from->texture.width ||
				(unsigned long)copy->y + copy->height > from->texture.height || copy->width > to->texture.width ||
				copy->height > to->texture.height)
			{
				GPU_VALIDATION_REPORT(GPU_VALIDATION_COPY_IGNORED, 4, "Metal: %ux%u at %u,%u of texture %u into texture "
					"%u: a texture without storage, or out of bounds", copy->width, copy->height, copy->x, copy->y,
					source, copy->destination);
				continue;
			}
			/* a view: of a destination the rectangle's size, at an offset the buffer allows (not of a texture that is
			itself the linear source of views) */
			if (views && copy->width == to->description.width && copy->height == to->description.height &&
				to->description.format == GPU_FORMAT_BGRA8 && to->levels == 1 && !to->description.foveated_eye &&
				!to->linear_buffer && alignment && offset % alignment == 0)
			{
				if (to->view_parent != from->texture || to->view_offset != offset)
				{
					MTLTextureDescriptor *view = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:
						MTLPixelFormatBGRA8Unorm width:copy->width height:copy->height mipmapped:NO];
					id<MTLTexture> texture;

					view.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
					view.storageMode = from->linear_buffer.storageMode;
					texture = [from->linear_buffer newTextureWithDescriptor:view offset:offset bytesPerRow:from->linear_pitch];
					if (texture)
					{
						if (copy->destination == pass_color || copy->destination == pass_depth)
							pass_end();
						to->texture = texture;
						to->view_parent = from->texture;
						to->view_parent_handle = source;
						to->view_offset = offset;
					}
				}
				if (to->view_parent == from->texture && to->view_offset == offset)
				{
					if (pass_log)
						[pass_log appendFormat:@"\n  view: %ux%u at %u,%u of texture %u as texture %u", copy->width,
							copy->height, copy->x, copy->y, source, copy->destination];
					use_texture(to);
					continue;
				}
			}
			if (from->texture.pixelFormat != to->texture.pixelFormat)
			{
				if (blit)
				{
					[blit endEncoding];
					blit = nil;
				}
				copy_as_draw(from, copy->x, copy->y, copy->width, copy->height, to, 0, 0, 0);
				continue;
			}
			if (!blit)
			{
				pass_end();
				blit = [command_buffer() blitCommandEncoder];
				if (metal_debug)
					blit.label = @"copy rectangles";
				use_texture(from);
			}
			if (pass_log)
				[pass_log appendFormat:@"\n  blit: copy %ux%u at %u,%u of texture %u into texture %u", copy->width,
					copy->height, copy->x, copy->y, source, copy->destination];
			[blit copyFromTexture:from->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(copy->x, copy->y, 0)
				sourceSize:MTLSizeMake(copy->width, copy->height, 1) toTexture:to->texture destinationSlice:0
				destinationLevel:0 destinationOrigin:MTLOriginMake(0, 0, 0)];
			use_texture(to);
			texture_written(to);
		}
		[blit endEncoding];
	}
}

static void gpu_metal_texture_copy_level(gpu_texture source, gpu_texture destination, uint32_t level)
{
	@autoreleasepool
	{
		MetalTexture *from = texture_record(source), *to = texture_record(destination);
		id<MTLBlitCommandEncoder> blit;
		unsigned long width, height;

		if (!from || !to || !from->texture || !to->texture || level >= to->levels)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_COPY_IGNORED, 1, "Metal: texture %u into level %u of texture %u: a texture "
				"without storage, or no such level", source, level, destination);
			return;
		}
		width = level_dimension(to->description.width, level);
		height = level_dimension(to->description.height, level);
		if (width > from->texture.width || height > from->texture.height)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_COPY_IGNORED, 2, "Metal: texture %u is smaller than level %u of texture %u",
				source, level, destination);
			return;
		}
		if (from->texture.pixelFormat != to->texture.pixelFormat)
		{
			copy_as_draw(from, 0, 0, (uint32_t)width, (uint32_t)height, to, level, 0, 0);
			return;
		}
		pass_end();
		blit = [command_buffer() blitCommandEncoder];
		if (metal_debug)
			blit.label = @"copy level";
		if (pass_log)
			[pass_log appendFormat:@"\n  blit: copy %lux%lu of texture %u into level %u of texture %u", width, height, source,
				level, destination];
		[blit copyFromTexture:from->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
			sourceSize:MTLSizeMake(width, height, 1) toTexture:to->texture destinationSlice:0
			destinationLevel:level destinationOrigin:MTLOriginMake(0, 0, 0)];
		[blit endEncoding];
		use_texture(from);
		use_texture(to);
		texture_written(to);
	}
}

/* the levels after base_level from base_level */
static void gpu_metal_texture_generate_mipmaps(gpu_texture texture, uint32_t base_level)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(texture);
		id<MTLTexture> levels;
		id<MTLBlitCommandEncoder> blit;

		if (!record || !record->texture || base_level + 1 >= record->levels)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_MIPMAPS_IGNORED, record != nil, "Metal: texture %u from level %u: no storage, "
				"or no levels after it", texture, base_level);
			return;
		}
		levels = base_level ? [record->texture newTextureViewWithPixelFormat:record->texture.pixelFormat
			textureType:MTLTextureType2D levels:NSMakeRange(base_level, record->levels - base_level)
			slices:NSMakeRange(0, 1)] : record->texture;
		pass_end();
		blit = [command_buffer() blitCommandEncoder];
		if (metal_debug)
			blit.label = @"mipmaps";
		if (pass_log)
			[pass_log appendFormat:@"\n  blit: mipmaps of texture %u (%lux%lu) from level %u, %lu levels", texture,
				(unsigned long)record->texture.width, (unsigned long)record->texture.height, base_level, record->levels];
		[blit generateMipmapsForTexture:levels];
		[blit endEncoding];
		use_texture(record);
		texture_written(record);
	}
}

/* ---------- buffers and streams */

static gpu_buffer gpu_metal_buffer_create(uint32_t size)
{
	@autoreleasepool
	{
		MetalBuffer *record = [MetalBuffer new];

		record->buffer = [device newBufferWithLength:size ? size : 1 options:MTLResourceStorageModeShared];
		return [buffers add:record];
	}
}

/* no memory for a rename (METAL_WRITE_AFTER_WAIT): the commands that read the buffer run to their end, the open
command buffer committed first if it holds one, and the write then goes in place */
static void buffer_wait_unused(MetalBuffer *record)
{
	if (record->used >= current_serial)
		commit(NO);
	while (busy(record->used))
	{
		[last_committed waitUntilCompleted];
		/* (a completion handler can run after waitUntilCompleted returns) */
		if (busy(record->used))
			usleep(100);
	}
}

static void gpu_metal_buffer_write(gpu_buffer buffer, uint32_t offset, uint32_t size, const void *data, uint32_t flags)
{
	@autoreleasepool
	{
		MetalBuffer *record = buffer_record(buffer);

		/* (a stream chunk is the producer's: written only by gpu_metal_stream, never renamed) */
		if (!record || record->transient || offset > record->buffer.length || size > record->buffer.length - offset)
			return;
		/* a range no queued draw reads (GPU_WRITE_UNUSED), or a buffer nothing
		recorded or running uses, takes the write in place; otherwise the
		buffer gets new storage holding the old contents and the write, and
		the commands already recorded keep the old storage */
		if (!(flags & GPU_WRITE_UNUSED) && busy(record->used))
		{
			id<MTLBuffer> renamed = shared_buffer(record->buffer.length, "a buffer written while in use");

			if (metal_write_plan(0, 1, renamed != nil) == METAL_WRITE_RENAMED)
			{
				memcpy(renamed.contents, record->buffer.contents, record->buffer.length);
				record->buffer = renamed;
				record->used = 0;
				renames++;
			}
			else
				buffer_wait_unused(record);
		}
		memcpy((unsigned char *)record->buffer.contents + offset, data, size);
	}
}

/* ---------- the producer's streams (gpu_stream_ring.h): touched only by
the caller of stream, stream_reserve and stream_frame_end, never by the
encoder, which marks a chunk used when a draw names it. Each chunk's record is
made at initialize, so the buffer table changes only on the encoder's side;
the producer assigns a record its buffer before any record naming the chunk
is written. PRODUCER_LEAD: frames the producer may run ahead of the encoder:
none, since a frame ahead would read input a refresh earlier than the display
needs it (the present is a barrier; the encode thread design's revision 4) */
#define PRODUCER_LEAD 0
/* (the pacer keeps one frame's start values until its Present: host_frame_pacer.h) */
_Static_assert(PRODUCER_LEAD <= FRAME_PACER_START_LEAD,
	"a producer ahead of the encoder would overwrite a frame's late start values before its Present: pass them with the frame");
/* the most sets the ring may get (the encode queue on); with it off, FRAMES (gpu_stream_ring_set_count) */
#define PRODUCER_FRAMES (FRAMES + 1 + PRODUCER_LEAD)
_Static_assert(PRODUCER_FRAMES <= GPU_STREAM_RING_SETS, "the producer's ring has room for its sets");

static struct gpu_stream_ring producer_streams;
static gpu_buffer producer_handles[PRODUCER_FRAMES][GPU_STREAM_RING_CHUNKS];
static __unsafe_unretained MetalBuffer *producer_records[PRODUCER_FRAMES][GPU_STREAM_RING_CHUNKS];

static int producer_grow(void *context, unsigned set, unsigned index, uint32_t size, struct gpu_stream_chunk *chunk)
{
	__unsafe_unretained MetalBuffer *record = producer_records[set][index];

	(void)context;
	record->buffer = [device newBufferWithLength:size > CHUNK_SIZE ? size : CHUNK_SIZE
		options:MTLResourceStorageModeShared];
	if (!record->buffer)
		return 0;
	chunk->handle = producer_handles[set][index];
	chunk->contents = record->buffer.contents;
	chunk->length = record->buffer.length;
	return 1;
}

static uint64_t producer_completed(void *context)
{
	(void)context;
	return atomic_load(&completed_serial);
}

/* (rare: the ring has a set more than the frames in flight) */
static void producer_wait(void *context, uint64_t serial)
{
	CFTimeInterval waited = CACurrentMediaTime();

	(void)context;
	while (atomic_load(&completed_serial) < serial)
	{
		static BOOL reported;

		/* (as frame_begin waits for a frame slot without a limit; a command buffer that never completes is logged) */
		if (!reported && CACurrentMediaTime() - waited > 1.0)
		{
			reported = YES;
			platform_log("Metal: the stream ring has waited over 1 s for command buffer %llu (reported once)",
				(unsigned long long)serial);
		}
		usleep(100);
	}
	frame_waits_add_game(CACurrentMediaTime() - waited);
}

static void producer_log(void *context, const char *line)
{
	(void)context;
	platform_log("Metal: %s", line);
}

/* (a present came without its stream_frame_end, or the producer ran a ring ahead: the set's streams may still be
read, so going on would draw with overwritten vertices) */
static void producer_unstamped(void *context, unsigned long frame)
{
	(void)context;
	host_crash("Metal: frame %lu's stream set was met before its present was encoded", frame);
}

static void producer_streams_initialize(void)
{
	struct gpu_stream_ring_owner owner = {
		.grow = producer_grow, .completed = producer_completed, .wait = producer_wait, .log = producer_log,
		.unstamped = producer_unstamped, .lead = PRODUCER_LEAD,
	};
	unsigned set, index, sets = gpu_stream_ring_set_count(FRAMES, PRODUCER_LEAD, host_gpu_encode_queue_possible());

	for (set = 0; set < sets; set++)
		for (index = 0; index < GPU_STREAM_RING_CHUNKS; index++)
		{
			MetalBuffer *record = [MetalBuffer new];

			record->transient = YES;
			producer_records[set][index] = record;
			producer_handles[set][index] = [buffers add:record];
		}
	gpu_stream_ring_init(&producer_streams, sets, &owner);
}

static void gpu_metal_stream_reserve(uint32_t vertex_bytes, uint32_t index_bytes)
{
	(void)vertex_bytes;
	(void)index_bytes;
	/* a new chunk never discards the frame's earlier streams, so there is nothing to keep together; only the set
	must be free */
	gpu_stream_ring_reserve(&producer_streams);
}

static uint32_t gpu_metal_stream(uint32_t kind, const void *data, uint32_t size, gpu_buffer *buffer)
{
	/* copies size bytes and keeps the next stream 16-aligned (gpu_gl.c copies the rounded size, reading past the
	caller's data) */
	uint32_t offset = gpu_stream_ring_copy(&producer_streams, data, size, 16, buffer);

	(void)kind;
	if (offset == UINT32_MAX)
		host_crash("Metal: no room for a %u-byte stream (a frame streamed more than %d chunks, or a chunk could not be "
			"made)", size, GPU_STREAM_RING_CHUNKS);
	return offset;
}

/* ---------- shaders */

/* vertex shaders' and pixel shaders' (gpu_metal_initialize) */
static MTLCompileOptions *compile_options, *pixel_compile_options;

/* debug.gl_debug: the shader work done while drawing, which a frame waits
for: shader libraries compiled, vertex functions specialized and pipelines
made (each the newLibrary, newFunction or newRenderPipelineState call
alone), with their time and the longest one; logged and reset at a frame
with any (gpu_metal_present) */
/* (COMPILE_GENERIC: a pixel shader specialized from the generic library instead of its source compiled) */
enum { COMPILE_LIBRARY, COMPILE_SPECIALIZE, COMPILE_PIPELINE, COMPILE_GENERIC, COMPILE_KINDS };
static struct
{
	unsigned long count[COMPILE_KINDS];
	double seconds[COMPILE_KINDS], longest[COMPILE_KINDS];
	unsigned long total_count[COMPILE_KINDS];
	double total_seconds[COMPILE_KINDS];
} compile_stats;

/* Every request made of Metal's compiler, by the phase the game was in (metal_compile_ledger.h). The requests
made in a menu, in play or in a rebuild are logged one by one while the ledger gives a line for them (it caps a
launch's): the target is none, and tools/compile_ledger.py reads these lines and the summaries. */
static struct metal_compile_ledger compile_ledger = METAL_COMPILE_LEDGER_INITIALIZER;

/* this thread's requests are the launch's, until it says otherwise (metal_compile_calls.h) */
static _Thread_local int compile_note_launch;

void metal_compile_launch_work(int launch)
{
	compile_note_launch = launch;
}

void metal_compile_note(int kind, const char *requester, CFTimeInterval started)
{
	char line[256];

	metal_ledger_note_as(&compile_ledger, compile_note_launch ? METAL_LEDGER_LAUNCH : -1, kind, requester,
		CACurrentMediaTime() - started, line, sizeof(line));
	if (line[0])
		platform_log("%s", line);
}

/* the ledger's lines (a summary, a level's closing ones, the launch's table), each logged by itself */
static void compile_ledger_log(char *text)
{
	char *line, *next;

	for (line = text; line && *line; line = next)
	{
		if ((next = strchr(line, '\n')))
			*next++ = 0;
		platform_log("%s", line);
	}
}
/* (workers count their compiles too, under display.async_shaders) */
static os_unfair_lock compile_stats_lock = OS_UNFAIR_LOCK_INIT;

/* play: made for a draw, outside warming */
static void compile_count(int kind, CFTimeInterval started, int play)
{
	double seconds = CACurrentMediaTime() - started;

	host_benchmark_compile(seconds);
	if (play) host_perf_hooks_dynamic_ignore(DYNAMIC_RESOLUTION_COMPILE);
	os_unfair_lock_lock(&compile_stats_lock);
	compile_stats.count[kind]++;
	compile_stats.seconds[kind] += seconds;
	if (seconds > compile_stats.longest[kind])
		compile_stats.longest[kind] = seconds;
	compile_stats.total_count[kind]++;
	compile_stats.total_seconds[kind] += seconds;
	os_unfair_lock_unlock(&compile_stats_lock);
}

/* compiling at map load (gpu_warm_begin to gpu_warm_end): shaders compile
in parallel, joining warm_group until they are done, and the pipelines the
map's list names wait in warm_list for warm_end, which builds them in
parallel too (or, under display.async_shaders, starts them building and
returns) */
static BOOL warming;
static dispatch_group_t warm_group;
static NSMutableData *warm_list;

/* display.async_shaders (GPU_INITIALIZE_ASYNC_SHADERS, which the front end
leaves off in a deterministic run: the runners, check-metal, an input
replay, a benchmark): nothing the game thread does waits on Metal's
compiler. On visionOS the game thread is the main thread, and a cold
launch's compiles there held it long enough for the system to end the app.
Shader libraries compile on worker threads; a pipeline is claimed by the
first draw that needs it (or the map's list at warm_end) and built on a
worker once its shaders are compiled (pipeline_request), then published to
pipeline_table; until then its draws are skipped (gpu_metal_draw) and the
window may show its last whole frame again (metal_hold_frame). Without it
everything compiles on the game thread at its first use, as before, so
those runs draw exactly the same frames. */
static BOOL async_compiles;
/* shaders and pipelines still compiling on workers */
static _Atomic unsigned long compiles_outstanding;
static struct metal_compile_progress loading_compiles = { .lock = PTHREAD_MUTEX_INITIALIZER };
/* the launch's totals and this frame's skips (metal_compile_async.h) */
static struct metal_compile_totals compile_totals;
static struct metal_skip_frame skip_frame;
static struct metal_hold window_hold;
/* the window's frames held in a row at most: half a second at 60 Hz */
#define HOLD_LIMIT 30
/* the level's first seconds, which hold any frame that skips a draw (metal_start_hold), and the most held in a row.
A pipeline the map's list lacks is first needed when the view reaches what uses it (3 s and 5.5 s in on the
Silent Cartographer's opening), so the window runs 10 s, not the 3 s (180 frames) it first had */
#define START_HOLD_WINDOW_SECONDS 10.0
#define START_HOLD_LIMIT 30
static struct metal_start_hold start_hold;
/* gpu_metal_present held this frame (async_frame_end counts it) */
static BOOL frame_held;
/* when the backend started (the launch's lines), and the frames in a row
with skipped draws */
static CFTimeInterval compile_started;
static unsigned long skipping_frames;

static const char *compile_kind_name(int kind)
{
	return kind == COMPILE_LIBRARY ? "shader library" : kind == COMPILE_SPECIALIZE ? "vertex specialization" :
		kind == COMPILE_GENERIC ? "generic specialization" : "pipeline";
}

/* the workers' queue: a draw's compiles ahead of a map list's */
static dispatch_queue_t compile_queue(int play)
{
	return dispatch_get_global_queue(play ? QOS_CLASS_USER_INTERACTIVE : QOS_CLASS_USER_INITIATED, 0);
}

int gpu_metal_async_compiles(void)
{
	return async_compiles;
}

/* a shader that doesn't compile, as one line a log search finds (SHADER COMPILE FAILED): its stage, the
light paths it takes, a hash of its text (the front end's line for the same failure names its key) and
the compiler's first error line. Its draws are skipped from then on, so the line is the only sign */
static void shader_failure_line(MetalShader *record, uint32_t stage, NSString *text, NSError *error)
{
	const char *message = error ? error.localizedDescription.UTF8String : "no error text";
	const char *line = message, *end;
	uint32_t hash = 2166136261u;
	const unsigned char *byte;

	/* the first line that names an error, else the first line */
	for (const char *at = message; at && *at; at = strchr(at, '\n') ? strchr(at, '\n') + 1 : NULL)
	{
		if (strncmp(at, "error:", 6) == 0 || (strstr(at, ": error:") && (!strchr(at, '\n') ||
			strstr(at, ": error:") < strchr(at, '\n'))))
		{
			line = at;
			break;
		}
	}
	end = strchr(line, '\n');
	for (byte = (const unsigned char *)text.UTF8String; *byte; byte++)
		hash = (hash ^ *byte) * 16777619u;
	platform_log("SHADER COMPILE FAILED: %s shader%s%s%s, text hash 0x%08x: %.*s",
		stage == GPU_SHADER_VERTEX ? "vertex" : "pixel", record->reads_constants ? " PER_PIXEL_LIGHT" : "",
		record->traced_light ? " TRACED_LIGHT" : "", record->traced_shadow ? " TRACED_SHADOW" : "", hash,
		(int)(end ? end - line : (long)strlen(line)), line);
}

/* ---------- the generic shader library (display.shader_library)

The app carries a library compiled at build time from port/ios/shaders, the same for every game: one pixel
function whose function constants are a pixel shader key's words (generic_constants.h). With the setting on, the
front end heads a base key's translated source with a comment that carries the key (d3d8_device.c's
fragment_shader_get), and the shader is made by specializing the library's function with those constants; the
source is not compiled. A key the function does not cover, or a function that cannot be made, compiles its
source as ever. One library file for each pixel math mode (shaders/build_library.sh), since a library keeps the
mode it was compiled with. */
_Static_assert(GENERIC_PIXEL_KEY_SIZE == SHADER_RECORD_KEY_BASE_SIZE,
	"the generic function's key is not a base key (generic_constants.h, shader_record.h)");
static id<MTLLibrary> generic_library;
/* what this launch made each way (pixel shaders and their exact-border variants) and the seconds its threads
spent, summed over the workers, logged after each warm (generic_log): unlike compile_stats, which counts only
what is made while drawing (COMPILE_GENERIC beside COMPILE_LIBRARY), these count a warm's work too, the A/B
that tells the library's cost from the source compiles it replaces */
static _Atomic unsigned long generic_made, generic_failed, generic_source_made;
static _Atomic uint64_t generic_microseconds, generic_source_microseconds;

static id<MTLLibrary> generic_library_get(void)
{
	static dispatch_once_t once;

	dispatch_once(&once, ^
	{
		const char *mode = "safe";
		NSError *error = nil;
		NSURL *url;

		if (@available(iOS 18.0, tvOS 18.0, visionOS 2.0, macOS 15.0, *))
			mode = pixel_compile_options.mathMode == MTLMathModeFast ? "fast" :
				pixel_compile_options.mathMode == MTLMathModeRelaxed ? "relaxed" : "safe";
		url = [[NSBundle mainBundle] URLForResource:[NSString stringWithFormat:@"generic-%s", mode]
			withExtension:@"metallib" subdirectory:@"generic-shaders"];
		if (url)
			generic_library = metal_compile_library_file(device, url, "generic-shader-library", &error);
		if (generic_library)
			platform_log("Metal: generic shader library: generic-%s.metallib loaded (display.shader_library)", mode);
		else
			platform_log("Metal: generic shader library: cannot load generic-%s.metallib (%s); every shader compiles "
				"from source", mode, url ? error.localizedDescription.UTF8String : "not in the app");
	});
	return generic_library;
}

/* the key a source's first line carries, if it does and the library covers it */
static BOOL generic_key_parse(const char *source, uint8_t key[GENERIC_PIXEL_KEY_SIZE])
{
	return generic_key_mark_read(source, key) && generic_pixel_covers(key, GENERIC_PIXEL_KEY_SIZE) &&
		generic_library_get() != nil;
}

/* the library's function for a key, with the stages in exact (a mask) rebuilding their border colors; nil,
logged, if it cannot be made */
static id<MTLFunction> generic_function(const uint8_t *key, unsigned exact)
{
	struct generic_pixel_constants constants;
	MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
	CFTimeInterval started = CACurrentMediaTime();
	NSError *error = nil;
	id<MTLFunction> function;
	int index;

	generic_pixel_constants_fill(&constants, key, exact);
	for (index = 0; index < constants.word_count; index++)
		[values setConstantValue:&constants.words[index].value type:MTLDataTypeUInt atIndex:constants.words[index].index];
	for (index = 0; index < constants.flag_count; index++)
		[values setConstantValue:&constants.flags[index].value type:MTLDataTypeBool atIndex:constants.flags[index].index];
	function = metal_compile_function(generic_library, @(constants.entry), values, "generic-shader", &error);
	if (function)
	{
		atomic_fetch_add(&generic_made, 1);
		atomic_fetch_add(&generic_microseconds, (uint64_t)((CACurrentMediaTime() - started) * 1e6));
	}
	else
	{
		atomic_fetch_add(&generic_failed, 1);
		platform_log("Metal: generic shader library: cannot specialize %s (exact borders %#x): %s; compiling the source",
			constants.entry, exact, error.localizedDescription.UTF8String);
	}
	return function;
}

/* a pixel shader's source compiled, counted beside the library's specializations */
static id<MTLLibrary> pixel_source_compile(NSString *text, const char *name, NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLLibrary> library = metal_compile_library(device, text, pixel_compile_options, name, error);

	atomic_fetch_add(&generic_source_made, 1);
	atomic_fetch_add(&generic_source_microseconds, (uint64_t)((CACurrentMediaTime() - started) * 1e6));
	return library;
}

static void generic_log(const char *when)
{
	platform_log("Metal: pixel shader functions %s: %lu specialized from the generic library in %.1f ms, %lu compiled "
		"from source in %.1f ms (thread time, summed), %lu specializations failed", when,
		(unsigned long)atomic_load(&generic_made), atomic_load(&generic_microseconds) / 1e3,
		(unsigned long)atomic_load(&generic_source_made), atomic_load(&generic_source_microseconds) / 1e3,
		(unsigned long)atomic_load(&generic_failed));
}

/* a shader's library made into its record: its function (a vertex shader's
unspecialized one) and what later specializations or variants compile from;
NO, logged, if it can't be */
static BOOL shader_finish(MetalShader *record, uint32_t stage, NSString *text, id<MTLLibrary> library, NSError *error)
{
	/* debug.gl_debug: the warnings of a shader that compiled */
	if (library && error && metal_debug)
		platform_log("the %s shader compiled with warnings:\n%s", stage == GPU_SHADER_VERTEX ? "vertex" : "pixel",
			error.localizedDescription.UTF8String);
	if (!library)
	{
		shader_failure_line(record, stage, text, error);
		platform_log("cannot compile the %s shader:\n%s\n%s", stage == GPU_SHADER_VERTEX ? "vertex" : "pixel",
			error.localizedDescription.UTF8String, text.UTF8String);
		GPU_VALIDATION_REPORT(GPU_VALIDATION_SHADER_COMPILE_FAILED, stage << 8 | 1, "Metal: cannot compile a %s shader: %s",
			stage == GPU_SHADER_VERTEX ? "vertex" : "pixel", error.localizedDescription.UTF8String);
		return NO;
	}
	/* a vertex shader's attribute kinds are function constants, which the
	unspecialized function leaves undefined: its fetches read the kinds
	from the attribute table (nv2a_msl.c) */
	error = nil;
	record->function = stage == GPU_SHADER_VERTEX ?
		metal_compile_function(library, @"vertex_main", [MTLFunctionConstantValues new], "game-shader", &error) :
		[library newFunctionWithName:@"fragment_main"];
	if (!record->function)
	{
		platform_log("cannot make the %s shader's function: %s", stage == GPU_SHADER_VERTEX ? "vertex" : "pixel",
			error ? error.localizedDescription.UTF8String : "no entry point");
		GPU_VALIDATION_REPORT(GPU_VALIDATION_SHADER_COMPILE_FAILED, stage << 8 | 2, "Metal: cannot make a %s shader's function",
			stage == GPU_SHADER_VERTEX ? "vertex" : "pixel");
		return NO;
	}
	if (stage != GPU_SHADER_VERTEX)
		record->source = text;
	else
		record->library = library;
	return YES;
}

/* a record the generic library covers made from it (its source kept, as shader_finish keeps it); NO for any other,
and for one whose function cannot be made, which then compiles its source */
static BOOL shader_generic_make(MetalShader *record, NSString *text)
{
	if (!record->generic)
		return NO;
	record->function = generic_function(record->generic_key, 0);
	record->generic = record->function != nil;
	if (record->generic)
		record->source = text;
	return record->generic;
}

/* the translators' MSL (nv2a_msl.c); 0 if it doesn't compile, which the front
end counts as a draw skipped for its program, as under GL. While warming,
the handle comes back at once and the shader compiles in the background (and
so under display.async_shaders); one that fails then has no function, and
its draws are skipped as a pipeline that can't be made (draw_pipeline) */
static gpu_shader gpu_metal_shader_create(uint32_t stage, const char *source)
{
	uint32_t flags = stage;

	stage &= GPU_SHADER_STAGE_MASK;
	@autoreleasepool
	{
		NSError *error = nil;
		NSString *text = @(source);
		MTLCompileOptions *options = stage == GPU_SHADER_VERTEX ? compile_options : pixel_compile_options;
		MetalShader *record = [MetalShader new];
		CFTimeInterval started;
		id<MTLLibrary> library;

		record->compiled = dispatch_group_create();
		record->reads_constants = stage == GPU_SHADER_PIXEL && (flags & GPU_SHADER_READS_CONSTANTS) != 0;
		record->traced_shadow = stage == GPU_SHADER_PIXEL && (flags & GPU_SHADER_TRACES_SHADOW) != 0;
		record->traced_light = stage == GPU_SHADER_PIXEL && (flags & GPU_SHADER_TRACES_LIGHT) != 0;
		record->reads_light_map = stage == GPU_SHADER_PIXEL && (flags & GPU_SHADER_READS_LIGHT_MAP) != 0;
		record->generic = stage == GPU_SHADER_PIXEL && generic_key_parse(source, record->generic_key);
		/* (each on a worker thread, compiled synchronously there: not with
		newLibraryWithSource's completion handler, which runs on Metal's
		compiler queue, where shader_finish's newFunctionWithName waits on
		that same queue and libdispatch traps) */
		if (warming || async_compiles)
		{
			BOOL play = !warming;
			dispatch_group_t group = warming ? warm_group : nil;
			uint64_t progress_token = metal_compile_progress_schedule(&loading_compiles);

			dispatch_group_enter(record->compiled);
			if (group)
				dispatch_group_enter(group);
			atomic_fetch_add(&compiles_outstanding, 1);
			dispatch_async(compile_queue(play), ^
			{
				@autoreleasepool
				{
					NSError *failure = nil;
					CFTimeInterval begun = CACurrentMediaTime();
					id<MTLLibrary> compiled = shader_generic_make(record, text) ? nil : stage == GPU_SHADER_PIXEL ?
						pixel_source_compile(text, "game-shader", &failure) : metal_compile_library(device, text, options, "game-shader", &failure);

					int kind = record->generic ? COMPILE_GENERIC : COMPILE_LIBRARY;

					if (play)
						compile_count(kind, begun, 1);
					metal_compile_finished(&compile_totals, kind, CACurrentMediaTime() - begun);
					BOOL succeeded = record->generic || shader_finish(record, stage, text, compiled, failure);
					metal_compile_progress_finish(&loading_compiles, progress_token, succeeded);
					atomic_fetch_sub(&compiles_outstanding, 1);
					dispatch_group_leave(record->compiled);
					if (group)
						dispatch_group_leave(group);
				}
			});
			return [shaders add:record];
		}
		started = CACurrentMediaTime();
		library = shader_generic_make(record, text) ? nil : stage == GPU_SHADER_PIXEL ? pixel_source_compile(text, "game-shader", &error) :
			metal_compile_library(device, text, options, "game-shader", &error);
		compile_count(record->generic ? COMPILE_GENERIC : COMPILE_LIBRARY, started, 1);
		if (!record->generic && !shader_finish(record, stage, text, library, error))
			return 0;
		return [shaders add:record];
	}
}

/* a pixel shader's function for a draw whose stages in exact (a mask of
exact_borders) rebuild their border colors: the shader compiled again with
EXACT_BORDERS on the first draw that asks for that mask. nil if it doesn't
compile (logged once), and the draw then samples the plain way. (Workers
building pipelines call it too, hence the lock on the record.) */
static id<MTLFunction> pixel_function(MetalShader *pixel, unsigned exact)
{
	if (!exact)
		return pixel->function;
	@synchronized (pixel)
	{
		if (!(pixel->exact_tried & (1u << exact)) && pixel->source)
		{
			@autoreleasepool
			{
				NSError *error = nil;
				NSString *text = [NSString stringWithFormat:@"#define EXACT_BORDERS %u\n%@", exact, pixel->source];
				id<MTLLibrary> library = nil;

				pixel->exact_tried |= 1u << exact;
				if (pixel->generic)
					pixel->exact[exact] = generic_function(pixel->generic_key, exact);
				/* relaxed, as the plain variant (gpu_metal_initialize) */
				if (!pixel->exact[exact] && (library = pixel_source_compile(text, "exact-borders", &error)) != nil)
					pixel->exact[exact] = [library newFunctionWithName:@"fragment_main"];
				if (!pixel->exact[exact])
				{
					platform_log("cannot compile the pixel shader with exact border colors (stages %#x): %s", exact,
						library ? "no entry point" : error.localizedDescription.UTF8String);
					GPU_VALIDATION_REPORT(GPU_VALIDATION_EXACT_BORDERS_FAILED, exact, "Metal: a pixel shader does not compile "
						"with exact border colors (stages %#x)", exact);
				}
			}
		}
		return pixel->exact[exact];
	}
}

/* ---------- foveation (Task 10)

A foveated eye's targets (gpu_texture_description.foveated_eye) are
allocated at the Compositor's drawable size per view and drawn through the
eye's rate map (host_stereo_rate_map), which fills their top left: every
pass that writes one binds the map, and its viewports and scissors are in
the map's screen coordinates, the eye's logical size (target_size). What
reads them maps each screen point to where the map put it: the presenter
(host_stereo.m), the game's shaders (nv2a_msl.c's foveated sampler) and
foveation_resolve here, which draws a picture at its screen shape for the
film's paths, the screenshots and the depth reads. */

/* debug.rate_map_test (the Mac's runner): the mono screen's targets, which
the front end marks as eye 1's, render through a synthetic map the size of
the screen, made here (test_map) since there's no Compositor: full rate in
the middle third each way, half outside it, except the top band at three
quarters, so a flip shows as the dense band at the bottom. Each map with its
parameter data, by screen size */
static BOOL rate_map_test;
static NSMutableDictionary<NSString *, NSArray *> *test_maps;

static NSArray *test_map(NSUInteger width, NSUInteger height)
{
	NSString *key = [NSString stringWithFormat:@"%lux%lu", (unsigned long)width, (unsigned long)height];
	NSArray *entry = test_maps[key];

	if (!entry)
	{
		/* The samples are points from edge to edge, the rate between them
		interpolated: 31 a side put samples 10 to 20 on the middle third's
		edges and inside it, so it is all at 1.0. The sides' rates are
		nudged until the middle third's offset from the screen is even each
		way: the GPU takes derivatives over 2x2 quads in physical pixels, and
		an odd offset pairs other rows or columns than the reference does,
		which changes the texture level of detail a little on detailed
		surfaces (a10's ship, by up to 22 levels) though the remap is exact */
		enum { SAMPLES = 31 };
		static const float sides[] = { 0.5f, 0.55f, 0.45f, 0.6f, 0.4f };
		static const float tops[] = { 0.75f, 0.7f, 0.8f, 0.65f, 0.85f };
		float horizontal[SAMPLES], vertical[SAMPLES];
		id<MTLRasterizationRateMap> map = nil;
		id<MTLBuffer> parameters;
		MTLSize physical;
		MTLCoordinate2D middle = { 0.0f, 0.0f };
		float side = sides[0], top = tops[0];
		int index, tried;

		if (!metal_pass(METAL_PASS_RATE_MAP))
		{
			platform_log("Metal: debug.rate_map_test: this GPU has no rate maps");
			rate_map_test = NO;
			return nil;
		}
		for (tried = 0; tried < 25; tried++)
		{
			MTLRasterizationRateLayerDescriptor *layer;
			float screen_x = (float)(width / 2) + 0.5f, screen_y = (float)(height / 2) + 0.5f;

			side = sides[tried % 5];
			top = tops[tried / 5];
			for (index = 0; index < SAMPLES; index++)
			{
				BOOL inside = index >= 10 && index <= 20;

				horizontal[index] = inside ? 1.0f : side;
				vertical[index] = inside ? 1.0f : index < 10 ? top : 0.5f;
			}
			layer = [[MTLRasterizationRateLayerDescriptor alloc] initWithSampleCount:MTLSizeMake(SAMPLES, SAMPLES, 0)
				horizontal:horizontal vertical:vertical];
			map = [device newRasterizationRateMapWithDescriptor:[MTLRasterizationRateMapDescriptor
				rasterizationRateMapDescriptorWithScreenSize:MTLSizeMake(width, height, 0) layer:layer]];
			if (!map)
				return nil;
			middle = [map mapScreenToPhysicalCoordinates:MTLCoordinate2DMake(screen_x, screen_y) forLayer:0];
			middle.x = screen_x - middle.x;
			middle.y = screen_y - middle.y;
			if (fmodf(middle.x, 2.0f) == 0.0f && fmodf(middle.y, 2.0f) == 0.0f)
				break;
		}
		parameters = [device newBufferWithLength:map.parameterBufferSizeAndAlign.size options:MTLResourceStorageModeShared];
		[map copyParameterDataToBuffer:parameters offset:0];
		physical = [map physicalSizeForLayer:0];
		platform_log("Metal: debug.rate_map_test: a %lux%lu screen renders through a synthetic map into %lux%lu "
			"(granularity %lux%lu; the sides at %.2f, the top at %.2f, the bottom at 0.50): the middle third is "
			"1:1, %.2f, %.2f pixels from the screen's", (unsigned long)width, (unsigned long)height,
			(unsigned long)physical.width, (unsigned long)physical.height, (unsigned long)map.physicalGranularity.width,
			(unsigned long)map.physicalGranularity.height, side, top, middle.x, middle.y);
		entry = @[ map, parameters ];
		test_maps[key] = entry;
	}
	return entry;
}

/* the eye's map for a foveated target this frame, or nil */
/* the open pass's rate map parameters (nil when it is not a foveated eye's), and whether bind_stages bound a
sampled foveated target's map for the current draw: a traced light rebuilt from depth decodes the pass's own
(traced_light_bind) */
static __strong id<MTLBuffer> pass_rate_map_data;
static BOOL stages_rate_map;

static id<MTLRasterizationRateMap> foveation_map(MetalTexture *record)
{
	id<MTLRasterizationRateMap> map;

	if (!record || !record->description.foveated_eye)
		return nil;
	map = host_stereo_rate_map(record->description.foveated_eye - 1);
	if (!map && rate_map_test)
		map = test_map(record->description.width, record->description.height).firstObject;
	return map;
}

/* the map's parameter data, for a shader's rasterization_rate_map_decoder */
static id<MTLBuffer> foveation_parameters(MetalTexture *record)
{
	id<MTLBuffer> parameters;

	if (!record || !record->description.foveated_eye)
		return nil;
	parameters = host_stereo_rate_map_parameters(record->description.foveated_eye - 1);
	if (!parameters && rate_map_test)
		parameters = test_map(record->description.width, record->description.height).lastObject;
	return parameters;
}

/* a foveated target's screen size (the eye's logical size, which the game's
viewports cover; a test map's, the target's) and its map's physical size;
NO if it isn't foveated this frame */
static BOOL foveation_sizes(MetalTexture *record, MTLSize *screen, MTLSize *physical)
{
	id<MTLRasterizationRateMap> map;
	int screen_width, screen_height, allocated_width, allocated_height;

	/* (as foveation_map's own test, before the strong map: every draw asks for its targets and stages) */
	if (!record || !record->description.foveated_eye)
		return NO;
	map = foveation_map(record);
	if (!map)
		return NO;
	if (host_stereo_rate_map(record->description.foveated_eye - 1))
	{
		if (!host_stereo_foveated_size(&screen_width, &screen_height, &allocated_width, &allocated_height))
			return NO;
		*screen = MTLSizeMake((NSUInteger)screen_width, (NSUInteger)screen_height, 1);
	}
	else
		*screen = MTLSizeMake(record->description.width, record->description.height, 1);
	*physical = [map physicalSizeForLayer:0];
	return YES;
}

/* ---------- render passes */

/* the targets' size in the units of their viewports and scissors: a
foveated target's screen size, else its texture's */
/* dynamic resolution's pool: a pass whose attachments hold the same content
(gpu_texture_set_content) renders only that part of them (pass_begin's
renderTargetWidth and Height), so its loads, stores and clears cost the
content's tiles, not the allocation's; 0 when the pass is the whole texture */
static int pass_content(const MetalTexture *color, const MetalTexture *depth, NSUInteger *width, NSUInteger *height)
{
	const MetalTexture *part = color && color->content_width ? color : depth && depth->content_width ? depth : NULL;

	if (!part)
		return 0;
	if ((color && (color->content_width != part->content_width || color->content_height != part->content_height)) ||
		(depth && (depth->content_width != part->content_width || depth->content_height != part->content_height)))
		return 0;
	*width = part->content_width;
	*height = part->content_height;
	return 1;
}

static void target_size(gpu_texture color, gpu_texture depth, unsigned long *width, unsigned long *height)
{
	MetalTexture *record = texture_record(color ? color : depth);
	MTLSize screen, physical;
	NSUInteger content_width, content_height;

	if (foveation_sizes(record, &screen, &physical))
	{
		*width = screen.width;
		*height = screen.height;
		return;
	}
	/* (scissors and whole-target clears stay inside a pass limited to the content) */
	if (pass_content(texture_record(color), texture_record(depth), &content_width, &content_height))
	{
		*width = content_width;
		*height = content_height;
		return;
	}
	*width = record && record->texture ? record->texture.width : 0;
	*height = record && record->texture ? record->texture.height : 0;
}

/* the color attachment of depth-only passes, by size */
static NSMutableDictionary<NSString *, id<MTLTexture>> *scratch_colors;

static id<MTLTexture> scratch_color(NSUInteger width, NSUInteger height, uint32_t samples)
{
	NSString *key = [NSString stringWithFormat:@"%lux%lu/%u", (unsigned long)width, (unsigned long)height, samples];
	id<MTLTexture> texture = scratch_colors[key];

	if (!texture)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
			width:width height:height mipmapped:NO];

		if (samples > 1)
		{
			descriptor.textureType = MTLTextureType2DMultisample;
			descriptor.sampleCount = samples;
		}
		descriptor.usage = MTLTextureUsageRenderTarget;
		descriptor.storageMode = MTLStorageModeMemoryless;
		texture = [device newTextureWithDescriptor:descriptor];
		scratch_colors[key] = texture;
	}
	return texture;
}

/* opens a pass on the pair, unless it is the open one; a load action of
Clear clears what it names before anything in the pass */
/* render passes and the memory their attachments load and store, which on a
tile-based GPU is most of what a pass costs beyond its draws; logged every
600 frames (gpu_metal_present) */
static struct
{
	unsigned long passes;
	double loaded, stored;           /* bytes */
} pass_traffic;

static void pass_attachment_traffic(id<MTLTexture> texture, NSUInteger width, NSUInteger height, MTLLoadAction load,
	MTLStoreAction store, double bytes_per_pixel)
{
	double bytes;

	if (!texture)
		return;
	/* (a pass limited to its targets' content loads and stores only that
	much of them; a multisampled attachment's every sample) */
	if (!width || !height)
	{
		width = texture.width;
		height = texture.height;
	}
	bytes = (double)width * (double)height * bytes_per_pixel * (double)texture.sampleCount;
	if (load == MTLLoadActionLoad)
		pass_traffic.loaded += bytes;
	if (store == MTLStoreActionStore)
		pass_traffic.stored += bytes;
}

static void pass_traffic_count(MTLRenderPassDescriptor *pass)
{
	NSUInteger width = pass.renderTargetWidth, height = pass.renderTargetHeight;

	pass_traffic.passes++;
	pass_traffic_width = width;
	pass_traffic_height = height;
	pass_attachment_traffic(pass.colorAttachments[0].texture, width, height, pass.colorAttachments[0].loadAction,
		pass.colorAttachments[0].storeAction, 4.0);
	pass_attachment_traffic(pass.depthAttachment.texture, width, height, pass.depthAttachment.loadAction,
		pass.depthAttachment.storeAction, 4.0);
	pass_attachment_traffic(pass.stencilAttachment.texture, width, height, pass.stencilAttachment.loadAction,
		pass.stencilAttachment.storeAction, 1.0);
}

/* display.native_hud (native_pass): a pass on these targets may run ahead
of the display-sized pass: nothing in that pass's command buffer has used
them yet (a draw made before this one that sampled one would see what this
pass draws) */
static BOOL native_side_allowed(MetalTexture *color, MetalTexture *depth)
{
	MetalTexture *parent;

	/* (a view's parent shares its memory) */
	if (color && (parent = texture_view_parent(color)) && parent->used == current_serial)
		return NO;
	if (depth && (parent = texture_view_parent(depth)) && parent->used == current_serial)
		return NO;
	return !(color && color->used == current_serial) && !(depth && depth->used == current_serial);
}

/* the textures multisample_fill reads: the color's, its depth's and that depth's stencil view */
struct multisample_sources { __unsafe_unretained id<MTLTexture> color, depth, stencil; };
static void multisample_sources(MetalTexture *color, MetalTexture *depth, BOOL stencil, struct multisample_sources *sources);
static void multisample_fill(MetalTexture *record, uint32_t samples, MTLPixelFormat depth,
	const struct multisample_sources *sources, BOOL fill_depth, BOOL fill_stencil);

/* debug.metal_scene_park: a pass with a depth target whose color target is
at least a million pixels (the screen's, at 1080 lines and up) is parked
when another pass interrupts it, as the HUD's is (native_pass); foveated
eyes' passes are not. The pixels counted are the ones the pass draws
(metal_scene_park.h), so dynamic resolution's pooled target drawn at 720
lines is treated as a 720-line target is */
static int scene_park = -1;

static BOOL scene_park_eligible(MetalTexture *color, MetalTexture *depth)
{
	if (scene_park < 0)
	{

		scene_park = host_config_boolean("debug.metal_scene_park", 1);
	}
	return scene_park && color && depth &&
		metal_scene_park_size(color->texture.width, color->texture.height, color->content_width, color->content_height) &&
		!foveation_map(color) && !foveation_map(depth) && !color->samples && !depth->samples;
}

static BOOL pass_begin(gpu_texture color, gpu_texture depth, const struct gpu_clear *clear)
{
	/* (a scene-color or multisampled target came or went since the last pass: this pass's draws may need the
	map's listed pipelines in formats they were not built for) */
	if (atomic_load(&warm_formats_dirty))
		warm_formats_check();

	MetalTexture *color_record = texture_record(color), *depth_record = texture_record(depth);
	MTLRenderPassDescriptor *pass;
	uint32_t samples;
	BOOL fill = NO, fill_depth = NO, fill_stencil = NO;
	struct multisample_sources sources = { nil, nil, nil };

	if (encoder && pass_color == color && pass_depth == depth && !clear)
		return YES;
	if ((color && (!color_record || !color_record->texture)) || (depth && (!depth_record || !depth_record->texture)) ||
		(!color && !depth))
		return NO;
	/* (the front end gives a draw's targets the same samples) */
	samples = color ? color_record->samples : depth_record->samples;
	if ((color && samples && !color_record->multisample) || (depth && (depth_record->samples != samples ||
		(samples && !depth_record->multisample))))
	{
		static int logged;

		if (!logged++)
			platform_log("Metal: targets %u and %u are not multisampled alike", color, depth);
		return NO;
	}
	/* display.native_hud (native_pass): the draws come back to the parked
	pass; or leave it for a pass that may run ahead of it; or neither */
	if (native_pass.parked && color == native_pass.color && depth == native_pass.depth && !clear)
	{
		native_unpark();
		return YES;
	}
	if (native_pass.color && color != native_pass.color && native_side_allowed(color_record, depth_record) &&
		(native_pass.parked || (encoder && pass_color == native_pass.color && pass_depth == native_pass.depth)))
	{
		if (native_pass.parked)
			pass_finish_open(NO);
		else
			native_park();
	}
	else
	{
		if (native_pass.color && encoder)
			native_pass.in_order++;
		pass_end();
	}
	pass = [MTLRenderPassDescriptor renderPassDescriptor];
	pass.visibilityResultBuffer = visibility_buffer;
	/* a foveated eye's targets render through its map; both attachments are
	the eye's then, at the same allocated size */
	pass.rasterizationRateMap = foveation_map(color ? color_record : depth_record);
	pass_rate_map_data = pass.rasterizationRateMap ? foveation_parameters(color ? color_record : depth_record) : nil;
	if (color && depth && foveation_map(color_record) != foveation_map(depth_record))
	{
		static int logged;

		if (!logged++)
			platform_log("Metal: a pass pairs targets %u and %u, of which only one is a foveated eye's", color, depth);
	}
	if (!color)
	{
		/* a depth-only pass: the game's pixel shaders still write a color
		(and may discard), so they need an attachment to write it to, which
		never leaves the GPU's tile memory */
		pass.colorAttachments[0].texture = scratch_color(depth_record->texture.width, depth_record->texture.height, samples);
		pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
		pass.colorAttachments[0].storeAction = MTLStoreActionDontCare;
	}
	else
	{
		pass.colorAttachments[0].texture = color_record->texture;
		pass.colorAttachments[0].loadAction = MTLLoadActionLoad;
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		if (samples)
		{
			/* the samples are resolved into the texture as the pass ends,
			and kept or not (pass_finish_open) */
			pass.colorAttachments[0].texture = color_record->multisample;
			pass.colorAttachments[0].resolveTexture = color_record->texture;
			pass.colorAttachments[0].storeAction = MTLStoreActionUnknown;
			pass_multisample_color = color_record;
		}
		if (clear && (clear->flags & GPU_CLEAR_COLOR))
		{
			float red = (float)((clear->color >> 16) & 0xff) / 255.0f, green = (float)((clear->color >> 8) & 0xff) / 255.0f;
			float blue = (float)(clear->color & 0xff) / 255.0f, alpha = (float)(clear->color >> 24) / 255.0f;

			pass.colorAttachments[0].loadAction = MTLLoadActionClear;
			pass.colorAttachments[0].clearColor = MTLClearColorMake(red, green, blue, alpha);
			color_record->multisample_stale = NO;
		}
		else if (samples && color_record->multisample_stale)
		{
			/* the samples lack the texture's pixels: drawn from it below,
			with nothing to load first */
			pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
			fill = YES;
		}
		if (samples && pass.colorAttachments[0].loadAction == MTLLoadActionClear)
			color_record->multisample_stale = NO;
		use_texture(color_record);
	}
	if (depth)
	{
		pass.depthAttachment.texture = samples ? depth_record->multisample : depth_record->texture;
		pass.depthAttachment.loadAction = clear && (clear->flags & GPU_CLEAR_DEPTH) ? MTLLoadActionClear : MTLLoadActionLoad;
		pass.depthAttachment.storeAction = MTLStoreActionUnknown;
		pass.depthAttachment.clearDepth = reversed_depth(clear ? clear->depth : 1.0f);
		pass.stencilAttachment.texture = pass.depthAttachment.texture;
		pass.stencilAttachment.loadAction = clear && (clear->flags & GPU_CLEAR_STENCIL) ? MTLLoadActionClear : MTLLoadActionLoad;
		pass.stencilAttachment.storeAction = MTLStoreActionUnknown;
		pass.stencilAttachment.clearStencil = clear ? clear->stencil & 0xff : 0;
		if (samples && depth_record->multisample_stale)
		{
			/* the samples lack the texture's depth and stencil: whatever
			the pass does not clear is drawn back from it below */
			if (pass.depthAttachment.loadAction != MTLLoadActionClear)
			{
				pass.depthAttachment.loadAction = MTLLoadActionDontCare;
				fill_depth = YES;
			}
			if (pass.stencilAttachment.loadAction != MTLLoadActionClear)
			{
				pass.stencilAttachment.loadAction = MTLLoadActionDontCare;
				fill_stencil = YES;
			}
			depth_record->multisample_stale = NO;
		}
		if (samples)
		{
			pass_multisample_depth_record = depth_record;
			/* multisampled depth is resolved into the texture as the pass
			ends, as color is: readers of the texture (a stereo eye's depth,
			which the Compositor reprojects with) see the nearest sample,
			the largest reversed depth; stencil takes the first sample */
			pass.depthAttachment.resolveTexture = depth_record->texture;
			pass.depthAttachment.depthResolveFilter = MTLMultisampleDepthResolveFilterMax;
			pass.stencilAttachment.resolveTexture = depth_record->texture;
			pass.stencilAttachment.stencilResolveFilter = MTLMultisampleStencilResolveFilterSample0;
			pass_multisample_depth = YES;
		}
		pass_depth_texture = pass.depthAttachment.texture;
#if HALO_TURN_WARP_HOST
		warp_depth_texture = pass_depth_texture;
		warp_depth_color = color;
#endif
		use_texture(depth_record);
	}
	{
		NSUInteger content_width, content_height;

		if (pass_content(color ? color_record : NULL, depth ? depth_record : NULL, &content_width, &content_height))
		{
			pass.renderTargetWidth = content_width;
			pass.renderTargetHeight = content_height;
		}
	}
	pass_traffic_count(pass);
	if (pass_log)
	{
		id<MTLTexture> target = pass.colorAttachments[0].texture;

		[pass_log appendFormat:@"\n  pass: color %u %lux%lu %s/%s", color, (unsigned long)target.width,
			(unsigned long)target.height, color ? load_name(pass.colorAttachments[0].loadAction) : "memoryless",
			store_name(pass.colorAttachments[0].storeAction)];
		if (samples)
			[pass_log appendFormat:@" (%u samples%s%s)", samples, fill ? ", filled from the texture" : "",
				fill_depth || fill_stencil ? ", depth-stencil filled" : ""];
		if (depth)
			[pass_log appendFormat:@", depth %u %lux%lu %s, stencil %s", depth, (unsigned long)depth_record->texture.width,
				(unsigned long)depth_record->texture.height, load_name(pass.depthAttachment.loadAction),
				load_name(pass.stencilAttachment.loadAction)];
		if (pass.renderTargetWidth)
			[pass_log appendFormat:@", limited to %lux%lu", (unsigned long)pass.renderTargetWidth,
				(unsigned long)pass.renderTargetHeight];
	}
	/* (the fill's sources, copied before the pass: it resolves into the textures they come from) */
	if (fill || fill_depth || fill_stencil)
		multisample_sources(fill ? color_record : nil, fill_depth || fill_stencil ? depth_record : nil, fill_stencil,
			&sources);
	id<MTLCommandBuffer> perf_commands = command_buffer();
	perf_pass_token = host_perf_metal_prepare(perf_commands, pass, !color ? 2 : depth ? 0 : 1, perf_group);
	encoder = [perf_commands renderCommandEncoderWithDescriptor:pass];
	host_perf_metal_begin(perf_pass_token, encoder);
	metal_state_reset(&state_cache);
	encoder_depth_clamp = 0;
	if (metal_debug)
	{
		id<MTLTexture> sized = pass.colorAttachments[0].texture ?: pass.depthAttachment.texture;

		encoder.label = [NSString stringWithFormat:@"targets %u/%u %lux%lu, frame %lu", color, depth,
			(unsigned long)sized.width, (unsigned long)sized.height, frames];
	}
	pass_color = color;
	pass_depth = depth;
	pass_commands = 0;
	texture_written(color_record);
	texture_written(depth_record);
	/* the scene's pass becomes the one a later pass may run ahead of */
	if (!native_pass.color && scene_park_eligible(color_record, depth_record))
	{
		native_pass.color = color;
		native_pass.depth = depth;
	}
	pass_samples = samples ? samples : 1;
	if (fill || fill_depth || fill_stencil)
	{
		multisample_fill(color ? color_record : depth_record, samples, depth ? pass.depthAttachment.texture.pixelFormat :
			MTLPixelFormatInvalid, &sources, fill_depth, fill_stencil);
		if (fill)
			color_record->multisample_stale = NO;
		/* (the next draw sets again everything the fill set) */
		metal_state_reset(&state_cache);
	}
	return YES;
}

/* ---------- clears */

/* the pipelines that draw a clear as a triangle covering the scissor: by
color format (or none), depth-stencil format (or none) and write mask */
static NSMutableDictionary<NSNumber *, id<MTLRenderPipelineState>> *clear_pipelines;
static NSMutableDictionary<NSNumber *, id<MTLDepthStencilState>> *clear_depth_states;
/* display.upscaler = "metalfx": a back buffer smaller than its place in the
drawable is scaled up by MetalFX's spatial scaler (edge-aware, with
sharpening) into upscaled, which the present quad then draws 1:1, rather
than stretched by the quad's bilinear sampler. The scaler is made again when
either size changes. */
static BOOL metalfx_wanted, metalfx_requested;
#ifdef HAVE_METALFX
static id<MTLFXSpatialScaler> upscaler API_AVAILABLE(ios(16.0), tvos(27.1), visionos(1.0));
#endif
static id<MTLTexture> upscaled;

static id<MTLFunction> clear_vertex, clear_fragment, present_vertex, present_fragment, fill_fragment;
/* multisample_fill's pipelines, by samples and depth-stencil format */
static NSMutableDictionary<NSNumber *, id<MTLRenderPipelineState>> *fill_pipelines;
/* the phone's companion picture while an external display shows the game (companion_present): its pipeline follows the
phone layer's format, which layer_format_follow may have moved off BGRA8 before the display connected */
static id<MTLFunction> companion_function;
#if HALO_DUO_DUAL
/* display.two_screens: one player's crop of the frame (duo_fragment), into the inner and cover drawables */
static id<MTLFunction> duo_function;
/* The guest's two player views, taken once per present in duo_prepare (host_duo_dual_viewports_take) */
static unsigned duo_view_count;
static float duo_views[8];
#endif

/* quad_pipeline's fragment functions: gpu_upscale's (the present quad into the display-sized back buffer, no depth);
display.crt_effect's CRT television in Hardcore graphics (crt_shader.h; nil if it does not compile); the present
dither (display.scene_precision); a copy between unlike formats (copy_as_draw) */
static id<MTLFunction> upscale_function, crt_function, present_dither_function;
/* the present dither's noise (blue_noise.h) */
static id<MTLTexture> dither_noise;

/* The guest commits the effective mode and switch before rendering, including unsaved previews. */
static BOOL crt_enabled;

static void gpu_metal_set_crt(int enabled)
{
	if (crt_enabled != (enabled != 0))
		platform_log("Metal: CRT effect %s", enabled ? "on" : "off");
	crt_enabled = enabled != 0;
}

/* the limit the frames use, eased toward min(polled headroom, ceiling) once a frame (hdr_limit_ease): the headroom
is polled once a second while iOS ramps it over about a second after the layer goes float or the player changes the
brightness, so the picture's ceiling rises smoothly instead of in one-second steps. A drop applies at once: the
display would clip anything above it anyway. */
static _Atomic(float) hdr_limit_eased = 1.0f;

/* a step of SECONDS from now toward target: the drop at once, the rise closing the gap with a time constant of
HDR_LIMIT_EASE_SECONDS whatever the frame rate (about 8% of it a frame at 60 Hz, 4% at 120) */
#define HDR_LIMIT_EASE_SECONDS 0.2f
static float hdr_limit_step(float now, float target, float seconds)
{
	if (target <= now)
		return target;
	now += (target - now) * (1.0f - expf(-fmaxf(seconds, 0.0f) / HDR_LIMIT_EASE_SECONDS));
	return target - now < 0.001f ? target : now;
}

/* the present pass, once a frame (render thread): the step is the time since the last present, at most a quarter
second (the first frame, or one after a stall, takes a quarter second's step) */
static void hdr_limit_ease(void)
{
	static CFTimeInterval last;
	CFTimeInterval now = CACurrentMediaTime();
	float target = fmaxf(fminf(atomic_load(&hdr_current), hdr_ceiling), 1.0f);
	float seconds = last > 0.0 && now > last ? fminf((float)(now - last), 0.25f) : 0.25f;

	last = now;
	atomic_store(&hdr_limit_eased, hdr_limit_step(atomic_load(&hdr_limit_eased), target, seconds));
}

/* the present limit for a pass writing target, in linear light: the eased min(current headroom, ceiling) for the float
layer's format, 1.0 for any other (a unorm target clamps there as it is written) */
static float hdr_present_limit(MTLPixelFormat target)
{
	if (target != MTLPixelFormatRGBA16Float)
		return 1.0f;
	return atomic_load(&hdr_limit_eased);
}

float host_hdr_limit(void)
{
	return hdr_present_limit(atomic_load(&hdr_layer_float) ? MTLPixelFormatRGBA16Float : MTLPixelFormatBGRA8Unorm);
}

void host_hdr_state(int *active, const char **layer_format, float *headroom, float *limit)
{
	int on = atomic_load(&hdr_layer_float);

	*active = on;
	*layer_format = pixel_format_name(on ? MTLPixelFormatRGBA16Float : (MTLPixelFormat)atomic_load(&layer_format_reported));
	*headroom = atomic_load(&hdr_current);
	*limit = host_hdr_limit();
}

/* a picture's scale, carried by the texture itself (an associated object): MetalFX's output when it scaled the HDR
scene divided by HDR_RANGE (upscale_into; its Perceptual mode takes values in [0, 1]) holds HDR_RANGE, and the passes
that read it scale it back up; every other picture holds none, 1. Set on each picture upscale_into returns, so a
texture used again carries its new scale */
static char hdr_picture_scale_key;

static void hdr_picture_scale_set(id<MTLTexture> picture, float scale)
{
	if (picture)
		objc_setAssociatedObject(picture, &hdr_picture_scale_key, scale == 1.0f ? nil : @(scale),
			OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}

static float hdr_picture_scale(id<MTLTexture> picture)
{
	NSNumber *scale = picture ? objc_getAssociatedObject(picture, &hdr_picture_scale_key) : nil;

	return scale ? scale.floatValue : 1.0f;
}

/* the present and upscale passes' parameters for a pass reading picture and writing target: x the largest encoded
value (hdr_present_limit, sRGB encoded), z the picture's scale (hdr_picture_scale) */
/* a cap no value reaches: a pass that only scales the picture (scaler_input) */
#define HDR_NO_CAP 1.0e6f

static void hdr_cap_parameters(MTLPixelFormat target, id<MTLTexture> picture, float cap[4])
{
	cap[0] = hdr_srgb_encode(hdr_present_limit(target));
	cap[1] = cap[3] = 0.0f;
	cap[2] = hdr_picture_scale(picture);
}

static id<MTLSamplerState> present_sampler;

static NSString *const utility_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct ClearOut { float4 position [[position]]; };\n"
	"vertex ClearOut clear_vertex(uint id [[vertex_id]], constant float &depth [[buffer(0)]])\n"
	"{\n"
	"\tClearOut out;\n"
	"\tout.position = float4(id == 1 ? 3.0 : -1.0, id == 2 ? 3.0 : -1.0, depth, 1.0);\n"
	"\treturn out;\n"
	"}\n"
	"fragment float4 clear_fragment(constant float4 &color [[buffer(0)]]) { return color; }\n"
	"struct PresentOut { float4 position [[position]]; float2 coordinates; };\n"
	/* probe-region: picture-fragments */
	/* HDR light sources (hdr_cap_parameters): the picture times its scale (z: HDR_RANGE for a picture MetalFX scaled on
	the scene divided by HDR_RANGE, else 1), limited per channel to the encoded present limit (x); negative values go to
	zero */
	"static float3 hdr_limit(float3 c, float4 hdr)\n"
	"{\n"
	"\treturn min(max(c * hdr.z, 0.0), hdr.x);\n"
	"}\n"
	"vertex PresentOut present_vertex(uint id [[vertex_id]])\n"
	"{\n"
	"\tPresentOut out;\n"
	"\tfloat2 corner = float2(id & 1, id >> 1);\n"
	"\tout.position = float4(corner.x * 2.0 - 1.0, 1.0 - corner.y * 2.0, 0.0, 1.0);\n"
	"\tout.coordinates = corner;\n"
	"\treturn out;\n"
	"}\n"
	PRESENT_CROP_SOURCE
	"fragment float4 present_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], constant float4 &hdr [[buffer(1)]])\n"
	"{\n"
	"\treturn float4(hdr_limit(picture.sample(linear, in.coordinates).rgb, hdr), 1.0);\n"
	"}\n"
	/* display.scene_precision: the present pass from a picture with more bits than the drawable. Two blue-noise masks
	(blue_noise.h, fixed: a changing pattern is moving grain on a TV and noise a video encoder never stops coding)
	make triangular noise one level of the drawable wide on each side (dither.x, 1 / its levels), faded to nothing
	within a level of black and white so neither is lifted or dimmed. debug.precision_ramp draws the test ramp
	(dither.y 1): the darkest sixteen 8-bit levels left to right, the top third rounded to 8 bits, the middle third as
	the frame holds it, the bottom third dithered */
	"fragment float4 present_dither_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], texture2d<float> noise [[texture(1)]], constant float4 &dither [[buffer(0)]],\n"
	"\tconstant float4 &hdr [[buffer(1)]], constant float4 &crop [[buffer(2)]])\n"
	"{\n"
	/* (HDR light sources' present limit as present_fragment's: a float picture can reach this pass, into a 10-bit
	drawable when the float layer was refused, or in the frames before main applies it) */
	"\tfloat3 color = hdr_limit(picture.sample(linear, present_crop(picture, in.coordinates, crop)).rgb, hdr);\n"
	"\tbool dithered = true;\n"
	"\tif (dither.y > 0.5)\n"
	"\t{\n"
	"\t\tcolor = float3(in.coordinates.x * 16.0 / 255.0);\n"
	"\t\tif (in.coordinates.y < 1.0 / 3.0)\n"
	"\t\t\tcolor = floor(color * 255.0 + 0.5) / 255.0;\n"
	"\t\tdithered = in.coordinates.y >= 2.0 / 3.0;\n"
	"\t}\n"
	"\tif (dithered && dither.x > 0.0)\n"
	"\t{\n"
	"\t\tuint2 size = uint2(noise.get_width(), noise.get_height());\n"
	"\t\tfloat2 masks = (noise.read(uint2(in.position.xy) % size).rg * 255.0 + 0.5) / 256.0;\n"
	"\t\tfloat3 room = clamp(min(color, 1.0 - color) / dither.x, 0.0, 1.0);\n"
	"\t\tcolor += (masks.x + masks.y - 1.0) * dither.x * room;\n"
	"\t}\n"
	"\treturn float4(color, 1.0);\n"
	"}\n"
	/* a copy between unlike formats (copy_as_draw): the source's texel at the destination pixel's offset */
	"fragment float4 copy_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tconstant int4 &offset [[buffer(0)]])\n"
	"{\n"
	"\treturn picture.read(uint2(int2(in.position.xy) + offset.xy));\n"
	"}\n"
	"fragment float4 companion_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], constant float &brightness [[buffer(0)]])\n"
	"{ return float4(picture.sample(linear, in.coordinates).rgb * brightness, 1.0); }\n"
	/* one player's crop (present_crop_shader.h) */
	"fragment float4 duo_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], constant float4 &hdr [[buffer(1)]], constant float4 &crop [[buffer(2)]])\n"
	"{ return float4(hdr_limit(picture.sample(linear, present_crop(picture, in.coordinates, crop)).rgb, hdr), 1.0); }\n"
	/* gpu_upscale: alpha too, which the game's later draws may read; the
	picture's part of its texture (gpu_texture_set_content): xy its size as
	texture coordinates, zw its outermost texel centers (2 for a whole
	texture, which leaves every coordinate as it was) */
	"fragment float4 upscale_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], constant float4 &content [[buffer(0)]], constant float4 &hdr [[buffer(1)]])\n"
	"{\n"
	"\tfloat4 c = picture.sample(linear, min(in.coordinates * content.xy, content.zw));\n"
	"\treturn float4(hdr_limit(c.rgb, hdr), c.a);\n"
	"}\n"
	/* probe-region-end: picture-fragments */
	/* a multisampled target's samples given its texture's pixels
	(multisample_fill) */
	"fragment float4 fill_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]])\n"
	"{\n"
	"\treturn picture.read(uint2(in.position.xy));\n"
	"}\n"
	/* display.crt_effect (crt_shader.h) */
	CRT_SHADER_SOURCE;

/* the backend's full-screen passes (the present quad with one of utility_source's fragment functions), one pipeline
per function and color format: no pass names a format, each asks its target's (a scene-color target is RGBA16Unorm
with display.scene_precision 16, and the layer follows it) */
static NSMutableDictionary<NSString *, id<MTLRenderPipelineState>> *quad_pipelines;
/* the fragment functions those passes draw with, each taken from the utilities through quad_function so that
utility_pipelines_warm makes its pipelines before play */
static NSMutableArray<id<MTLFunction>> *quad_functions;

static id<MTLFunction> quad_function(id<MTLLibrary> library, NSString *name)
{
	id<MTLFunction> function = [library newFunctionWithName:name];

	if (!quad_functions)
		quad_functions = [NSMutableArray array];
	if (function)
		[quad_functions addObject:function];
	return function;
}

static id<MTLRenderPipelineState> quad_pipeline(id<MTLFunction> fragment, MTLPixelFormat format)
{
	NSString *key = [NSString stringWithFormat:@"%@/%lu", fragment.name, (unsigned long)format];
	id<MTLRenderPipelineState> pipeline = quad_pipelines[key];

	if (!pipeline && fragment)
	{
		MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
		NSError *error = nil;

		descriptor.vertexFunction = present_vertex;
		descriptor.fragmentFunction = fragment;
		descriptor.colorAttachments[0].pixelFormat = format;
		pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "quad", &error);
		if (!pipeline)
			host_crash("Metal: cannot create the %s pipeline for %s: %s", fragment.name.UTF8String,
				pixel_format_name(format), error.description.UTF8String);
		if (!quad_pipelines)
			quad_pipelines = [NSMutableDictionary dictionary];
		quad_pipelines[key] = pipeline;
	}
	return pipeline;
}

static id<MTLRenderPipelineState> clear_pipeline(MTLPixelFormat color, MTLPixelFormat depth, uint32_t mask,
	uint32_t samples)
{
	NSNumber *key = @(((uint64_t)samples << 36) | (color << 20) | (depth << 4) | mask);
	id<MTLRenderPipelineState> pipeline = clear_pipelines[key];

	if (!pipeline)
	{
		MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
		NSError *error = nil;

		descriptor.vertexFunction = clear_vertex;
		descriptor.fragmentFunction = clear_fragment;
		descriptor.colorAttachments[0].pixelFormat = color;
		descriptor.colorAttachments[0].writeMask = (mask & GPU_CHANNEL_RED ? MTLColorWriteMaskRed : 0) |
			(mask & GPU_CHANNEL_GREEN ? MTLColorWriteMaskGreen : 0) | (mask & GPU_CHANNEL_BLUE ? MTLColorWriteMaskBlue : 0) |
			(mask & GPU_CHANNEL_ALPHA ? MTLColorWriteMaskAlpha : 0);
		descriptor.depthAttachmentPixelFormat = depth;
		descriptor.stencilAttachmentPixelFormat = depth;
		descriptor.rasterSampleCount = samples;
		pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "clear", &error);
		if (!pipeline)
			host_crash("Metal: cannot create the clear pipeline: %s", error.description.UTF8String);
		clear_pipelines[key] = pipeline;
	}
	return pipeline;
}

static id<MTLDepthStencilState> clear_depth_state(BOOL depth, BOOL stencil)
{
	NSNumber *key = @((depth ? 1 : 0) | (stencil ? 2 : 0));
	id<MTLDepthStencilState> state = clear_depth_states[key];

	if (!state)
	{
		MTLDepthStencilDescriptor *descriptor = [MTLDepthStencilDescriptor new];
		MTLStencilDescriptor *replace = [MTLStencilDescriptor new];

		descriptor.depthCompareFunction = MTLCompareFunctionAlways;
		descriptor.depthWriteEnabled = depth;
		if (stencil)
		{
			replace.stencilCompareFunction = MTLCompareFunctionAlways;
			replace.depthStencilPassOperation = MTLStencilOperationReplace;
			replace.writeMask = 0xff;
			descriptor.frontFaceStencil = replace;
			descriptor.backFaceStencil = replace;
		}
		state = [device newDepthStencilStateWithDescriptor:descriptor];
		clear_depth_states[key] = state;
	}
	return state;
}

/* rect clamped to a width x height target; NO if nothing is left */
static BOOL clamp_rect(const struct gpu_rect *rect, unsigned long width, unsigned long height, MTLScissorRect *clamped)
{
	long left = rect->x < 0 ? 0 : rect->x, top = rect->y < 0 ? 0 : rect->y;
	long right = (long)rect->x + rect->width, bottom = (long)rect->y + rect->height;

	if (right > (long)width)
		right = (long)width;
	if (bottom > (long)height)
		bottom = (long)height;
	if (right <= left || bottom <= top)
		return NO;
	*clamped = (MTLScissorRect){ (NSUInteger)left, (NSUInteger)top, (NSUInteger)(right - left), (NSUInteger)(bottom - top) };
	return YES;
}

/* the open pass's multisampled color target given its texture's pixels in
every sample, before anything else in the pass: the samples were dropped at
the end of the last frame (pass_finish_open) or are new. Edges drawn before
come back as their resolved colors, already smoothed. */
/* multisample_fill's depth and stencil writers, built on first use: color and depth from the sources, and with
stencil feedback (msaa_stencil_export) the stencil too */
static NSString *const fill_depth_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct PresentOut { float4 position [[position]]; float2 coordinates; };\n"
	"struct FillDepth { float4 color [[color(0)]]; float depth [[depth(any)]]; };\n"
	"fragment FillDepth fill_depth_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tdepth2d<float> depth [[texture(1)]])\n"
	"{\n"
	"\tuint2 at = uint2(in.position.xy);\n"
	"\tFillDepth out;\n"
	"\tout.color = picture.read(min(at, uint2(picture.get_width() - 1, picture.get_height() - 1)));\n"
	"\tout.depth = depth.read(at);\n"
	"\treturn out;\n"
	"}\n";
static NSString *const fill_stencil_source =
	@"struct FillStencil { float4 color [[color(0)]]; float depth [[depth(any)]]; uint stencil [[stencil]]; };\n"
	"fragment FillStencil fill_stencil_fragment(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tdepth2d<float> depth [[texture(1)]], texture2d<uint> stencil [[texture(2)]])\n"
	"{\n"
	"\tuint2 at = uint2(in.position.xy);\n"
	"\tFillStencil out;\n"
	"\tout.color = picture.read(min(at, uint2(picture.get_width() - 1, picture.get_height() - 1)));\n"
	"\tout.depth = depth.read(at);\n"
	"\tout.stencil = stencil.read(at).r;\n"
	"\treturn out;\n"
	"}\n";
static id<MTLFunction> fill_depth_fragment, fill_stencil_fragment;
/* copies of resolved textures for multisample_fill to read, by size and format; and a 1x1 picture for a fill that
writes no color */
static NSMutableDictionary<NSString *, id<MTLTexture>> *fill_copies;
static id<MTLTexture> fill_blank;
static NSMutableDictionary<NSNumber *, id<MTLDepthStencilState>> *fill_depth_states;

static id<MTLTexture> fill_copy(id<MTLTexture> source, NSString *role)
{
	NSString *key = [NSString stringWithFormat:@"%@ %lux%lu/%lu", role, (unsigned long)source.width,
		(unsigned long)source.height, (unsigned long)source.pixelFormat];
	id<MTLTexture> copy = fill_copies[key];

	if (!copy)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:source.pixelFormat
			width:source.width height:source.height mipmapped:NO];

		descriptor.usage = MTLTextureUsageShaderRead |
			(source.pixelFormat == MTLPixelFormatDepth32Float_Stencil8 ? MTLTextureUsagePixelFormatView : 0);
		descriptor.storageMode = MTLStorageModePrivate;
		copy = [device newTextureWithDescriptor:descriptor];
		if (!fill_copies)
			fill_copies = [NSMutableDictionary dictionary];
		fill_copies[key] = copy;
	}
	return copy;
}

/* the fill's sources: the resolved textures themselves (HALO_MSAA_FILL_DIRECT) or copies of them made now, before
the pass that resolves into them begins */
static void multisample_sources(MetalTexture *color, MetalTexture *depth, BOOL stencil, struct multisample_sources *sources)
{
	id<MTLBlitCommandEncoder> blit = nil;

	sources->color = color ? color->texture : nil;
	sources->depth = depth ? depth->texture : nil;
	if (!msaa_fill_direct)
	{
		if (color)
		{
			sources->color = fill_copy(color->texture, @"color");
			blit = [command_buffer() blitCommandEncoder];
			[blit copyFromTexture:color->texture toTexture:sources->color];
			pass_attachment_traffic(color->texture, 0, 0, MTLLoadActionLoad, MTLStoreActionDontCare, 4.0);
		}
		if (depth)
		{
			sources->depth = fill_copy(depth->texture, @"depth");
			if (!blit)
				blit = [command_buffer() blitCommandEncoder];
			[blit copyFromTexture:depth->texture toTexture:sources->depth];
			pass_attachment_traffic(depth->texture, 0, 0, MTLLoadActionLoad, MTLStoreActionDontCare, 5.0);
		}
		if (blit)
		{
			if (metal_debug)
				blit.label = @"multisample fill sources";
			[blit endEncoding];
		}
	}
	/* (a stencil view of the depth texture; a view per texture, kept with it) */
	sources->stencil = nil;
	if (depth && stencil && sources->depth)
	{
		static NSMapTable<id<MTLTexture>, id<MTLTexture>> *views;
		id<MTLTexture> view;

		if (!views)
			views = [NSMapTable weakToStrongObjectsMapTable];
		view = [views objectForKey:sources->depth];
		if (!view && (sources->depth.usage & MTLTextureUsagePixelFormatView))
		{
			view = [sources->depth newTextureViewWithPixelFormat:MTLPixelFormatX32_Stencil8];
			if (view)
				[views setObject:view forKey:sources->depth];
		}
		sources->stencil = view;
	}
}

static id<MTLDepthStencilState> fill_depth_state(BOOL depth, BOOL stencil)
{
	NSNumber *key = @((depth ? 1 : 0) | (stencil ? 2 : 0));
	id<MTLDepthStencilState> state = fill_depth_states[key];

	if (!state)
	{
		MTLDepthStencilDescriptor *descriptor = [MTLDepthStencilDescriptor new];

		descriptor.depthCompareFunction = MTLCompareFunctionAlways;
		descriptor.depthWriteEnabled = depth;
		if (stencil)
		{
			MTLStencilDescriptor *face = [MTLStencilDescriptor new];

			face.stencilCompareFunction = MTLCompareFunctionAlways;
			face.stencilFailureOperation = MTLStencilOperationReplace;
			face.depthFailureOperation = MTLStencilOperationReplace;
			face.depthStencilPassOperation = MTLStencilOperationReplace;
			face.readMask = 0xff;
			face.writeMask = 0xff;
			descriptor.frontFaceStencil = face;
			descriptor.backFaceStencil = face;
		}
		state = [device newDepthStencilStateWithDescriptor:descriptor];
		if (!fill_depth_states)
			fill_depth_states = [NSMutableDictionary dictionary];
		fill_depth_states[key] = state;
	}
	return state;
}

/* the open pass's multisampled targets given their textures' pixels in
every sample, before anything else in the pass: the samples were dropped
(memoryless, or at the end of the frame), and those not cleared are drawn
back from the resolved textures (sources) */
static void multisample_fill(MetalTexture *record, uint32_t samples, MTLPixelFormat depth,
	const struct multisample_sources *sources, BOOL fill_depth, BOOL fill_stencil)
{
	BOOL color = sources->color != nil, stencil = fill_stencil && sources->stencil != nil;
	int kind = fill_depth || stencil ? (stencil ? 2 : 1) : 0;
	/* (the color attachment's format is the target's: a scene-color target may be RGBA16Unorm) */
	MTLPixelFormat color_format = record->texture && !record->description.foveated_eye &&
		record->description.format != GPU_FORMAT_DEPTH_STENCIL ? record->texture.pixelFormat : MTLPixelFormatBGRA8Unorm;
	NSNumber *key = @(((uint64_t)color_format << 44) | ((uint64_t)samples << 32) | ((uint64_t)depth << 4) |
		(uint64_t)(kind << 1) | (color ? 1 : 0));
	id<MTLRenderPipelineState> pipeline = fill_pipelines[key];

	if (fill_stencil && !stencil)
	{
		static int logged;

		if (!logged++)
			platform_log("Metal: a multisampled pass loads stencil that cannot be drawn back; it starts at 0");
	}
	if (kind && !fill_depth_fragment)
	{
		NSError *error = nil;
		NSString *stencil_source = fill_stencil_source;
		id<MTLLibrary> library = metal_compile_library(device, msaa_stencil_export ? [fill_depth_source stringByAppendingString:stencil_source] : fill_depth_source, nil, "multisample-fill", &error);

		if (!library)
			host_fatal_text(host_player_text_filled(_text_fatal_metal_multisample_compile,
				PLAYER_TEXT_STRING("error", error.description.UTF8String)).UTF8String,
				"Metal: cannot compile the multisample depth fill: %s", error.description.UTF8String);
		fill_depth_fragment = [library newFunctionWithName:@"fill_depth_fragment"];
		fill_stencil_fragment = msaa_stencil_export ? [library newFunctionWithName:@"fill_stencil_fragment"] : nil;
	}
	if (!pipeline)
	{
		MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
		NSError *error = nil;

		descriptor.vertexFunction = present_vertex;
		descriptor.fragmentFunction = kind == 2 ? fill_stencil_fragment : kind == 1 ? fill_depth_fragment : fill_fragment;
		descriptor.colorAttachments[0].pixelFormat = color_format;
		descriptor.colorAttachments[0].writeMask = color ? MTLColorWriteMaskAll : MTLColorWriteMaskNone;
		descriptor.depthAttachmentPixelFormat = depth;
		descriptor.stencilAttachmentPixelFormat = depth;
		descriptor.rasterSampleCount = samples;
		pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "multisample-fill", &error);
		if (!pipeline)
			host_fatal_text(host_player_text_filled(_text_fatal_metal_multisample_pipeline,
				PLAYER_TEXT_STRING("error", error.description.UTF8String)).UTF8String,
				"Metal: cannot create the multisample fill pipeline: %s", error.description.UTF8String);
		fill_pipelines[key] = pipeline;
	}
	if (!fill_blank)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
			width:1 height:1 mipmapped:NO];

		descriptor.usage = MTLTextureUsageShaderRead;
		fill_blank = [device newTextureWithDescriptor:descriptor];
	}
	[encoder setRenderPipelineState:pipeline];
	[encoder setDepthStencilState:kind ? fill_depth_state(fill_depth, stencil) : clear_depth_state(NO, NO)];
	if (stencil)
		[encoder setStencilReferenceValue:0];
	[encoder setCullMode:MTLCullModeNone];
	{
		/* in a foveated pass the viewport and scissor are in the map's
		screen units, and the quad over the whole screen covers every
		physical pixel, each of which reads its own texel */
		MTLSize screen = MTLSizeMake(record->texture.width, record->texture.height, 1), physical;

		foveation_sizes(record, &screen, &physical);
		[encoder setViewport:(MTLViewport){ 0.0, 0.0, (double)screen.width, (double)screen.height, 0.0, 1.0 }];
		[encoder setScissorRect:(MTLScissorRect){ 0, 0, screen.width, screen.height }];
	}
	[encoder setFragmentTexture:color ? sources->color : fill_blank atIndex:0];
	if (kind)
		[encoder setFragmentTexture:sources->depth atIndex:1];
	if (kind == 2)
		[encoder setFragmentTexture:sources->stencil atIndex:2];
	if (visibility.entry_open)
		[encoder setVisibilityResultMode:MTLVisibilityResultModeDisabled offset:0];
	[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
	visibility.entry_open = 0;
}

static void gpu_metal_texture_multisample(gpu_texture texture, uint32_t samples)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(texture);
		MTLTextureDescriptor *descriptor;

		if (samples < 2)
			samples = 0;
		/* a count the GPU does not take becomes the next one it does (the
		visionOS simulator takes 4 and not 2), else none */
		if (samples && ![device supportsTextureSampleCount:samples])
		{
			uint32_t wanted = samples;
			static uint32_t logged;

			while (samples <= 8 && ![device supportsTextureSampleCount:samples])
				samples *= 2;
			if (samples > 8)
				samples = 0;
			if (logged != wanted)
			{
				logged = wanted;
				platform_log("Metal: this GPU does not take %u samples a pixel; multisampling with %u", wanted, samples);
			}
		}
		if (!record || !record->texture || record->description.usage != GPU_USAGE_RENDER_TARGET ||
			record->description.type != GPU_TEXTURE_2D || record->samples == samples)
			return;
		/* (the open pass on it resolves what it drew into the texture) */
		if (texture == pass_color || texture == pass_depth || texture == native_pass.color || texture == native_pass.depth)
			pass_end();
		multisample_changed(record->samples, samples);
		record->samples = samples;
		record->multisample = nil;
		record->multisample_stale = NO;
		if (!samples)
			return;
		descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:record->texture.pixelFormat
			width:record->texture.width height:record->texture.height mipmapped:NO];
		descriptor.textureType = MTLTextureType2DMultisample;
		descriptor.sampleCount = samples;
		descriptor.usage = MTLTextureUsageRenderTarget;
		msaa_options();
		record->multisample_memoryless = !msaa_keep_samples && record->description.format != GPU_FORMAT_DEPTH_STENCIL;
		descriptor.storageMode = record->multisample_memoryless ? MTLStorageModeMemoryless : MTLStorageModePrivate;
		record->multisample = [device newTextureWithDescriptor:descriptor];
		if (!record->multisample)
		{
			/* drawn without samples rather than not at all */
			platform_log("Metal: cannot make a %ux%u target with %u samples; drawing it without",
				(unsigned)descriptor.width, (unsigned)descriptor.height, samples);
			multisample_changed(record->samples, 0);
			record->samples = 0;
			return;
		}
		/* the samples take the texture's pixels when a pass first loads
		them; stored depth and stencil start cleared, as a new target does */
		if (record->description.format == GPU_FORMAT_DEPTH_STENCIL && !record->multisample_memoryless)
			target_zero(record->multisample);
		else
			record->multisample_stale = YES;
	}
}

/* each rectangle, as glClear inside glScissor does it: no viewport, depth
range, color mask (the clear's channel_mask instead) or visibility test */
static void gpu_metal_clear(const struct gpu_clear *clear, const struct gpu_rect *rectangles, uint32_t count)
{
	@autoreleasepool
	{
		uint32_t flags = clear->flags & (GPU_CLEAR_COLOR | (clear->depth_target ? GPU_CLEAR_DEPTH | GPU_CLEAR_STENCIL : 0));
		unsigned long width, height, index;
		uint32_t mask = flags & GPU_CLEAR_COLOR ? clear->channel_mask & 0xf : 0;
		MetalTexture *color = texture_record(clear->color_target), *depth = texture_record(clear->depth_target);

		float color_value[4], depth_value = reversed_depth(clear->depth);

		frame_begin();
		if (!flags || !count || (!mask && !(flags & (GPU_CLEAR_DEPTH | GPU_CLEAR_STENCIL))))
			return;
		target_size(clear->color_target, clear->depth_target, &width, &height);
		/* a whole-target clear of every channel, before anything else in the
		pass, is the pass's load action */
		if (count == 1 && rectangles[0].x <= 0 && rectangles[0].y <= 0 &&
			(long)rectangles[0].x + rectangles[0].width >= (long)width &&
			(long)rectangles[0].y + rectangles[0].height >= (long)height &&
			(!(flags & GPU_CLEAR_COLOR) || mask == 0xf) &&
			!(encoder && pass_color == clear->color_target && pass_depth == clear->depth_target && pass_commands))
		{
			struct gpu_clear whole = *clear;

			whole.flags = flags;
			pass_begin(clear->color_target, clear->depth_target, &whole);
			return;
		}
		if (!pass_begin(clear->color_target, clear->depth_target, NULL))
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_PASS_NOT_BEGUN, 1, "Metal: no pass for targets %u and %u (one has no "
				"storage); the clear is dropped", clear->color_target, clear->depth_target);
			return;
		}
		color_value[0] = (float)((clear->color >> 16) & 0xff) / 255.0f;
		color_value[1] = (float)((clear->color >> 8) & 0xff) / 255.0f;
		color_value[2] = (float)(clear->color & 0xff) / 255.0f;
		color_value[3] = (float)(clear->color >> 24) / 255.0f;
		/* every pass has a BGRA8 color attachment: a depth-only pass a scratch
		one (pass_begin), which a clear leaves alone */
		[encoder setRenderPipelineState:clear_pipeline(color && color->texture ? color->texture.pixelFormat : MTLPixelFormatBGRA8Unorm,
			depth && depth->texture ? depth->texture.pixelFormat : MTLPixelFormatInvalid, color ? mask : 0, pass_samples)];
		[encoder setDepthStencilState:clear_depth_state((flags & GPU_CLEAR_DEPTH) != 0, (flags & GPU_CLEAR_STENCIL) != 0)];
		[encoder setStencilReferenceValue:clear->stencil & 0xff];
		[encoder setCullMode:MTLCullModeNone];
		[encoder setDepthBias:0.0f slopeScale:0.0f clamp:0.0f];
		[encoder setViewport:(MTLViewport){ 0.0, 0.0, (double)width, (double)height, 0.0, 1.0 }];
		[encoder setVertexBytes:&depth_value length:sizeof(depth_value) atIndex:0];
		[encoder setFragmentBytes:color_value length:sizeof(color_value) atIndex:0];
		/* a clear passes no samples to a visibility test, as glClear doesn't */
		if (visibility.entry_open)
			[encoder setVisibilityResultMode:MTLVisibilityResultModeDisabled offset:0];
		for (index = 0; index < count; index++)
		{
			MTLScissorRect scissor;

			if (!clamp_rect(&rectangles[index], width, height, &scissor))
				continue;
			[encoder setScissorRect:scissor];
			[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
			pass_commands++;
		}
		/* the test's next draw opens a new entry rather than counting into
		this one again in the same pass */
		visibility.entry_open = 0;
		/* the next draw sets again what the quad changed */
		metal_state_clear_quad(&state_cache);
	}
}

/* ---------- draws */

/* per-attribute vertex buffers start here (nv2a_msl.c's bindings) */
#define VERTEX_STREAM_BINDING 10

/* the vertex shader's description of each attribute (AttributeTable,
nv2a_msl.c): the GPU_ATTRIBUTE_* format; the stream (GPU_STREAM_CONSTANT or
above: the constant); its byte offset in the buffer bound for it; and the
vertex stride */
struct metal_attribute
{
	uint32_t format, stream, offset, stride;
};

struct metal_attribute_table
{
	struct metal_attribute entries[GPU_ATTRIBUTE_COUNT];
	float constants[GPU_ATTRIBUTE_COUNT][4];
};

/* what a pipeline is made of besides the shaders' text. Every descriptor
field draw_pipeline sets must be in it (a sample count for anti-aliasing,
say): the caches return a pipeline for an equal key, and nothing checks the
descriptor against the target it draws to. */
struct pipeline_key
{
	gpu_shader vertex_shader, pixel_shader;
	uint8_t blend, source, destination, operation, write_mask, alpha_source, alpha_destination;
	/* the stages that rebuild their border colors (exact_borders) */
	uint8_t exact_borders;
	/* the targets' samples a pixel (gpu_texture_multisample), 0 for none */
	uint8_t samples;
	uint8_t pad[3];
	uint32_t color_format, depth_format;
	/* the vertex function's specialization (attribute_kinds) */
	uint8_t attribute_kinds[GPU_ATTRIBUTE_COUNT];
};

/* debug.gl_debug's count of pipeline changes (gpu_metal_draw), logged every
600 frames, and the last draw's shaders */
static struct
{
	unsigned long changes, same_shaders;
	gpu_shader vertex_shader, pixel_shader;
} pipeline_changes;

/* a direct-mapped cache in front of pipelines, depth_states and samplers:
nearly every draw repeats a recent key, which then costs a hash and a
compare of its bytes rather than an NSData and a dictionary lookup. The
dictionaries keep every object for good, so the cache needn't retain them. */
#define FRONT_CACHE_ENTRIES 256
#define FRONT_CACHE_KEY 48
struct front_cache
{
	struct
	{
		uint8_t key[FRONT_CACHE_KEY];
		__unsafe_unretained id object;
	} entries[FRONT_CACHE_ENTRIES];
};

static struct front_cache pipeline_cache, depth_state_cache, sampler_cache;

static unsigned long front_cache_index(const void *key, size_t length)
{
	const uint8_t *bytes = key;
	uint32_t hash = 2166136261u;
	size_t index;

	/* FNV-1a over 32-bit words (and any bytes after the last whole one) */
	for (index = 0; index + 4 <= length; index += 4)
	{
		uint32_t word;

		memcpy(&word, bytes + index, sizeof(word));
		hash = (hash ^ word) * 16777619u;
	}
	for (; index < length; index++)
		hash = (hash ^ bytes[index]) * 16777619u;
	/* the multiplies carry a difference only upward, so one in the last
	word's top byte (attribute kind 15) reaches only bits 24-31: fold those
	down into the 8 bits the index keeps */
	hash ^= hash >> 16;
	return (hash ^ (hash >> 8)) & (FRONT_CACHE_ENTRIES - 1);
}

/* the object cached for key, or NULL. Unretained (void *): its callers hand it straight back, and an id return
would be retained and released at every draw; the object's own table keeps it */
static void *front_cache_get(struct front_cache *cache, const void *key, size_t length)
{
	unsigned long index = front_cache_index(key, length);

	return cache->entries[index].object && !memcmp(cache->entries[index].key, key, length) ?
		(__bridge void *)cache->entries[index].object : NULL;
}

static void front_cache_put(struct front_cache *cache, const void *key, size_t length, id object)
{
	unsigned long index = front_cache_index(key, length);

	memcpy(cache->entries[index].key, key, length);
	cache->entries[index].object = object;
}

/* every pipeline made, by its pipeline_key: the object, or NSNull for one
that can't be made, retained for good (pipeline_publish). Draws claim the
keys they miss, and workers publish them under display.async_shaders */
static struct metal_compile_table pipeline_table;
static NSMutableDictionary<NSData *, id<MTLDepthStencilState>> *depth_states;
static NSMutableDictionary<NSData *, id<MTLSamplerState>> *samplers;
/* bound where a draw has nothing: black textures of each type (as GL samples
a texture with no storage), a sampler, and a vertex buffer for constant
attributes */
static id<MTLTexture> empty_textures[4];
static id<MTLSamplerState> empty_sampler;
static id<MTLBuffer> empty_buffer;
/* the frame's last constant snapshot, which draws share until a serial moves */
static struct
{
	unsigned long frame;
	uint64_t constants_serial;
	uint32_t uniforms_serial;
	gpu_buffer buffer;
	uint32_t offset;
	BOOL valid;
} snapshot;
static _Atomic BOOL layout_checked;

static MTLBlendFactor blend_factor(uint8_t factor)
{
	switch (factor)
	{
	case GPU_BLEND_ONE: return MTLBlendFactorOne;
	case GPU_BLEND_SOURCE_COLOR: return MTLBlendFactorSourceColor;
	case GPU_BLEND_ONE_MINUS_SOURCE_COLOR: return MTLBlendFactorOneMinusSourceColor;
	case GPU_BLEND_SOURCE_ALPHA: return MTLBlendFactorSourceAlpha;
	case GPU_BLEND_ONE_MINUS_SOURCE_ALPHA: return MTLBlendFactorOneMinusSourceAlpha;
	case GPU_BLEND_DESTINATION_ALPHA: return MTLBlendFactorDestinationAlpha;
	case GPU_BLEND_ONE_MINUS_DESTINATION_ALPHA: return MTLBlendFactorOneMinusDestinationAlpha;
	case GPU_BLEND_DESTINATION_COLOR: return MTLBlendFactorDestinationColor;
	case GPU_BLEND_ONE_MINUS_DESTINATION_COLOR: return MTLBlendFactorOneMinusDestinationColor;
	case GPU_BLEND_SOURCE_ALPHA_SATURATE: return MTLBlendFactorSourceAlphaSaturated;
	case GPU_BLEND_CONSTANT_COLOR: return MTLBlendFactorBlendColor;
	case GPU_BLEND_ONE_MINUS_CONSTANT_COLOR: return MTLBlendFactorOneMinusBlendColor;
	case GPU_BLEND_CONSTANT_ALPHA: return MTLBlendFactorBlendAlpha;
	case GPU_BLEND_ONE_MINUS_CONSTANT_ALPHA: return MTLBlendFactorOneMinusBlendAlpha;
	default: return MTLBlendFactorZero;
	}
}

static MTLBlendOperation blend_operation(uint8_t operation)
{
	switch (operation)
	{
	case GPU_BLEND_OP_SUBTRACT: return MTLBlendOperationSubtract;
	case GPU_BLEND_OP_REVERSE_SUBTRACT: return MTLBlendOperationReverseSubtract;
	case GPU_BLEND_OP_MIN: return MTLBlendOperationMin;
	case GPU_BLEND_OP_MAX: return MTLBlendOperationMax;
	default: return MTLBlendOperationAdd;
	}
}

/* GPU_COMPARE_* is MTLCompareFunction's order */
static MTLCompareFunction compare_function(uint8_t function)
{
	return function <= GPU_COMPARE_ALWAYS ? (MTLCompareFunction)function : MTLCompareFunctionNever;
}

/* Reversed-Z: the vertex shaders write w - z (nv2a_vsh.c's MSL epilogue), so
a depth the game gives as d is stored as 1 - d, and its depth tests and
biases point the other way. With Depth32Float that keeps depth precision at a
distance, which a longer draw distance (rasterizer_far_clip_distance) needs */
static float reversed_depth(float depth)
{
	return 1.0f - depth;
}

static MTLCompareFunction depth_compare_function(uint8_t function)
{
	switch (function)
	{
	case GPU_COMPARE_LESS: return MTLCompareFunctionGreater;
	case GPU_COMPARE_LESS_EQUAL: return MTLCompareFunctionGreaterEqual;
	case GPU_COMPARE_GREATER: return MTLCompareFunctionLess;
	case GPU_COMPARE_GREATER_EQUAL: return MTLCompareFunctionLessEqual;
	default: return compare_function(function);
	}
}

static MTLStencilOperation stencil_operation(uint8_t operation)
{
	switch (operation)
	{
	case GPU_STENCIL_ZERO: return MTLStencilOperationZero;
	case GPU_STENCIL_REPLACE: return MTLStencilOperationReplace;
	case GPU_STENCIL_INCREMENT_CLAMP: return MTLStencilOperationIncrementClamp;
	case GPU_STENCIL_DECREMENT_CLAMP: return MTLStencilOperationDecrementClamp;
	case GPU_STENCIL_INVERT: return MTLStencilOperationInvert;
	case GPU_STENCIL_INCREMENT_WRAP: return MTLStencilOperationIncrementWrap;
	case GPU_STENCIL_DECREMENT_WRAP: return MTLStencilOperationDecrementWrap;
	default: return MTLStencilOperationKeep;
	}
}

static MTLColorWriteMask write_mask(uint8_t mask)
{
	return (mask & 1 ? MTLColorWriteMaskRed : 0) | (mask & 2 ? MTLColorWriteMaskGreen : 0) |
		(mask & 4 ? MTLColorWriteMaskBlue : 0) | (mask & 8 ? MTLColorWriteMaskAlpha : 0);
}

/* with debug.gl_debug, once: struct Uniforms (nv2a_msl.c) must have struct
gpu_uniforms' layout, which the backend copies as is */
static void check_uniform_layout(MTLRenderPipelineReflection *reflection)
{
	NSMutableArray<id<MTLBinding>> *bindings = [NSMutableArray arrayWithArray:reflection.vertexBindings];
	unsigned long checked = 0, wrong = 0;

	[bindings addObjectsFromArray:reflection.fragmentBindings];
	for (id<MTLBinding> binding in bindings)
	{
		MTLStructType *type;

		if (![binding.name isEqualToString:@"u"] || binding.type != MTLBindingTypeBuffer || !binding.used)
			continue;
		type = ((id<MTLBufferBinding>)binding).bufferStructType;
#define CHECK_ROW(name, glsl_type, count, uniform_stage) GPU_UNIFORM_IF_NOT_CONSTANTS_##uniform_stage( \
		{ \
			MTLStructMember *member = [type memberByName:@#name]; \
			if (!member || member.offset != offsetof(struct gpu_uniforms, name)) \
			{ \
				platform_log("uniform layout: " #name " is at %ld in MSL, %lu in C", \
					member ? (long)member.offset : -1L, (unsigned long)offsetof(struct gpu_uniforms, name)); \
				wrong++; \
			} \
			checked++; \
		})
		GPU_UNIFORMS(CHECK_ROW)
#undef CHECK_ROW
	}
	platform_log("uniform layout: %lu rows checked, %lu wrong", checked, wrong);
}

/* the pipeline for a draw, or nil if it can't be made (cached either way) */
/* a draw's attributes, decided once (gpu_metal_draw) for both the pipeline
(the vertex function's specialization) and the bindings (bind_attributes), so
the two can't disagree: each streamed attribute's buffer record, nil for a
constant (GPU_STREAM_NONE never arrives: the front end makes every unused
attribute a constant; a stream with no buffer is one too), and its kind, as
the vertex shaders' function constants take it (nv2a_msl.c): 0 for a
constant, else its GPU_ATTRIBUTE_* format */
struct draw_attributes
{
	__unsafe_unretained MetalBuffer *records[GPU_ATTRIBUTE_COUNT];
	uint8_t kinds[GPU_ATTRIBUTE_COUNT];
};

static void draw_attributes_decide(const struct gpu_draw *draw, struct draw_attributes *attributes)
{
	int index;

	for (index = 0; index < GPU_ATTRIBUTE_COUNT; index++)
	{
		const struct gpu_vertex_attribute *attribute = &draw->attributes[index];

		attributes->records[index] = attribute->stream < GPU_STREAM_CONSTANT ?
			buffer_record(draw->streams[attribute->stream].buffer) : nil;
		/* (a producer chunk's record made at initialize has no buffer until the ring grows into it) */
		if (attributes->records[index] && !attributes->records[index]->buffer)
			attributes->records[index] = nil;
		attributes->kinds[index] = attributes->records[index] ? attribute->format : 0;
	}
}

/* a vertex shader's function specialized for these attribute kinds, which
folds its fetches' format switches away; made with the pipeline, so once
for each pair. The unspecialized function if it can't be made (logged
once): it reads the same kinds from the attribute table. play: made for a
draw, not a map's list. (Workers building pipelines call it too, hence the
lock on the record.) */
static id<MTLFunction> vertex_function(MetalShader *vertex, const uint8_t kinds[GPU_ATTRIBUTE_COUNT], int play)
{
	NSData *name = [NSData dataWithBytes:kinds length:GPU_ATTRIBUTE_COUNT];
	id<MTLFunction> function;

	if (!vertex->library || specialize_off)
		return vertex->function;
	@synchronized (vertex)
	{
		if (!vertex->specialized)
			vertex->specialized = [NSMutableDictionary dictionary];
		function = vertex->specialized[name];
		if (!function)
		{
			MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
			NSError *error = nil;
			NSUInteger index;
			CFTimeInterval started;

			for (index = 0; index < GPU_ATTRIBUTE_COUNT; index++)
			{
				uint32_t kind = kinds[index];

				[values setConstantValue:&kind type:MTLDataTypeUInt atIndex:index];
			}
			started = CACurrentMediaTime();
			function = metal_compile_function(vertex->library, @"vertex_main", values, "vertex-specialization", &error);
			compile_count(COMPILE_SPECIALIZE, started, play);
			if (!function)
			{
				/* (once for each shader and set of kinds, which the dictionary
				then keeps with the fallback) */
				platform_log("Metal: cannot specialize vertex shader %p for its attributes, which it then reads per draw: %s",
					(__bridge void *)vertex, error.localizedDescription.UTF8String);
				GPU_VALIDATION_REPORT(GPU_VALIDATION_SPECIALIZATION_FAILED, 0, "Metal: a vertex shader cannot be specialized "
					"for its attributes: %s", error.localizedDescription.UTF8String);
				function = vertex->function;
			}
			vertex->specialized[name] = function;
		}
	}
	return function;
}

/* a pipeline's descriptor, its functions made first (vertex_function,
pixel_function), which may compile */
static MTLRenderPipelineDescriptor *pipeline_descriptor(const struct pipeline_key *key, MetalShader *vertex,
	MetalShader *pixel, int play)
{
	MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
	MTLRenderPipelineColorAttachmentDescriptor *attachment = descriptor.colorAttachments[0];

	descriptor.vertexFunction = vertex_function(vertex, key->attribute_kinds, play);
	descriptor.fragmentFunction = pixel_function(pixel, key->exact_borders) ?: pixel->function;
	attachment.pixelFormat = (MTLPixelFormat)key->color_format;
	attachment.writeMask = write_mask(key->write_mask);
	if (key->blend)
	{
		attachment.blendingEnabled = YES;
		attachment.sourceRGBBlendFactor = blend_factor(key->source);
		attachment.sourceAlphaBlendFactor = blend_factor(key->alpha_source);
		attachment.destinationRGBBlendFactor = blend_factor(key->destination);
		attachment.destinationAlphaBlendFactor = blend_factor(key->alpha_destination);
		attachment.rgbBlendOperation = attachment.alphaBlendOperation = blend_operation(key->operation);
		/* a traced shadow's draw writes its penumbra radius to alpha: where shadows overlap, the smallest stays, so
		a shadow close to its caster keeps its hard edge inside a wide one */
		if (pixel->traced_shadow)
		{
			attachment.alphaBlendOperation = MTLBlendOperationMin;
			attachment.sourceAlphaBlendFactor = attachment.destinationAlphaBlendFactor = MTLBlendFactorOne;
		}
	}
	descriptor.depthAttachmentPixelFormat = (MTLPixelFormat)key->depth_format;
	descriptor.stencilAttachmentPixelFormat = (MTLPixelFormat)key->depth_format;
	descriptor.rasterSampleCount = key->samples ? key->samples : 1;
	return descriptor;
}

/* the pipelines this device has compiled before, kept between launches in
the app's caches folder: a pipeline found there is loaded rather than
compiled, and one that isn't is compiled and added, then written out at the
next warm_end (archive_save). The file's name holds the app's build, the
GPU and the system's version, which an archive is only good for; any other
file there is a stale one and is deleted, and one that can't be read is
replaced by an empty archive. */
static id<MTLBinaryArchive> archive;
static NSURL *archive_url;
static BOOL archive_dirty;
/* the archive's reads (pipelines loaded from it, in parallel at warm_end)
share this lock, and its writes (pipelines added, the file written) hold it
alone: Metal's headers promise nothing about using one archive from several
threads at once */
static pthread_rwlock_t archive_lock = PTHREAD_RWLOCK_INITIALIZER;

/* HALO_METAL_COLD in the app's environment (cold-start measurements of display.shader_library): before the device is
made, delete what earlier launches left of compiled shaders in the app's caches folder, the system's Metal cache
(every folder named com.apple.metal) and the pipeline archives, and log what was there. A measurement's cold start
without reinstalling the app. It deletes files, so only development builds have it. */
#ifdef HALO_DEVELOPMENT_HOOKS
static void metal_cold_start(void)
{
	if (!getenv("HALO_METAL_COLD"))
		return;

	NSFileManager *files = [NSFileManager defaultManager];
	NSString *bundle = [NSBundle mainBundle].bundleIdentifier;
	NSMutableArray<NSURL *> *roots = [NSMutableArray array], *found = [NSMutableArray array];
	char user_caches[PATH_MAX] = "";

	/* both roots below are named after the bundle; without its name there is no folder known to be the app's own */
	if (!bundle.length)
	{
		platform_log("Metal: cold start: no bundle identifier, nothing deleted (HALO_METAL_COLD)");
		return;
	}
	/* the app's own folders only: a Mac app outside a sandbox shares its caches folder with every other app, and
	the system keeps its Metal cache in the user's cache folder under the bundle's name */
#if TARGET_OS_OSX || TARGET_OS_MACCATALYST
	[roots addObject:[[NSURL fileURLWithPath:@(host_startup_get()->caches_root) isDirectory:YES]
		URLByAppendingPathComponent:bundle isDirectory:YES]];
#else
	[roots addObject:[NSURL fileURLWithPath:@(host_startup_get()->caches_root) isDirectory:YES]];
#endif
	if (confstr(_CS_DARWIN_USER_CACHE_DIR, user_caches, sizeof(user_caches)) && user_caches[0])
		[roots addObject:[[NSURL fileURLWithPath:@(user_caches) isDirectory:YES] URLByAppendingPathComponent:bundle
			isDirectory:YES]];
	for (NSURL *root in roots)
	{
		NSDirectoryEnumerator<NSURL *> *walk = [files enumeratorAtURL:root includingPropertiesForKeys:nil options:0
			errorHandler:nil];

		for (NSURL *item in walk)
		{
			NSString *name = item.lastPathComponent;

			if ([name isEqualToString:@"com.apple.metal"] || [name isEqualToString:@"metal-pipelines"])
			{
				[found addObject:item];
				[walk skipDescendants];
			}
			else if (walk.level >= 3)
				[walk skipDescendants];
		}
	}
	for (NSURL *item in found)
	{
		unsigned long long bytes = 0;
		NSError *error = nil;
		BOOL removed;

		for (NSString *inner in [files subpathsAtPath:item.path])
			bytes += [[files attributesOfItemAtPath:[item.path stringByAppendingPathComponent:inner] error:nil] fileSize];
		removed = [files removeItemAtURL:item error:&error];
		platform_log("Metal: cold start: %s, %llu bytes: " HOST_LOG_PRIVATE "/" HOST_LOG_PRIVATE "%s" HOST_LOG_PRIVATE,
			removed ? "deleted" : "could not delete", bytes,
			item.URLByDeletingLastPathComponent.lastPathComponent.UTF8String, item.lastPathComponent.UTF8String,
			removed ? "" : ": ", removed ? "" : error.localizedDescription.UTF8String);
	}
	platform_log("Metal: cold start: %lu shader cache folders found (HALO_METAL_COLD)", (unsigned long)found.count);
}
#endif

static void archive_open(void)
{
	NSFileManager *files = [NSFileManager defaultManager];
	/* (the bundle's own folder: an app outside a sandbox, the Mac app, shares
	its caches folder with every other) */
	NSURL *folder = [[[NSURL fileURLWithPath:@(host_startup_get()->caches_root) isDirectory:YES]
		URLByAppendingPathComponent:[NSBundle mainBundle].bundleIdentifier ?: @"VISR" isDirectory:YES]
		URLByAppendingPathComponent:@"metal-pipelines" isDirectory:YES];
	NSString *build = [NSBundle mainBundle].infoDictionary[@"CFBundleVersion"] ?: @"0";
	NSString *system = [NSProcessInfo processInfo].operatingSystemVersionString;
	NSMutableString *name = [NSMutableString stringWithFormat:@"%@ %@ %@", build, device.name, system];
	MTLBinaryArchiveDescriptor *descriptor = [MTLBinaryArchiveDescriptor new];
	NSError *error = nil;
	NSUInteger index;

	/* binary archives need GPU family Apple3 (an A9) or a Mac */
	if (!metal_feature(METAL_FEATURE_BINARY_ARCHIVES))
	{
		platform_log("Metal: no pipeline archive (this GPU has no binary archives); every launch compiles its pipelines");
		return;
	}

	/* a file name: letters, digits, dots and dashes */
	for (index = 0; index < name.length; index++)
	{
		unichar c = [name characterAtIndex:index];

		if (!(isalnum(c) || c == '.' || c == '-'))
			[name replaceCharactersInRange:NSMakeRange(index, 1) withString:@"_"];
	}
	[files createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:nil];
	archive_url = [folder URLByAppendingPathComponent:[name stringByAppendingString:@".binarchive"]];
	for (NSURL *old in [files contentsOfDirectoryAtURL:folder includingPropertiesForKeys:nil options:0 error:nil])
	{
		if (![old.lastPathComponent isEqualToString:archive_url.lastPathComponent])
		{
			platform_log("Metal: deleting a stale pipeline archive, " HOST_LOG_PRIVATE, old.lastPathComponent.UTF8String);
			[files removeItemAtURL:old error:nil];
		}
	}
	if ([files fileExistsAtPath:archive_url.path])
	{
		descriptor.url = archive_url;
		archive = [device newBinaryArchiveWithDescriptor:descriptor error:&error];
		if (!archive)
		{
			platform_log("Metal: the pipeline archive can't be read, starting a new one: " HOST_LOG_FAILURE,
				HOST_LOG_FAILURE_OF(error));
			[files removeItemAtURL:archive_url error:nil];
		}
	}
	if (!archive)
	{
		descriptor.url = nil;
		archive = [device newBinaryArchiveWithDescriptor:descriptor error:&error];
		if (!archive)
			platform_log("Metal: no pipeline archive: %s", error.localizedDescription.UTF8String);
	}
	platform_log("Metal: pipeline archive " HOST_LOG_PRIVATE, archive_url.lastPathComponent.UTF8String);
}

/* writes the archive out if pipelines were added since (on a worker, under
display.async_shaders, while others may add to it) */
static void archive_save(void)
{
	NSError *error = nil;
	CFTimeInterval started = CACurrentMediaTime();

	if (!archive)
		return;
	pthread_rwlock_wrlock(&archive_lock);
	if (!archive_dirty)
	{
		pthread_rwlock_unlock(&archive_lock);
		return;
	}
	if ([archive serializeToURL:archive_url error:&error])
	{
		platform_log("Metal: wrote the pipeline archive in %.0f ms", (CACurrentMediaTime() - started) * 1e3);
		archive_dirty = NO;
	}
	else
	{
		/* (diagnosis, 2026-10-06: the Mac app's writes to its caches folder
		fail with "cannot create temporary file"; try the temporary folder,
		then move the file into place) */
		NSURL *temporary = [NSURL fileURLWithPath:[NSTemporaryDirectory()
			stringByAppendingPathComponent:archive_url.lastPathComponent]];
		NSError *second = nil, *moved = nil;
		char folder[1024];

		struct rlimit limit = { 0 };
		int descriptor, open_files = 0;
		char user_temporary[1024] = "?";

		getrlimit(RLIMIT_NOFILE, &limit);
		for (descriptor = 0; descriptor < (int)(limit.rlim_cur < 65536 ? limit.rlim_cur : 65536); descriptor++)
			open_files += fcntl(descriptor, F_GETFD) != -1;
		confstr(_CS_DARWIN_USER_TEMP_DIR, user_temporary, sizeof(user_temporary));
		platform_log("Metal: the pipeline archive write failed: %s %ld; its folder %s, %d files open of %llu (hard limit %llu), "
			"TMPDIR " HOST_LOG_PRIVATE ", user temporary folder " HOST_LOG_PRIVATE ", HOME " HOST_LOG_PRIVATE
			", working folder " HOST_LOG_PRIVATE ": " HOST_LOG_PRIVATE,
			error.domain.UTF8String ?: "no error given", (long)error.code,
			[[NSFileManager defaultManager] isWritableFileAtPath:archive_url.URLByDeletingLastPathComponent.path] ?
			"writable" : "not writable", open_files, (unsigned long long)limit.rlim_cur, (unsigned long long)limit.rlim_max,
			getenv("TMPDIR") ?: "(unset)", user_temporary, getenv("HOME") ?: "(unset)",
			getcwd(folder, sizeof(folder)) ?: "?",
			error.localizedDescription.UTF8String ?: "");
		[[NSFileManager defaultManager] removeItemAtURL:temporary error:nil];
		if ([archive serializeToURL:temporary error:&second])
		{
			[[NSFileManager defaultManager] removeItemAtURL:archive_url error:nil];
			if ([[NSFileManager defaultManager] moveItemAtURL:temporary toURL:archive_url error:&moved])
			{
				archive_dirty = NO;
				platform_log("Metal: wrote the pipeline archive by way of the temporary folder in %.0f ms (directly: "
					HOST_LOG_FAILURE ")", (CACurrentMediaTime() - started) * 1e3, HOST_LOG_FAILURE_OF(error));
			}
			else
				platform_log("Metal: wrote the pipeline archive to the temporary folder but can't move it: " HOST_LOG_FAILURE,
					HOST_LOG_FAILURE_OF(moved));
		}
		else
			platform_log("Metal: can't write the pipeline archive, %s %ld, nor to the temporary folder, %s %ld: "
				HOST_LOG_PRIVATE ": " HOST_LOG_PRIVATE "; " HOST_LOG_PRIVATE,
				error.domain.UTF8String, (long)error.code, second.domain.UTF8String, (long)second.code,
				archive_url.path.UTF8String, error.description.UTF8String, second.description.UTF8String);
	}
	pthread_rwlock_unlock(&archive_lock);
}

/* the pipeline for a descriptor, or NSNull, logged, if it can't be made
(as a GL link failure: the draws are skipped): loaded from the archive when
it has it, else compiled and added to it. Safe on any thread. requester: the
compile ledger's name for it (pipeline_requester). */
static id pipeline_make(MTLRenderPipelineDescriptor *descriptor, const char *requester)
{
	NSError *error = nil;
	id pipeline = nil;

	if (descriptor.vertexFunction && descriptor.fragmentFunction)
	{
		if (archive)
		{
			descriptor.binaryArchives = @[archive];
			pthread_rwlock_rdlock(&archive_lock);
			pipeline = metal_compile_render_pipeline_archived(device, descriptor, requester);
			pthread_rwlock_unlock(&archive_lock);
		}
		if (!pipeline)
		{
			/* (compiled without the archive: Metal would read it outside
			archive_lock, while another thread adds to it) */
			descriptor.binaryArchives = nil;
			pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, requester, &error);
			if (pipeline && archive)
			{
				pthread_rwlock_wrlock(&archive_lock);
				if ([archive addRenderPipelineFunctionsWithDescriptor:descriptor error:nil])
					archive_dirty = YES;
				pthread_rwlock_unlock(&archive_lock);
			}
		}
	}

	if (!pipeline)
	{
		platform_log("cannot link a shader program: %s",
			error ? error.localizedDescription.UTF8String : "a shader did not compile");
		GPU_VALIDATION_REPORT(GPU_VALIDATION_PIPELINE_FAILED, 1, "Metal: a pipeline cannot be built: %s",
			error ? error.localizedDescription.UTF8String : "a shader did not compile");
		pipeline = [NSNull null];
	}
	return pipeline;
}

/* The compile ledger's name for a game draw's pipeline: the kinds a map's list has to cover are told apart, so
a request made in play names the kind that was missed. */
static const char *pipeline_requester(const struct pipeline_key *key, MetalShader *pixel, unsigned roles)
{
	if (key->samples)
		return "game-pipeline-multisampled";
	if (pixel && (pixel->traced_shadow || pixel->traced_light))
		return "game-pipeline-traced";
	/* (the draw's own role, or its list line's: a HUD or UI draw, in the back buffer or a stereo frame's HUD layer) */
	if (roles & SHADER_RECORD_ROLE_HUD)
		return "game-pipeline-hud";
	return "game-pipeline";
}

/* a key's description in the front end's terms (gpu.h), and back */
static void pipeline_describe(const struct pipeline_key *key, uint32_t roles, struct gpu_pipeline_description *description)
{
	memset(description, 0, sizeof(*description));
	description->vertex_shader = key->vertex_shader;
	description->pixel_shader = key->pixel_shader;
	description->blend = key->blend;
	description->source = key->source;
	description->destination = key->destination;
	description->operation = key->operation;
	description->alpha_source = key->alpha_source;
	description->alpha_destination = key->alpha_destination;
	description->write_mask = key->write_mask;
	description->exact_borders = key->exact_borders;
	description->depth = key->depth_format != MTLPixelFormatInvalid;
	/* (the draw's own roles, its target's kind among them: the front end's, gpu_draw.roles) */
	description->roles = (uint16_t)(roles & SHADER_RECORD_ROLES_MAX);
	memcpy(description->attribute_kinds, key->attribute_kinds, sizeof(description->attribute_kinds));
}

static void pipeline_key_from_description(const struct gpu_pipeline_description *description, MTLPixelFormat color,
	uint32_t samples, struct pipeline_key *key)
{
	memset(key, 0, sizeof(*key));
	key->vertex_shader = description->vertex_shader;
	key->pixel_shader = description->pixel_shader;
	key->blend = description->blend != 0;
	if (key->blend)
	{
		key->source = description->source;
		key->destination = description->destination;
		key->operation = description->operation;
		/* alpha's factors are color's but in the stereo HUD layer's draws
		(gpu_blend_state.alpha_separate); a list's line from before it
		carried them reads as color's (halo_shader_list_warm) */
		key->alpha_source = description->alpha_source;
		key->alpha_destination = description->alpha_destination;
	}
	key->write_mask = description->write_mask & 0xf;
	key->exact_borders = description->exact_borders & 0xf;
	/* (the color format and sample count are the caller's: warm_keys, for the formats in force; depth-stencil
	targets are Depth32Float_Stencil8) */
	key->color_format = (uint32_t)color;
	key->samples = (uint8_t)(samples > 1 ? samples : 0);
	key->depth_format = (uint32_t)(description->depth ? MTLPixelFormatDepth32Float_Stencil8 : MTLPixelFormatInvalid);
	memcpy(key->attribute_kinds, description->attribute_kinds, sizeof(key->attribute_kinds));
}

/* ---------- the formats a map's listed pipelines are built for

A list's line says what a pipeline is, not the pixel formats it is built with. Those are the device's and the
settings': display.scene_precision moves the scene's color off BGRA8, and multisampling gives a target's passes
a sample count. So a map's list is kept (warmed_list) and its pipelines are built for the formats in force when
the map loads, and again whenever those change (warm_formats_check): a setting that changes a format, a device
profile's other scene context, the first scene target made after the list was warmed. Without this a pipeline
warmed for one format is compiled again, in play, at the first draw in another.

A line says its target's kind in its roles (SHADER_RECORD_ROLE_TARGET); one from before the kinds were listed does
not, and is built for both kinds. With multisampling in force every line
is built with and without the samples: the lists do not say which targets a setting multisamples. */
struct warm_formats
{
	uint32_t scene_color; /* MTLPixelFormat */
	uint32_t samples;     /* of the multisampled targets alive; 0 without any */
	uint32_t more_samples; /* a mask of sample counts built besides (HALO_MSAA_WARM) */
};
/* a line's keys at most: two color formats, each without samples and with up to three sample counts */
#define WARM_KEYS 8
static NSData *warmed_list;
static struct warm_formats warmed_formats;
/* the multisampled targets alive and their sample count (gpu_metal_texture_multisample) */
static _Atomic(int) multisampled_targets;
static _Atomic(uint32_t) multisample_count;
/* (warm_formats_dirty, declared above: a scene-color or multisampled target was made or destroyed, so the formats
in force may have changed) */
/* gpu_metal_warm_end is building a kept list again (warm_formats_check), not a map's new one */
static BOOL warm_rebuild;

static void multisample_changed(uint32_t before, uint32_t after)
{
	if (!before == !after)
		return;
	atomic_fetch_add(&multisampled_targets, after ? 1 : -1);
	if (after)
		atomic_store(&multisample_count, after);
	atomic_store(&warm_formats_dirty, 1);
}

static struct warm_formats warm_formats_now(void)
{
	struct warm_formats formats = { 0 };
	/* HALO_MSAA_WARM (a comparison session's "2,4"): those sample counts too, so that switching to multisampling
	while the game runs finds its pipelines made. Read once */
	static uint32_t more_samples;
	static BOOL more_read;

	if (!more_read)
	{
		const char *more = host_development_getenv("HALO_MSAA_WARM");

		for (; more && *more; more++)
		{
			uint32_t samples = (uint32_t)(*more - '0');

			if ((samples == 2 || samples == 4 || samples == 8) && [device supportsTextureSampleCount:samples])
				more_samples |= 1u << samples;
		}
		more_read = YES;
	}
	formats.scene_color = (uint32_t)scene_color_format();
	formats.samples = atomic_load(&multisampled_targets) > 0 ? atomic_load(&multisample_count) : 0;
	formats.more_samples = more_samples & ~(1u << formats.samples);
	return formats;
}

/* The color formats the targets of the scene's kind have in force (a line's SHADER_RECORD_TARGET_SCENE: the back
buffer in every layer and the scene's copy, d3d8_device.c scene_kind_surface): the scene's color format, and BGRA8
beside it, because the layers that do not take a higher precision (the stereo eyes, a foveated eye) stay BGRA8 and
the backend is not told which of them are alive. The one place that maps the kind to formats: when more layers take the scene's
format, or the backend learns which are alive, this changes and no list does. Returns how many, at most 2. */
static unsigned scene_kind_formats(const struct warm_formats *formats, MTLPixelFormat colors[2])
{
	unsigned count = 0;

	colors[count++] = (MTLPixelFormat)formats->scene_color;
	if (formats->scene_color != MTLPixelFormatBGRA8Unorm)
		colors[count++] = MTLPixelFormatBGRA8Unorm;
	return count;
}

/* the keys a listed pipeline is built under for these formats (the header above); returns how many */
static unsigned warm_keys(const struct gpu_pipeline_description *description, const struct warm_formats *formats,
	struct pipeline_key keys[WARM_KEYS])
{
	MTLPixelFormat colors[2];
	uint32_t samples[4] = { 0 }, count;
	unsigned color_count = 0, sample_count = 1, made = 0, color, sample;

	unsigned kind = description->roles & SHADER_RECORD_ROLE_TARGET;

	/* (a line from before the kinds were listed is built as both; a derived form says where it is drawn itself) */
	if (kind == SHADER_RECORD_TARGET_BGRA8 || (description->flags & GPU_PIPELINE_PLAIN_TARGET))
		colors[color_count++] = MTLPixelFormatBGRA8Unorm;
	else
		color_count = scene_kind_formats(formats, colors);
	if (formats->samples)
		samples[sample_count++] = formats->samples;
	for (count = 2; count <= 8; count *= 2)
	{
		if (formats->more_samples & (1u << count))
			samples[sample_count++] = count;
	}
	for (color = 0; color < color_count; color++)
		for (sample = 0; sample < sample_count; sample++)
			pipeline_key_from_description(description, colors[color], samples[sample], &keys[made++]);
	return made;
}

/* every key of a list of descriptions, for the formats */
/* (roles: each key's line's roles, in step with the keys) */
static NSData *warm_list_keys(NSData *descriptions, const struct warm_formats *formats, NSMutableData *roles)
{
	const struct gpu_pipeline_description *list = descriptions.bytes;
	unsigned long count = descriptions.length / sizeof(*list), index;
	NSMutableData *keys = [NSMutableData dataWithCapacity:count * sizeof(struct pipeline_key)];

	for (index = 0; index < count; index++)
	{
		struct pipeline_key made[WARM_KEYS];
		unsigned key_count = warm_keys(&list[index], formats, made), key;
		uint32_t line_roles = list[index].roles;

		[keys appendBytes:made length:key_count * sizeof(made[0])];
		for (key = 0; key < key_count; key++)
			[roles appendBytes:&line_roles length:sizeof(line_roles)];
	}
	return keys;
}

/* a draw's blend in its pipeline's key (color: the draw has a color target) */
static void pipeline_key_blend(struct pipeline_key *key, const struct gpu_blend_state *blend, BOOL color)
{
	key->blend = blend->enable != 0;
	key->source = key->destination = key->operation = key->alpha_source = key->alpha_destination = 0;
	/* GL sets blending's factors only while it is on (gpu_gl.c) */
	if (key->blend)
	{
		key->source = blend->source;
		key->destination = blend->destination;
		key->operation = blend->operation;
		key->alpha_source = gpu_blend_alpha_source(blend);
		key->alpha_destination = gpu_blend_alpha_destination(blend);
	}
	key->write_mask = color ? blend->color_write_mask & 0xf : 0;
}

/* pipelines built for draws outside warming, which gpu_pipeline_built_take
hands to the front end to log and record (shader_list.c), oldest first */
/* The render thread only appends bounded values; it never grows an Objective-C
   buffer at pipeline creation. Present drains these before map activation. */
#define BUILT_PIPELINE_CAPACITY 4096
static struct gpu_pipeline_description built_during_play[BUILT_PIPELINE_CAPACITY];
static unsigned long built_count, built_taken;

/* (flags: GPU_PIPELINE_*, what the draw was and whether anything compiled) */
static void built_note(const struct gpu_pipeline_description *built, uint8_t flags)
{
	if (built_count >= BUILT_PIPELINE_CAPACITY)
		return;
	built_during_play[built_count] = *built;
	built_during_play[built_count++].flags = flags;
}

/* The roles each listed or drawn pipeline is known in (gpu_pipeline_description.roles): a draw that uses a pipeline
in a role new to it is a line for the map's list, though nothing compiles (GPU_PIPELINE_ROLE_ONLY), since the warm-up builds a
role's other forms from the line. A pipeline here is what a line names, without the formats and sample count in
force, so one entry stands for every form of it. Open addressing over the hash of the description with its roles;
emptied when a map's warm-up begins, since each map's list is its own; a full table records nothing more. */
#define PIPELINE_ROLES_CAPACITY 16384
static uint64_t pipeline_roles_known[PIPELINE_ROLES_CAPACITY];
static unsigned long pipeline_roles_count;
static os_unfair_lock pipeline_roles_lock = OS_UNFAIR_LOCK_INIT;

/* 1 when the described pipeline was not yet known in its roles, which it now is */
static int pipeline_roles_claim(const struct gpu_pipeline_description *description)
{
	struct gpu_pipeline_description named = *description;
	uint64_t hash;
	unsigned long slot;
	int claimed = 0;

	named.flags = 0;
	hash = shader_record_hash((const uint8_t *)&named, sizeof(named));
	hash += !hash;
	os_unfair_lock_lock(&pipeline_roles_lock);
	for (slot = (unsigned long)(hash % PIPELINE_ROLES_CAPACITY); pipeline_roles_known[slot] && pipeline_roles_known[slot] != hash;
		slot = (slot + 1) % PIPELINE_ROLES_CAPACITY)
		;
	if (!pipeline_roles_known[slot] && pipeline_roles_count < PIPELINE_ROLES_CAPACITY / 2)
	{
		pipeline_roles_known[slot] = hash;
		pipeline_roles_count++;
		claimed = 1;
	}
	os_unfair_lock_unlock(&pipeline_roles_lock);
	return claimed;
}

static void pipeline_roles_forget(void)
{
	os_unfair_lock_lock(&pipeline_roles_lock);
	memset(pipeline_roles_known, 0, sizeof(pipeline_roles_known));
	pipeline_roles_count = 0;
	os_unfair_lock_unlock(&pipeline_roles_lock);
}

/* a pipeline built on this thread (the game thread, or a worker): its
descriptor, whose functions may compile first, then the pipeline; the first
under debug.gl_debug also checks the uniform layout. play: for a draw; roles: the draw's or its list line's
(SHADER_RECORD_ROLES), which name the request in the compile ledger */
static id pipeline_build(const struct pipeline_key *key, MetalShader *vertex, MetalShader *pixel, unsigned roles, int play)
{
	MTLRenderPipelineDescriptor *descriptor = pipeline_descriptor(key, vertex, pixel, play);
	const char *requester = pipeline_requester(key, pixel, roles);
	CFTimeInterval started = CACurrentMediaTime();
	id pipeline = nil;

	if (metal_debug && !atomic_load(&layout_checked) && descriptor.vertexFunction && descriptor.fragmentFunction)
	{
		MTLRenderPipelineReflection *reflection = nil;

		pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionBindingInfo | MTLPipelineOptionBufferTypeInfo, &reflection, requester, nil);
		if (pipeline && !atomic_exchange(&layout_checked, YES))
			check_uniform_layout(reflection);
	}
	if (!pipeline)
		pipeline = pipeline_make(descriptor, requester);
	if (play)
		compile_count(COMPILE_PIPELINE, started, 1);
	return pipeline;
}

/* files a key's pipeline (or NSNull) in pipeline_table, which keeps it for
good; returns what the table holds for the key (the first, if another got
there before), nil if it couldn't be filed */
static id pipeline_publish(const struct pipeline_key *key, id pipeline)
{
	void *extra = metal_compile_publish(&pipeline_table, key, sizeof(*key), (__bridge_retained void *)pipeline);

	if (!extra)
		return pipeline;
	CFBridgingRelease(extra);
	return (__bridge id)metal_compile_lookup(&pipeline_table, key, sizeof(*key));
}

/* builds a claimed key's pipeline on a worker once both shaders are
compiled (their groups empty), and publishes it; joins group, if any, until
then */
static void pipeline_request(const struct pipeline_key *key, MetalShader *vertex, MetalShader *pixel, unsigned roles,
	dispatch_group_t group, int play)
{
	struct pipeline_key copy = *key;
	dispatch_queue_t queue = compile_queue(play);
	uint64_t progress_token = metal_compile_progress_schedule(&loading_compiles);

	atomic_fetch_add(&compiles_outstanding, 1);
	if (group)
		dispatch_group_enter(group);
	dispatch_group_notify(vertex->compiled, queue, ^
	{
		dispatch_group_notify(pixel->compiled, queue, ^
		{
			@autoreleasepool
			{
				CFTimeInterval begun = CACurrentMediaTime();
				id pipeline = pipeline_build(&copy, vertex, pixel, roles, play);

				metal_compile_finished(&compile_totals, COMPILE_PIPELINE, CACurrentMediaTime() - begun);
				id published = pipeline_publish(&copy, pipeline);
				metal_compile_progress_finish(&loading_compiles, progress_token, published && published != [NSNull null]);
				atomic_fetch_sub(&compiles_outstanding, 1);
				if (group)
					dispatch_group_leave(group);
			}
		});
	});
}

/* the pipeline for a draw, or nil if it can't be made (cached either way)
or, with pending set, isn't made yet (display.async_shaders: it's building) */
/* (unretained, as front_cache_get: pipeline_table keeps every pipeline for good) */
static void *draw_pipeline(const struct gpu_draw *draw, const struct draw_attributes *attributes,
	MetalShader *vertex, MetalShader *pixel, unsigned exact, MTLPixelFormat color, MTLPixelFormat depth, uint32_t samples,
	BOOL *pending)
{
	/* the front cache's key: the pipeline in the draw's roles, so a draw in a role new to the pipeline comes
	through here once and is recorded */
	struct
	{
		struct pipeline_key key;
		uint32_t roles;
	} drawn;
#define key drawn.key
	struct gpu_pipeline_description built;
	void *found, *cached;
	id pipeline;
	int role_new, state, noted = 1;
	/* (a form of the game's draw says so on whatever it builds or claims: gpu.h, GPU_PIPELINE_DERIVED_FORM) */
	uint8_t derived = draw->derived ? GPU_PIPELINE_DERIVED_FORM : 0;

	*pending = NO;
	memset(&drawn, 0, sizeof(drawn));
	drawn.roles = draw->roles & SHADER_RECORD_ROLES_MAX;
	key.vertex_shader = draw->vertex_shader;
	key.pixel_shader = draw->pixel_shader;
	pipeline_key_blend(&key, &draw->blend, draw->color_target != 0);
	key.exact_borders = (uint8_t)exact;
	key.samples = (uint8_t)(samples > 1 ? samples : 0);
	key.color_format = (uint32_t)color;
	key.depth_format = (uint32_t)depth;
	memcpy(key.attribute_kinds, attributes->kinds, sizeof(key.attribute_kinds));
	_Static_assert(sizeof(drawn) <= FRONT_CACHE_KEY, "pipeline_key and its roles fit the front cache");
	_Static_assert(sizeof(key) <= METAL_COMPILE_KEY_BYTES, "pipeline_key fits the pipeline table");
	if ((cached = front_cache_get(&pipeline_cache, &drawn, sizeof(drawn))))
		return (__bridge id)cached == [NSNull null] ? NULL : cached;
	/* (a multisampled draw's pipeline is not listed: the lists hold those
	of draws without multisampling) */
	pipeline_describe(&key, drawn.roles, &built);
	role_new = !key.samples && pipeline_roles_claim(&built);
	state = metal_compile_claim(&pipeline_table, &key, sizeof(key), &found);
	/* (a form's note describes the game's draw, the one a list line holds: the game's blend and, where it has been
	made, the game's pixel shader, which is what the list's line claimed these roles by. A game's draw the lists or an
	earlier note already gave these roles is not said again) */
	if (derived && !key.samples && (state == METAL_CLAIM_NEW || role_new))
	{
		struct pipeline_key game = key;
		struct gpu_pipeline_description form = built;

		pipeline_key_blend(&game, &draw->game_blend, draw->color_target != 0);
		if (draw->game_pixel_shader)
			game.pixel_shader = draw->game_pixel_shader;
		pipeline_describe(&game, drawn.roles, &built);
		noted = !memcmp(&form, &built, sizeof(built)) || pipeline_roles_claim(&built);
	}
	/* (one the backend has or is building, in a role new to it: a line for the list and no compile) */
	if (state != METAL_CLAIM_NEW && role_new && noted)
		built_note(&built, GPU_PIPELINE_ROLE_ONLY | derived);
	switch (state)
	{
	case METAL_CLAIM_PENDING:
		*pending = YES;
		return NULL;
	case METAL_CLAIM_READY:
		pipeline = (__bridge id)found;
		break;
	default:
	{
		if (!key.samples)
			/* (a form compiled: counted, whether or not its game's draw is news) */
			built_note(&built, noted ? derived : derived | GPU_PIPELINE_NO_LINE);
		/* (a compile at a draw is what the lists and the warm-up exist to prevent: it says the key it was built
		under, so a form the warm-up built under another key shows which field differs) */
		platform_log("Metal: a pipeline compiled at a draw: color format %u, depth format %u, samples %u, blend %u "
			"(%u, %u, operation %u; alpha %u, %u), write mask %x, borders %x, roles %u%s", key.color_format,
			key.depth_format, key.samples, key.blend, key.source, key.destination, key.operation, key.alpha_source,
			key.alpha_destination, key.write_mask, key.exact_borders, drawn.roles, derived ? ", a form" : "");
		if (async_compiles)
		{
			pipeline_request(&key, vertex, pixel, drawn.roles, nil, 1);
			*pending = YES;
			return NULL;
		}
		pipeline = pipeline_publish(&key, pipeline_build(&key, vertex, pixel, drawn.roles, 1));
		if (!pipeline)
			return NULL;
	}
	}
	front_cache_put(&pipeline_cache, &drawn, sizeof(drawn), pipeline);
	return pipeline == [NSNull null] ? NULL : (__bridge void *)pipeline;
#undef key
}

static uint32_t gpu_metal_pipeline_built_take(struct gpu_pipeline_description *description)
{
	unsigned long count = built_count;

	if (built_taken >= count)
	{
		built_count = 0;
		built_taken = 0;
		return 0;
	}
	*description = built_during_play[built_taken++];
	return 1;
}

static void gpu_metal_compile_progress(uint32_t action, struct gpu_compile_progress *progress)
{
	/* the compile ledger's load phase lasts while the loading screen is up */
	if (action == GPU_COMPILE_PROGRESS_BEGIN)
		metal_ledger_screen(&compile_ledger, METAL_LEDGER_SCREEN_BEGIN);
	else if (action == GPU_COMPILE_PROGRESS_FIRST_FRAME)
		metal_ledger_screen(&compile_ledger, METAL_LEDGER_SCREEN_FIRST_FRAME);
	else if (action == GPU_COMPILE_PROGRESS_CANCEL)
		metal_ledger_screen(&compile_ledger, METAL_LEDGER_SCREEN_CANCEL);
	if (action == GPU_COMPILE_PROGRESS_FIRST_FRAME)
	{
		if (async_compiles)
			metal_start_hold_arm(&start_hold, CACurrentMediaTime());
		memset(progress, 0, sizeof(*progress));
		return;
	}
	metal_compile_progress_update(&loading_compiles, action, progress);
}

static uint32_t gpu_metal_compiles_outstanding(void)
{
	return (uint32_t)atomic_load(&compiles_outstanding);
}

/* the frame's streams end (gpu_backend.h's GPU_HOST_OPERATIONS): its set waits for its present's stamp */
static void gpu_metal_stream_frame_end(void)
{
	gpu_stream_ring_frame_end(&producer_streams);
}

/* ---------- compiling at map load (gpu.h; the front end's shader_list.c) */

static uint32_t gpu_metal_warm_list_read(const char *name, char *text, uint32_t size)
{
	@autoreleasepool
	{
		NSString *path = [[NSBundle mainBundle] pathForResource:@(name) ofType:@"txt" inDirectory:@"shader-lists"];
		NSData *list = host_shader_update_list(name);
		if (!list) list = path ? [NSData dataWithContentsOfFile:path] : nil;

		if (!list)
			return 0;
		if (list.length <= size)
			memcpy(text, list.bytes, list.length);
		return (uint32_t)list.length;
	}
}

static void gpu_metal_warm_begin(void)
{
	metal_ledger_warming(&compile_ledger, 1);
	warming = YES;
	pipeline_roles_forget();
	memset(&pipeline_cache, 0, sizeof(pipeline_cache));
	warm_list = [NSMutableData data];
	warm_group = dispatch_group_create();
}

static void gpu_metal_pipeline_warm(const struct gpu_pipeline_description *description)
{
	struct gpu_pipeline_description named;
	struct pipeline_key key;

	if (!warming)
		return;
	[warm_list appendBytes:description length:sizeof(*description)];
	/* the line's pipeline is known in the line's roles (through its key and back, as a draw's is described) */
	pipeline_key_from_description(description, scene_color_format(), 0, &key);
	pipeline_describe(&key, description->roles, &named);
	(void)pipeline_roles_claim(&named);
}

/* display.async_shaders: claims the listed pipelines and starts them
building on workers, each once its shaders are compiled (their
specializations and variants with it), and returns at once: a draw that
needs one first skips until it's published. The archive is written once
they're all done */
static void warm_end_background(NSData *keys, NSData *key_roles)
{
	const struct pipeline_key *list = keys.bytes;
	const uint32_t *roles = key_roles.bytes;
	unsigned long count = keys.length / sizeof(*list), index, requested = 0;
	unsigned long listed = warm_list.length / sizeof(struct gpu_pipeline_description);
	dispatch_group_t shaders_compiled = warm_group, pipelines_built = dispatch_group_create();
	CFTimeInterval started = CACurrentMediaTime();
	BOOL rebuild = warm_rebuild;

	warming = NO;
	/* (the ledger's load phase ends here unless the loading screen is up: what the workers still compile once
	frames of the level are shown is counted in play, where its draws are skipped. A list built again for other
	formats has no loading screen: its phase lasts until its pipelines are made, and frames that would skip a
	draw meanwhile are held, as at a level's start) */
	if (!rebuild)
		metal_ledger_warming(&compile_ledger, 0);
	else
		metal_start_hold_arm(&start_hold, CACurrentMediaTime());
	for (index = 0; index < count; index++)
	{
		struct pipeline_key key = list[index];
		MetalShader *vertex, *pixel;
		void *found;

		vertex = table_get(shaders, key.vertex_shader);
		pixel = table_get(shaders, key.pixel_shader);
		if (!vertex || !pixel || metal_compile_claim(&pipeline_table, &key, sizeof(key), &found) != METAL_CLAIM_NEW)
			continue;
		pipeline_request(&key, vertex, pixel, roles[index], pipelines_built, 0);
		requested++;
	}
	warm_list = nil;
	warm_group = nil;
	/* (the shaders no listed pipeline uses too) */
	dispatch_group_notify(pipelines_built, compile_queue(0), ^
	{
		dispatch_group_notify(shaders_compiled, compile_queue(0), ^
		{
			@autoreleasepool
			{
				archive_save();
				if (rebuild)
				{
					metal_ledger_warming(&compile_ledger, 0);
					metal_ledger_rebuilding(&compile_ledger, 0);
				}
				platform_log("Metal: warmed %lu pipelines (%lu listed) in the background, done %.0f ms after the load "
					"started them", requested, listed, (CACurrentMediaTime() - started) * 1e3);
			}
		});
	});
	platform_log("Metal: %lu pipelines of %lu listed building in the background; the load goes on", requested, listed);
}

/* ---------- the backend's own pipelines, made before play

A full-screen pass or a clear makes its pipeline the first time one is asked for (quad_pipeline, clear_pipeline),
keyed by the formats of the target it meets. Those formats are the device's and the settings', like a listed
pipeline's, so the whole set a frame can ask for is made here: when a map's list is built (gpu_metal_warm_end) and
again when the formats in force change (warm_formats_check). Nothing here knows which pass draws to which target:
every function a pass can draw with (quad_function) is made for every color format in force, and a clear for
every channel mask (metal_utility_set.h). */
static void utility_clear_warm(void *context, uint32_t color, int depth, uint32_t mask, uint32_t samples)
{
	(void)context;
	clear_pipeline((MTLPixelFormat)color, depth ? MTLPixelFormatDepth32Float_Stencil8 : MTLPixelFormatInvalid, mask, samples);
}

static void utility_pipelines_warm(const struct warm_formats *formats)
{
	/* a plain target, the scene's color, the layer that shows it, the layer as last asked for, and MetalFX's input */
	const uint32_t candidates[METAL_UTILITY_COLORS] = { MTLPixelFormatBGRA8Unorm, formats->scene_color,
		(uint32_t)output_format_for((MTLPixelFormat)formats->scene_color), (uint32_t)layer_format_asked, MTLPixelFormatRGBA16Float };
	uint32_t colors[METAL_UTILITY_COLORS];
	unsigned count = metal_utility_colors(candidates, colors), color;

	for (color = 0; color < count; color++)
		for (id<MTLFunction> function in quad_functions)
			quad_pipeline(function, (MTLPixelFormat)colors[color]);
	metal_utility_clears(MTLPixelFormatBGRA8Unorm, formats->scene_color, formats->samples, utility_clear_warm, NULL);
}

/* waits for the shaders, then builds the listed pipelines: the vertex
functions' specializations and the pipelines themselves in parallel, the
bookkeeping (dictionaries, which aren't thread-safe) on this thread (or,
under display.async_shaders, warm_end_background) */
static void gpu_metal_warm_end(void)
{
	@autoreleasepool
	{
		struct warm_formats formats = warm_formats_now();
		NSData *keys;
		NSMutableData *key_roles = [NSMutableData data];
		const struct pipeline_key *list;
		unsigned long count, index, listed;
		NSMutableArray *names = [NSMutableArray array], *descriptors = [NSMutableArray array];
		NSMutableArray<NSValue *> *requesters = [NSMutableArray array];
		NSMutableSet *named = [NSMutableSet set];
		NSMutableArray *specialize = [NSMutableArray array];
		NSMutableDictionary<NSData *, id> *specialized = [NSMutableDictionary dictionary];
		CFTimeInterval started = CACurrentMediaTime(), shaders_done;
		NSMutableArray *made;

		if (!warming)
			return;
		/* the list is kept, and built for the formats in force now (the header at warm_formats) */
		atomic_store(&warm_formats_dirty, 0);
		warmed_list = [warm_list copy];
		warmed_formats = formats;
		utility_pipelines_warm(&formats);
		keys = warm_list_keys(warm_list, &formats, key_roles);
		list = keys.bytes;
		count = keys.length / sizeof(*list);
		listed = warm_list.length / sizeof(struct gpu_pipeline_description);
		if (async_compiles)
		{
			warm_end_background(keys, key_roles);
			return;
		}
		dispatch_group_wait(warm_group, DISPATCH_TIME_FOREVER);
		warming = NO;
		shaders_done = CACurrentMediaTime();
		/* the specializations the pipelines need and don't have, made in
		parallel and filed under their shaders here */
		for (index = 0; index < count; index++)
		{
			struct pipeline_key key = list[index];
			MetalShader *vertex;
			NSMutableData *name;

			vertex = table_get(shaders, key.vertex_shader);
			if (!vertex || !vertex->library || specialize_off)
				continue;
			name = [NSMutableData dataWithBytes:&key.vertex_shader length:sizeof(key.vertex_shader)];
			[name appendBytes:key.attribute_kinds length:sizeof(key.attribute_kinds)];
			if (vertex->specialized[[NSData dataWithBytes:key.attribute_kinds length:sizeof(key.attribute_kinds)]] ||
				specialized[name])
				continue;
			specialized[name] = [NSNull null];
			[specialize addObject:name];
		}
		{
			NSMutableArray *functions = [NSMutableArray arrayWithCapacity:specialize.count];

			for (index = 0; index < specialize.count; index++)
				[functions addObject:[NSNull null]];
			dispatch_apply(specialize.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t item)
			{
				NSData *name = specialize[item];
				gpu_shader handle;
				MetalShader *vertex;
				MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
				NSUInteger attribute;
				id function;

				memcpy(&handle, name.bytes, sizeof(handle));
				vertex = table_get(shaders, handle);
				for (attribute = 0; attribute < GPU_ATTRIBUTE_COUNT; attribute++)
				{
					uint32_t kind = ((const uint8_t *)name.bytes)[sizeof(handle) + attribute];

					[values setConstantValue:&kind type:MTLDataTypeUInt atIndex:attribute];
				}
				function = metal_compile_function(vertex->library, @"vertex_main", values, "vertex-specialization", nil);
				if (function)
				{
					@synchronized (functions)
					{
						functions[item] = function;
					}
				}
			});
			for (index = 0; index < specialize.count; index++)
			{
				NSData *name = specialize[index];
				gpu_shader handle;

				MetalShader *vertex;

				memcpy(&handle, name.bytes, sizeof(handle));
				vertex = table_get(shaders, handle);
				if (!vertex->specialized)
					vertex->specialized = [NSMutableDictionary dictionary];
				/* (one that failed gets the unspecialized function, as
				vertex_function files it, rather than compiling again there) */
				if (functions[index] == [NSNull null])
				{
					platform_log("Metal: cannot specialize vertex shader %p for its attributes, which it then reads per draw",
						(__bridge void *)vertex);
					GPU_VALIDATION_REPORT(GPU_VALIDATION_SPECIALIZATION_FAILED, 1, "Metal: a listed vertex shader cannot be "
						"specialized for its attributes");
				}
				vertex->specialized[[name subdataWithRange:NSMakeRange(sizeof(handle), GPU_ATTRIBUTE_COUNT)]] =
					functions[index] != [NSNull null] ? functions[index] : vertex->function;
			}
		}
		/* the pixel shaders' exact-border variants the pipelines need
		(pixel_function), compiled in parallel too and filed here, so that
		pipeline_descriptor finds them made */
		{
			NSMutableArray *variants = [NSMutableArray array], *compiled = [NSMutableArray array];
			NSMutableSet *seen = [NSMutableSet set];

			for (index = 0; index < count; index++)
			{
				struct pipeline_key key = list[index];
				MetalShader *pixel;
				NSData *variant;

				pixel = table_get(shaders, key.pixel_shader);
				if (!key.exact_borders || !pixel || !pixel->source || (pixel->exact_tried & (1u << key.exact_borders)))
					continue;
				variant = [NSData dataWithBytes:(uint32_t[2]){ key.pixel_shader, key.exact_borders } length:8];
				if ([seen containsObject:variant])
					continue;
				[seen addObject:variant];
				[variants addObject:variant];
				[compiled addObject:[NSNull null]];
			}
			dispatch_apply(variants.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t item)
			{
				@autoreleasepool
				{
					const uint32_t *variant = ((NSData *)variants[item]).bytes;
					MetalShader *pixel = table_get(shaders, variant[0]);
					NSString *text = [NSString stringWithFormat:@"#define EXACT_BORDERS %u\n%@", variant[1], pixel->source];
					id function = pixel->generic ? generic_function(pixel->generic_key, variant[1]) : nil;

					if (!function)
						function = [pixel_source_compile(text, "exact-borders", NULL) newFunctionWithName:@"fragment_main"];

					if (function)
					{
						@synchronized (compiled)
						{
							compiled[item] = function;
						}
					}
				}
			});
			for (index = 0; index < variants.count; index++)
			{
				const uint32_t *variant = ((NSData *)variants[index]).bytes;
				MetalShader *pixel = table_get(shaders, variant[0]);

				/* (one that failed is left untried, for pixel_function to compile and log) */
				if (compiled[index] == [NSNull null])
					continue;
				pixel->exact_tried |= 1u << variant[1];
				pixel->exact[variant[1]] = compiled[index];
			}
		}
		/* the descriptors, then the pipelines in parallel */
		for (index = 0; index < count; index++)
		{
			struct pipeline_key key = list[index];
			MetalShader *vertex, *pixel;
			NSData *name;

			name = [NSData dataWithBytes:&key length:sizeof(key)];
			vertex = table_get(shaders, key.vertex_shader);
			pixel = table_get(shaders, key.pixel_shader);
			if (metal_compile_lookup(&pipeline_table, &key, sizeof(key)) || [named containsObject:name] || !vertex ||
				!pixel)
				continue;
			[names addObject:name];
			[named addObject:name];
			[descriptors addObject:pipeline_descriptor(&key, vertex, pixel, 0)];
			[requesters addObject:[NSValue valueWithPointer:pipeline_requester(&key, pixel, ((const uint32_t *)key_roles.bytes)[index])]];
		}
		made = [NSMutableArray arrayWithCapacity:names.count];
		/* This synchronous path bypasses pipeline_request. Register the same
		unique jobs before dispatch and retain their load generation through publication. */
		NSMutableData *progress_tokens = [NSMutableData dataWithLength:names.count * sizeof(uint64_t)];
		for (index = 0; index < names.count; index++)
		{
			[made addObject:[NSNull null]];
			((uint64_t *)progress_tokens.mutableBytes)[index] = metal_compile_progress_schedule(&loading_compiles);
		}
		dispatch_apply(names.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t item)
		{
			id pipeline = pipeline_make(descriptors[item], requesters[item].pointerValue);

			@synchronized (made)
			{
				made[item] = pipeline;
			}
		});
		for (index = 0; index < names.count; index++)
		{
			id published = pipeline_publish(((NSData *)names[index]).bytes, made[index]);
			metal_compile_progress_finish(&loading_compiles, ((const uint64_t *)progress_tokens.bytes)[index],
				published && published != [NSNull null]);
		}
		warm_list = nil;
		warm_group = nil;
		archive_save();
		metal_ledger_warming(&compile_ledger, 0);
		if (warm_rebuild)
			metal_ledger_rebuilding(&compile_ledger, 0);
		platform_log("Metal: warmed %lu pipelines (%lu listed, %lu specializations) in %.0f ms, after waiting %.0f ms "
			"for the shaders",
			(unsigned long)names.count, listed, (unsigned long)specialize.count,
			(CACurrentMediaTime() - shaders_done) * 1e3, (shaders_done - started) * 1e3);
		generic_log("since launch, after this warm");
	}
}

/* The kept list built again when the formats in force are no longer the ones it was built for (the header at
warm_formats). Called at each frame's end and, once a scene-color or multisampled target has been made or
destroyed, before the next pass begins, so that pass's draws find their pipelines made. Only pipelines not made
yet are built: going back to formats seen before builds nothing. */
static void warm_formats_check(void)
{
	struct warm_formats formats;

	atomic_store(&warm_formats_dirty, 0);
	if (!warmed_list || warming)
		return;
	formats = warm_formats_now();
	if (!memcmp(&formats, &warmed_formats, sizeof(formats)))
		return;
	platform_log("Metal: the map's %lu listed pipelines were built for %s with %u samples; now %s with %u: building them "
		"for these", (unsigned long)(warmed_list.length / sizeof(struct gpu_pipeline_description)),
		pixel_format_name((MTLPixelFormat)warmed_formats.scene_color), (unsigned)warmed_formats.samples,
		pixel_format_name((MTLPixelFormat)formats.scene_color), (unsigned)formats.samples);
	/* (the ledger's rebuild phase, not a load: tools/compile_ledger.py fails a rebuild made after frames of the
	level were shown) */
	metal_ledger_rebuilding(&compile_ledger, 1);
	metal_ledger_warming(&compile_ledger, 1);
	warming = YES;
	warm_rebuild = YES;
	warm_list = [warmed_list mutableCopy];
	warm_group = dispatch_group_create();
	gpu_metal_warm_end();
	warm_rebuild = NO;
}

/* (unretained, as front_cache_get: depth_states keeps every state for good) */
static void *depth_state(const struct gpu_depth_stencil_state *state)
{
	struct gpu_depth_stencil_state key;
	NSData *name;
	id<MTLDepthStencilState> result;
	void *cached;

	/* the reference is the encoder's; tests that are off ignore the rest,
	as GL does (gpu_gl.c sets them only while on) */
	memset(&key, 0, sizeof(key));
	if (state->depth_test)
	{
		key.depth_test = 1;
		key.depth_write = state->depth_write != 0;
		key.depth_function = state->depth_function;
	}
	if (state->stencil_test)
	{
		key.stencil_test = 1;
		key.stencil_function = state->stencil_function;
		key.stencil_fail = state->stencil_fail;
		key.stencil_depth_fail = state->stencil_depth_fail;
		key.stencil_pass = state->stencil_pass;
		key.stencil_read_mask = state->stencil_read_mask & 0xff;
		key.stencil_write_mask = state->stencil_write_mask & 0xff;
	}
	_Static_assert(sizeof(key) <= FRONT_CACHE_KEY, "the depth key fits the front cache");
	if ((cached = front_cache_get(&depth_state_cache, &key, sizeof(key))))
		return cached;
	name = [NSData dataWithBytes:&key length:sizeof(key)];
	result = depth_states[name];
	if (!result)
	{
		MTLDepthStencilDescriptor *descriptor = [MTLDepthStencilDescriptor new];

		descriptor.depthCompareFunction = key.depth_test ? depth_compare_function(key.depth_function) : MTLCompareFunctionAlways;
		descriptor.depthWriteEnabled = key.depth_write;
		if (key.stencil_test)
		{
			MTLStencilDescriptor *stencil = [MTLStencilDescriptor new];

			stencil.stencilCompareFunction = compare_function(key.stencil_function);
			stencil.stencilFailureOperation = stencil_operation(key.stencil_fail);
			stencil.depthFailureOperation = stencil_operation(key.stencil_depth_fail);
			stencil.depthStencilPassOperation = stencil_operation(key.stencil_pass);
			stencil.readMask = key.stencil_read_mask;
			stencil.writeMask = key.stencil_write_mask;
			descriptor.frontFaceStencil = stencil;
			descriptor.backFaceStencil = stencil;
		}
		result = [device newDepthStencilStateWithDescriptor:descriptor];
		depth_states[name] = result;
	}
	front_cache_put(&depth_state_cache, &key, sizeof(key), result);
	return (__bridge void *)result;
}

/* whether the GPU has border colors (Apple7 and later, and Macs): BORDER
addressing then samples the game's border color instead of clamping to the
edge, which smeared a shadow map's edge texels into long streaks across the
ground */
static BOOL border_colors;

/* Metal's border color for a D3DCOLOR (ARGB): its own when Metal has it
(transparent black, opaque black, opaque white). Any other color (the motion
sensor's sweep has 0x46000000, the loading bar 0x05050505) is rebuilt in the
pixel shader from this sampler's transparent black border and an opaque white
one (exact_borders). */
static MTLSamplerBorderColor border_color(uint32_t color)
{
	return color == 0xffffffffu ? MTLSamplerBorderColorOpaqueWhite :
		color == 0xff000000u ? MTLSamplerBorderColorOpaqueBlack : MTLSamplerBorderColorTransparentBlack;
}

/* exact border colors, after pfista/halo-og's native Metal renderer: the
stages of a draw whose BORDER addressing has a color Metal lacks, bit n for
stage n. Each samples its texture a second time, with an opaque white border
(sampler 4 + n), and the pixel shader compiled with EXACT_BORDERS
(nv2a_msl.c) rebuilds the game's color from the two, as xemu's custom border
colors sample it. A cube texture never samples its border in Metal. Other
draws are as before. */
static unsigned exact_borders(const struct gpu_draw *draw)
{
	unsigned mask = 0;
	int stage;

	if (!border_colors)
		return 0;
	for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
	{
		const struct gpu_stage *packet = &draw->stages[stage];
		const struct gpu_sampler_state *state = &packet->sampler;
		uint32_t color = state->border_color;

		if (!packet->type || packet->type == GPU_TEXTURE_CUBE ||
			color == 0 || color == 0xff000000u || color == 0xffffffffu)
			continue;
		if (state->address_u == GPU_ADDRESS_BORDER || state->address_v == GPU_ADDRESS_BORDER ||
			(packet->type == GPU_TEXTURE_3D && state->address_w == GPU_ADDRESS_BORDER))
			mask |= 1u << stage;
	}
	return mask;
}

/* ClampToZero is available before native border colors, but its alpha is
opaque for formats without alpha. Use the real storage's format and type:
even the game's R5G6B5 shadow targets are BGRA8 here. Missing storage must
stay ineligible before bind_stages substitutes an empty texture. */
static BOOL zero_border_eligible(const struct gpu_stage *packet, MetalTexture *record)
{
	return !border_colors && packet->type == GPU_TEXTURE_2D && record && record->texture &&
		!record->description.foveated_eye && record->texture.textureType == MTLTextureType2D &&
		format_has_alpha(record->texture.pixelFormat) && packet->sampler.border_color == 0 &&
		(packet->sampler.address_u == GPU_ADDRESS_BORDER || packet->sampler.address_v == GPU_ADDRESS_BORDER);
}

/* a stage's sampler, mapped as gpu_gl.c maps it on OpenGL ES: every filter
but POINT is linear, ANISOTROPIC turns on anisotropy, the first level sampled
is D3D's MAXMIPLEVEL, BORDER addressing clamps to the border (border_colors)
or eligible zero border, else the edge, and the LOD bias is the shader's.
white: an opaque white border, an exact border stage's second sampler. */
/* (unretained, as front_cache_get: samplers keeps every sampler for good) */
static void *sampler_state(const struct gpu_sampler_state *state, BOOL white, BOOL zero_border)
{
	struct
	{
		struct gpu_sampler_state state;
		uint32_t white, zero_border;
	} key;
	NSData *name;
	id<MTLSamplerState> result;
	void *cached;

	memset(&key, 0, sizeof(key));
	key.state = *state;
	key.white = white;
	key.zero_border = zero_border;
	_Static_assert(sizeof(key) <= FRONT_CACHE_KEY, "the sampler key fits the front cache");
	if ((cached = front_cache_get(&sampler_cache, &key, sizeof(key))))
		return cached;
	name = [NSData dataWithBytes:&key length:sizeof(key)];
	result = samplers[name];
	if (!result)
	{
		MTLSamplerDescriptor *descriptor = [MTLSamplerDescriptor new];
		const uint8_t addresses[3] = { state->address_u, state->address_v, state->address_w };
		MTLSamplerAddressMode modes[3];
		int axis;

		descriptor.minFilter = state->min_filter == GPU_FILTER_POINT ? MTLSamplerMinMagFilterNearest : MTLSamplerMinMagFilterLinear;
		descriptor.magFilter = state->mag_filter == GPU_FILTER_POINT ? MTLSamplerMinMagFilterNearest : MTLSamplerMinMagFilterLinear;
		descriptor.mipFilter = state->mip_filter == GPU_FILTER_NONE ? MTLSamplerMipFilterNotMipmapped :
			state->mip_filter == GPU_FILTER_POINT ? MTLSamplerMipFilterNearest : MTLSamplerMipFilterLinear;
		for (axis = 0; axis < 3; axis++)
			modes[axis] = addresses[axis] == GPU_ADDRESS_WRAP ? MTLSamplerAddressModeRepeat :
				addresses[axis] == GPU_ADDRESS_MIRROR ? MTLSamplerAddressModeMirrorRepeat :
				addresses[axis] == GPU_ADDRESS_BORDER && border_colors ? MTLSamplerAddressModeClampToBorderColor :
				addresses[axis] == GPU_ADDRESS_BORDER && zero_border ? MTLSamplerAddressModeClampToZero :
				MTLSamplerAddressModeClampToEdge;
		if (border_colors)
			descriptor.borderColor = white ? MTLSamplerBorderColorOpaqueWhite : border_color(state->border_color);
		descriptor.sAddressMode = modes[0];
		descriptor.tAddressMode = modes[1];
		descriptor.rAddressMode = modes[2];
		descriptor.lodMinClamp = (float)state->max_mip_level;
		descriptor.maxAnisotropy = state->min_filter == GPU_FILTER_ANISOTROPIC && state->max_anisotropy > 1 ?
			(state->max_anisotropy > 16 ? 16 : state->max_anisotropy) : 1;
		result = [device newSamplerStateWithDescriptor:descriptor];
		samplers[name] = result;
	}
	front_cache_put(&sampler_cache, &key, sizeof(key), result);
	return (__bridge void *)result;
}

/* the bytes of one vertex of a format, for a stride of 0, which GL reads as
tightly packed */
static uint32_t attribute_size(uint8_t format)
{
	if (format >= GPU_ATTRIBUTE_FLOAT1 && format <= GPU_ATTRIBUTE_FLOAT4)
		return 4u * (format - GPU_ATTRIBUTE_FLOAT1 + 1);
	if (format >= GPU_ATTRIBUTE_SHORT1 && format <= GPU_ATTRIBUTE_SHORT4)
		return 2u * (format - GPU_ATTRIBUTE_SHORT1 + 1);
	if (format >= GPU_ATTRIBUTE_NORMSHORT1 && format <= GPU_ATTRIBUTE_NORMSHORT4)
		return 2u * (format - GPU_ATTRIBUTE_NORMSHORT1 + 1);
	if (format >= GPU_ATTRIBUTE_UBYTE1 && format <= GPU_ATTRIBUTE_UBYTE4)
		return format - GPU_ATTRIBUTE_UBYTE1 + 1u;
	return 4;
}

/* c[192] and struct gpu_uniforms, as the shaders read them, shared by the
frame's draws until a serial moves: a Metal draw reads everything bound, so
each snapshot is whole */
static void bind_constants(const struct gpu_constant_store *constants, const struct gpu_uniforms *uniforms,
	BOOL pixel_constants)
{
	__unsafe_unretained MetalBuffer *record;

	if (!snapshot.valid || snapshot.frame != frames || snapshot.constants_serial != constants->serial ||
		snapshot.uniforms_serial != uniforms->serial)
	{
		struct transient *memory = &snapshots[frame_slot];
		unsigned char *base;

		record = transient_room(memory, sizeof(constants->c) + sizeof(*uniforms), CONSTANT_ALIGNMENT);
		snapshot.offset = (uint32_t)memory->offset;
		snapshot.buffer = memory->chunks[memory->chunk];
		base = (unsigned char *)record->buffer.contents + snapshot.offset;
		memcpy(base, constants->c, sizeof(constants->c));
		memcpy(base + sizeof(constants->c), uniforms, sizeof(*uniforms));
		memory->offset += sizeof(constants->c) + sizeof(*uniforms);
		snapshot.frame = frames;
		snapshot.constants_serial = constants->serial;
		snapshot.uniforms_serial = uniforms->serial;
		snapshot.valid = YES;
	}
	record = buffer_record(snapshot.buffer);
	use_buffer(record);
	if (metal_state_object(&state_cache, METAL_STATE_VERTEX_BUFFER, (__bridge void *)record->buffer, snapshot.offset))
		[encoder setVertexBuffer:record->buffer offset:snapshot.offset atIndex:0];
	if (metal_state_object(&state_cache, METAL_STATE_VERTEX_BUFFER + 1, (__bridge void *)record->buffer,
		snapshot.offset + sizeof(constants->c)))
		[encoder setVertexBuffer:record->buffer offset:snapshot.offset + sizeof(constants->c) atIndex:1];
	if (metal_state_object(&state_cache, METAL_STATE_FRAGMENT_BUFFER, (__bridge void *)record->buffer,
		snapshot.offset + sizeof(constants->c)))
		[encoder setFragmentBuffer:record->buffer offset:snapshot.offset + sizeof(constants->c) atIndex:0];
	/* per-pixel lighting's pixel shaders read c[] too */
	if (pixel_constants && metal_state_object(&state_cache, METAL_STATE_FRAGMENT_CONSTANTS,
		(__bridge void *)record->buffer, snapshot.offset))
	{
		[encoder setFragmentBuffer:record->buffer offset:snapshot.offset atIndex:4];
	}
}

static void bind_attributes(const struct gpu_draw *draw, const struct draw_attributes *attributes)
{
	struct metal_attribute_table table;
	int index;

	memset(&table, 0, sizeof(table));
	for (index = 0; index < GPU_ATTRIBUTE_COUNT; index++)
	{
		const struct gpu_vertex_attribute *attribute = &draw->attributes[index];
		struct metal_attribute *entry = &table.entries[index];
		__unsafe_unretained MetalBuffer *record = attributes->records[index];

		entry->format = attribute->format;
		if (!record)
		{
			/* a constant (draw_attributes) */
			entry->stream = GPU_STREAM_CONSTANT;
			memcpy(table.constants[index], draw->constant_values[index], sizeof(table.constants[index]));
			if (metal_state_object(&state_cache, METAL_STATE_ATTRIBUTE_BUFFER + index, (__bridge void *)empty_buffer, 0))
				[encoder setVertexBuffer:empty_buffer offset:0 atIndex:VERTEX_STREAM_BINDING + index];
			continue;
		}
		entry->stream = attribute->stream;
		entry->offset = draw->streams[attribute->stream].offset + attribute->offset;
		entry->stride = draw->streams[attribute->stream].stride ? draw->streams[attribute->stream].stride :
			attribute_size(attribute->format);
		/* use_buffer whether or not the binding is skipped: renaming reads it */
		use_buffer(record);
		if (metal_state_object(&state_cache, METAL_STATE_ATTRIBUTE_BUFFER + index, (__bridge void *)record->buffer, 0))
			[encoder setVertexBuffer:record->buffer offset:0 atIndex:VERTEX_STREAM_BINDING + index];
	}
	[encoder setVertexBytes:&table length:sizeof(table) atIndex:2];
	metal_state_always(&state_cache);
}

/* each stage's last sampler state, storage eligibility and sampler:
consecutive draws mostly sample the same way. Eligibility can change with
the bound texture while the guest state stays the same. The samplers
dictionary keeps every sampler for good, so these needn't retain them. */
static struct
{
	struct gpu_sampler_state state;
	uint32_t zero_border;
	__unsafe_unretained id<MTLSamplerState> sampler;
} stage_samplers[GPU_STAGE_COUNT];

/* soft particle edges (host_soft_depth_prepare): the scene's view distances, bound to every draw while a view's
transparent geometry is drawn; only shaders with soft edges read them (nv2a_msl.c) */
static struct
{
	id<MTLComputePipelineState> linearize;
	id<MTLTexture> distances, stencil_view;
	float parameters[4];
	BOOL active, tried, failed;
} soft;

/* flashlight shadow maps (display.flashlight_shadows; gpu_metal_light_map_bind): the map and its values,
bound to the draws whose shader reads them (texture and fragment buffer GPU_METAL_LIGHT_MAP_SLOT) while they last */
enum { GPU_METAL_LIGHT_MAP_SLOT = LIGHT_VISIBILITY_MAP_SLOT, GPU_METAL_LIGHT_MAP_FLOATS = 32 };
_Static_assert(GPU_METAL_LIGHT_MAP_FLOATS >= 4 * LIGHT_VISIBILITY_MAP_ROWS, "the light map values fit");
static struct
{
	id<MTLTexture> texture;
	float values[GPU_METAL_LIGHT_MAP_FLOATS];
	BOOL active;
} light_map;

static void bind_stages(const struct gpu_draw *draw, unsigned exact)
{
	int stage;
	/* a foveated eye's target read through its map (nv2a_msl.c's foveated
	sampler): the map's parameter data, and per stage its screen and
	physical sizes, then its allocated size */
	float foveation[GPU_STAGE_COUNT][2][4];
	id<MTLBuffer> foveation_map_data = nil;

	stages_rate_map = NO;
	memset(foveation, 0, sizeof(foveation));
	for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
	{
		const struct gpu_stage *packet = &draw->stages[stage];
		__unsafe_unretained MetalTexture *record = packet->type ? texture_record(packet->texture) : nil;
		__unsafe_unretained id<MTLTexture> texture = record ? record->texture : nil;
		__unsafe_unretained id<MTLSamplerState> sampler;
		BOOL zero_border = zero_border_eligible(packet, record);
		MTLSize screen, physical;

		if (texture && foveation_sizes(record, &screen, &physical))
		{
			foveation[stage][0][0] = (float)screen.width;
			foveation[stage][0][1] = (float)screen.height;
			foveation[stage][0][2] = (float)physical.width;
			foveation[stage][0][3] = (float)physical.height;
			foveation[stage][1][0] = (float)texture.width;
			foveation[stage][1][1] = (float)texture.height;
			foveation_map_data = foveation_parameters(record);
		}

		/* a stage with no texture, or one with no storage yet, samples black,
		as GL's texture 0 or an incomplete texture does */
		if (!texture)
			texture = empty_textures[packet->type <= GPU_TEXTURE_CUBE ? packet->type : 0];
		use_texture(record);
		/* a view of another texture's rectangle (gpu_metal_texture_copy_rects): that texture is what passes write,
		so the encoder declares it, for Metal to order the draw after them */
		if (record && record->view_parent && record->texture == texture)
			[encoder useResource:record->view_parent usage:MTLResourceUsageRead stages:MTLRenderStageFragment];
		if (metal_state_object(&state_cache, METAL_STATE_TEXTURE + stage, (__bridge void *)texture, 0))
			[encoder setFragmentTexture:texture atIndex:stage];
		if (!packet->type)
			sampler = empty_sampler;
		else if (stage_samplers[stage].sampler &&
			stage_samplers[stage].zero_border == (uint32_t)zero_border &&
			!memcmp(&stage_samplers[stage].state, &packet->sampler, sizeof(packet->sampler)))
			sampler = stage_samplers[stage].sampler;
		else
		{
			sampler = (__bridge id<MTLSamplerState>)sampler_state(&packet->sampler, NO, zero_border);
			stage_samplers[stage].state = packet->sampler;
			stage_samplers[stage].zero_border = zero_border;
			stage_samplers[stage].sampler = sampler;
		}
		if (metal_state_object(&state_cache, METAL_STATE_SAMPLER + stage, (__bridge void *)sampler, 0))
			[encoder setFragmentSamplerState:sampler atIndex:stage];
	}
	/* exact border colors (exact_borders): the white samplers and the colors,
	set on every such draw, which are few (the state cache doesn't track them) */
	if (exact)
	{
		float colors[GPU_STAGE_COUNT][4];

		memset(colors, 0, sizeof(colors));
		for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
		{
			uint32_t color = draw->stages[stage].sampler.border_color;

			if (!(exact & (1u << stage)))
				continue;
			[encoder setFragmentSamplerState:(__bridge id<MTLSamplerState>)sampler_state(&draw->stages[stage].sampler, YES, NO)
				atIndex:GPU_STAGE_COUNT + stage];
			metal_state_always(&state_cache);
			colors[stage][0] = (float)((color >> 16) & 0xff) / 255.0f;
			colors[stage][1] = (float)((color >> 8) & 0xff) / 255.0f;
			colors[stage][2] = (float)(color & 0xff) / 255.0f;
			colors[stage][3] = (float)(color >> 24) / 255.0f;
		}
		[encoder setFragmentBytes:colors length:sizeof(colors) atIndex:3];
		metal_state_always(&state_cache);
	}
	if (foveation_map_data)
	{
		/* set on every foveated draw (the state cache doesn't track them) */
		[encoder setFragmentBuffer:foveation_map_data offset:0 atIndex:1];
		stages_rate_map = YES;
		metal_state_always(&state_cache);
		[encoder setFragmentBytes:foveation length:sizeof(foveation) atIndex:2];
		metal_state_always(&state_cache);
	}
}

/* fans and loops, which Metal can't draw, as 32-bit indexed lists of the
original vertices, written straight into the frame's stream memory; returns
the vertex count, 0 if there's nothing to draw */
/* room for count 32-bit indices in the frame's stream memory: its chunk's
handle and offset, and where to write them */
static uint32_t *stream_indices(uint32_t count, gpu_buffer *buffer, uint32_t *offset)
{
	struct transient *memory = &encode_streams[frame_slot];
	MetalBuffer *record = transient_room(memory, count * (uint32_t)sizeof(uint32_t), 4);
	uint32_t *indices = (uint32_t *)((unsigned char *)record->buffer.contents + memory->offset);

	*offset = (uint32_t)memory->offset;
	*buffer = memory->chunks[memory->chunk];
	memory->offset += count * sizeof(uint32_t);
	return indices;
}

static uint32_t convert_primitive(const struct gpu_draw *draw, MTLPrimitiveType *type, gpu_buffer *buffer, uint32_t *offset)
{
	const uint16_t *source = NULL;
	uint32_t count = draw->count, converted, index, *indices;
	__unsafe_unretained MetalBuffer *record;

	if (draw->index_buffer)
	{
		__unsafe_unretained MetalBuffer *index_record = buffer_record(draw->index_buffer);

		if (!index_record || draw->index_offset + (uint64_t)count * 2 > index_record->buffer.length)
			return 0;
		source = (const uint16_t *)((const unsigned char *)index_record->buffer.contents + draw->index_offset);
	}
#define VERTEX(i) (source ? (uint32_t)source[i] : (uint32_t)(i))
	if (draw->primitive == GPU_PRIMITIVE_TRIANGLE_FAN)
	{
		if (count < 3)
			return 0;
		converted = (count - 2) * 3;
		indices = stream_indices(converted, buffer, offset);
		for (index = 0; index + 2 < count; index++)
		{
			indices[index * 3] = VERTEX(0);
			indices[index * 3 + 1] = VERTEX(index + 1);
			indices[index * 3 + 2] = VERTEX(index + 2);
		}
		*type = MTLPrimitiveTypeTriangle;
	}
	else
	{
		if (count < 2)
			return 0;
		converted = count + 1;
		indices = stream_indices(converted, buffer, offset);
		for (index = 0; index < count; index++)
			indices[index] = VERTEX(index);
		indices[count] = VERTEX(0);
		*type = MTLPrimitiveTypeLineStrip;
	}
#undef VERTEX
	record = buffer_record(*buffer);
	use_buffer(record);
	return converted;
}

/* probe-region: traced-sections */
/* ---------- traced object shadows (display.traced_shadows; port/linux/game/traced_shadow_casters.c, d3d8_device.c)

Characters' and vehicles' shadows traced against their models instead of read from shadow maps, on GPUs with ray
tracing hardware (the Metal gate's TRACED_SHADOWS pass). The game sends records (traced_shadows_format.h) through
traced_shadows_data, in order with its draws:
- a model part once a map (rest vertices kept here, its triangles in a Metal buffer);
- a shadow's caster each frame: the parts under their node matrices. traced_shadows.h's cache says whether its
  acceleration structure is reused, updated in place or built; one that needs work is skinned here, straight into
  the frame's vertex buffer, and its build or refit waits for the next commit;
- a commit: every waiting build and refit, encoded in one encoder between render passes;
- the shadow the next traced draws apply, with its basis.
A draw whose pixel shader traces (MetalShader traced_shadow; nv2a_psh.c) binds its shadow's structure at fragment
buffer 6, the level's at 7 and the basis at 8, and is dropped when its shadow has no structure. Those draws go to
the traced term, a target of the front end's, which traced_shadows_resolve then multiplies into the scene.
Everything is encoded in the frame's own command buffer and nothing waits for the GPU. */
#include "traced_shadows.h"
#include "traced_resolve.h"

enum
{
	TRACED_VERTEX_BYTES = 1 << 22, /* a frame's skinned positions, to start with */
	TRACED_PENDING = TRACED_SHADOWS_SHADOWS,
};


static struct
{
	BOOL tried, programs_failed;
	uint32_t epoch;
	unsigned long frame;
	struct traced_caster_cache cache;
	/* parts, by the game's id */
	struct traced_shadows_vertex *part_vertices[TRACED_SHADOWS_PARTS];
	uint32_t part_vertex_count[TRACED_SHADOWS_PARTS], part_triangle_count[TRACED_SHADOWS_PARTS];
	/* each caster slot's structure: the size it was made with and the scratch a refit of it needs */
	uint64_t structure_size[TRACED_CASTER_SLOTS], refit_scratch[TRACED_CASTER_SLOTS];
	/* this frame's shadows: 0 none, else its caster slot + 1 */
	uint16_t shadow_slot[TRACED_SHADOWS_SHADOWS];
	/* and the light family each belongs to (traced_shadows_caster.family) */
	uint8_t shadow_family[TRACED_SHADOWS_SHADOWS];
	/* builds and refits waiting for a commit */
	uint32_t pending_count;
	uint16_t pending_slot[TRACED_PENDING];
	uint8_t pending_refit[TRACED_PENDING];
	uint64_t pending_scratch[TRACED_PENDING], pending_scratch_total;
	size_t vertices_used;
	BOOL world_pending;
	uint32_t world_triangles;
	/* the shadow being applied */
	uint32_t apply;
	float basis[TRACED_SHADOWS_BASIS_FLOATS];
	/* since the last log line */
	unsigned long log_casters, log_triangles, log_dropped;
	uint64_t structure_bytes;
} traced;
/* set from the encoder's thread when an allocation fails, read by traced_shadows_ready on the game's */
static atomic_int traced_failed;
/* (HALO_RT_GPU_LOG's blocks: resolves since the last frame start, and the pixels they covered) */
static _Atomic uint32_t traced_resolves_logged;
static _Atomic uint64_t traced_resolve_pixels_logged;
static __strong id<MTLBuffer> traced_part_indices[TRACED_SHADOWS_PARTS];
static __strong id<MTLAccelerationStructure> traced_structures[TRACED_CASTER_SLOTS];
static __strong MTLPrimitiveAccelerationStructureDescriptor *traced_pending_descriptors[TRACED_PENDING];
static __strong id<MTLBuffer> traced_vertices[FRAMES];
static __strong id<MTLBuffer> traced_scratch[FRAMES];
static __strong id<MTLAccelerationStructure> traced_world;
static __strong MTLPrimitiveAccelerationStructureDescriptor *traced_world_descriptor;
/* a work texture at least width x height, kept between frames (made again only to grow) */
static id<MTLTexture> work_texture(id<MTLTexture> kept, MTLPixelFormat format, unsigned long width, unsigned long height)
{
	MTLTextureDescriptor *descriptor;

	if (kept && kept.width >= width && kept.height >= height && kept.pixelFormat == format)
		return kept;
	if (kept)
	{
		width = MAX(width, kept.width);
		height = MAX(height, kept.height);
	}
	descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format width:width height:height mipmapped:NO];
	descriptor.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
	descriptor.storageMode = MTLStorageModePrivate;
	return [device newTextureWithDescriptor:descriptor];
}

/* a compute pass over width x height in 8 x 8 threadgroups */
static void compute_dispatch(id<MTLComputeCommandEncoder> compute, id<MTLComputePipelineState> pipeline,
	unsigned long width, unsigned long height)
{
	[compute setComputePipelineState:pipeline];
	metal_dispatch_grid(compute, MTLSizeMake(width, height, 1), MTLSizeMake(8, 8, 1));
}

/* the composite's pipelines (replace for the debug views, multiply for the term), one pair for each scene color
format they have drawn into (display.scene_precision moves the scene off BGRA8): traced_composite_pipeline */
static __strong NSMutableDictionary<NSNumber *, id<MTLRenderPipelineState>> *traced_composites;
static __strong id<MTLFunction> traced_vertex_function, traced_composite_function;
static __strong id<MTLComputePipelineState> traced_bounds_kernel, traced_radius_down, traced_radius_reach, traced_blur;
/* the filter's work textures (work_texture's kind: kept, made again only to grow): two of the covered rectangle and
two of half of it */
static __strong id<MTLTexture> traced_work[2], traced_half[2];
/* the darkened pixels' bounds the apply draws widen, and the rectangle traced_bounds makes of them (traced_resolve.h) */
static __strong id<MTLBuffer> traced_bounds_buffer, traced_rect_buffer;
static __strong id<MTLDepthStencilState> traced_level, traced_everything;

/* (the Metal gate's row holds the floor and the reason; any_gpu is debug.traced_shadows_any_gpu, for measuring GPUs
that trace in software) */
static uint32_t gpu_metal_traced_shadows_ready(uint32_t any_gpu)
{
	if (atomic_load_explicit(&traced_failed, memory_order_relaxed))
		return 0;
	return metal_pass(METAL_PASS_TRACED_SHADOWS) || (any_gpu && metal_feature(METAL_FEATURE_RAYTRACING_RENDER)) ? 1 : 0;
}

/* debug.traced_shadows_refit: a moved caster's structure is updated in place; off, it is built again every frame
(for measuring what refitting saves) */
static int traced_refit_allowed(void)
{
	static int flag = -1;

	if (flag < 0)
	{

		flag = host_config_boolean("debug.traced_shadows_refit", 1);
	}
	return flag;
}

/* HALO_RT_CPU_BOUNDS in the app's environment: the filter and the composite cover everything the game's covers give,
not the darkened pixels' bounds (for measuring what the bounds save) */
static int traced_cpu_bounds(void)
{
	static int flag = -1;

	if (flag < 0)
		flag = host_development_getenv("HALO_RT_CPU_BOUNDS") != NULL;
	return flag;
}

static void traced_fail(const char *what)
{
	if (!atomic_exchange_explicit(&traced_failed, 1, memory_order_relaxed))
		platform_log("traced shadows: %s; shadows are drawn from their maps from the next frame", what);
}

/* a slot's structure goes (its caster left the cache, or another takes the slot) */
static void traced_structure_release(uint32_t slot)
{
	traced.structure_bytes -= MIN(traced.structure_bytes, traced.structure_size[slot]);
	traced_structures[slot] = nil;
	traced.structure_size[slot] = 0;
}

/* a build or refit that was not carried out: its slot is forgotten and its structure goes, so the caster is built
from nothing next time (traced_cache_forget) */
static void traced_forget(uint32_t slot)
{
	traced_cache_forget(&traced.cache, slot);
	traced_structure_release(slot);
}

static void traced_frame_check(void)
{
	if (traced.frame == frames)
		return;
	if (traced.log_casters && (frames % 600) == 0)
	{
		platform_log("traced shadows: frame %lu: %lu casters and %lu triangles updated in 600 frames (%u built, %u "
			"refitted, %u reused, %u refused, %u kept an older pose over the frame's budget), %lu draws dropped, %.1f MB of "
			"structures", frames, traced.log_casters, traced.log_triangles, traced.cache.builds, traced.cache.refits,
			traced.cache.reuses, traced.cache.refused, traced.cache.deferred,
			traced.log_dropped, (double)traced.structure_bytes / 1048576.0);
		traced.log_casters = traced.log_triangles = traced.log_dropped = 0;
		traced.cache.builds = traced.cache.refits = traced.cache.reuses = traced.cache.refused = 0;
		traced.cache.deferred = 0;
	}
	traced.frame = frames;
	memset(traced.shadow_slot, 0, sizeof(traced.shadow_slot));
	memset(traced.shadow_family, 0, sizeof(traced.shadow_family));
	/* (a frame's builds are committed before it ends; one that never was is dropped with its descriptors, and its slot
	is forgotten) */
	while (traced.pending_count)
	{
		traced.pending_count--;
		traced_pending_descriptors[traced.pending_count] = nil;
		traced_forget(traced.pending_slot[traced.pending_count]);
	}
	traced.pending_scratch_total = 0;
	traced.vertices_used = 0;
	traced.apply = TRACED_SHADOWS_SHADOWS;
	traced_cache_frame(&traced.cache, frames);
	{
		uint32_t looked = 0, slot;

		while (traced_cache_sweep(&traced.cache, &looked, &slot))
			traced_structure_release(slot);
	}
}

static void traced_part(uint32_t id, const void *bytes, uint32_t size)
{
	const struct traced_shadows_part *part;
	const struct traced_shadows_vertex *vertices;
	const uint16_t *triangles;
	struct traced_shadows_vertex *kept;

	if (id >= TRACED_SHADOWS_PARTS || !traced_part_read(bytes, size, &part, &vertices, &triangles) ||
		part->epoch != traced.epoch)
		return;
	kept = malloc((size_t)part->vertex_count * sizeof(*kept));
	if (!kept)
		return;
	memcpy(kept, vertices, (size_t)part->vertex_count * sizeof(*kept));
	free(traced.part_vertices[id]);
	traced.part_vertices[id] = kept;
	traced.part_vertex_count[id] = part->vertex_count;
	traced.part_triangle_count[id] = part->triangle_count;
	traced_part_indices[id] = [device newBufferWithBytes:triangles length:(NSUInteger)part->triangle_count * 3 * sizeof(uint16_t)
		options:MTLResourceStorageModeShared];
	if (!traced_part_indices[id])
		traced.part_triangle_count[id] = 0;
}

/* room for size more bytes of skinned positions in the frame's vertex buffer; a buffer outgrown mid-frame stays with
the descriptors that already name it */
static float *traced_vertex_room(size_t size, size_t *offset)
{
	id<MTLBuffer> buffer = traced_vertices[frame_slot];

	if (!buffer || traced.vertices_used + size > buffer.length)
	{
		size_t length = MAX((size_t)TRACED_VERTEX_BYTES, (buffer ? (size_t)buffer.length : 0) * 2);

		while (length < size)
			length *= 2;
		buffer = [device newBufferWithLength:length options:MTLResourceStorageModeShared];
		if (!buffer)
			return NULL;
		traced_vertices[frame_slot] = buffer;
		traced.vertices_used = 0;
	}
	*offset = traced.vertices_used;
	traced.vertices_used += (size + 15) & ~(size_t)15;
	return (float *)((uint8_t *)buffer.contents + *offset);
}

static void traced_caster(uint32_t shadow, const void *bytes, uint32_t size)
{
	const struct traced_shadows_caster *caster;
	const uint32_t *shape;
	const float *pose;
	uint32_t model, at = 0, triangles = 0, vertices = 0, slot = 0;
	int released = 0;
	enum traced_decision decision;

	if (shadow >= TRACED_SHADOWS_SHADOWS || !traced_caster_read(bytes, size, &caster, &shape, &pose) ||
		caster->epoch != traced.epoch)
		return;
	traced.shadow_family[shadow] = caster->family >= TRACED_SHADOWS_FAMILY_FIRST && caster->family <= TRACED_SHADOWS_FAMILY_LAST
		? (uint8_t)caster->family : 0;
	/* every part is one the map defined */
	for (model = 0; model < caster->model_count; model++)
	{
		uint32_t part_count = shape[at + 1], part;

		for (part = 0; part < part_count; part++)
		{
			uint32_t id = shape[at + 2 + part];

			if (id >= TRACED_SHADOWS_PARTS || !traced.part_triangle_count[id])
				return;
			triangles += traced.part_triangle_count[id];
			vertices += traced.part_vertex_count[id];
		}
		at += 2 + part_count;
	}
	if (!triangles)
		return;
	decision = traced_cache_decide(&traced.cache, caster->object, shape, caster->shape_size, pose, caster->pose_size,
		triangles, traced_refit_allowed(), &slot, &released);
	if (released)
		traced_structure_release(slot);
	if (decision == TRACED_REFUSED)
		return;
	if (decision == TRACED_REUSE)
	{
		/* (its structure, or the build of it that waits for this frame's commit) */
		if (traced.structure_size[slot])
			traced.shadow_slot[shadow] = (uint16_t)(slot + 1);
		return;
	}
	@autoreleasepool
	{
		NSMutableArray<MTLAccelerationStructureGeometryDescriptor *> *geometries = [NSMutableArray array];
		MTLPrimitiveAccelerationStructureDescriptor *descriptor = [MTLPrimitiveAccelerationStructureDescriptor descriptor];
		size_t offset = 0;
		float *positions = traced_vertex_room((size_t)vertices * 3 * sizeof(float), &offset);
		id<MTLBuffer> buffer = traced_vertices[frame_slot];
		const float *matrices = pose;
		BOOL refit = decision == TRACED_REFIT && traced_structures[slot] && traced.structure_size[slot];

		if (!positions || traced.pending_count >= TRACED_PENDING)
		{
			traced_forget(slot);
			return;
		}
		for (model = 0, at = 0; model < caster->model_count; model++)
		{
			uint32_t node_count = shape[at], part_count = shape[at + 1], part;

			for (part = 0; part < part_count; part++)
			{
				uint32_t id = shape[at + 2 + part];
				MTLAccelerationStructureTriangleGeometryDescriptor *geometry =
					[MTLAccelerationStructureTriangleGeometryDescriptor descriptor];

				traced_skin(traced.part_vertices[id], traced.part_vertex_count[id], matrices, node_count, positions);
				geometry.vertexBuffer = buffer;
				geometry.vertexBufferOffset = offset;
				geometry.vertexStride = 3 * sizeof(float);
				geometry.vertexFormat = MTLAttributeFormatFloat3;
				geometry.indexBuffer = traced_part_indices[id];
				geometry.indexType = MTLIndexTypeUInt16;
				geometry.triangleCount = traced.part_triangle_count[id];
				geometry.opaque = YES;
				[geometries addObject:geometry];
				positions += (size_t)traced.part_vertex_count[id] * 3;
				offset += (size_t)traced.part_vertex_count[id] * 3 * sizeof(float);
			}
			matrices += (size_t)node_count * TRACED_SHADOWS_NODE_FLOATS;
			at += 2 + part_count;
		}
		descriptor.geometryDescriptors = geometries;
		descriptor.usage = MTLAccelerationStructureUsageRefit | MTLAccelerationStructureUsagePreferFastBuild;
		if (!refit)
		{
			MTLAccelerationStructureSizes sizes = [device accelerationStructureSizesWithDescriptor:descriptor];

			if (!traced_structures[slot] || traced.structure_size[slot] < sizes.accelerationStructureSize)
			{
				traced.structure_bytes -= MIN(traced.structure_bytes, traced.structure_size[slot]);
				traced_structures[slot] = [device newAccelerationStructureWithSize:sizes.accelerationStructureSize];
				traced.structure_size[slot] = traced_structures[slot] ? sizes.accelerationStructureSize : 0;
				traced.structure_bytes += traced.structure_size[slot];
			}
			if (!traced_structures[slot])
			{
				traced_forget(slot);
				traced_fail("an acceleration structure could not be allocated");
				return;
			}
			traced.refit_scratch[slot] = sizes.refitScratchBufferSize;
			traced.pending_scratch[traced.pending_count] = sizes.buildScratchBufferSize;
		}
		else
			traced.pending_scratch[traced.pending_count] = traced.refit_scratch[slot];
		traced.pending_scratch[traced.pending_count] = (traced.pending_scratch[traced.pending_count] + 255) & ~(uint64_t)255;
		traced.pending_scratch_total += traced.pending_scratch[traced.pending_count];
		traced.pending_slot[traced.pending_count] = (uint16_t)slot;
		traced.pending_refit[traced.pending_count] = refit;
		traced_pending_descriptors[traced.pending_count++] = descriptor;
		traced.shadow_slot[shadow] = (uint16_t)(slot + 1);
		traced.log_casters++;
		traced.log_triangles += triangles;
	}
}

static void traced_world_take(const void *bytes, uint32_t size)
{
	const struct traced_shadows_world *world = bytes;

	if (!bytes || size < sizeof(*world) || world->epoch != traced.epoch || !world->triangle_count ||
		(uint64_t)sizeof(*world) + (uint64_t)world->triangle_count * 9 * sizeof(float) != size)
		return;
	@autoreleasepool
	{
		MTLAccelerationStructureTriangleGeometryDescriptor *geometry =
			[MTLAccelerationStructureTriangleGeometryDescriptor descriptor];
		MTLAccelerationStructureSizes sizes;

		geometry.vertexBuffer = [device newBufferWithBytes:world + 1 length:(NSUInteger)world->triangle_count * 9 * sizeof(float)
			options:MTLResourceStorageModeShared];
		geometry.vertexStride = 3 * sizeof(float);
		geometry.vertexFormat = MTLAttributeFormatFloat3;
		geometry.triangleCount = world->triangle_count;
		geometry.opaque = YES;
		traced_world_descriptor = [MTLPrimitiveAccelerationStructureDescriptor descriptor];
		traced_world_descriptor.geometryDescriptors = @[ geometry ];
		sizes = [device accelerationStructureSizesWithDescriptor:traced_world_descriptor];
		traced_world = geometry.vertexBuffer ? [device newAccelerationStructureWithSize:sizes.accelerationStructureSize] : nil;
		traced.world_pending = traced_world != nil;
		traced.world_triangles = world->triangle_count;
		if (!traced_world)
			traced_world_descriptor = nil;
		platform_log("traced shadows: the level's structure, %u triangles, %.1f MB", world->triangle_count,
			(double)sizes.accelerationStructureSize / 1048576.0);
	}
}

/* every build and refit that waits, in one encoder between passes, each with its own range of the scratch buffer
(they may run at the same time). The level's structure is built once, with scratch of its own */
static void traced_commit(void)
{
	if (!traced.pending_count && !traced.world_pending)
		return;
	@autoreleasepool
	{
		id<MTLAccelerationStructureCommandEncoder> build;
		id<MTLBuffer> scratch = traced_scratch[frame_slot], world_scratch = nil;
		uint64_t offset = 0;
		uint32_t index;

		/* (a refit may need no scratch at all: then the total is 0 and there is nothing to allocate) */
		if (!traced.pending_scratch_total)
			scratch = nil;
		else if (!scratch || scratch.length < traced.pending_scratch_total)
		{
			scratch = [device newBufferWithLength:(NSUInteger)traced.pending_scratch_total * 2
				options:MTLResourceStorageModePrivate];
			traced_scratch[frame_slot] = scratch;
		}
		if (traced.world_pending)
			world_scratch = [device newBufferWithLength:
				[device accelerationStructureSizesWithDescriptor:traced_world_descriptor].buildScratchBufferSize
				options:MTLResourceStorageModePrivate];
		if ((traced.pending_scratch_total && !scratch) || (traced.world_pending && !world_scratch))
		{
			traced_fail("a scratch buffer could not be allocated");
			for (index = 0; index < traced.pending_count; index++)
			{
				/* (not built: no shadow from it, and its slot is made again next time) */
				traced_forget(traced.pending_slot[index]);
				traced_pending_descriptors[index] = nil;
			}
			traced.pending_count = 0;
			traced.pending_scratch_total = 0;
			traced.world_pending = NO;
			traced_world = nil;
			return;
		}
		pass_end();
		build = [command_buffer() accelerationStructureCommandEncoder];
		for (index = 0; index < traced.pending_count; index++)
		{
			id<MTLAccelerationStructure> structure = traced_structures[traced.pending_slot[index]];

			if (traced.pending_refit[index])
				[build refitAccelerationStructure:structure descriptor:traced_pending_descriptors[index] destination:nil
					scratchBuffer:traced.pending_scratch[index] ? scratch : nil scratchBufferOffset:(NSUInteger)offset];
			else
				[build buildAccelerationStructure:structure descriptor:traced_pending_descriptors[index]
					scratchBuffer:scratch scratchBufferOffset:(NSUInteger)offset];
			offset += traced.pending_scratch[index];
			traced_pending_descriptors[index] = nil;
		}
		if (traced.world_pending)
		{
			[build buildAccelerationStructure:traced_world descriptor:traced_world_descriptor scratchBuffer:world_scratch
				scratchBufferOffset:0];
			/* (the structure holds its triangles: the descriptor and its vertex buffer go) */
			traced_world_descriptor = nil;
			traced.world_pending = NO;
		}
		[build endEncoding];
		if (pass_log)
			[pass_log appendFormat:@"\n  traced shadows: %u structures built or refitted", traced.pending_count];
		traced.pending_count = 0;
		traced.pending_scratch_total = 0;
	}
}

/* ---------- dynamic lights that walls and characters block (debug.traced_light_blocking; traced_shadow_casters.c's
traced_light_begin, nv2a_psh.c's traced light block)

The level's diffuse light pass draws each dynamic light's surfaces once more; with this on, those draws trace a ray
from each lit point to the light. What blocks it is one instance structure a frame: the level's structure (mask 2)
and every caster structure this frame's shadows built (mask 1, identity transforms: their triangles are skinned
into world space). It is made at the frame's first traced light draw, after every waiting build and refit is
encoded, and made again when more casters were committed since. A caster's structure is taken afresh each time
(a slot's structure is replaced when its caster grows). */
static struct
{
	struct traced_shadows_light light;
	unsigned long frame;      /* the frame the instances were made in */
	uint64_t made_with;       /* the casters they hold and their families (traced_light_casters) */
	uint32_t count;           /* their instances, the level's included */
	unsigned long draws, builds, skipped; /* since the last log line */
	int ab;                   /* HALO_RT_LIGHT_AB: every second block of 300 frames skips the rays (cost runs) */
} traced_lights = { .frame = (unsigned long)-1, .ab = -1 };
static __strong id<MTLAccelerationStructure> traced_light_instances[FRAMES];
static __strong id<MTLBuffer> traced_light_descriptors[FRAMES], traced_light_scratch[FRAMES];
static __strong NSMutableArray<id<MTLAccelerationStructure>> *traced_light_members[FRAMES];
/* the rate map a lit pass binds when it has none of its own (the shader declares it but does not read it there) */
static __strong id<MTLBuffer> traced_light_rate_stand_in;

/* Everything tracing made goes, and records of other epochs are refused until the game starts a new one: at a map's
unload (the game's TRACED_SHADOWS_RESET, epoch its new one) and when the frame decision turns tracing off
(d3d8_device.c's traced_shadows_release, epoch TRACED_SHADOWS_NO_EPOCH), after a failure as well. The class this is
the one path for: memory tracing made that stays for the session once tracing stops. The programs and pipeline
states stay (made once, not per map). tools/test_traced_shadows.py checks every resource of this section is
released here. */
static void traced_release(uint32_t epoch)
{
	uint32_t index;

	for (index = 0; index < TRACED_SHADOWS_PARTS; index++)
	{
		free(traced.part_vertices[index]);
		traced.part_vertices[index] = NULL;
		traced.part_vertex_count[index] = traced.part_triangle_count[index] = 0;
		traced_part_indices[index] = nil;
	}
	for (index = 0; index < TRACED_CASTER_SLOTS; index++)
		traced_structures[index] = nil;
	for (index = 0; index < TRACED_PENDING; index++)
		traced_pending_descriptors[index] = nil;
	for (index = 0; index < FRAMES; index++)
	{
		traced_vertices[index] = nil;
		traced_scratch[index] = nil;
		traced_light_instances[index] = nil;
		traced_light_descriptors[index] = nil;
		traced_light_scratch[index] = nil;
		traced_light_members[index] = nil;
	}
	for (index = 0; index < 2; index++)
	{
		traced_work[index] = nil;
		traced_half[index] = nil;
	}
	traced_bounds_buffer = nil;
	traced_rect_buffer = nil;
	traced_light_rate_stand_in = nil;
	traced_world = nil;
	traced_world_descriptor = nil;
	traced.pending_count = 0;
	traced.pending_scratch_total = 0;
	traced.vertices_used = 0;
	traced.world_pending = NO;
	traced.world_triangles = 0;
	traced.apply = TRACED_SHADOWS_SHADOWS;
	memset(traced.shadow_slot, 0, sizeof(traced.shadow_slot));
	memset(traced.shadow_family, 0, sizeof(traced.shadow_family));
	memset(traced.structure_size, 0, sizeof(traced.structure_size));
	memset(traced.refit_scratch, 0, sizeof(traced.refit_scratch));
	traced_cache_reset(&traced.cache);
	traced.structure_bytes = 0;
	traced_lights.frame = (unsigned long)-1;
	traced_lights.made_with = 0;
	traced_lights.count = 0;
	traced.epoch = epoch;
}

static void traced_light_take(const void *bytes, uint32_t size)
{
	if (bytes && size == sizeof(traced_lights.light))
		memcpy(&traced_lights.light, bytes, sizeof(traced_lights.light));
}

/* what the blockers' instance structure holds: each caster's shadow, structure and family. A window (or a second
eye) with the same casters reuses the structure; one whose set differs, even at the same count, rebuilds it */
static uint64_t traced_light_casters(void)
{
	uint64_t hash = 14695981039346656037ull;
	uint32_t shadow;

	for (shadow = 0; shadow < TRACED_SHADOWS_SHADOWS; shadow++)
	{
		if (traced.shadow_slot[shadow] && traced_structures[traced.shadow_slot[shadow] - 1])
		{
			uint64_t member = ((uint64_t)shadow << 40) ^ ((uint64_t)traced.shadow_slot[shadow] << 8) ^
				traced.shadow_family[shadow];
			hash = (hash ^ member) * 1099511628211ull;
		}
	}
	return hash;
}

/* the blockers' instance structure, made in the frame's command buffer between passes. NO: the light is drawn as
the game draws it */
static BOOL traced_light_ready(void)
{
	uint32_t shadow;
	uint64_t casters;

	if (atomic_load(&traced_failed) || !traced_world)
	{
		traced_lights.skipped++;
		return NO;
	}
	traced_frame_check();
	/* (every waiting build and refit first, in this command buffer) */
	traced_commit();
	if (frames != traced_lights.frame && (frames % 600) == 0 && traced_lights.frame != (unsigned long)-1)
	{
		platform_log("traced lights: frame %lu: %lu traced light draws, %lu instance builds, %lu draws left untraced "
			"since the last line", frames, traced_lights.draws, traced_lights.builds, traced_lights.skipped);
		traced_lights.draws = traced_lights.builds = traced_lights.skipped = 0;
	}
	casters = traced_light_casters();
	if (frames != traced_lights.frame || casters != traced_lights.made_with || !traced_light_instances[frame_slot])
	{
		@autoreleasepool
		{
			NSMutableArray<id<MTLAccelerationStructure>> *members = [NSMutableArray arrayWithObject:traced_world];
			static uint32_t masks[TRACED_SHADOWS_SHADOWS + 1];
			MTLInstanceAccelerationStructureDescriptor *descriptor = [MTLInstanceAccelerationStructureDescriptor descriptor];
			MTLAccelerationStructureInstanceDescriptor *instances;
			MTLAccelerationStructureSizes sizes;
			id<MTLAccelerationStructureCommandEncoder> build;
			uint32_t index;

			for (shadow = 0; shadow < TRACED_SHADOWS_SHADOWS; shadow++)
			{
				if (traced.shadow_slot[shadow] && traced_structures[traced.shadow_slot[shadow] - 1])
				{
					/* (a caster of a light family takes that family's bit: its own lights' rays leave it out) */
					masks[members.count] = traced.shadow_family[shadow] ? 1u << traced.shadow_family[shadow]
						: (uint32_t)TRACED_SHADOWS_MASK_NO_FAMILY;
					[members addObject:traced_structures[traced.shadow_slot[shadow] - 1]];
				}
			}
			if (!traced_light_descriptors[frame_slot] ||
				traced_light_descriptors[frame_slot].length < members.count * sizeof(*instances))
				traced_light_descriptors[frame_slot] = [device newBufferWithLength:
					(members.count + 64) * sizeof(*instances) options:MTLResourceStorageModeShared];
			if (!traced_light_descriptors[frame_slot])
			{
				traced_fail("the traced lights' instance list could not be allocated");
				return NO;
			}
			instances = (MTLAccelerationStructureInstanceDescriptor *)traced_light_descriptors[frame_slot].contents;
			for (index = 0; index < members.count; index++)
			{
				memset(&instances[index], 0, sizeof(instances[index]));
				instances[index].transformationMatrix.columns[0] = (MTLPackedFloat3){ 1.0f, 0.0f, 0.0f };
				instances[index].transformationMatrix.columns[1] = (MTLPackedFloat3){ 0.0f, 1.0f, 0.0f };
				instances[index].transformationMatrix.columns[2] = (MTLPackedFloat3){ 0.0f, 0.0f, 1.0f };
				instances[index].options = MTLAccelerationStructureInstanceOptionOpaque;
				instances[index].mask = index ? masks[index] : (uint32_t)TRACED_SHADOWS_MASK_LEVEL;
				instances[index].accelerationStructureIndex = index;
			}
			descriptor.instancedAccelerationStructures = members;
			descriptor.instanceCount = members.count;
			descriptor.instanceDescriptorBuffer = traced_light_descriptors[frame_slot];
			descriptor.usage = MTLAccelerationStructureUsagePreferFastBuild;
			sizes = [device accelerationStructureSizesWithDescriptor:descriptor];
			if (!traced_light_instances[frame_slot] ||
				traced_light_instances[frame_slot].size < sizes.accelerationStructureSize)
				traced_light_instances[frame_slot] =
					[device newAccelerationStructureWithSize:sizes.accelerationStructureSize * 2];
			if (!traced_light_scratch[frame_slot] || traced_light_scratch[frame_slot].length < sizes.buildScratchBufferSize)
				traced_light_scratch[frame_slot] = [device newBufferWithLength:sizes.buildScratchBufferSize * 2 + 256
					options:MTLResourceStorageModePrivate];
			if (!traced_light_instances[frame_slot] || !traced_light_scratch[frame_slot])
			{
				traced_fail("the traced lights' instance structure could not be allocated");
				return NO;
			}
			pass_end();
			build = [command_buffer() accelerationStructureCommandEncoder];
			[build buildAccelerationStructure:traced_light_instances[frame_slot] descriptor:descriptor
				scratchBuffer:traced_light_scratch[frame_slot] scratchBufferOffset:0];
			[build endEncoding];
			traced_light_members[frame_slot] = members;
			traced_lights.frame = frames;
			traced_lights.made_with = casters;
			traced_lights.count = (uint32_t)members.count;
			traced_lights.builds++;
		}
	}
	traced_lights.draws++;
	return YES;
}

static void traced_light_bind(void)
{
	struct traced_shadows_light light = traced_lights.light;

	if (traced_lights.ab < 0)
		traced_lights.ab = host_development_getenv("HALO_RT_LIGHT_AB") != NULL;
	light.skip = traced_lights.ab && ((frames / 300) & 1) ? 1.0f : 0.0f;
	/* (the pass's rate map, for a lit point rebuilt from depth on a foveated pass; a stand-in on any other, which
	the shader declares but does not read) */
	light.foveated = pass_rate_map_data ? 1.0f : 0.0f;
	if (!stages_rate_map)
	{
		if (!pass_rate_map_data && !traced_light_rate_stand_in)
			traced_light_rate_stand_in = [device newBufferWithLength:256 options:MTLResourceStorageModeShared];
		[encoder setFragmentBuffer:pass_rate_map_data ? pass_rate_map_data : traced_light_rate_stand_in offset:0
			atIndex:1];
		metal_state_always(&state_cache);
	}
	/* (an instance structure's members are not bound with it: each is made resident for the fragment stage) */
	for (id<MTLAccelerationStructure> member in traced_light_members[frame_slot])
		[encoder useResource:member usage:MTLResourceUsageRead stages:MTLRenderStageFragment];
	[encoder setFragmentAccelerationStructure:traced_light_instances[frame_slot] atBufferIndex:6];
	metal_state_always(&state_cache);
	[encoder setFragmentAccelerationStructure:traced_world atBufferIndex:7];
	metal_state_always(&state_cache);
	[encoder setFragmentBytes:&light length:sizeof(light) atIndex:8];
	metal_state_always(&state_cache);
}

static void gpu_metal_traced_shadows_data(uint32_t kind, uint32_t id, const void *bytes, uint32_t size)
{
	/* (a release is carried out after a failure too: it is what gives the failed feature's memory back) */
	if (kind == TRACED_SHADOWS_RESET)
	{
		traced_release(id);
		return;
	}
	if (!gpu_metal_traced_shadows_ready(1))
		return;
	traced_frame_check();
	switch (kind)
	{
	case TRACED_SHADOWS_PART:
		traced_part(id, bytes, size);
		break;
	case TRACED_SHADOWS_CASTER:
		traced_caster(id, bytes, size);
		break;
	case TRACED_SHADOWS_WORLD:
		traced_world_take(bytes, size);
		break;
	case TRACED_SHADOWS_COMMIT:
		traced_commit();
		break;
	case TRACED_SHADOWS_APPLY:
		if (bytes && size == sizeof(traced.basis))
		{
			traced.apply = id;
			memcpy(traced.basis, bytes, sizeof(traced.basis));
		}
		break;
	case TRACED_SHADOWS_LIGHT:
		traced_light_take(bytes, size);
		break;
	default:
		break;
	}
}

/* a traced draw's shadow has a structure to trace; its builds are encoded first, between passes (call before the
draw's pass begins). NO: the draw is dropped */
static BOOL traced_draw_ready(void)
{
	traced_frame_check();
	if (traced.apply >= TRACED_SHADOWS_SHADOWS || !traced.shadow_slot[traced.apply] ||
		!traced_structures[traced.shadow_slot[traced.apply] - 1])
	{
		traced.log_dropped++;
		return NO;
	}
	if (!traced_bounds_buffer)
	{
		traced_bounds_buffer = [device newBufferWithLength:TRACED_BOUNDS_BYTES options:MTLResourceStorageModeShared];
		traced_rect_buffer = [device newBufferWithLength:TRACED_RECT_BYTES options:MTLResourceStorageModePrivate];
		if (!traced_bounds_buffer || !traced_rect_buffer)
		{
			traced_bounds_buffer = traced_rect_buffer = nil;
			traced_fail("the darkened bounds' buffers could not be allocated");
			traced.log_dropped++;
			return NO;
		}
		traced_bounds_clear(traced_bounds_buffer);
	}
	traced_commit();
	return YES;
}

static void traced_draw_bind(void)
{
	id<MTLAccelerationStructure> caster = traced_structures[traced.shadow_slot[traced.apply] - 1];
	float basis[TRACED_SHADOWS_BASIS_FLOATS];

	memcpy(basis, traced.basis, sizeof(basis));
	/* (without the level's structure the shader never traces buffer 7: the caster stands in) */
	if (!traced_world)
		basis[15] = 0.0f;
	[encoder setFragmentAccelerationStructure:caster atBufferIndex:6];
	metal_state_always(&state_cache);
	[encoder setFragmentAccelerationStructure:traced_world ? traced_world : caster atBufferIndex:7];
	metal_state_always(&state_cache);
	[encoder setFragmentBytes:basis length:sizeof(basis) atIndex:8];
	metal_state_always(&state_cache);
	[encoder setFragmentBuffer:traced_bounds_buffer offset:0 atIndex:9];
	metal_state_always(&state_cache);
}

static BOOL traced_programs(void)
{
	NSError *error = nil;
	id<MTLLibrary> library;
	MTLRenderPipelineDescriptor *pipeline;
	MTLDepthStencilDescriptor *state;

	if (traced.tried)
		return !traced.programs_failed;
	traced.tried = YES;
	traced.programs_failed = YES;
	library = metal_compile_library(device, traced_resolve_source, nil, "traced-resolve", &error);
	if (!library)
	{
		platform_log("traced shadows: the resolve's shaders do not compile: %s", error.localizedDescription.UTF8String);
		return NO;
	}
	traced_vertex_function = [library newFunctionWithName:@"traced_vertex"];
	traced_composite_function = [library newFunctionWithName:@"traced_composite"];
	traced_radius_down = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"traced_radius_down"], "traced-resolve", &error);
	traced_radius_reach = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"traced_radius_reach"], "traced-resolve", &error);
	traced_blur = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"traced_blur"], "traced-resolve", &error);
	traced_bounds_kernel = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"traced_bounds"], "traced-resolve", &error);
	if (!traced_vertex_function || !traced_composite_function || !traced_radius_down || !traced_radius_reach ||
		!traced_blur || !traced_bounds_kernel)
	{
		platform_log("traced shadows: the resolve's pipeline cannot be made: %s",
			error ? error.localizedDescription.UTF8String : "?");
		return NO;
	}
	state = [MTLDepthStencilDescriptor new];
	state.depthCompareFunction = MTLCompareFunctionAlways;
	state.depthWriteEnabled = NO;
	traced_everything = [device newDepthStencilStateWithDescriptor:state];
	/* the level's pixels, as the ambient occlusion pass tests them */
	traced_level = level_stencil_state(device, state, HALO_STENCIL_LEVEL_ONLY_READ);
	traced.programs_failed = NO;
	return YES;
}

/* the composite's pipeline for a scene color format: multiplying the term in, or replacing (view) for the debug
views; nil if Metal refuses it */
static id<MTLRenderPipelineState> traced_composite_pipeline(MTLPixelFormat format, BOOL view)
{
	NSNumber *key = @(((uint64_t)format << 1) | (view ? 1u : 0u));
	id<MTLRenderPipelineState> made = traced_composites[key];
	MTLRenderPipelineDescriptor *pipeline;
	NSError *error = nil;

	if (made)
		return made;
	pipeline = [MTLRenderPipelineDescriptor new];
	pipeline.vertexFunction = traced_vertex_function;
	pipeline.fragmentFunction = traced_composite_function;
	pipeline.colorAttachments[0].pixelFormat = format;
	pipeline.colorAttachments[0].writeMask = MTLColorWriteMaskRed | MTLColorWriteMaskGreen | MTLColorWriteMaskBlue;
	pipeline.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	pipeline.stencilAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	if (!view)
	{
		pipeline.colorAttachments[0].blendingEnabled = YES;
		pipeline.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
		pipeline.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorZero;
		pipeline.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorSourceColor;
		pipeline.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
		pipeline.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorZero;
		pipeline.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorOne;
	}
	made = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "traced-resolve", &error);
	if (!made)
	{
		platform_log("traced shadows: the resolve's pipeline for %s cannot be made: %s", pixel_format_name(format),
			error ? error.localizedDescription.UTF8String : "?");
		return nil;
	}
	if (!traced_composites)
		traced_composites = [NSMutableDictionary dictionary];
	traced_composites[key] = made;
	return made;
}

/* The traced term (the front end's target, which the shadows' apply draws went to: the product of their darkening
in its color) multiplied into the scene's color over the level's pixels, as the first draw of the scene's pass,
loaded again. values are traced_shadows_format.h's */
static void gpu_metal_traced_shadows_resolve(gpu_texture color, gpu_texture depth, gpu_texture term, const float *values,
	uint32_t count)
{
	@autoreleasepool
	{
		MetalTexture *color_record = texture_record(color), *depth_record = texture_record(depth);
		MetalTexture *term_record = texture_record(term);
		struct { uint32_t ox, oy, w, h, view, shifted, pad0, pad1; } c;
		float size[2];
		BOOL filter;
		id<MTLTexture> shown;
		id<MTLRenderPipelineState> composite;
		struct gpu_rect rect;
		MTLScissorRect window, covered;
		unsigned long width, height;
		int view;

		if (count < TRACED_SHADOWS_RESOLVE_FLOATS || !values || !color_record || !color_record->texture || !depth_record ||
			!depth_record->texture || color_record->samples || depth_record->samples)
			return;
		/* the pass break alone (debug.traced_shadows_break_only): the scene's pass ends and begins again */
		if (values[TRACED_SHADOWS_RESOLVE_BREAK_ONLY] != 0.0f)
		{
			pass_end();
			(void)pass_begin(color, depth, NULL);
			return;
		}
		if (!term_record || !term_record->texture || (color_record->description.format != GPU_FORMAT_BGRA8 &&
			!gpu_format_scene_role(color_record->description.format)) ||
			term_record->description.format != GPU_FORMAT_BGRA8 || term_record->samples ||
			depth_record->description.format != GPU_FORMAT_DEPTH_STENCIL || foveation_map(color_record) ||
			foveation_map(depth_record) || term_record->texture.width != color_record->texture.width ||
			term_record->texture.height != color_record->texture.height || !traced_programs())
		{
			traced_fail("the resolve's targets or programs are not usable");
			return;
		}
		composite = traced_composite_pipeline(color_record->texture.pixelFormat,
			values[TRACED_SHADOWS_RESOLVE_VIEW] != 0.0f);
		if (!composite)
		{
			traced_fail("the resolve's pipeline cannot be made for the scene's format");
			return;
		}
		width = color_record->content_width ? color_record->content_width : color_record->texture.width;
		height = color_record->content_height ? color_record->content_height : color_record->texture.height;
		rect = (struct gpu_rect){ (int32_t)values[TRACED_SHADOWS_RESOLVE_WINDOW], (int32_t)values[TRACED_SHADOWS_RESOLVE_WINDOW + 1],
			(int32_t)values[TRACED_SHADOWS_RESOLVE_WINDOW + 2], (int32_t)values[TRACED_SHADOWS_RESOLVE_WINDOW + 3] };
		if (!clamp_rect(&rect, width, height, &window))
			return;
		rect = (struct gpu_rect){ (int32_t)values[TRACED_SHADOWS_RESOLVE_COVERED], (int32_t)values[TRACED_SHADOWS_RESOLVE_COVERED + 1],
			(int32_t)values[TRACED_SHADOWS_RESOLVE_COVERED + 2], (int32_t)values[TRACED_SHADOWS_RESOLVE_COVERED + 3] };
		{
			/* (what the shadows cover, within the window) */
			long left = MAX((long)rect.x, (long)window.x), top = MAX((long)rect.y, (long)window.y);
			long right = MIN((long)rect.x + rect.width, (long)(window.x + window.width));
			long bottom = MIN((long)rect.y + rect.height, (long)(window.y + window.height));

			if (right <= left || bottom <= top)
				return;
			covered = (MTLScissorRect){ (NSUInteger)left, (NSUInteger)top, (NSUInteger)(right - left), (NSUInteger)(bottom - top) };
		}
		atomic_fetch_add_explicit(&traced_resolves_logged, 1, memory_order_relaxed);
		atomic_fetch_add_explicit(&traced_resolve_pixels_logged, (uint64_t)covered.width * covered.height,
			memory_order_relaxed);
		/* the term's pass ends (its color is read below), and the scene's begins again, loaded */
		pass_end();
		if (pass_log)
			[pass_log appendFormat:@"\n  traced shadows resolve: %lux%lu at %lu,%lu", (unsigned long)covered.width,
				(unsigned long)covered.height, (unsigned long)covered.x, (unsigned long)covered.y];
		shown = term_record->texture;
		filter = values[TRACED_SHADOWS_RESOLVE_FILTER] != 0.0f && values[TRACED_SHADOWS_RESOLVE_RADIUS] >= 1.0f;
		view = (int)values[TRACED_SHADOWS_RESOLVE_VIEW];
		{
			id<MTLComputeCommandEncoder> compute;
			unsigned long half_width = (covered.width + 1) / 2, half_height = (covered.height + 1) / 2;
			int i;

			if (filter)
				for (i = 0; i < 2; ++i)
				{
					traced_work[i] = work_texture(traced_work[i], MTLPixelFormatRGBA8Unorm, covered.width, covered.height);
					traced_half[i] = work_texture(traced_half[i], MTLPixelFormatR16Float, half_width, half_height);
				}
			compute = [command_buffer() computeCommandEncoder];
			if (metal_debug)
				compute.label = @"traced shadows filter";
			/* (the debug views show the term over everything the game's covers give) */
			traced_filter_encode(compute, traced_bounds_kernel, traced_radius_down, traced_radius_reach, traced_blur,
				traced_bounds_buffer, traced_rect_buffer, covered, values[TRACED_SHADOWS_RESOLVE_RADIUS],
				!view && !traced_cpu_bounds(), filter, term_record->texture, depth_record->texture, traced_work[0],
				traced_work[1], traced_half[0], traced_half[1]);
			[compute endEncoding];
			if (filter)
				shown = traced_work[1];
		}
		if (!pass_begin(color, depth, NULL) || !encoder)
			return;
		c.ox = (uint32_t)window.x;
		c.oy = (uint32_t)window.y;
		c.w = (uint32_t)window.width;
		c.h = (uint32_t)window.height;
		c.view = (uint32_t)view;
		c.shifted = filter ? 1 : 0;
		c.pad0 = c.pad1 = 0;
		size[0] = (float)color_record->texture.width;
		size[1] = (float)color_record->texture.height;
		/* (the quad is traced_bounds' rectangle, inside covered: traced_resolve.h) */
		[encoder setViewport:(MTLViewport){ 0.0, 0.0, (double)size[0], (double)size[1], 0.0, 1.0 }];
		[encoder setScissorRect:covered];
		[encoder setCullMode:MTLCullModeNone];
		[encoder setRenderPipelineState:composite];
		[encoder setDepthStencilState:view ? traced_everything : traced_level];
		[encoder setStencilReferenceValue:HALO_STENCIL_LEVEL];
		[encoder setVertexBuffer:traced_rect_buffer offset:0 atIndex:0];
		[encoder setVertexBytes:size length:sizeof(size) atIndex:1];
		[encoder setFragmentTexture:shown atIndex:0];
		[encoder setFragmentBytes:&c length:sizeof(c) atIndex:0];
		[encoder setFragmentBuffer:traced_rect_buffer offset:0 atIndex:1];
		[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
		/* the game's next draw sets everything again */
		metal_state_reset(&state_cache);
	}
}

/* probe-region-end: traced-sections */
#if HALO_TURN_WARP_HOST
/* display.turn_warp: the texture the last re-aimed frame's scene was drawn in (gpu_metal_upscale), held so its address
cannot be reused by another texture; warp_scene_drawing is YES from a frame's submit to its scene's upscale, the only
stretch in which a draw into it is a scene draw (a draw into it after the upscale, a menu or the HUD, is never cut) */
static id<MTLTexture> warp_scene_last;
static BOOL warp_scene_drawing;
#endif

static uint32_t gpu_metal_draw(const struct gpu_draw *draw, const struct gpu_constant_store *constants,
	const struct gpu_uniforms *uniforms)
{
	@autoreleasepool
	{
		/* (unretained: the tables and caches keep these for longer than the
		draw, so retaining them would only cost a retain and a release each) */
		__unsafe_unretained MetalShader *vertex = table_get(shaders, draw->vertex_shader);
		__unsafe_unretained MetalShader *pixel = table_get(shaders, draw->pixel_shader);
		__unsafe_unretained MetalTexture *depth = texture_record(draw->depth_target);
#if HALO_TURN_WARP_HOST
		__unsafe_unretained MetalTexture *draw_color = texture_record(draw->color_target);
#endif
		__unsafe_unretained id<MTLRenderPipelineState> pipeline;
		unsigned long width, height;
		struct gpu_rect area;
		MTLScissorRect scissor;
		MTLPrimitiveType type;
		unsigned exact = exact_borders(draw);
		struct draw_attributes attributes;
		BOOL pending;
		uint32_t samples;

		/* as GL's program_get: no program, no draw */
		if (!vertex || !pixel)
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_SHADER_MISSING, 4, "Metal: shaders %u and %u: one is missing; the draw is "
				"skipped", draw->vertex_shader, draw->pixel_shader);
			return 0;
		}
#if HALO_RENDER_VALIDATION
		/* below Apple7, only ordinary zero-border BGRA8 stages are handled */
		if (!border_colors)
		{
			int stage;

			for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
				if (draw->stages[stage].type && (draw->stages[stage].sampler.address_u == GPU_ADDRESS_BORDER ||
					draw->stages[stage].sampler.address_v == GPU_ADDRESS_BORDER) &&
					!zero_border_eligible(&draw->stages[stage], texture_record(draw->stages[stage].texture)))
					GPU_VALIDATION_REPORT(GPU_VALIDATION_BORDER_UNSUPPORTED, 1, "Metal: stage %d: this GPU has no border colors; "
						"BORDER addressing clamps to the edge", stage);
		}
#endif
		draw_attributes_decide(draw, &attributes);
		MTLPixelFormat draw_color_format = MTLPixelFormatBGRA8Unorm;
		{
			__unsafe_unretained MetalTexture *color = texture_record(draw->color_target);

			samples = color ? color->samples : depth ? depth->samples : 0;
			if (color && color->texture)
				draw_color_format = color->texture.pixelFormat;
		}
		pipeline = (__bridge id<MTLRenderPipelineState>)draw_pipeline(draw, &attributes, vertex, pixel, exact, draw_color_format,
			depth && depth->texture ? depth->texture.pixelFormat : MTLPixelFormatInvalid, samples, &pending);
		/* display.async_shaders: a draw whose pipeline is still building is
		skipped this frame, as one that can't be made is; the runs of draws
		to each pair of targets tell whether a whole pass drew nothing */
		if (async_compiles && (pipeline || pending))
		{
			static int logged;

			metal_skip_draw(&skip_frame, (uint64_t)draw->depth_target << 32 | draw->color_target, pending);
			if (pending && !logged++)
				platform_log("Metal: frame %lu: a draw's pipeline is still compiling; such draws are skipped until "
					"theirs are ready", frames);
		}
		if (!pipeline)
		{
			/* a pipeline still compiling is the setting's doing; one that
			can't be made skips its draws for good */
			if (pending)
				GPU_VALIDATION_REPORT(GPU_VALIDATION_PIPELINE_COMPILING, 0, "Metal: the draw's pipeline is still compiling on a "
					"worker (display.async_shaders); it is skipped until then");
			else
				GPU_VALIDATION_REPORT(GPU_VALIDATION_PIPELINE_FAILED, (uint64_t)draw->vertex_shader << 32 | draw->pixel_shader,
					"Metal: the pipeline for shaders %u and %u could not be built; every draw with it is skipped",
					draw->vertex_shader, draw->pixel_shader);
			return 0;
		}
		/* a traced shadow's draw: its shadow's structure built first, between passes; one without a structure draws
		nothing */
		if (pixel->traced_shadow && !traced_draw_ready())
			return 1;
		/* a traced light's draw: its blockers' instance structure first, between passes; without the level's
		structure the shader cannot run, and the light is not drawn this frame */
		if (pixel->traced_light && !traced_light_ready())
			return 1;
		/* display.native_hud and debug.metal_scene_park (native_pass): a
		draw outside the display-sized or scene pass that samples its targets,
		or anything written earlier in its command buffer (parked: that
		buffer's epoch; still open: the open buffer is its own), must follow
		that pass's draws so far, so the pass ends here and the frame goes on
		in order */
		if (native_pass.color && draw->color_target != native_pass.color)
		{
			int stage;

			for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
			{
				gpu_texture sampled = draw->stages[stage].texture;
				MetalTexture *sampled_record;

				if (!sampled)
					continue;
				uint64_t epoch = native_pass.parked ? native_pass.epoch : write_epoch;

				if (sampled == native_pass.color || (native_pass.depth && sampled == native_pass.depth) ||
					((sampled_record = texture_record(sampled)) &&
					(sampled_record->written == epoch ||
					(sampled_record->view_parent && texture_view_parent(sampled_record) &&
					texture_view_parent(sampled_record)->written == epoch))))
				{
					native_pass.in_order++;
					pass_end();
					break;
				}
			}
		}
		/* a multisampled pass's targets have in their textures only what
		earlier passes resolved: a draw that samples one of them ends the
		pass, which resolves it, and goes on in a new one */
		if (encoder && pass_samples > 1)
		{
			int stage;

			for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
			{
				gpu_texture sampled = draw->stages[stage].type ? draw->stages[stage].texture : 0;

				if (sampled && (sampled == pass_color || sampled == pass_depth))
				{
					pass_end();
					break;
				}
			}
		}
		if (!pass_begin(draw->color_target, draw->depth_target, NULL))
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_PASS_NOT_BEGUN, 0, "Metal: no pass for targets %u and %u (one has no "
				"storage); the draw is dropped", draw->color_target, draw->depth_target);
			return 1;
		}
		target_size(draw->color_target, draw->depth_target, &width, &height);
		/* GL takes a scissor outside the target, Metal doesn't; an empty one
		draws nothing, but the draw happened */
		area = draw->scissor.width > 0 && draw->scissor.height > 0 ? draw->scissor :
			(struct gpu_rect){ 0, 0, (int32_t)width, (int32_t)height };
		if (!clamp_rect(&area, width, height, &scissor))
		{
			GPU_VALIDATION_REPORT(GPU_VALIDATION_DRAW_DROPPED, 1, "Metal: the scissor %d,%d %dx%d leaves nothing of a %lux%lu "
				"target; the draw is dropped", area.x, area.y, area.width, area.height, width, height);
			return 1;
		}
#if HALO_TURN_WARP_HOST
		/* display.turn_warp: a re-aimed frame's scene is drawn wider than it is shown each way, and a tilt needs
		less of that than a turn: the rows past the tilt's margin are left out of every draw into the scene */
		if (warp_scene_drawing && warp_scene_last && draw_color && draw_color->texture == warp_scene_last &&
			host_turn_warp_presenting() && host_turn_warp_reaims())
		{
			float rows = host_turn_warp_rows();

			if (rows < 1.0f)
			{
				NSUInteger content_width, content_height, top, bottom, from, to;

				texture_content(draw_color, draw_color->texture, &content_width, &content_height);
				top = (NSUInteger)floorf((float)content_height * (1.0f - rows) * 0.5f);
				bottom = (NSUInteger)ceilf((float)content_height * (1.0f + rows) * 0.5f);
				from = scissor.y > top ? scissor.y : top;
				to = scissor.y + scissor.height < bottom ? scissor.y + scissor.height : bottom;
				if (to <= from)
					return 1;
				scissor.y = from;
				scissor.height = to - from;
			}
		}
#endif
		if (visibility.active && !visibility.entry_open)
		{
			long entry = visibility_ring_take(&visibility_ring);

			/* 8,191 entries in flight at once: three frames of lens flares
			are far fewer. With no room the pass is not counted for the test
			(the encoder's mode is off), so no other test's entry is written over */
			if (entry == VISIBILITY_RING_FULL)
			{
				static int full;

				if (!full)
				{
					platform_log("Metal: the visibility ring is full of tests still on the GPU; a test's pass is not counted");
					GPU_VALIDATION_REPORT(GPU_VALIDATION_VISIBILITY_FULL, 0, "Metal: the visibility ring is full of tests "
						"still on the GPU");
					full = 1;
				}
			}
			else
			{
				if (!visibility.count)
					visibility.first = (unsigned long)entry;
				visibility.count++;
				visibility.entry_open = 1;
				((uint64_t *)visibility_buffer.contents)[entry] = 0;
				[encoder setVisibilityResultMode:visibility_counts ? MTLVisibilityResultModeCounting : MTLVisibilityResultModeBoolean
					offset:(NSUInteger)entry * sizeof(uint64_t)];
				metal_state_always(&state_cache);
			}
		}
		if (metal_state_object(&state_cache, METAL_STATE_PIPELINE, (__bridge void *)pipeline, 0))
		{
			[encoder setRenderPipelineState:pipeline];
			/* debug.gl_debug: how often the pipeline changes between draws of
			one pass, and how often the shaders stay the same (only blending,
			the write mask or the vertex specialization changed) */
			if (metal_debug)
			{
				pipeline_changes.changes++;
				if (pipeline_changes.vertex_shader == draw->vertex_shader &&
					pipeline_changes.pixel_shader == draw->pixel_shader)
					pipeline_changes.same_shaders++;
			}
		}
		if (metal_debug)
		{
			pipeline_changes.vertex_shader = draw->vertex_shader;
			pipeline_changes.pixel_shader = draw->pixel_shader;
		}
		{
			__unsafe_unretained id<MTLDepthStencilState> depth_stencil =
				(__bridge id<MTLDepthStencilState>)depth_state(&draw->depth_stencil);
			uint32_t reference = draw->depth_stencil.stencil_reference & 0xff;
			MTLViewport viewport = { (double)draw->viewport.x, (double)draw->viewport.y,
				(double)draw->viewport.width, (double)draw->viewport.height, draw->viewport.min_z, draw->viewport.max_z };
			MTLCullMode cull = draw->raster.cull_mode == GPU_CULL_FRONT ? MTLCullModeFront :
				draw->raster.cull_mode == GPU_CULL_BACK ? MTLCullModeBack : MTLCullModeNone;
			MTLWinding winding = draw->raster.front_face == GPU_FRONT_COUNTER_CLOCKWISE ?
				MTLWindingCounterClockwise : MTLWindingClockwise;
			/* glPolygonOffset(slope, constant); filled polygons only, as on ES */
			float bias[3] = { 0.0f, 0.0f, 0.0f };
			float blend[4] = { (float)((draw->blend.color >> 16) & 0xff) / 255.0f,
				(float)((draw->blend.color >> 8) & 0xff) / 255.0f, (float)(draw->blend.color & 0xff) / 255.0f,
				(float)(draw->blend.color >> 24) / 255.0f };

			if (draw->raster.depth_bias_enable)
			{
				bias[0] = -draw->raster.depth_bias_constant;
				bias[1] = -draw->raster.depth_bias_slope;
			}
			if (metal_state_object(&state_cache, METAL_STATE_DEPTH_STENCIL, (__bridge void *)depth_stencil, 0))
				[encoder setDepthStencilState:depth_stencil];
			if (metal_state_value(&state_cache, METAL_STATE_STENCIL_REFERENCE, &reference, sizeof(reference)))
				[encoder setStencilReferenceValue:reference];
			if (metal_state_value(&state_cache, METAL_STATE_VIEWPORT, &viewport, sizeof(viewport)))
				[encoder setViewport:viewport];
			if (metal_state_value(&state_cache, METAL_STATE_SCISSOR, &scissor, sizeof(scissor)))
				[encoder setScissorRect:scissor];
			if (metal_state_value(&state_cache, METAL_STATE_CULL_MODE, &cull, sizeof(cull)))
				[encoder setCullMode:cull];
			if (metal_state_value(&state_cache, METAL_STATE_WINDING, &winding, sizeof(winding)))
				[encoder setFrontFacingWinding:winding];
			if (metal_state_value(&state_cache, METAL_STATE_DEPTH_BIAS, bias, sizeof(bias)))
				[encoder setDepthBias:bias[0] slopeScale:bias[1] clamp:bias[2]];
			if (metal_state_value(&state_cache, METAL_STATE_BLEND_COLOR, blend, sizeof(blend)))
				[encoder setBlendColorRed:blend[0] green:blend[1] blue:blend[2] alpha:blend[3]];
			if ((draw->raster.depth_clamp != 0) != encoder_depth_clamp)
			{
				encoder_depth_clamp = draw->raster.depth_clamp != 0;
				[encoder setDepthClipMode:encoder_depth_clamp ? MTLDepthClipModeClamp : MTLDepthClipModeClip];
			}
		}
		bind_stages(draw, exact);
		/* soft particle edges (host_soft_depth_prepare): the scene's distances, on every draw while they last (the
		state cache doesn't track them); only shaders with soft edges read them */
		if (soft.active)
		{
			[encoder setFragmentTexture:soft.distances atIndex:8];
			metal_state_always(&state_cache);
			[encoder setFragmentBytes:soft.parameters length:sizeof(soft.parameters) atIndex:5];
			metal_state_always(&state_cache);
		}
		if (pixel->traced_shadow)
			traced_draw_bind();
		if (pixel->traced_light)
			traced_light_bind();
		/* a flashlight shadow map (gpu_metal_light_map_bind), on the draws whose shader reads it */
		if (light_map.active && pixel && pixel->reads_light_map)
		{
			[encoder setFragmentTexture:light_map.texture atIndex:GPU_METAL_LIGHT_MAP_SLOT];
			metal_state_always(&state_cache);
			[encoder setFragmentBytes:light_map.values length:sizeof(light_map.values) atIndex:GPU_METAL_LIGHT_MAP_SLOT];
			metal_state_always(&state_cache);
		}
		bind_constants(constants, uniforms, pixel && pixel->reads_constants);
		bind_attributes(draw, &attributes);
		pass_commands++;
		/* the draw call itself, made below unless a conversion leaves nothing */
		metal_state_always(&state_cache);
		metal_state_draw(&state_cache);
		switch (draw->primitive)
		{
		case GPU_PRIMITIVE_TRIANGLE_FAN:
		case GPU_PRIMITIVE_LINE_LOOP:
		{
			gpu_buffer indices;
			uint32_t offset, count = convert_primitive(draw, &type, &indices, &offset);

			/* (the converted indices are the draw's own, so its base vertex
			still applies; 0 for a draw without indices) */
			if (!count)
				GPU_VALIDATION_REPORT(GPU_VALIDATION_DRAW_DROPPED, 2, "Metal: a fan or loop of %u vertices has nothing to draw, "
					"or its indices lie outside their buffer", draw->count);
			if (count && base_vertex_draws)
				[encoder drawIndexedPrimitives:type indexCount:count indexType:MTLIndexTypeUInt32
					indexBuffer:buffer_record(indices)->buffer indexBufferOffset:offset instanceCount:1
					baseVertex:draw->base_vertex baseInstance:0];
			else if (count)
				[encoder drawIndexedPrimitives:type indexCount:count indexType:MTLIndexTypeUInt32
					indexBuffer:buffer_record(indices)->buffer indexBufferOffset:offset];
			return 1;
		}
		case GPU_PRIMITIVE_POINTS: type = MTLPrimitiveTypePoint; break;
		case GPU_PRIMITIVE_LINES: type = MTLPrimitiveTypeLine; break;
		case GPU_PRIMITIVE_LINE_STRIP: type = MTLPrimitiveTypeLineStrip; break;
		case GPU_PRIMITIVE_TRIANGLE_STRIP: type = MTLPrimitiveTypeTriangleStrip; break;
		default: type = MTLPrimitiveTypeTriangle; break;
		}
		if (draw->index_buffer)
		{
			__unsafe_unretained MetalBuffer *record = buffer_record(draw->index_buffer);

			/* (a producer chunk's record has no buffer until the ring grows into it) */
			if (!record || !record->buffer)
			{
				GPU_VALIDATION_REPORT(GPU_VALIDATION_DRAW_DROPPED, 3, "Metal: index buffer %u does not exist; the draw is "
					"dropped", draw->index_buffer);
				return 1;
			}
			use_buffer(record);
			/* the vertex shaders' vertex_id, which their fetches index the
			streams with (nv2a_msl.c), is the index plus the base vertex.
			Without gpu_capabilities.base_vertex the front end leaves it 0,
			and the call that takes one isn't made: a GPU below family Apple3
			doesn't have it */
			if (base_vertex_draws)
				[encoder drawIndexedPrimitives:type indexCount:draw->count indexType:MTLIndexTypeUInt16
					indexBuffer:record->buffer indexBufferOffset:draw->index_offset instanceCount:1
					baseVertex:draw->base_vertex baseInstance:0];
			else
				[encoder drawIndexedPrimitives:type indexCount:draw->count indexType:MTLIndexTypeUInt16
					indexBuffer:record->buffer indexBufferOffset:draw->index_offset];
		}
		else
		{
			[encoder drawPrimitives:type vertexStart:0 vertexCount:draw->count];
		}
		return 1;
	}
}

/* ---------- visibility tests (the state is declared before the transient memory) */

/* the answer an entry's test gave, waiting for the GPU if it hasn't written it yet (committing the open command
buffer if the test is in it) */
static uint64_t visibility_history_answer(struct visibility_history_entry *entry)
{
	uint64_t serial = atomic_load(&entry->serial);

	if ((atomic_load(&entry->answer) >> VISIBILITY_COUNT_BITS) == serial)
		return atomic_load(&entry->answer) & VISIBILITY_COUNT_MAXIMUM;
	CFTimeInterval wait_started = CACurrentMediaTime();

	if (serial == current_serial)
		commit(NO);
	while ((atomic_load(&entry->answer) >> VISIBILITY_COUNT_BITS) != serial)
		[last_committed waitUntilCompleted];
	perf_gpu_waited += CACurrentMediaTime() - wait_started;
	return atomic_load(&entry->answer) & VISIBILITY_COUNT_MAXIMUM;
}

/* this frame's test of slot ends: it takes the slot's entry for this frame (a test earlier in the frame gives it
up), and the entry it displaces, from VISIBILITY_HISTORY frames back, becomes the settled answer. Returns the entry */
static uint32_t visibility_history_record(uint32_t slot)
{
	struct visibility_history *history = &visibility_histories[slot];
	int displaced;
	uint32_t index = visibility_history_slot(history, frames, &displaced);
	struct visibility_history_entry *entry = &history->entries[index];

	if (displaced)
	{
		history->settled_answer = visibility_history_answer(entry);
		history->settled_frame = entry->frame;
		history->settled = 1;
	}
	entry->frame = frames;
	atomic_store(&entry->answer, 0);
	atomic_store(&entry->serial, current_serial);
	return index;
}

/* the answer for a read of slot in this frame: its latest test from visibility_latency or more frames before, or 0
when it had none */
static uint32_t visibility_history_result(uint32_t slot)
{
	struct visibility_history *history = &visibility_histories[slot];
	int none, index = visibility_history_pick(history, frames, visibility_latency, &none);

	if (index >= 0)
		return (uint32_t)visibility_history_answer(&history->entries[index]);
	return none ? 0 : (uint32_t)history->settled_answer;
}

/* frames: 0 for the fixed timestep's wait or real time's latest answer, or how many frames back answers come from
(below VISIBILITY_HISTORY). Between frames, on the drawing thread; a change forgets the answers kept */
static void gpu_metal_visibility_latency_set(int frames_back)
{
	if (frames_back < 0)
		frames_back = 0;
	if (frames_back >= VISIBILITY_HISTORY)
		frames_back = VISIBILITY_HISTORY - 1;
	if (frames_back == visibility_latency)
		return;
	/* (no handler may write into what is freed or reset) */
	if (last_committed)
		[last_committed waitUntilCompleted];
	if (frames_back && !visibility_histories)
		visibility_histories = calloc(GPU_VISIBILITY_SLOTS, sizeof(*visibility_histories));
	else if (visibility_histories)
		memset(visibility_histories, 0, GPU_VISIBILITY_SLOTS * sizeof(*visibility_histories));
	visibility_latency = visibility_histories ? frames_back : 0;
	platform_log("Metal: visibility answers %s", visibility_latency ? "come a fixed number of frames late" :
		visibility_wait ? "wait for the GPU" : "are the latest the GPU has");
	if (visibility_latency)
		platform_log("Metal: visibility answers from %d frames before", visibility_latency);
}

static void gpu_metal_visibility_begin(void)
{
	visibility.active = 1;
	visibility.count = 0;
	visibility.entry_open = 0;
}

static void gpu_metal_visibility_end(uint32_t slot)
{
	if (visibility.entry_open)
		[encoder setVisibilityResultMode:MTLVisibilityResultModeDisabled offset:0];
	visibility.active = 0;
	visibility.entry_open = 0;
	visibility.slots[slot].first = visibility.first;
	visibility.slots[slot].count = visibility.count;
	visibility.slots[slot].serial = current_serial;
	/* (with latency, a test that reached no pass is answered 0 by the same handler, in test order, so a later test of
	the slot in the same command buffer cannot be answered before an earlier one) */
	if (visibility.count || visibility_latency)
	{
		struct visibility_pending test = { slot, (uint32_t)visibility.first, (uint32_t)visibility.count,
			visibility_latency ? visibility_history_record(slot) : UINT32_MAX };

		[visibility.pending appendBytes:&test length:sizeof(test)];
	}
}

/* how many samples passed (GPU_OCCLUSION_EXACT), or on a GPU that can't
count, whether any did (GPU_OCCLUSION_ANY_SAMPLE). With the fixed
timestep, a result the GPU hasn't written yet is waited for, committing the
open command buffer if it writes it: the game asks again until it has an
answer (lens flares), so an answer now keeps runs repeatable, as a wait under
GL does. In real time that wait makes the CPU and the GPU take turns every
frame, so the answer is the latest the GPU has written for the slot: this
test's, or while the GPU is behind, an earlier one's (a flare fades a frame
late), as desktop GL's persistent results do (gpu_gl.c) */
static uint32_t gpu_metal_visibility_result(uint32_t slot, uint32_t *samples)
{
	@autoreleasepool
	{
		*samples = 0;
		if (visibility_latency)
		{
			*samples = visibility_history_result(slot);
			return 1;
		}
		if (!visibility.slots[slot].count)
			return 1;
		if (!visibility_wait)
		{
			*samples = (uint32_t)(atomic_load(&visibility_answers[slot]) & VISIBILITY_COUNT_MAXIMUM);
			return 1;
		}
		if (visibility.slots[slot].serial == current_serial)
			commit(NO);
		/* wait for the answer itself: waitUntilCompleted can return before
		the completion handler has run, and a later command buffer's handler
		can raise completed_serial before this one's has written the answer */
		CFTimeInterval wait_started = CACurrentMediaTime();
		while ((atomic_load(&visibility_answers[slot]) >> VISIBILITY_COUNT_BITS) < visibility.slots[slot].serial)
			[last_committed waitUntilCompleted];
		perf_gpu_waited += CACurrentMediaTime() - wait_started;
		*samples = (uint32_t)(atomic_load(&visibility_answers[slot]) & VISIBILITY_COUNT_MAXIMUM);
		return 1;
	}
}

/* ---------- frame pacing

The game draws a frame whenever it can, and the interpolation blends the
world for the moment each frame is shown (render_interpolation.c). For the
motion to look even, every frame must also stay on screen equally long: a
frame shown for one refresh followed by one shown for two judders, though
both are drawn right. So each frame is presented to stay up at least a whole
number of refreshes after the one before (presentDrawable:afterMinimumDuration:;
a schedule of absolute times would have to know the compositor's latency), and
Present returns when the next frame should show, for the blend. The number of
refreshes rises at once when frames stay up longer than asked, and falls after
PACING_SETTLE frames that would fit in fewer with room to spare. With
display.frame_pacing = "tick" only numbers that give a multiple of 30 frames a
second are used (1 or 3 at 90 Hz, 1 or 2 at 60 Hz), so every game tick spans
the same number of frames; "refresh" allows any (2 at 90 Hz: 45 a second).
Pacing is off by default (display.frame_pacing = "off") until it has been
tried on a Vision Pro; frames are measured by the time between Presents
(pacing_schedule). The simulators can't hold a frame, so there it only
measures.

The refresh period comes from a display link on a thread of its own, since
the game's thread doesn't return to its run loop. Every 600 frames the log
says how many refreshes frames stayed on screen, in every mode. */

/* frames that must fit in fewer refreshes (all but PACING_OVER) before the
rate rises, and the misses (frames up longer than asked) among the last
PACING_WINDOW that lower it */
#define PACING_SETTLE 180
#define PACING_OVER 2
#define PACING_WINDOW 30
#define PACING_MISSES 3
/* a frame "fits" in n refreshes when its CPU and GPU time each take at most
this much of them */
#define PACING_HEADROOM 0.8

@interface PacingClock : NSObject
/* where the link came from and the rate the screen offers, for the line that says what rate it really runs at */
@property(nonatomic,copy) NSString *source;
@property(nonatomic) double asked;
- (void)refresh:(CADisplayLink *)link;
@end

static os_unfair_lock pacing_lock = OS_UNFAIR_LOCK_INIT;
/* the frames a report's percentiles can cover (reports come every 600) */
#define PACING_TIMED_FRAMES 1024
static CFTimeInterval refresh_period; /* CACurrentMediaTime's clock */
/* how many refreshes the display link has called for (frame_context_wait counts them) */
static _Atomic unsigned long refresh_count;
/* the virtual display counts the refreshes instead while it runs (debug.benchmark_virtual_display) */
static _Atomic int virtual_display_on;
#if !TARGET_OS_VISION && !TARGET_OS_MACCATALYST && !HALO_NATIVE_MAC
/* the pacing link's screen's highest rate (pacing_start), and the rate the link asks for: display.frame_rate's cap
under it (host_gpu_dispatch.c), so the display itself runs at the cap. Not under 60, where the game's 60 Hz blank
(frame_pacer_vertical_blank_wait) comes from; a cap of 30 is held by the pacer's spacing instead */
static float pacing_screen_rate;
static float pacing_link_rate(float screen_rate)
{
    float rate = screen_rate;
    double cap = host_frame_rate_cap();
    if (cap > 0.0 && cap < rate) rate = (float)cap;
    return rate < 60 ? 60 : rate;
}
#endif
@implementation PacingClock
{
	unsigned _measured;
	CFTimeInterval _first;
}
- (void)refresh:(CADisplayLink *)link
{
#if HALO_NATIVE_MAC
    float rate = (float)host_macos_refresh_rate();
    if (link.preferredFrameRateRange.maximum != rate)
        link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(80, rate), rate, rate);
#elif !TARGET_OS_VISION && !TARGET_OS_MACCATALYST
    /* (a benchmark case's display.frame_rate changes the cap between runs: host_frame_rate_override) */
    float rate = pacing_link_rate(pacing_screen_rate);
    if (pacing_screen_rate > 0.0f && link.preferredFrameRateRange.maximum != rate)
        link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(80, rate), rate, rate);
#endif
	/* (the virtual display's refreshes count while it runs: debug.benchmark_virtual_display) */
	if (atomic_load(&virtual_display_on))
		return;
	atomic_fetch_add(&refresh_count, 1);
	os_unfair_lock_lock(&pacing_lock);
	refresh_period = link.targetTimestamp - link.timestamp;
	os_unfair_lock_unlock(&pacing_lock);
	/* (the pacer's clock: host_frame_pacer.h) */
	frame_pacer_refresh(link.timestamp, link.targetTimestamp - link.timestamp);
	/* the rate the link really runs at, measured over its first 240 refreshes after each start: an external
	display's frames should come at its own rate (a 60 Hz monitor's 60, not a 120 Hz panel's) */
	if (_measured < 241)
	{
		if (!_measured++)
			_first = link.timestamp;
		else if (_measured == 241 && link.timestamp > _first)
			host_logf(HOST_LOG_INFO, "Metal: frame pacing follows %s at %.2f Hz measured (the screen offers %.0f Hz, the link asks %.0f)",
				_source ? _source.UTF8String : "the display", 240.0 / (link.timestamp - _first), _asked,
				(double)link.preferredFrameRateRange.preferred);
	}
}
@end

static struct
{
	BOOL off, any_rate;
	long refreshes;                  /* a frame's refreshes */
	CFTimeInterval work_started;     /* when the frame being drawn began (the last Present returned) */
	uint64_t gpu_counted;            /* pacing_gpu_nanoseconds at the last Present */
	uint64_t gpu_used, gpu_refused;  /* gpu_metal_gpu_spans' counts then */
	double cost;                     /* the slowest frame (CPU or GPU) since the rate last changed, in seconds */
	unsigned long over;              /* frames since then too slow for one refresh fewer */
	unsigned long since_change;
	unsigned long misses;            /* frames up longer than asked, since the window began */
	unsigned long shown[6];          /* frames that stayed up 1-4 and 5 or more refreshes, since the last report */
	CFTimeInterval last_present;     /* when Present last asked for a schedule */
	CFTimeInterval due;              /* when the next frame shows, as the schedule reckons it */
	unsigned long window;
	unsigned long reported;
	/* each frame's CPU and GPU time since the last report, for its medians
	and 95th percentiles (a loading stall would swamp an average) */
	double cpu_times[PACING_TIMED_FRAMES], gpu_times[PACING_TIMED_FRAMES];
	unsigned long timed;
} pacing;

static int compare_times(const void *a, const void *b)
{
	double x = *(const double *)a, y = *(const double *)b;

	return x < y ? -1 : x > y;
}

/* the median and 95th percentile of count times, in milliseconds (sorts them) */
static void pacing_percentiles(double *times, unsigned long count, double *median, double *high)
{
	struct host_window_stats stats = host_window_stats(times, count);

	*median = stats.median * 1000.0;
	*high = stats.high * 1000.0;
}

static void frame_log_start(void);

@interface OutputDisplayLinks : NSObject
+ (void)stop:(id)link;
@end
@implementation OutputDisplayLinks
+ (void)stop:(id)link {
    [link invalidate];
    [NSThread.currentThread cancel];
    CFRunLoopStop(CFRunLoopGetCurrent());
}
@end
static NSThread *pacing_thread;
static CADisplayLink *pacing_link;
static uint32_t output_initialize_flags;
static void output_link_stop(id link, NSThread *thread) {
    if(link && thread && !thread.finished)
        [OutputDisplayLinks performSelector:@selector(stop:) onThread:thread withObject:link waitUntilDone:YES];
}

static void pacing_start(uint32_t flags)
{
    output_initialize_flags=flags;
	/* (the backend's own pacing only: CAMetalLayer's displaySyncEnabled is macOS-only, and on an iPhone or iPad the
	layer still holds presents to the display's refresh; an iPad Air 4 ran a fixed-timestep run at one frame each
	16.67 ms) */
	pacing.off = (flags & (GPU_INITIALIZE_PACING_OFF | GPU_INITIALIZE_FIXED_TIMESTEP)) != 0;
	pacing.any_rate = (flags & GPU_INITIALIZE_PACING_ANY_RATE) != 0;
	pacing.refreshes = 1;
    static int log_started;
    if(!log_started++){frame_log_start();}
	if (flags & GPU_INITIALIZE_FIXED_TIMESTEP)
		return;
    output_initialize_flags=flags;
    dispatch_semaphore_t started=dispatch_semaphore_create(0);
#if HALO_NATIVE_MAC
    /* AppKit window access stays on the main thread. The owned worker only schedules the link. */
    CADisplayLink *native_link=host_macos_display_link([PacingClock new],@selector(refresh:));
    float native_rate=(float)host_macos_refresh_rate();
#endif
    BOOL create_on_worker=host_on_main_thread();
    __block CADisplayLink *created_link;
#if !HALO_NATIVE_MAC && !TARGET_OS_VISION
    __block UIScreen *screen;
    __block PacingClock *clock;
    __block CADisplayLink *scene_link=nil;
    __block float screen_rate;
    host_main_sync(^{
        /* (read here, on the thread that moves the output, not on the link's) */
        screen=(__bridge UIScreen *)host_external_screen();
        clock=[PacingClock new];

#if !TARGET_OS_MACCATALYST && ((TARGET_OS_IOS && __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000) || \
        (TARGET_OS_TV && __TV_OS_VERSION_MAX_ALLOWED >= 270000))
        /* The frames go to the scene's display, so they are paced by that display's own refreshes: an external
           monitor's 60 Hz, not the phone panel's. UIScreen's link (deprecated in iOS 27) is not tied to the display
           the scene is on; frames paced against another display's clock drift through the monitor's refreshes,
           smooth while the two line up and stuttering while they don't. */
        if (@available(iOS 27.0, tvOS 27.0, *)) {
            UIWindowScene *scene=(__bridge UIWindowScene *)host_external_scene();
            if(scene)scene_link=[scene displayLinkWithTarget:clock selector:@selector(refresh:)];
        }
#endif
        clock.source=scene_link?@"the window scene's display":@"the screen";
        clock.asked=(double)screen.maximumFramesPerSecond;
        if(!create_on_worker)screen_rate=(float)screen.maximumFramesPerSecond;
    });
#endif
    dispatch_block_t create_link=^{
#if HALO_NATIVE_MAC
        created_link=native_link;
#elif TARGET_OS_VISION
        created_link=[CADisplayLink displayLinkWithTarget:[PacingClock new] selector:@selector(refresh:)];
#else
        created_link=scene_link?:[screen displayLinkWithTarget:clock selector:@selector(refresh:)];
#endif
    };
    /* Keep today's main-thread caller's worker ordering. An off-main caller
       creates on main before the startup wait, so the worker cannot deadlock
       against that wait by synchronously asking main for its link. */
    if(!create_on_worker)host_main_sync(create_link);
	NSThread *thread = [[NSThread alloc] initWithBlock:^{
        if(create_on_worker)create_link();
        CADisplayLink *link=created_link;
        pacing_link=link;

#if !TARGET_OS_VISION
		/* ask for 120 Hz, which the system clamps to what the screen can do: a ProMotion
		iPhone otherwise stays at 60 Hz, even with CADisableMinimumFrameDurationOnPhone
		(Info.plist) */
#if HALO_NATIVE_MAC
        float rate=native_rate;
#else
        float rate=create_on_worker?(float)screen.maximumFramesPerSecond:screen_rate;
        /* display.frame_rate's cap (pacing_link_rate); the Mac app keeps the display's
        rate and holds its caps by host_frame_rate_limit */
#if !TARGET_OS_MACCATALYST
        pacing_screen_rate=rate;
        frame_pacer_panel_period(rate>0 ? 1.0/rate : 0.0);
        rate=pacing_link_rate(rate);
#endif
#endif
        if(rate<60)rate=60;
		link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(80,rate), rate, rate);
#endif
		[link addToRunLoop:NSRunLoop.currentRunLoop forMode:NSDefaultRunLoopMode];
        dispatch_semaphore_signal(started);
		while(!NSThread.currentThread.cancelled)
			[NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:NSDate.distantFuture];
	}];
    pacing_thread=thread;
	thread.name = @"Metal frame pacing";
	thread.qualityOfService = NSQualityOfServiceUserInteractive;
	[thread start];
    dispatch_semaphore_wait(started,DISPATCH_TIME_FOREVER);
}

/* ---------- the virtual display (debug.benchmark_virtual_display)

A presented run of an offscreen launch, drawn offscreen in real time against a
display that isn't there, so that frames are paced as a shown run's are while
nothing is shown: a thread of its own refreshes at the rate the display link
would run at (the display's highest, or display.frame_rate's cap under it, not
under 60), counting refreshes and telling the frame pacer as the display link
does. Frames draw into one of VIRTUAL_DRAWABLES textures, waiting for a free
one as nextDrawable waits for a drawable. A frame goes on the virtual screen
at the first refresh after its GPU work has finished at which the frame
before has been up for its hold (presentDrawable:afterMinimumDuration:'s
rule), and its texture is freed when the next frame replaces it, as the
display holds a drawable. That refresh is the frame's presented time, for the
pacer's frames in flight and its log. What it leaves out: the compositor, the
display's own scan-out and its bandwidth, and CAMetalDisplayLink's jitter. */
#define VIRTUAL_DRAWABLES 3
#define VIRTUAL_QUEUE 8

struct virtual_frame
{
	int texture;
	double hold;
	struct frame_pacer_frame paced;
	_Atomic int completed;
	int perf;
	uint64_t perf_frame, perf_budget;
};

static struct
{
	pthread_t thread;
	int thread_started;
	double period;
	id<MTLTexture> textures[VIRTUAL_DRAWABLES];
	dispatch_semaphore_t free_count;
	os_unfair_lock lock;
	int texture_free[VIRTUAL_DRAWABLES];
	struct virtual_frame *queue[VIRTUAL_QUEUE];
	int head, count;
	int showing;           /* the texture on the virtual screen; -1 none */
	double shown_at;       /* the refresh it went up at; 0 none */
	unsigned long shown, refreshes;
} virtual_display = { .lock = OS_UNFAIR_LOCK_INIT, .showing = -1 };

static void *virtual_display_main(void *unused)
{
	mach_timebase_info_data_t timebase;
	uint64_t period_ticks, next;

	(void)unused;
	pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
	pthread_setname_np("Metal virtual display");
	mach_timebase_info(&timebase);
	period_ticks = (uint64_t)(virtual_display.period * 1e9 * (double)timebase.denom / (double)timebase.numer);
	next = mach_absolute_time() + period_ticks;
	while (atomic_load(&virtual_display_on))
	{
		struct virtual_frame *shown = NULL;
		double now;

		mach_wait_until(next);
		/* (stopped while it waited: the display link counts again) */
		if (!atomic_load(&virtual_display_on))
			break;
		now = CACurrentMediaTime();
		atomic_fetch_add(&refresh_count, 1);
		os_unfair_lock_lock(&pacing_lock);
		refresh_period = virtual_display.period;
		os_unfair_lock_unlock(&pacing_lock);
		frame_pacer_refresh(now, virtual_display.period);
		os_unfair_lock_lock(&virtual_display.lock);
		virtual_display.refreshes++;
		if (virtual_display.count)
		{
			struct virtual_frame *frame = virtual_display.queue[virtual_display.head];

			/* (a quarter refresh's allowance for the refreshes' timing) */
			if (atomic_load(&frame->completed) && (virtual_display.shown_at <= 0.0 ||
				now - virtual_display.shown_at >= frame->hold - 0.25 * virtual_display.period))
			{
				virtual_display.head = (virtual_display.head + 1) % VIRTUAL_QUEUE;
				virtual_display.count--;
				if (virtual_display.showing >= 0)
				{
					virtual_display.texture_free[virtual_display.showing] = 1;
					dispatch_semaphore_signal(virtual_display.free_count);
				}
				virtual_display.showing = frame->texture;
				virtual_display.shown_at = now;
				virtual_display.shown++;
				shown = frame;
			}
		}
		os_unfair_lock_unlock(&virtual_display.lock);
		if (shown)
		{
			if (frame_pacer_watches(&shown->paced))
				frame_pacer_presented(&shown->paced, now);
			if (shown->perf)
				host_perf_metal_presented(shown->perf_frame, (uint64_t)(now * 1e6), shown->perf_budget);
			free(shown);
		}
		next += period_ticks;
		/* (a refresh missed by more than a period, as when the thread was held: the next from now) */
		if (mach_absolute_time() > next + period_ticks)
			next = mach_absolute_time() + period_ticks;
	}
	return NULL;
}

/* starts the virtual display, sized as the layer's drawables, at the display link's rate */
static void virtual_display_start(void)
{
	CGSize size = layer.drawableSize;
	double rate = 60.0;
	int index;

	if (atomic_load(&virtual_display_on))
		return;
#if !TARGET_OS_VISION && !TARGET_OS_MACCATALYST && !HALO_NATIVE_MAC
	{
		__block float screen_rate;
        if(host_game_thread_enabled())
            host_main_sync(^{ screen_rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond; });
        else screen_rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond;

		pacing_screen_rate = screen_rate;
		frame_pacer_panel_period(screen_rate > 0 ? 1.0 / screen_rate : 0.0);
		rate = pacing_link_rate(screen_rate > 0 ? screen_rate : 60.0f);
	}
#endif
	virtual_display.period = 1.0 / rate;
	/* (the first frame's schedule reads it before the first virtual refresh) */
	os_unfair_lock_lock(&pacing_lock);
	refresh_period = virtual_display.period;
	os_unfair_lock_unlock(&pacing_lock);
	for (index = 0; index < VIRTUAL_DRAWABLES; index++)
	{
		id<MTLTexture> texture = virtual_display.textures[index];

		if (!texture || texture.width != (NSUInteger)size.width || texture.height != (NSUInteger)size.height ||
			texture.pixelFormat != layer.pixelFormat)
		{
			MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:layer.pixelFormat
				width:(NSUInteger)size.width height:(NSUInteger)size.height mipmapped:NO];

			descriptor.usage = MTLTextureUsageRenderTarget;
			descriptor.storageMode = MTLStorageModePrivate;
			virtual_display.textures[index] = [device newTextureWithDescriptor:descriptor];
		}
		virtual_display.texture_free[index] = 1;
	}
	/* (made once: a semaphore released below its starting value aborts; virtual_display_stop gives every texture back) */
	if (!virtual_display.free_count)
		virtual_display.free_count = dispatch_semaphore_create(VIRTUAL_DRAWABLES);
	virtual_display.head = virtual_display.count = 0;
	virtual_display.showing = -1;
	virtual_display.shown_at = 0.0;
	virtual_display.shown = virtual_display.refreshes = 0;
	atomic_store(&virtual_display_on, 1);
	virtual_display.thread_started = pthread_create(&virtual_display.thread, NULL, virtual_display_main, NULL) == 0;
	platform_log("Metal: the virtual display refreshes at %.0f Hz with %d drawables (debug.benchmark_virtual_display)", rate,
		VIRTUAL_DRAWABLES);
}

/* stops it once every frame given it has finished on the GPU (the caller has waited); frames not yet up are dropped
from the pacer's slots */
static void virtual_display_stop(void)
{
	int index;

	if (!atomic_load(&virtual_display_on))
		return;
	atomic_store(&virtual_display_on, 0);
	if (virtual_display.thread_started)
		pthread_join(virtual_display.thread, NULL);
	virtual_display.thread_started = 0;
	for (index = 0; index < virtual_display.count; index++)
	{
		struct virtual_frame *frame = virtual_display.queue[(virtual_display.head + index) % VIRTUAL_QUEUE];
		int waited;

		frame_pacer_frame_dropped(&frame->paced);
		/* (its completed handler may run after waitUntilCompleted returns: freed only once it has, else kept) */
		for (waited = 0; waited < 1000 && !atomic_load(&frame->completed); waited++)
			usleep(1000);
		if (atomic_load(&frame->completed))
			free(frame);
	}
	virtual_display.count = 0;
	/* every texture goes back, the one on the virtual screen and the queued frames' */
	for (index = 0; index < VIRTUAL_DRAWABLES; index++)
		if (!virtual_display.texture_free[index])
		{
			virtual_display.texture_free[index] = 1;
			dispatch_semaphore_signal(virtual_display.free_count);
		}
	virtual_display.showing = -1;
	platform_log("Metal: the virtual display stops after %lu frames shown in %lu refreshes", virtual_display.shown,
		virtual_display.refreshes);
}

/* a free texture for the frame, waiting up to a second for one as nextDrawable would; -1 none */
static int virtual_display_take(void)
{
	int index;

	if (dispatch_semaphore_wait(virtual_display.free_count, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)))
		return -1;
	os_unfair_lock_lock(&virtual_display.lock);
	for (index = 0; index < VIRTUAL_DRAWABLES && !virtual_display.texture_free[index]; index++)
		;
	if (index < VIRTUAL_DRAWABLES)
		virtual_display.texture_free[index] = 0;
	os_unfair_lock_unlock(&virtual_display.lock);
	return index < VIRTUAL_DRAWABLES ? index : -1;
}

/* the frame drawn into texture index goes to the virtual screen once commands has finished on the GPU: held at
least hold seconds after the frame before. Returns 0 when the queue is full (the texture goes back) */
__attribute__((unused)) static int virtual_display_present(id<MTLCommandBuffer> commands_of_frame, int index, double hold,
	const struct frame_pacer_frame *paced, int perf, uint64_t perf_frame, uint64_t perf_budget)
{
	struct virtual_frame *frame = calloc(1, sizeof(*frame));
	int queued = 0;

	if (frame)
	{
		frame->texture = index;
		frame->hold = hold;
		frame->paced = *paced;
		frame->perf = perf;
		frame->perf_frame = perf_frame;
		frame->perf_budget = perf_budget;
		[commands_of_frame addCompletedHandler:^(id<MTLCommandBuffer> completed)
		{
			(void)completed;
			atomic_store(&frame->completed, 1);
		}];
		os_unfair_lock_lock(&virtual_display.lock);
		if (virtual_display.count < VIRTUAL_QUEUE)
		{
			virtual_display.queue[(virtual_display.head + virtual_display.count) % VIRTUAL_QUEUE] = frame;
			virtual_display.count++;
			queued = 1;
		}
		os_unfair_lock_unlock(&virtual_display.lock);
	}
	/* (VIRTUAL_QUEUE is more than the drawables, so the queue never fills) */
	_Static_assert(VIRTUAL_QUEUE > VIRTUAL_DRAWABLES, "virtual display queue");
	if (!queued)
	{
		/* (the handler may still run: the frame stays allocated) */
		os_unfair_lock_lock(&virtual_display.lock);
		virtual_display.texture_free[index] = 1;
		os_unfair_lock_unlock(&virtual_display.lock);
		dispatch_semaphore_signal(virtual_display.free_count);
	}
	return queued;
}

/* host_benchmark_presented: a launch on the fixed timestep (debug.benchmark_offscreen) whose frames are shown in
real time for a while, paced by the display as a presented launch's are, and then not again. The pacing
thread starts at the first such frame and stays */
static BOOL fixed_timestep_launch;
static void gpu_metal_benchmark_realtime(int on)
{
	if (!fixed_timestep_launch)
		return;
	visibility_wait = !on;
	/* (debug.benchmark_virtual_display: the run's frames go to the virtual display, not the screen) */
	BOOL virtual_frames = on && host_benchmark_virtual_display();

	if (!virtual_frames && atomic_load(&virtual_display_on))
	{
		if (last_committed)
			[last_committed waitUntilCompleted];
		virtual_display_stop();
	}
	if (virtual_frames)
	{
		/* (pacing_start's flags, which the display link's start would have set) */
		pacing.any_rate = (output_initialize_flags & GPU_INITIALIZE_PACING_ANY_RATE) != 0;
		pacing.refreshes = 1;
		virtual_display_start();
	}
	else if (on && !pacing_thread)
	{
		uint32_t flags = output_initialize_flags;

		pacing_start(flags & ~GPU_INITIALIZE_FIXED_TIMESTEP);
		output_initialize_flags = flags;
	}
	pacing.off = on ? (output_initialize_flags & GPU_INITIALIZE_PACING_OFF) != 0 : YES;
	pacing.last_present = 0;
	pacing.due = 0;
	if (on)
		frame_pacer_start(0);
	else
		frame_pacer_stop();
}

/* whether n refreshes a frame is allowed at this refresh rate: with "tick",
a multiple of 30 frames a second when the display runs at one */
static BOOL pacing_allowed(long n, CFTimeInterval period)
{
	double rate = 1.0 / period;
	long ticks = lround(rate / 30.0);

	if (pacing.any_rate || ticks < 1 || fabs(rate - 30.0 * (double)ticks) > 2.0)
		return n <= 4;
	return ticks % n == 0;
}

static long pacing_step(long n, int direction, CFTimeInterval period)
{
	long step;

	for (step = n + direction; step >= 1 && step <= 4; step += direction)
		if (pacing_allowed(step, period))
			return step;
	return n;
}

static void pacing_set(long refreshes, CFTimeInterval period, const char *why)
{
	platform_log("Metal: pacing %ld refresh%s a frame (%.0f frames a second): %s, slowest frame %.1f ms",
		refreshes, refreshes == 1 ? "" : "es", 1.0 / (period * (double)refreshes), why, pacing.cost * 1000.0);
	pacing.refreshes = refreshes;
	pacing.cost = 0.0;
	pacing.over = 0;
	pacing.since_change = 0;
	pacing.window = 0;
	pacing.misses = 0;
}

/* how long drawable must stay up after the frame before it (0: no minimum),
and how long from now until the next frame should show, in microseconds
(0: unknown); picks the rate for the frames after this one.

Frames are measured by the time between Presents. Present waits in
nextDrawable for a drawable the display has let go of, so once frames are
held for whole refreshes, Presents come that many refreshes apart; one that
comes later stayed up longer than asked (a miss). That works where a
drawable's presented handler never reports a time (a visionOS window, the
simulators). The next frame is due a frame's refreshes after this one, or a
frame's refreshes from now when the game ran late; only how much that lead
varies from frame to frame matters to the blend (render_interpolation.c). */
/* ---------- the frames' context, and the frame log

gpu_frame_context (port/linux/game/scene_class.c): the scene class of the
frames from now on, the most frames a second the device's profile wants for
it (0: every refresh) and the map. The rate is kept by holding each frame up
for the whole number of refreshes that gives it (30 at 60 Hz: two), with
the pacing's own number when that is more.

debug.frame_log ("auto": on an Apple TV, where nothing else can show how a
session went; "on", "off") appends a line to frame-log.txt in the data
folder every FRAME_LOG_SECONDS and whenever the context changes, so a
hand-played session can be read afterwards (tools/frame_log.py):

	frames time=125.0 scene=cutscene level=a10 frames=150 fps=30.0 mean_ms=33.4 p95_ms=33.5 p99_ms=50.1
		late=1 gaps=0 size=1280x720 cap=30 hz=59.9 footprint_mb=512 peak_mb=660 thermal=nominal

time is seconds since the game started drawing; a frame's time is from its
Present to the next; late counts frames that stayed up more refreshes than
asked (one, or the cap's); gaps are waits of a quarter second or more (a
load, the background), which are no frame and are left out of the rest. A
"session" line opens each launch. The cost is one comparison and one stored
number a frame. */

#define FRAME_LOG_SECONDS 5.0
#define FRAME_LOG_TIMES 2048

static struct
{
	uint32_t scene_class, rate;
	char level[32];
} frame_context;

static struct
{
	int on, skip_transition;
	FILE *file;
	CFTimeInterval started, window_started;
	unsigned long frames, late, gaps;
	double seconds;
	float times[FRAME_LOG_TIMES];
	unsigned width, height;
} frame_log;

static int frame_time_compare(const void *left, const void *right)
{
	float a = *(const float *)left, b = *(const float *)right;

	return a < b ? -1 : a > b;
}

/* the window so far as a line, and a new one begun */
static void frame_log_flush(CFTimeInterval now, CFTimeInterval period)
{
	static const char *const scenes[] = { "gameplay", "menu", "cutscene" };

	if (frame_log.file && frame_log.frames)
	{
		unsigned long kept = frame_log.frames < FRAME_LOG_TIMES ? frame_log.frames : FRAME_LOG_TIMES;
		task_vm_info_data_t info;
		mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
		unsigned long long footprint = 0, peak = 0;
		NSProcessInfoThermalState thermal = NSProcessInfo.processInfo.thermalState;

		if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&info, &count) == KERN_SUCCESS)
		{
			footprint = (unsigned long long)info.phys_footprint >> 20;
			peak = (unsigned long long)info.ledger_phys_footprint_peak >> 20;
		}
		qsort(frame_log.times, kept, sizeof(frame_log.times[0]), frame_time_compare);
		fprintf(frame_log.file, "frames time=%.1f scene=%s level=%s frames=%lu fps=%.1f mean_ms=%.1f p95_ms=%.1f p99_ms=%.1f "
			"late=%lu gaps=%lu size=%ux%u cap=%u hz=%.1f footprint_mb=%llu peak_mb=%llu thermal=%s\n",
			now - frame_log.started, frame_context.scene_class < 3 ? scenes[frame_context.scene_class] : "other",
			frame_context.level[0] ? frame_context.level : "none", frame_log.frames,
			frame_log.seconds > 0.0 ? (double)frame_log.frames / frame_log.seconds : 0.0,
			frame_log.seconds * 1000.0 / (double)frame_log.frames, (double)frame_log.times[kept * 95 / 100] * 1000.0,
			(double)frame_log.times[kept * 99 / 100] * 1000.0, frame_log.late, frame_log.gaps, frame_log.width,
			frame_log.height, (unsigned)frame_context.rate, period > 0.0 ? 1.0 / period : 0.0, footprint, peak,
			thermal == NSProcessInfoThermalStateNominal ? "nominal" : thermal == NSProcessInfoThermalStateFair ? "fair" :
			thermal == NSProcessInfoThermalStateSerious ? "serious" : "critical");
		fflush(frame_log.file);
	}
	frame_log.frames = frame_log.late = frame_log.gaps = 0;
	frame_log.seconds = 0.0;
	frame_log.window_started = now;
}

static void frame_log_start(void)
{
	char setting[16];

	host_config_string("debug.frame_log", "auto", setting, sizeof(setting));
#if TARGET_OS_TV
	frame_log.on = strcmp(setting, "off") != 0;
#else
	frame_log.on = !strcmp(setting, "on");
#endif
	if (!frame_log.on)
		return;
	/* (the working directory is the data folder) */
	frame_log.file = fopen("frame-log.txt", "a");
	if (!frame_log.file)
	{
		platform_log("debug.frame_log: cannot open frame-log.txt; no frame log");
		frame_log.on = 0;
		return;
	}
	@autoreleasepool
	{
		NSDateFormatter *format = host_fixed_date_formatter(@"yyyy-MM-dd'T'HH:mm:ssZ", nil);

		fprintf(frame_log.file, "session start=%s build=%s version=%s\n",
			[format stringFromDate:NSDate.date].UTF8String,
			[[NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleVersion"] description].UTF8String ?: "?",
			[host_app_version_description() description].UTF8String ?: "?");
		fflush(frame_log.file);
	}
	frame_log.started = frame_log.window_started = CACurrentMediaTime();
	platform_log("debug.frame_log: frame-log.txt in the data folder, a line every %.0f s and at each change of scene class",
		FRAME_LOG_SECONDS);
}

/* one frame: how long the one before it stayed up, in seconds and refreshes
(0: no frame, a wait), against the refreshes asked */
static void frame_log_frame(CFTimeInterval now, CFTimeInterval interval, long up, long asked, CFTimeInterval period)
{
    if(frame_log.skip_transition) { frame_log.skip_transition=0;return; }
	if (!frame_log.on)
		return;
	if (up <= 0)
	{
		if (interval >= 0.25)
			frame_log.gaps++;
	}
	else
	{
		if (frame_log.frames < FRAME_LOG_TIMES)
			frame_log.times[frame_log.frames] = (float)interval;
		frame_log.frames++;
		frame_log.seconds += interval;
		if (up > asked)
			frame_log.late++;
	}
	if (now - frame_log.window_started >= FRAME_LOG_SECONDS)
		frame_log_flush(now, period);
}

static void gpu_metal_frame_context(uint32_t scene_class, uint32_t frame_rate, const char *level)
{
	CFTimeInterval period;

	if (scene_class == frame_context.scene_class && frame_rate == frame_context.rate &&
		!strncmp(frame_context.level, level ? level : "", sizeof(frame_context.level) - 1))
		return;
	host_benchmark_live_reset();
	os_unfair_lock_lock(&pacing_lock);
	period = refresh_period;
	os_unfair_lock_unlock(&pacing_lock);
	/* (the frames so far were the old context's) */
	if (frame_log.on)
		frame_log_flush(CACurrentMediaTime(), period);
	if (scene_class != frame_context.scene_class)
		host_perf_hooks_dynamic_ignore(DYNAMIC_RESOLUTION_SCENE);
	if (frame_rate != frame_context.rate)
	{
		if (frame_rate)
			platform_log("Metal: at most %u frames a second from here (the device profile's rate for this scene class)",
				(unsigned)frame_rate);
		else
			platform_log("Metal: a frame every refresh again");
	}
	frame_context.scene_class = scene_class;
	frame_context.rate = frame_rate;
	host_frame_rate_scene((double)frame_rate);
	snprintf(frame_context.level, sizeof(frame_context.level), "%s", level ? level : "");
	{
		char closing[512];

		if (metal_ledger_context(&compile_ledger, scene_class == GPU_SCENE_CLASS_MENU, frame_context.level, closing,
			sizeof(closing)))
			compile_ledger_log(closing);
	}
}

/* the refreshes a frame stays up to keep the context's frame rate: 2 for 30
at 60 Hz, 3 at 90; 1 without a rate or when the display is no faster */
static long frame_context_refreshes(CFTimeInterval period)
{
	return frame_pacer_scene_refreshes(period, host_frame_rate_overridden() ? 0.0 : (double)frame_context.rate);
}

/* Holding a frame up for the scene class's refreshes (presentDrawable:afterMinimumDuration:) does
not by itself slow the game: on an Apple TV HD the layer took a frame every refresh for a whole
cutscene while each was asked to stay up two, and a wait measured from the last Present landed
some frames one refresh after the last and some two (35 frames a second for 30). So a Present under
a frame rate waits for the display itself: until the display link has called for as many refreshes
since the last Present as a frame stays up. Presented right after that call, the frame shows at the
next refresh, that many after the one before. A frame that is already late goes at once. */
static void frame_context_wait(BOOL aimed)
{
	static unsigned long presented_at;
	CFTimeInterval period, began = CACurrentMediaTime();
	long refreshes;

	os_unfair_lock_lock(&pacing_lock);
	period = refresh_period;
	os_unfair_lock_unlock(&pacing_lock);
	refreshes = frame_context_refreshes(period);
	/* (a frame the pacer's late start aimed at its slot waited before the game read its input, and is on time as it
	comes: frame_pacer.h, "a late start, extended") */
	if (refreshes > 1 && !aimed)
	{
		/* (a quarter second at most: a display link that stopped must not stop the game) */
		while (atomic_load(&refresh_count) < presented_at + (unsigned long)refreshes && CACurrentMediaTime() - began < 0.25)
			usleep(500);
		/* (not the frame's work: the CPU times in the log leave it out) */
		frame_waits_add_display(CACurrentMediaTime() - began);
	}
	presented_at = atomic_load(&refresh_count);
}

/* ---------- each frame's deadline for the CPU's clock (display.frame_deadline)

Under a frame rate cap the drawing thread waits a large part of each frame,
and the system then lowers the CPU's clock as if the work were light: on an
A9X iPad Pro (d40-maw-fight at 30 frames a second) it fell a step a frame
to its lowest, about a fifth of its highest, and stayed there while frames ran
late, so 89% were on time against 98% at 60. The drawing thread joins an
os_workgroup interval (AudioWorkIntervalCreate) and marks each frame's work,
from the end of one Present to the start of the next, with its deadline: the
frame rate's period (display.frame_rate's cap or a scene class's rate, as
the pacer holds them, else the display's refresh). The system then keeps the
clock that meets the deadline: there 100% were on time, the frame's CPU time
fell from 27.9 to 10.3 ms and the app's CPU time a second by more than half.
Offscreen benchmark frames have no deadline. A Vision Pro's frames are the
Compositor's to time (host_stereo.m), so none of this is compiled there.
display.frame_deadline = false leaves it off. (The workgroup API is meant for
audio's realtime threads; the drawing thread is not one, and the interval's
deadline is what was measured to work. Keep it unless a device says otherwise.)
The work ends before the dispatch's background hold too, and a level load
between Presents stays inside the frame's interval, past its deadline. */
#if !TARGET_OS_VISION
static struct
{
	int state;               /* FRAME_DEADLINE_*: 0 not set up, 1 joined, 2 left (rejoins at the next frame), -1 off */
	os_workgroup_interval_t interval;
	struct os_workgroup_join_token_opaque_s token, producer_token;
	pthread_t thread;        /* the thread that joined: a workgroup is left on the thread that joined it */
	int producer_joined;     /* with the encode thread, the game thread joined as well (frame_deadline_join) */
	int open, start_failed;
	int held;                /* a UIKit dialog is up over the game: no frame joins (gpu_metal_frame_deadline_hold) */
	uint64_t deadline;       /* the open interval's deadline (mach time) */
	mach_timebase_info_data_t timebase;
} frame_deadline;

static void frame_deadline_join(void);

/* the frame's work begins now (Present has returned) */
static void frame_deadline_begin(BOOL offscreen)
{
	double period;

	if (!frame_deadline.state && !offscreen && !frame_deadline.held)
	{
		frame_deadline.state = -1;
		mach_timebase_info(&frame_deadline.timebase);
		if (host_config_boolean("display.frame_deadline", 1))
		{
			if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
			{
				frame_deadline.interval = AudioWorkIntervalCreate("VISR frame", OS_CLOCK_MACH_ABSOLUTE_TIME, NULL);
				int joined = frame_deadline.interval ? os_workgroup_join(frame_deadline.interval, &frame_deadline.token) : -1;

				if (!joined)
				{
					frame_deadline.state = FRAME_DEADLINE_JOINED;
					frame_deadline.thread = pthread_self();
				}
				host_logf(HOST_LOG_INFO, "Metal: each frame's deadline goes to the system (display.frame_deadline): %s",
					!joined ? "on" : frame_deadline.interval ? "the drawing thread could not join the workgroup" :
					"no workgroup interval");
			}
		}
		else
			host_logf(HOST_LOG_INFO, "Metal: display.frame_deadline is off");
	}
	if (frame_deadline_rejoin_wanted(frame_deadline.state, offscreen, frame_deadline.held))
	{
		/* (after gpu_metal_frame_deadline_leave: the same interval, joined again on this thread) */
		if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
		{
			if (os_workgroup_join(frame_deadline.interval, &frame_deadline.token))
				frame_deadline.state = FRAME_DEADLINE_OFF;
			else
			{
				frame_deadline.state = FRAME_DEADLINE_JOINED;
				frame_deadline.thread = pthread_self();
			}
		}
	}
	/* (the encode thread, presenting, joins beside the game thread that joined first when it started mid-session) */
	frame_deadline_join();
	if (frame_deadline.state != FRAME_DEADLINE_JOINED || offscreen)
		return;
	os_unfair_lock_lock(&pacing_lock);
	period = refresh_period;
	os_unfair_lock_unlock(&pacing_lock);
	/* (what the pacer holds: its own refreshes a frame or the scene class's, as the frame's budget counts them) */
	if (period > 0.0)
		period *= fmax(pacing.off ? 1 : pacing.refreshes, frame_context_refreshes(period));
	period = frame_deadline_period(host_frame_rate_target(), period);
	if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
	{
		uint64_t now = mach_absolute_time();

		if (frame_deadline.open)
			os_workgroup_interval_finish(frame_deadline.interval, NULL);
		int started = os_workgroup_interval_start(frame_deadline.interval, now,
			now + (uint64_t)(period * 1e9 * (double)frame_deadline.timebase.denom / (double)frame_deadline.timebase.numer),
			NULL);

		frame_deadline.open = started == 0;
		frame_deadline.deadline = now + (uint64_t)(period * 1e9 * (double)frame_deadline.timebase.denom /
			(double)frame_deadline.timebase.numer);
		if (started && !frame_deadline.start_failed++)
			host_logf(HOST_LOG_ERROR, "Metal: a frame's deadline was refused (os_workgroup_interval_start %d)", started);
	}
}

/* the pacer's late start slept this long after the interval began at Present's return: the frame's work begins now,
toward the same deadline */
/* With the encode thread (debug.encode_thread = "thread") Present runs there, so that thread joins and starts each
frame's interval; the game thread, whose translation is the frame's other half, joins the same workgroup at its next
frame start. The two never touch the interval at once: the game thread does (frame_deadline_late_start) only after
the present barrier, while the encode thread waits for the next frame's records. */
static void frame_deadline_join(void)
{
	if (!frame_deadline_second_join_wanted(frame_deadline.state, pthread_equal(frame_deadline.thread, pthread_self()),
			frame_deadline.producer_joined))
		return;
	if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
		frame_deadline.producer_joined = os_workgroup_join(frame_deadline.interval, &frame_deadline.producer_token) ? -1 :
			1;
}

static void frame_deadline_late_start(double slept)
{
	if (slept < 0.0002 || !frame_deadline.open)
		return;
	if (!frame_deadline_interval_member(pthread_equal(frame_deadline.thread, pthread_self()),
			frame_deadline.producer_joined))
		return;
	if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
	{
		uint64_t now = mach_absolute_time();

		os_workgroup_interval_finish(frame_deadline.interval, NULL);
		frame_deadline.open = now < frame_deadline.deadline &&
			!os_workgroup_interval_start(frame_deadline.interval, now, frame_deadline.deadline, NULL);
	}
}

/* the frame's work ends now (Present is about to wait, or the dispatch to hold in the background). With the encode
thread, a game thread that has not joined (before its first late start, or a join that failed) leaves the end to the
encode thread's present (frame_deadline_interval_member). */
void gpu_metal_frame_deadline_end(void)
{
	if (!frame_deadline_interval_member(pthread_equal(frame_deadline.thread, pthread_self()),
			frame_deadline.producer_joined))
		return;
	if (frame_deadline.open)
	{
		if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
			os_workgroup_interval_finish(frame_deadline.interval, NULL);
		frame_deadline.open = 0;
	}
}

/* The thread is about to run UIKit's own loop (host_benchmark_menu.m's ask): leave the workgroup, since UIKit raises an
   exception when its interval begins on a thread of another workgroup (known-bugs, benchmark menu drag). The next
   shown frame joins again. Does nothing on any thread but the one that joined. */
void gpu_metal_frame_deadline_leave(void)
{
#if HALO_NATIVE_MAC || TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION)
	/* Main handles UI independently; the game thread keeps its membership. */
	if (host_game_thread_enabled()) return;
#endif
	int on_joined_thread = frame_deadline.state == FRAME_DEADLINE_JOINED && pthread_equal(frame_deadline.thread, pthread_self());

	if (!frame_deadline_leave_wanted(frame_deadline.state, on_joined_thread))
		return;
	gpu_metal_frame_deadline_end();
	if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
		os_workgroup_leave(frame_deadline.interval, &frame_deadline.token);
	frame_deadline.state = FRAME_DEADLINE_LEFT;
}

/* The encode thread is about to end or start again (a change of workload context: host_gpu_dispatch.c's rewrap), on the game
thread. When the encode thread is the first member, the game thread, the second, leaves first. The second's try starts
again after a switch (a refused join is not final). */
void gpu_metal_frame_deadline_before_switch(void)
{
	int leaves = frame_deadline_game_thread_leaves_before_switch(frame_deadline.state,
		pthread_equal(frame_deadline.thread, pthread_self()), frame_deadline.producer_joined);

	if (leaves)
	{
		if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
			os_workgroup_leave(frame_deadline.interval, &frame_deadline.producer_token);
	}
	/* (the encode thread's own join, when it is the second member, stays recorded: its end hook leaves it) */
	frame_deadline.producer_joined = frame_deadline_second_after_before_switch(leaves, frame_deadline.producer_joined);
}

/* The encode thread ends (gpu_queue_set_consumer_ending), on the encode thread: it leaves what it joined, since a thread
that ends in a workgroup brings the process down. As the first member it ends the interval it started, and the game thread
joins as the first at its next frame (state "left"). */
void gpu_metal_frame_deadline_encode_thread_ending(void)
{
	int action = frame_deadline_encode_thread_ending(frame_deadline.state,
		pthread_equal(frame_deadline.thread, pthread_self()), frame_deadline.producer_joined);

	if (action == FRAME_DEADLINE_ENDING_NONE)
		return;
	if (frame_deadline.open)
	{
		if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
			os_workgroup_interval_finish(frame_deadline.interval, NULL);
		frame_deadline.open = 0;
	}
	if (@available(iOS 14.0, tvOS 14.0, macOS 11.0, *))
		os_workgroup_leave(frame_deadline.interval, action == FRAME_DEADLINE_ENDING_LEAVE_FIRST ? &frame_deadline.token :
			&frame_deadline.producer_token);
	if (action == FRAME_DEADLINE_ENDING_LEAVE_FIRST)
		frame_deadline.state = FRAME_DEADLINE_LEFT;
	frame_deadline.producer_joined = 0;
}

/* A UIKit dialog goes up over the game, which keeps presenting frames while it is up (host_tv.m's text dialog): the
   game's event pump runs the dialog's animations between frames, and UIKit raises from its own interval there as in
   gpu_metal_frame_deadline_leave (an Apple TV crashed as the text dialog came up). Held, the thread leaves the
   workgroup and no frame joins again until the hold ends; the next shown frame after it joins. */
void gpu_metal_frame_deadline_hold(int held)
{
#if HALO_NATIVE_MAC || TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION)
	/* Main handles UI independently; the game thread keeps its membership. */
	if (host_game_thread_enabled()) return;
#endif
	frame_deadline.held = held != 0;
	if (held)
		gpu_metal_frame_deadline_leave();
}
#else
void gpu_metal_frame_deadline_end(void)
{
}

void gpu_metal_frame_deadline_before_switch(void)
{
}

void gpu_metal_frame_deadline_encode_thread_ending(void)
{
}

void gpu_metal_frame_deadline_leave(void)
{
}

void gpu_metal_frame_deadline_hold(int held)
{
	(void)held;
}
#endif

/* shown: the frame has a drawable, or a texture of the virtual display's */
#if HALO_TURN_WARP_HOST
static BOOL pacing_warp_frame;
#endif
static CFTimeInterval pacing_schedule(BOOL shown, uint32_t *next_frame_due)
{
	CFTimeInterval now = CACurrentMediaTime(), period, hold, interval;
	long context_refreshes;
	uint64_t gpu_total = atomic_load(&pacing_gpu_nanoseconds);
	double cpu, gpu, simulation_cpu, render_cpu, translation_cpu, waited;
	struct frame_waits_taken waits;
	long lower, up;
	int ticks;
	BOOL gpu_measured;

	*next_frame_due = 0;
	host_frame_cpu_split(&simulation_cpu, &render_cpu, &translation_cpu, &ticks);
	waits = frame_waits_take(host_gpu_present_called());
	waited = waits.cpu;
	cpu = pacing.work_started > 0.0 ? now - pacing.work_started - waited : 0.0;
	/* (shadow mode's CPU input also leaves out readback and visibility waits;
	pacing, the benchmark and reports without it keep the plain figure) */
	{
		double perf_cpu = cpu - (host_perf_hooks_dynamic_enabled() ? perf_gpu_waited : 0.0);
		host_perf_hooks_cpu(perf_cpu >= 0.0 ? (uint64_t)(perf_cpu * 1e6) : UINT64_MAX);
	}
	/* (the benchmark's per-frame waits: for the GPU in the frame, and for the workers at the end of the one before) */
	double frame_gpu_waited = perf_gpu_waited, frame_worker_waited = host_benchmark_worker_waited_take();
	perf_gpu_waited = 0.0;
	gpu = (double)(gpu_total - pacing.gpu_counted) / 1e9;
	pacing.gpu_counted = gpu_total;
	/* (no measurement, not an idle GPU: the benchmark keeps it apart) */
	gpu_measured = gpu_metal_gpu_spans(&pacing.gpu_used, &pacing.gpu_refused);
	host_perf_hooks_pacing(waited > 0.0 ? (uint64_t)(waited * 1e6) : 0);
	/* (the row's display wait is inside the frame: not the late start, which is before the controller read; with the
	encode thread, the part of the barrier that is not encoding) */
	host_frame_timeline_waits(waits.display, -1.0);
	interval = pacing.last_present > 0.0 ? now - pacing.last_present : 0.0;
	pacing.last_present = now;
	os_unfair_lock_lock(&pacing_lock);
	period = refresh_period;
	os_unfair_lock_unlock(&pacing_lock);
	/* Match the effective cap and scene hold; unknown periods remain unavailable. */
    double perf_target = host_frame_rate_target();
    double perf_budget = period > 0.0 ? period * fmax(pacing.off ? 1 : pacing.refreshes, frame_context_refreshes(period)) : 0.0;
    if (perf_target > 0.0 && 1.0 / perf_target > perf_budget) perf_budget = 1.0 / perf_target;
    host_perf_hooks_context(8, period > 0.0 ? (uint64_t)(1000.0 / period) : 0);
    host_perf_hooks_budget(perf_budget > 0.0 ? (uint64_t)(perf_budget * 1e6) : UINT64_MAX);
    perf_presentation_budget = perf_budget > 0.0 ? (uint64_t)(perf_budget * 1e6) : 0;
    /* the device benchmark (host_benchmark.m): every presented frame while a run's window is open */
	if (!frame_log.skip_transition)
	{
		host_benchmark_upscaler(metalfx_requested ? "metalfx" : "bilinear", frame_upscale_paths ?: HOST_UPSCALER_NONE);
		host_benchmark_frame(interval, cpu > 0.0 ? cpu : -1.0, gpu_measured ? gpu : -1.0, period >= 1.0 / 240.0 && period <= 1.0 / 20.0 ? period : 0.0,
			simulation_cpu, render_cpu, translation_cpu, ticks);
		host_benchmark_frame_waits(frame_gpu_waited, frame_worker_waited);
		host_benchmark_frame_probe();
	}
	if (!shown || period < 1.0 / 240.0 || period > 1.0 / 20.0)
	{
#if HALO_TURN_WARP_HOST
		/* display.turn_warp: a frame handed to the re-aim has no drawable of its own and is not paced here, but it
		is a frame of the game's: the frame log counts it (its lines, the thermal state among them, are what a device's
		gates read), late against the frame rate's cap alone */
		if (pacing_warp_frame && period >= 1.0 / 240.0 && period <= 1.0 / 20.0)
		{
			double target = host_frame_rate_target();
			long asked = target > 0.0 ? lround(1.0 / (period * target)) : 1;

			frame_log_frame(now, interval, interval > 0.0 && interval < 0.25 ? lround(interval / period) : 0, asked > 1 ? asked : 1, period);
			return 0.0;
		}
#endif
		/* (the one frame an output change skips is this one: frame_log_frame, below, is not reached to end the
		skip, and without this an offscreen benchmark, which has no drawable, would skip every frame after one) */
		frame_log.skip_transition = 0;
		return 0.0;
	}
	if (!pacing_allowed(pacing.refreshes, period))
		pacing.refreshes = 1;
	hold = pacing.off ? 0.0 : period * (double)pacing.refreshes;
	/* the scene class's frame rate, when it asks for more refreshes a frame than the pacing does */
	context_refreshes = frame_context_refreshes(period);
	if (context_refreshes > 1 && hold < period * (double)context_refreshes)
		hold = period * (double)context_refreshes;
	/* how many refreshes the frame before this one stayed up; a quarter
	second or more is a load or the background, not a frame */
	up = interval > 0.0 && interval < 0.25 ? lround(interval / period) : 0;
	{
		/* (a frame is late in the log only past what it was asked to stay up: the pacing's refreshes, the scene
		class's, or a cap's under the display's rate, Low Power Mode's included) */
		long asked = context_refreshes > (pacing.off ? 1 : pacing.refreshes) ? context_refreshes :
			pacing.off ? 1 : pacing.refreshes;
		double target = host_frame_rate_target();
		long target_refreshes = target > 0.0 ? lround(1.0 / (period * target)) : 1;

		frame_log_frame(now, interval, up, target_refreshes > asked ? target_refreshes : asked, period);
	}
	if (up > 0)
	{
		pacing.shown[up > 5 ? 5 : up]++;
		if (!pacing.off && up > pacing.refreshes)
			pacing.misses++;
	}
	if (cpu > 0.0 && pacing.timed < PACING_TIMED_FRAMES)
	{
		pacing.cpu_times[pacing.timed] = cpu;
		pacing.gpu_times[pacing.timed] = gpu;
		pacing.timed++;
	}
	if (frames >= pacing.reported + 600)
	{
		double cpu_median, cpu_high, gpu_median, gpu_high;

		pacing_percentiles(pacing.cpu_times, pacing.timed, &cpu_median, &cpu_high);
		pacing_percentiles(pacing.gpu_times, pacing.timed, &gpu_median, &gpu_high);
		pacing.reported = frames;
		platform_log("Metal: frames shown for 1/2/3/4/5+ refreshes at %.1f Hz: %lu/%lu/%lu/%lu/%lu (pacing %s); "
			"frame CPU %.1f ms, GPU %.1f ms (medians; 95th %.1f, %.1f)", 1.0 / period, pacing.shown[1], pacing.shown[2], pacing.shown[3],
			pacing.shown[4], pacing.shown[5],
			pacing.off ? "off" : pacing.refreshes == 1 ? "1 refresh" : pacing.refreshes == 2 ? "2 refreshes" :
			pacing.refreshes == 3 ? "3 refreshes" : "4 refreshes",
			cpu_median, gpu_median, cpu_high, gpu_high);
		memset(pacing.shown, 0, sizeof(pacing.shown));
		pacing.timed = 0;
	}
	if (pacing.off)
		return 0.0;
	lower = pacing_step(pacing.refreshes, -1, period);
	/* a frame over a quarter second (a load, the background) says nothing
	about the rate */
	if (cpu < 0.25 && gpu < 0.25)
	{
		pacing.cost = fmax(pacing.cost, fmax(cpu, gpu));
		if (fmax(cpu, gpu) > PACING_HEADROOM * period * (double)lower)
			pacing.over++;
	}
	pacing.since_change++;
	if (++pacing.window >= PACING_WINDOW)
	{
		unsigned long misses = pacing.misses;

		pacing.misses = 0;
		pacing.window = 0;
		if (misses >= PACING_MISSES && pacing_step(pacing.refreshes, 1, period) != pacing.refreshes)
			pacing_set(pacing_step(pacing.refreshes, 1, period), period, "frames stayed up longer than asked");
	}
	if (lower != pacing.refreshes && pacing.since_change >= PACING_SETTLE && pacing.over <= PACING_OVER)
		pacing_set(lower, period, "frames fit in fewer refreshes");
	else if (pacing.since_change >= PACING_SETTLE)
	{
		/* start a new measure, so the slowest frame is a recent one */
		pacing.cost = 0.0;
		pacing.over = 0;
		pacing.since_change = 0;
	}
	pacing.due = fmax(pacing.due + hold, now + hold);
	*next_frame_due = (uint32_t)fmax(1.0, (pacing.due - now) * 1e6);
	return hold;
}

/* The phone's drawable is fetched off the game thread. A generation fences
an in-flight nextDrawable across disconnect/reconnect, including reusing the
same phone layer. Only one drawable is held, and only one request is in flight. */
/* probe-region: secondary-drawables */
@interface VISRSecondaryDrawables : NSObject
{
@public
	os_unfair_lock lock;
	CAMetalLayer *layer;
	id<CAMetalDrawable> ready;
	dispatch_semaphore_t wanted;
	unsigned generation, identity;
	BOOL busy;
}
@end
@implementation VISRSecondaryDrawables
@end
static VISRSecondaryDrawables *companion_drawables;
static BOOL companion_statistics;
static gpu_texture companion_target;
static unsigned long companion_shown, companion_unshown;

/* The external display's companion and the Duo's outer display use the same
nonblocking acquisition and generation fence, with separate workers so a
missing cover cannot starve the companion. identity is a second fence for a
layer UIKit reuses across scene generations. */
static void secondary_drawable_request(VISRSecondaryDrawables *__strong *slot, CAMetalLayer *layer, unsigned identity)
{
	if (!*slot && layer)
	{
		VISRSecondaryDrawables *state = [VISRSecondaryDrawables new];
		state->lock = (os_unfair_lock)OS_UNFAIR_LOCK_INIT;
		state->wanted = dispatch_semaphore_create(0);
		*slot = state;
		NSThread *thread = [[NSThread alloc] initWithBlock:^{
			for (;;)
			{
				dispatch_semaphore_wait(state->wanted, DISPATCH_TIME_FOREVER);
				@autoreleasepool
				{
					os_unfair_lock_lock(&state->lock);
					CAMetalLayer *requested = state->layer;
					unsigned generation = state->generation;
					os_unfair_lock_unlock(&state->lock);
					/* nil is a skipped frame, never a reason to spin. */
					id<CAMetalDrawable> next = [requested nextDrawable];
					os_unfair_lock_lock(&state->lock);
					if (generation == state->generation && requested == state->layer)
						state->ready = next;
					state->busy = NO;
					os_unfair_lock_unlock(&state->lock);
				}
			}
		}];
		thread.name = @"Secondary drawables";
		thread.qualityOfService = NSQualityOfServiceUserInteractive;
		[thread start];
	}
	VISRSecondaryDrawables *state = *slot;
	if (!state) return;
	os_unfair_lock_lock(&state->lock);
	if (layer != state->layer || identity != state->identity)
	{
		state->generation++;
		state->identity = identity;
		state->layer = layer;
		state->ready = nil;
	}
	if (layer && !state->ready && !state->busy)
	{
		state->busy = YES;
		dispatch_semaphore_signal(state->wanted);
	}
	os_unfair_lock_unlock(&state->lock);
}

#if HALO_DUO_DUAL
static id<CAMetalDrawable> secondary_drawable_take(VISRSecondaryDrawables *__strong *slot,
	CAMetalLayer *layer, unsigned identity)
{
	secondary_drawable_request(slot, layer, identity);
	VISRSecondaryDrawables *state = *slot;
	if (!state) return nil;
	os_unfair_lock_lock(&state->lock);
	id<CAMetalDrawable> drawable = state->ready;
	state->ready = nil;
	os_unfair_lock_unlock(&state->lock);
	/* Replenish immediately; waiting until the next frame would halve the cover rate. */
	secondary_drawable_request(slot, layer, identity);
	return drawable;
}
#endif
/* probe-region-end: secondary-drawables */

static void companion_drawable_request(CAMetalLayer *phone)
{
	secondary_drawable_request(&companion_drawables, phone, 0);
}

static uint32_t gpu_metal_companion_size(uint32_t *width, uint32_t *height)
{
	CAMetalLayer *phone = host_external_active() ? (__bridge CAMetalLayer *)host_external_phone_layer() : nil;
	*width = *height = 0;
	if (phone)
	{
		CGSize size = phone.drawableSize;
		*width = (uint32_t)size.width;
		*height = (uint32_t)size.height;
	}
	companion_drawable_request(phone);
	return *width > 0 && *height > 0;
}

static void gpu_metal_companion_set(gpu_texture target)
{
	companion_target = target;
}

/* Called after committing the display frame, on the same command queue.
The buffer retains its texture even if the front end expires the target.
Nothing here waits for either a drawable or GPU completion. */
static void companion_present(BOOL main_shown)
{
	gpu_texture target = companion_target;
	companion_target = 0;
	if (!target || !host_external_active() || !companion_drawables)
		return;
	MetalTexture *record = texture_record(target);
	os_unfair_lock_lock(&companion_drawables->lock);
	id<CAMetalDrawable> drawable = main_shown ? companion_drawables->ready : nil;
	if (main_shown)
		companion_drawables->ready = nil;
	os_unfair_lock_unlock(&companion_drawables->lock);
	if (!drawable || !record || !record->texture)
		companion_unshown++;
	else
	{
		id<MTLCommandBuffer> buffer = [queue commandBuffer];
		MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
		pass.colorAttachments[0].texture = drawable.texture;
		pass.colorAttachments[0].loadAction = MTLLoadActionClear;
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 1);
		struct halo_display_size fit = halo_display_present_size(drawable.texture.width, drawable.texture.height,
			record->texture.width, record->texture.height);
		float brightness = (float)host_external_companion_dim();
		id<MTLRenderCommandEncoder> present = [buffer renderCommandEncoderWithDescriptor:pass];
		present.label = @"companion present";
		[present setRenderPipelineState:quad_pipeline(companion_function, drawable.texture.pixelFormat)];
		[present setViewport:(MTLViewport){(double)((drawable.texture.width-fit.width)/2),
			(double)((drawable.texture.height-fit.height)/2), (double)fit.width, (double)fit.height, 0, 1}];
		[present setFragmentTexture:record->texture atIndex:0];
		[present setFragmentSamplerState:present_sampler atIndex:0];
		[present setFragmentBytes:&brightness length:sizeof(brightness) atIndex:0];
		[present drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
		[present endEncoding];
		host_present_stall_note();
		[buffer presentDrawable:drawable];
		[buffer addCompletedHandler:^(id<MTLCommandBuffer> completed) {
			if (completed.status == MTLCommandBufferStatusError)
				platform_log("companion: present failed: %s", completed.error.description.UTF8String);
		}];
		[buffer commit];
		companion_shown++;
	}
	companion_drawable_request((__bridge CAMetalLayer *)host_external_phone_layer());
	if (companion_statistics && (companion_shown + companion_unshown) >= 60)
	{
		platform_log("companion: %lu frames submitted, %lu skipped (phone drawable or main frame unavailable)",
			companion_shown, companion_unshown);
		companion_shown = companion_unshown = 0;
	}
}

/* what the present does with this picture's bits in a drawable of this format. (The CRT only over Hardcore's 480-line
picture: until the next level a mode change can leave the picture at the device's size) */
static enum present_dither_state present_state(id<MTLTexture> picture, MTLPixelFormat format)
{
	return present_dither_state(picture.pixelFormat, format, crt_function && picture.height <= 540 && crt_enabled);
}

/* The present's one draw, whichever display it is on: the picture, or a player's crop of it (four fractions, x y width
height; NULL, the whole), with the CRT, the dither or neither, for the drawable's own format, which follows the
picture's (layer_format_follow). */
static void present_quad(id<MTLRenderCommandEncoder> encoder, id<MTLTexture> picture, const float *crop,
	MTLViewport viewport, MTLPixelFormat format, enum present_dither_state dither_state)
{
	static const float whole[4] = { 0.0f, 0.0f, 1.0f, 1.0f };
	const float *part = crop ? crop : whole;

	if (dither_state == PRESENT_DITHER_CRT)
	{
		float sizes[4] = { roundf((float)picture.width * part[2]), roundf((float)picture.height * part[3]),
			(float)viewport.width, (float)viewport.height };

		[encoder setRenderPipelineState:quad_pipeline(crt_function, format)];
		[encoder setFragmentBytes:sizes length:sizeof(sizes) atIndex:0];
	}
	/* display.scene_precision: the dither where the picture has more bits than the drawable (never from an
	8-bit frame: nothing is left to dither), and debug.precision_ramp's test ramp */
	else if (dither_state == PRESENT_DITHER_ON || dither_state == PRESENT_DITHER_RAMP)
	{
		float dither[4] = { atomic_load(&present_dither_on) ? 1.0f / format_levels(format) : 0.0f,
			precision_ramp ? 1.0f : 0.0f, 0.0f, 0.0f };

		[encoder setRenderPipelineState:quad_pipeline(present_dither_function, format)];
		[encoder setFragmentBytes:dither length:sizeof(dither) atIndex:0];
		[encoder setFragmentTexture:dither_noise atIndex:1];
	}
#if HALO_DUO_DUAL
	else if (crop)
		[encoder setRenderPipelineState:quad_pipeline(duo_function, format)];
#endif
	else
		[encoder setRenderPipelineState:quad_pipeline(present_fragment, format)];
	/* (every present fragment reads its HDR light sources' cap at 1 and the crop at 2; one that does not ignores it) */
	{
		float cap[4];

		hdr_cap_parameters(format, picture, cap);
		[encoder setFragmentBytes:cap length:sizeof(cap) atIndex:1];
	}
	[encoder setFragmentBytes:part length:4 * sizeof(float) atIndex:2];
	[encoder setViewport:viewport];
	[encoder setFragmentTexture:picture atIndex:0];
	[encoder setFragmentSamplerState:present_sampler atIndex:0];
	[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
}

/* a layer's format, set on the main thread with the turn warp's presenter held off from here until it is settled there,
whichever layer it is: the presenter never draws to the Duo's cover, but both displays go through one window server, and
a pause costs nothing while the presenter is idle. One it refuses is logged once and never asked for again */
static void layer_format_set(CAMetalLayer *target, MTLPixelFormat wanted, _Atomic(uint32_t) *refused, const char *name)
{
	host_turn_warp_pause();
	host_main_async(^{
		MTLPixelFormat reported = MTLPixelFormatInvalid;

		@try
		{
			target.pixelFormat = wanted;
			reported = target.pixelFormat;
		}
		@catch (NSException *exception)
		{
			platform_log("Metal: the %s refused %s: %s", name, pixel_format_name(wanted), exception.reason.UTF8String);
		}
		if (reported != wanted)
		{
			atomic_fetch_or(refused, layer_format_bit(wanted));
			target.pixelFormat = MTLPixelFormatBGRA8Unorm;
			hdr_layer_configure(target);
			platform_log("Metal: the %s reports %s (%lu) for %s; it stays bgra8%s", name, pixel_format_name(reported),
				(unsigned long)reported, pixel_format_name(wanted), wanted == MTLPixelFormatRGBA16Float ?
				" until the next frame asks for the 10-bit layer, and HDR stays off from the next level" : "");
		}
		else
		{
			platform_log("Metal: the %s is %s (%lu)", name, pixel_format_name(wanted), (unsigned long)wanted);
			/* (the float layer is the extended-range one, and any other is not: HDR light sources) */
			hdr_layer_configure(target);
		}
		host_turn_warp_resume();
	});
}

#if HALO_DUO_DUAL
/* display.two_screens: the frame holds two stacked player views
(compute_window_bounds shapes them for their displays); player 1's crop
(HALO_VIEW_INNER) fills the game's drawable, which in the laptop L is the upper
half's layer (host_external.m posture_picture), and player 2's crop
(HALO_VIEW_COVER) goes to the outer display's layer (host_duo_dual.m).
debug.duo_dual_simulate draws both into the game's drawable instead: player 1
on the left half, player 2 at the cover's shape on the right. */
static VISRSecondaryDrawables *duo_drawables;
static struct host_duo_dual_snapshot duo_logged;
static double duo_logged_aspect;
static int duo_layout_active;
static const char *duo_inactive_reason;
#if !TARGET_OS_SIMULATOR
static unsigned duo_first_generation = ~0u;
#endif
static os_unfair_lock duo_pacing_lock = OS_UNFAIR_LOCK_INIT;
static struct host_duo_pacing duo_pacing;
static unsigned duo_pacing_generation = ~0u;

/* A frame with the cover connected: the cover's own pacing line (the frame pacer's and the encoder's are the inner
display's). A new cover scene starts a new window. */
static void duo_pacing_note(unsigned generation, BOOL had_drawable)
{
	struct host_duo_pacing_report report;
	os_unfair_lock_lock(&duo_pacing_lock);
	if (duo_pacing_generation != generation)
	{
		duo_pacing_generation = generation;
		memset(&duo_pacing, 0, sizeof(duo_pacing));
	}
	int done = host_duo_pacing_frame(&duo_pacing, had_drawable, &report);
	os_unfair_lock_unlock(&duo_pacing_lock);
	if (done)
		host_logf(HOST_LOG_INFO, "duo dual: cover: of the last %u frames, %u shown, %u had no drawable ready, %u given up; "
			"%u came over 1.5 times the median %.1f ms after the one before (longest %.1f ms) t=%.3f",
			report.frames, report.shown, report.missing, report.unshown, report.late, report.median * 1000.0,
			report.longest * 1000.0, CACurrentMediaTime());
	if (done && report.lags)
		host_logf(HOST_LOG_INFO, "duo dual: latency: %u frames on both displays; the cover's came %.1f ms after the inner "
			"display's (median; most %.1f ms) t=%.3f", report.lags, report.lag * 1000.0, report.lag_longest * 1000.0,
			CACurrentMediaTime());
}

#if !TARGET_OS_SIMULATOR
/* debug.latency_log: when a display showed the frame (the latency line's times are the inner display's) */
static void duo_pair_note(id<CAMetalDrawable> drawable, int cover)
{
	uint64_t frame = host_frame_timeline_frame_id();

	if (!host_frame_timeline_logging()) return;
	[drawable addPresentedHandler:^(id<MTLDrawable> shown) {
		os_unfair_lock_lock(&duo_pacing_lock);
		host_duo_pacing_pair(&duo_pacing, frame, cover, shown.presentedTime);
		os_unfair_lock_unlock(&duo_pacing_lock);
	}];
}
#endif

/* the cover's layer in the format of the game's own, so both displays show the same gradients */
static void duo_cover_format_follow(CAMetalLayer *cover)
{
	static __weak CAMetalLayer *asked_layer;
	static MTLPixelFormat asked;
	static _Atomic(uint32_t) refused;
	MTLPixelFormat wanted = layer_format_asked;

	if ((atomic_load(&layer_formats_refused) | atomic_load(&refused)) & layer_format_bit(wanted))
		wanted = MTLPixelFormatBGRA8Unorm;
	if (cover == asked_layer && wanted == asked)
		return;
	asked_layer = cover;
	asked = wanted;
	if (cover.pixelFormat != wanted)
		layer_format_set(cover, wanted, &refused, "cover's layer");
}

static double duo_upright_aspect(const struct host_duo_dual_snapshot *state, id<MTLTexture> target)
{
	/* (the simulated layout draws two displays of the cover's shape, side by side) */
	if (state->simulate) return state->cover_height > 0 ? state->cover_width / state->cover_height : 0;
	return target.height ? (double)target.width / target.height : 0;
}

/* The simulated displays at their own shape, the game's own screen's view on the left and the cover on the right, a gap between. */
static struct host_duo_rect duo_simulated_display(int half, double width, double height, const struct host_duo_dual_snapshot *state)
{
	return host_duo_dual_fit((struct host_duo_rect){width * (half * 0.5 + 0.005), 0, width * 0.49, height},
		state->cover_width, state->cover_height);
}

/* *cover is the cover's drawable for this frame, or nil: with the layout active it gets player 2's crop; while the
cover scene is connected but the frame is not two player views (menus, loading, a cinematic) it gets the whole
picture, so the cover never holds a stale frame that looks like a hang (*whole). */
static BOOL duo_prepare(struct host_duo_dual_snapshot *state, id<CAMetalDrawable> __strong *cover, BOOL *whole,
	id<MTLTexture> target, BOOL ordinary_display)
{
	*whole = NO;
	duo_view_count = host_duo_dual_viewports_take(duo_views);
	host_duo_dual_snapshot(state);
	const char *reason = state->reason ? state->reason : "setting off";
	BOOL active = state->enabled && state->want_layout;
	if (active && (!ordinary_display || !target || host_external_active()))
	{
		active = NO; reason = "another presentation output active";
	}
	if (active && !state->simulate)
	{
		/* The policy follows the same posture, but the picture may not have moved to the upper half yet. */
		struct host_posture_layout posture;
		host_posture_layout_snapshot(&posture);
		if (!posture.laptop)
		{
			active = NO; reason = "upper-half picture not active";
		}
	}
	if (active && !host_duo_dual_viewports_valid(duo_view_count, duo_views))
	{
		active = NO; reason = "not exactly 2 local player viewports";
	}
	double upright_aspect = active ? duo_upright_aspect(state, target) : 0;
	if (active && (!isfinite(upright_aspect) || upright_aspect <= 0 || state->cover_width <= 0 || state->cover_height <= 0))
	{
		active = NO; reason = "geometry unavailable";
	}
	CAMetalLayer *cover_layer = nil;
	if (state->enabled && !state->simulate && ordinary_display && target)
	{
		unsigned generation;
		cover_layer = CFBridgingRelease(host_duo_dual_cover_acquire(&generation));
		if (generation != state->generation)
			cover_layer = nil;
		if (active && !cover_layer)
		{
			active = NO; reason = "cover scene disconnected";
		}
	}
	if (active && (!duo_function || !quad_pipeline(duo_function, target.pixelFormat) ||
		(cover_layer && !quad_pipeline(duo_function, cover_layer.pixelFormat))))
	{
		active = NO; reason = "present pipeline unavailable";
	}
	if (!active && cover_layer && !(duo_function && quad_pipeline(duo_function, cover_layer.pixelFormat)))
		cover_layer = nil;
	*whole = !active && cover_layer;
	secondary_drawable_request(&duo_drawables, cover_layer, state->generation);
	*cover = nil;
	if (cover_layer && duo_drawables)
	{
		*cover = secondary_drawable_take(&duo_drawables, cover_layer, state->generation);
		/* Recheck the scene after taking a drawable, even if UIKit reused its layer. */
		unsigned generation;
		CAMetalLayer *current = CFBridgingRelease(host_duo_dual_cover_acquire(&generation));
		if (current != cover_layer || generation != state->generation)
		{
			if (active) reason = "cover scene disconnected";
			active = NO; *whole = NO; *cover = nil;
			secondary_drawable_request(&duo_drawables, nil, generation);
		}
	}
	if (cover_layer)
		duo_cover_format_follow(cover_layer);
	if (cover_layer)
		duo_pacing_note(state->generation, *cover != nil);
	if (active)
	{
		if (!duo_layout_active || duo_logged.generation != state->generation ||
			duo_logged.simulate != state->simulate || duo_logged_aspect != upright_aspect ||
			duo_logged.cover_width != state->cover_width || duo_logged.cover_height != state->cover_height)
		{
			host_logf(HOST_LOG_INFO, "duo dual: layout active, without the upscaler (inner drawable %lux%lu, upright aspect %.3f, cover=%.0fx%.0f)%s t=%.3f",
				(unsigned long)target.width, (unsigned long)target.height, upright_aspect,
				state->cover_width, state->cover_height, state->simulate ? " simulated" : "",
				CACurrentMediaTime());
			duo_logged = *state;
			duo_logged_aspect = upright_aspect;
		}
		duo_inactive_reason = NULL;
	}
	else if ((state->enabled || duo_layout_active) &&
		(!duo_inactive_reason || strcmp(reason, duo_inactive_reason)))
	{
		host_logf(HOST_LOG_INFO, "duo dual: layout inactive (%s) t=%.3f", reason, CACurrentMediaTime());
		duo_inactive_reason = reason;
	}
	duo_layout_active = active;
	double pixels_high[2] = {state->cover_height, (double)target.height};
	if (state->simulate)
		pixels_high[0] = pixels_high[1] = duo_simulated_display(0, target.width, target.height, state).height;
	host_duo_dual_presenting(active ? state : NULL, upright_aspect, pixels_high, active || cover_layer != nil);
	return active;
}

static void duo_draw(id<MTLRenderCommandEncoder> encoder, id<MTLTexture> picture,
	const float *source, struct host_duo_rect destination, MTLPixelFormat format)
{
	float crop[4];
	host_duo_dual_trim(source, picture.width, picture.height, destination, crop);
	struct host_duo_rect fit = host_duo_dual_fit(destination, picture.width * crop[2], picture.height * crop[3]);
	if (fabs(fit.width - destination.width) < 1 && fabs(fit.height - destination.height) < 1) fit = destination;
	if (fit.width <= 0 || fit.height <= 0) return;
	present_quad(encoder, picture, crop, (MTLViewport){fit.x, fit.y, fit.width, fit.height, 0, 1}, format,
		present_state(picture, format));
}

static void duo_draw_inner(id<MTLRenderCommandEncoder> encoder, id<MTLTexture> picture,
	id<MTLTexture> target, const struct host_duo_dual_snapshot *state)
{
	double width = target.width, height = target.height;
	if (!state->simulate)
	{
		duo_draw(encoder, picture, host_duo_dual_crop(duo_views, 0), (struct host_duo_rect){0, 0, width, height}, target.pixelFormat);
		return;
	}
	for (int half = 0; half < 2; half++)
	{
		duo_draw(encoder, picture, host_duo_dual_crop(duo_views, half), duo_simulated_display(half, width, height, state),
			target.pixelFormat);
	}
}

static void duo_draw_cover(id<CAMetalDrawable> cover, id<MTLTexture> picture,
	const struct host_duo_dual_snapshot *state, BOOL whole)
{
	static const float everything[4] = {0, 0, 1, 1};
	if (!cover) return;
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	pass.colorAttachments[0].texture = cover.texture;
	pass.colorAttachments[0].loadAction = MTLLoadActionClear;
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 1);
	id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
	if (!encoder)
	{
		host_logf(HOST_LOG_ERROR, "duo dual: error: cover encoder unavailable");
		return;
	}
	encoder.label = @"duo cover present";
	struct host_duo_rect display = {0, 0, cover.texture.width, cover.texture.height};
	/* (a whole frame is laid out for the game's own screen: the cover fits it clear of its own cutout) */
	duo_draw(encoder, picture, whole ? everything : host_duo_dual_crop(duo_views, 1),
		whole ? host_duo_dual_safe(display, state->cover_insets) : display, cover.texture.pixelFormat);
	[encoder endEncoding];
#if !TARGET_OS_SIMULATOR
	duo_pair_note(cover, 1);
	unsigned shown_generation = state->generation;
	[cover addPresentedHandler:^(id<MTLDrawable> shown) {
		os_unfair_lock_lock(&duo_pacing_lock);
		if (duo_pacing_generation == shown_generation)
			host_duo_pacing_shown(&duo_pacing, shown.presentedTime);
		os_unfair_lock_unlock(&duo_pacing_lock);
	}];
	if (duo_first_generation != state->generation)
	{
		duo_first_generation = state->generation;
		[cover addPresentedHandler:^(id<MTLDrawable> shown) {
			(void)shown;
			host_logf(HOST_LOG_INFO, "duo dual: first drawable presented t=%.3f", CACurrentMediaTime());
		}];
	}
#else
	(void)state;
#endif
	[commands presentDrawable:cover];
	[commands addCompletedHandler:^(id<MTLCommandBuffer> completed) {
		if (completed.error) host_logf(HOST_LOG_ERROR, "duo dual: error: present: %s", completed.error.description.UTF8String);
	}];
}
#endif

/* display.frame_rate in the Mac app (host_gpu_dispatch.c): when the setting
is "unlimited" or a cap above the display's rate, frames stop waiting for the
display's refresh. The layer no longer holds a drawable back for the refresh
(displaySyncEnabled), so a drawable comes back as soon as the window server
lets go of one. Present still waits for it in nextDrawable, as a frame at the
display's rate does: drawing frames there is no drawable for, and not showing
them, cost three quarters of the work on a light level (2,550 frames drawn a
second, 585 shown, on an M6 Mac mini) and showed no more of them. Behind a
locked or hidden screen the wait is the window server's pace (two drawables a
refresh) or nextDrawable's one-second timeout, as for a frame at the
display's rate. A cap at or under the display's rate keeps the refresh wait
too, so those frames don't tear, and host_frame_rate_limit holds the cap. The
display's rate is the pacing clock's, which starts a few frames in (not at
all with debug.fixed_timestep, where only "unlimited" lifts the wait).
Returns whether frames go unsynchronized. The layer is changed on the main
thread, and only when the wanted value changes, inside the turn-warp presenter's
gate (host_turn_warp_pause): the frame path only notes what it wants. */
static BOOL frame_rate_sync(void)
{
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
	static int sync_asked = -1;
	/* weak, so a freed layer reads nil and a new one at the same address still counts as new */
	static __weak CAMetalLayer *sync_layer;
	double cap = host_frame_rate_cap();
	CFTimeInterval period;
	BOOL sync;

	os_unfair_lock_lock(&pacing_lock);
	period = refresh_period;
	os_unfair_lock_unlock(&pacing_lock);
	sync = !host_frame_rate_unlimited() && !(period > 0.0 && cap > 1.0 / period + 0.5);
	if (@available(macCatalyst 13.1, *))
	{
		if (sync_asked != (int)sync || sync_layer != layer)
		{
			CAMetalLayer *target = layer;

			sync_asked = sync;
			sync_layer = layer;
			host_turn_warp_pause();
			host_main_async(^{
				if (target.displaySyncEnabled != sync)
				{
					target.displaySyncEnabled = sync;
					platform_log("Metal: frames %s the display's refresh (display.frame_rate)", sync ? "wait for" :
						"no longer wait for");
				}
				host_turn_warp_resume();
			});
		}
		return !sync;
	}
#endif
	return NO;
}

/* the display's 60 Hz blank for the game's vertical blank thread
(d3d8_device.c), which the pacer keeps from the display link's refreshes */
static uint32_t gpu_metal_vertical_blank_wait(void)
{
	return frame_pacer_vertical_blank_wait();
}

/* the game's start of a frame, before it reads input: the pacer may wait
(display.late_start), and is told what the GPU's frames have been costing */
static void gpu_metal_frame_start(void)
{
#if HALO_FRAME_PACING
	static uint64_t counted;
	double slept;
	uint64_t total = atomic_load(&pacing_gpu_nanoseconds);

	frame_pacer_gpu_time((double)(total - counted) / 1e9);
	/* (the debug.rt_object_shadows spike's cost runs: HALO_RT_GPU_LOG in the app's environment logs the GPU time
	of every 300 frames' completed command buffers, median and mean a frame) */
	{
		static int rt_gpu_log = -1;
		static double times[300];
		static int timed;
		static unsigned long blocks;
		/* (traced shadows: whether the frame before encoded a resolve, since a frame's command buffers complete
		about a frame after it is encoded; the split below is that approximation) */
		static unsigned char resolved[300], resolved_before;
		static uint64_t resolve_pixels;
		static unsigned long resolve_count;

		if (rt_gpu_log < 0)
			rt_gpu_log = host_development_getenv("HALO_RT_GPU_LOG") != NULL;
		if (rt_gpu_log && counted)
		{
			uint32_t resolves = atomic_exchange_explicit(&traced_resolves_logged, 0, memory_order_relaxed);

			resolve_count += resolves;
			resolve_pixels += atomic_exchange_explicit(&traced_resolve_pixels_logged, 0, memory_order_relaxed);
			resolved[timed] = resolved_before;
			resolved_before = resolves != 0;
			times[timed++] = (double)(total - counted) / 1e6;
			if (timed == 300)
			{
				double sorted[300], with[300], without[300], sum = 0.0;
				int index, with_count = 0, without_count = 0;

				memcpy(sorted, times, sizeof(sorted));
				qsort(sorted, 300, sizeof(double), compare_times);
				for (index = 0; index < 300; index++)
				{
					sum += times[index];
					if (resolved[index])
						with[with_count++] = times[index];
					else
						without[without_count++] = times[index];
				}
				qsort(with, (size_t)with_count, sizeof(double), compare_times);
				qsort(without, (size_t)without_count, sizeof(double), compare_times);
				platform_log("rt-gpu: block %lu traced resolves: %lu, %d frames after one (GPU median %.3f ms, p90 %.3f ms), "
					"%d without (median %.3f ms, p90 %.3f ms); %.0f thousand pixels a resolve", blocks, resolve_count,
					with_count, with_count ? with[with_count / 2] : 0.0, with_count ? with[with_count * 9 / 10] : 0.0,
					without_count, without_count ? without[without_count / 2] : 0.0,
					without_count ? without[without_count * 9 / 10] : 0.0,
					resolve_count ? (double)resolve_pixels / (double)resolve_count / 1000.0 : 0.0);
				resolve_pixels = 0;
				resolve_count = 0;
				/* and the process's CPU time (every thread, user and system) and the wall time a frame, over the block */
				{
					static double cpu_before, wall_before;
					struct rusage usage;
					double cpu_now, wall_now = CACurrentMediaTime();

					getrusage(RUSAGE_SELF, &usage);
					cpu_now = (double)usage.ru_utime.tv_sec + (double)usage.ru_utime.tv_usec / 1e6 +
						(double)usage.ru_stime.tv_sec + (double)usage.ru_stime.tv_usec / 1e6;
					platform_log("rt-gpu: block %lu (frames to %lu): GPU median %.3f ms, mean %.3f ms, p90 %.3f ms; "
						"process CPU %.3f ms, wall %.3f ms a frame", blocks++, frames, sorted[150], sum / 300.0, sorted[270],
						cpu_before > 0.0 ? (cpu_now - cpu_before) * 1000.0 / 300.0 : 0.0,
						wall_before > 0.0 ? (wall_now - wall_before) * 1000.0 / 300.0 : 0.0);
					cpu_before = cpu_now;
					wall_before = wall_now;
				}
				/* (and the process's memory, for display.shader_library measurements) */
				{
					task_vm_info_data_t info;
					mach_msg_type_number_t info_count = TASK_VM_INFO_COUNT;

					if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&info, &info_count) == KERN_SUCCESS)
						platform_log("rt-gpu: block %lu memory: footprint %.1f MB", blocks - 1,
							(double)info.phys_footprint / 1048576.0);
				}
				timed = 0;
			}
		}
	}
	counted = total;
	/* (debug.benchmark_offscreen: nothing waits on the display) */
	slept = CACurrentMediaTime();
	/* (display.frame_pacing's whole-refresh holds are a share of the display the late start does not follow) */
	if (!render_offscreen_active())
		frame_pacer_frame_start(pacing.off);
	slept = CACurrentMediaTime() - slept;
	/* the late start's sleep is a wait, not the frame's work: it leaves the frame's CPU time, and the frame's deadline
	interval starts after it (the input latency audit, revision 2 item 1) */
	frame_waits_add_game(slept);
#if !TARGET_OS_VISION
	frame_deadline_join();
	frame_deadline_late_start(slept);
	if (!render_offscreen_active())
		host_frame_timeline_late_start(slept);
#endif
#endif
}

/* debug.benchmark_offscreen (host_benchmark_offscreen.h): the texture a frame
is drawn into in place of the drawable it would have had, the same size and
format, never shown */
static id<MTLTexture> offscreen_target(void)
{
	static id<MTLTexture> target;
	CGSize size = layer.drawableSize;
	NSUInteger width = (NSUInteger)size.width, height = (NSUInteger)size.height;

	if (!width || !height)
		return nil;
	if (!target || target.width != width || target.height != height || target.pixelFormat != layer.pixelFormat)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:layer.pixelFormat
			width:width height:height mipmapped:NO];

		descriptor.usage = MTLTextureUsageRenderTarget;
		descriptor.storageMode = MTLStorageModePrivate;
		target = [device newTextureWithDescriptor:descriptor];
	}
	return target;
}

#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
/* display.frame_source = "system" (host_frame_pacer.h): the system's own
pacer, a CAMetalDisplayLink (iOS 17, tvOS 17, macOS 14), hands over one
drawable for each refresh, on a thread of its own since the game's thread
never returns to a run loop, and Present takes the latest. One the game
was too late for is let go when the next comes. The pacer asks for the
delay it keeps (preferredFrameLatency) and has no rules of its own here. */
static struct
{
	BOOL active;
	dispatch_semaphore_t came;
	/* a retained id<CAMetalDrawable>, or NULL */
	_Atomic(void *) ready;
} system_frames;

API_AVAILABLE(ios(17.0), tvos(17.0), macCatalyst(17.0), macos(14.0))
@interface SystemFrames : NSObject <CAMetalDisplayLinkDelegate>
@end

@implementation SystemFrames
- (void)metalDisplayLink:(CAMetalDisplayLink *)link needsUpdate:(CAMetalDisplayLinkUpdate *)update
{
#if HALO_NATIVE_MAC
    float rate = (float)host_macos_refresh_rate();
    if (link.preferredFrameRateRange.maximum != rate)
        link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(80, rate), rate, rate);
#endif
	void *stale = atomic_exchange(&system_frames.ready, (__bridge_retained void *)update.drawable);

	(void)link;
	if (stale)
		(void)(__bridge_transfer id<CAMetalDrawable>)stale;
	else
		dispatch_semaphore_signal(system_frames.came);
}
@end

static NSThread *system_frames_thread;
static id system_frames_link;
static void system_frames_start(void)
{
	if (!frame_pacer_wants_system_source())
		return;
#if HALO_TURN_WARP_HOST
	/* display.turn_warp: the re-aim's own display link takes the layer's drawables */
	if (host_turn_warp_presenting())
		return;
#endif
	if (@available(iOS 17.0, tvOS 17.0, macCatalyst 17.0, macOS 14.0, *))
	{
		int latency = frame_pacer_in_flight();
		NSThread *thread;

		system_frames.came = dispatch_semaphore_create(0);
        dispatch_semaphore_t started=dispatch_semaphore_create(0);
        CAMetalLayer *output_layer=layer;
#if HALO_NATIVE_MAC
        float native_rate=(float)host_macos_refresh_rate();
#endif
        BOOL create_on_worker=host_on_main_thread();
        __block CAMetalDisplayLink *created_link;
        __block SystemFrames *frames_delegate;
        dispatch_block_t create_link=^{
			created_link = [[CAMetalDisplayLink alloc] initWithMetalLayer:output_layer];
			frames_delegate = [SystemFrames new];

			created_link.delegate = frames_delegate;
			if (latency)
				created_link.preferredFrameLatency = (float)latency;
#if HALO_NATIVE_MAC
            float rate=native_rate;
#elif TARGET_OS_VISION
            float rate=120;
#else
            float rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond;
#endif
            if(rate<60)rate=60;
			created_link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(80,rate), rate, rate);
        };
        if(!create_on_worker)host_main_sync(create_link);
		thread = [[NSThread alloc] initWithBlock:^{
            if(create_on_worker)create_link();
            CAMetalDisplayLink *link=created_link;
			[link addToRunLoop:NSRunLoop.currentRunLoop forMode:NSDefaultRunLoopMode];
            system_frames_link=link;
            dispatch_semaphore_signal(started);
			while(!NSThread.currentThread.cancelled)
				[NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:NSDate.distantFuture];
		}];
        system_frames_thread=thread;
		thread.name = @"Metal system frames";
		thread.qualityOfService = NSQualityOfServiceUserInteractive;
		[thread start];
        dispatch_semaphore_wait(started,DISPATCH_TIME_FOREVER);
		system_frames.active = YES;
		frame_pacer_system_source();
	}
	else
		platform_log("Metal: display.frame_source \"system\" needs iOS 17, tvOS 17 or macOS 14; using \"clock\"");
}

/* the system's next drawable, waited for 100 ms at most (nil in the
background, where none come) */
static id<CAMetalDrawable> system_frame_take(void)
{
	void *taken;

	if (dispatch_semaphore_wait(system_frames.came, dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC)))
		return nil;
	taken = atomic_exchange(&system_frames.ready, NULL);
	return taken ? (__bridge_transfer id<CAMetalDrawable>)taken : nil;
}
#endif

/* Called by host_external_commit before the next frame's first draw. */
static void output_slot_wait(void *context) {
    (void)context;dispatch_semaphore_wait(frame_slots,DISPATCH_TIME_FOREVER);
}
static void output_slot_release(void *context) {
    (void)context;dispatch_semaphore_signal(frame_slots);
}
/* Every change to the layer's properties waits for the turn-warp presenter's presents to come back and keeps it
from asking for a drawable until the change is made (host_turn_warp_pause). */
static void output_mutate(void *context) {
    dispatch_block_t mutation=(__bridge dispatch_block_t)context;
    host_turn_warp_pause();
    mutation();
    host_turn_warp_resume();
}
static BOOL output_cap_layer(CAMetalLayer *target, int width, int height);
static int output_change(void *new_layer, void *screen, int width, int height, int change_scale)
{
    if(!device || !new_layer || width<=0 || height<=0)return 0;
    if(frame_started)commit(YES);
    /* (that commit moved on to the next frame slot without a present, so `frames` did not move: the constants'
       snapshot, kept while `frames` stays, would otherwise be bound again from the slot just left, whose chunks are
       rewritten while this frame may still be on the GPU) */
    snapshot.valid = NO;
    __block BOOL applied=YES;
    dispatch_block_t mutation=^{
        output_link_stop(pacing_link,pacing_thread);pacing_link=nil;pacing_thread=nil;
#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
        output_link_stop(system_frames_link,system_frames_thread);
        system_frames_link=nil;system_frames_thread=nil;
        void *stale=atomic_exchange(&system_frames.ready,NULL);
        if(stale)(void)(__bridge_transfer id<CAMetalDrawable>)stale;
        system_frames.active=NO;
#endif
        /* Reject a phone drawable fetched before this output/size transaction.
           The helper releases its lock before main changes layer properties. */
        if(host_game_thread_enabled())companion_drawable_request(nil);
        perf_output = screen ? 3 : 1;
        /* This hop runs while every frame_slots entry is held. Main must never
           wait on a frame slot (drawable callback, present handler), or this
           becomes a deadlock. */
        host_main_sync(^{
            /* (on main, where the HDR poll and hdr_layer_configure read `layer` between frames: stored on this
               thread it could be released under a read there, and the layer of a display that is going away has
               no other owner) */
            layer=(__bridge CAMetalLayer *)new_layer;
            /* Both scale and drawable size change after the old frames complete. */
            if(change_scale && !output_cap_layer(layer,width,height)){applied=NO;return;}
            /* (BGRA8 until layer_format_follow asks again: an external display's layer stays BGRA8 in this version) */
            layer.device=device;layer.pixelFormat=MTLPixelFormatBGRA8Unorm;layer.framebufferOnly=YES;layer_format_asked=MTLPixelFormatBGRA8Unorm;
#if !HALO_NATIVE_MAC && !TARGET_OS_VISION
            if(host_game_thread_enabled())host_external_output_resize(new_layer,width,height);
#endif
            layer.drawableSize=CGSizeMake(width,height);
        });
    };
    host_output_fence((__bridge void *)mutation,FRAMES,output_slot_wait,output_mutate,output_slot_release);
    pacing.last_present=0;pacing.due=0;pacing.refreshes=1;
    pacing_start(output_initialize_flags);
#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
    system_frames_start();
#endif
    frame_log.skip_transition=1;
    if(frame_log.file) {
        fprintf(frame_log.file,"output-change size=%dx%d skip_next=1\n",width,height);
        fflush(frame_log.file);
    }
    host_logf(HOST_LOG_INFO,"Metal: output changed to %dx%d",width,height);
    return applied;
}

static int gpu_metal_output(void *new_layer, void *screen, int width, int height)
{
    return output_change(new_layer,screen,width,height,0);
}

/* The built-in output cap as the game runs (ios_host.h): the drawable is drained and resized as for an external
output, between frames, and the layer's scale lowered with it so SDL's view keeps that size at its next layout. A cap
at or above the panel's height gives the panel's own size. It is the built-in output's alone: an external output's
size is the external mode and its profile's [external.display] output_height, so while one is in use a cap asked for
waits for the game to come back to the device's screen. */
static _Atomic int output_cap_pending = -1;
static struct host_output_request output_cap_request = HOST_OUTPUT_REQUEST_INIT;

/* (height is the drawable's shorter side, and the scale comes from the bounds' shorter side: the app is landscape
only, but an iPhone's or iPad's layer may still be portrait when the renderer starts) */
static BOOL output_cap_layer(CAMetalLayer *target, int width, int height)
{
	__block BOOL changed = NO;
	host_main_sync(^{
		CGSize bounds = target.bounds.size;
		(void)width;
#if TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
		if (bounds.width <= 0 || bounds.height <= 0)
			bounds = UIScreen.mainScreen.bounds.size;
#endif
		CGFloat shorter = bounds.width < bounds.height ? bounds.width : bounds.height;
		if (shorter <= 0)
			return;
		target.contentsScale = (CGFloat)height / shorter;
		changed = YES;
	});
	return changed;
}

static void gpu_metal_request_output_cap(int cap)
{
	/* (below zero: forget one still waiting) */
	if(host_game_thread_enabled())host_output_request_set(&output_cap_request,cap);
	else atomic_store(&output_cap_pending, cap < 0 ? -1 : cap);
}

/* (a cap is for the built-in output: while an external output is in use one asked for waits, and counts as settled,
   until the game is back on the device's own screen) */
static int gpu_metal_output_cap_settled(void)
{
	return (host_game_thread_enabled()?host_output_request_cap(host_output_request_read(&output_cap_request)):
        atomic_load(&output_cap_pending)) < 0 || host_external_active();
}

static void gpu_metal_output_cap_commit(void)
{
#if TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
	int threaded=host_game_thread_enabled();
    uint64_t ticket=host_output_request_read(&output_cap_request);
    int cap = threaded?host_output_request_cap(ticket):atomic_load(&output_cap_pending);
    int native_width, native_height, width, height;
	__block CAMetalLayer *built_in;

	if (cap < 0 || host_external_active())
		return;
	if (!device)
	{
		/* (the OpenGL ES renderer: the cap is Metal's) */
		if(host_game_thread_enabled())host_output_request_complete(&output_cap_request,ticket);
		else atomic_store(&output_cap_pending, -1);
		return;
	}
	host_main_sync(^{ built_in = (__bridge CAMetalLayer *)host_sdl_metal_layer(); });
	host_sdl_native_output(&native_width, &native_height);
	if (!built_in || native_width <= 0 || native_height <= 0)
	{
		if(host_game_thread_enabled())host_output_request_complete(&output_cap_request,ticket);
		else atomic_store(&output_cap_pending, -1);
		return;
	}
	int capped = host_output_cap_apply(native_width, native_height, cap, &width, &height);
	BOOL applied;
	if (threaded)
		applied = output_change((__bridge void *)built_in, NULL, width, height, 1);
	else
	{
		host_turn_warp_pause();
		applied = output_cap_layer(built_in, width, height);
		host_turn_warp_resume();
		applied = applied && gpu_metal_output((__bridge void *)built_in, NULL, width, height);
	}
	if (!applied)
		return;
    dispatch_block_t publish=^{
        if (capped)
            host_sdl_cap_output(width, height);
        else
            host_sdl_uncap_output();
        host_sdl_output_native(native_width, native_height, cap);
    };
    /* Benchmark UI reads this metadata on main; the game is paused here. */
    if(threaded)host_main_sync(publish);
    else publish();
	if(host_game_thread_enabled())host_output_request_complete(&output_cap_request,ticket);
	else atomic_store(&output_cap_pending, -1);
	platform_log("Metal: built-in output %s: drawable %dx%d", capped ? "capped" : "at the panel's size", width, height);
#else
	if(host_game_thread_enabled())host_output_request_complete(&output_cap_request,host_output_request_read(&output_cap_request));
	else atomic_store(&output_cap_pending, -1);
#endif
}

static void gpu_metal_set_upscaler(int metalfx)
{
	metalfx_requested = metalfx != 0;
#ifdef HAVE_METALFX
	metalfx_wanted = metalfx != 0;
#else
	metalfx_wanted = NO;
#endif
}

static int gpu_metal_upscaler(void)
{
	return metalfx_requested ? 1 : 0;
}

#if HALO_FRAME_PACING
/* debug.frame_load_gpu: a made-up GPU load, that many extra full-size
draws of the frame's picture into a scratch texture before it is presented,
to see what the pacer's settings do when a frame's work doesn't fit in a
refresh (debug.frame_load_cpu is the pacer's own, host_frame_pacer.c) */
static long frame_load_passes;
static id<MTLTexture> frame_load_target;

static void frame_load_draw(id<MTLTexture> picture)
{
	long index;

	if (frame_load_passes <= 0 || !picture)
		return;
	if (!frame_load_target)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:layer.pixelFormat
			width:4096 height:4096 mipmapped:NO];

		descriptor.usage = MTLTextureUsageRenderTarget;
		descriptor.storageMode = MTLStorageModePrivate;
		frame_load_target = [device newTextureWithDescriptor:descriptor];
	}
	for (index = 0; index < frame_load_passes; index++)
	{
		MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
		id<MTLRenderCommandEncoder> load;

		pass.colorAttachments[0].texture = frame_load_target;
		pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		uint32_t perf_token = host_perf_metal_prepare(commands, pass, 1, HOST_PERF_HUD);
		load = [commands renderCommandEncoderWithDescriptor:pass];
		host_perf_metal_begin(perf_token, load);
		[load setRenderPipelineState:quad_pipeline(present_fragment, frame_load_target.pixelFormat)];
		[load setFragmentTexture:picture atIndex:0];
		[load setFragmentSamplerState:present_sampler atIndex:0];
		{ float cap[4]; hdr_cap_parameters(frame_load_target.pixelFormat, picture, cap); [load setFragmentBytes:cap length:sizeof(cap) atIndex:1]; }
		[load drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
		host_perf_metal_end(perf_token, load);
		[load endEncoding];
	}
}
#endif

/* ---------- anti-aliasing passes (gpu_anti_alias)

display.anti_aliasing's FXAA and SMAA, the passes gpu_gl.c runs from
upstream's xgpu_post.c (94882796), in MSL: on a render target in place, over
the rectangle of a window's 3D view. Each pass draws one triangle covering
the rectangle and finds its texels from the pixel's position, rows from the
top as in every target; the target's pixels are copied first, so that no
pass reads what it writes, and only color is written back (the game keeps
values of its own in destination alpha). FXAA is gpu_gl.c's shader line for
line. SMAA is port/third_party/smaa/SMAA.hlsl at its HIGH preset, through
its SMAA_CUSTOM_SL macros: the target's size, which SMAA reads as a global
(SMAA_RT_METRICS), is function constant 16 (0 to 15 are the game's
shaders'), so each pass's pipeline is made
for each size of target (a new one is a compile, once); HLSL's out and inout
parameters become references and its array parameters pointers
(smaa_metal_text). Point samples are linear ones, as in the GLSL that
gpu_gl.c compiles (SMAA takes them at texel centers). */

static NSString *const post_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct PostOut { float4 position [[position]]; };\n"
	"/* one triangle over the whole viewport */\n"
	"vertex PostOut post_vertex(uint id [[vertex_id]])\n"
	"{\n"
	"\tPostOut out;\n"
	"\tout.position = float4(float((id & 1) << 2) - 1.0, float((id & 2) << 1) - 1.0, 0.0, 1.0);\n"
	"\treturn out;\n"
	"}\n";

static NSString *const fxaa_source =
	@"/* 1 / width, 1 / height, width, height; and the rectangle's outermost\n"
	"texel centers, as texture coordinates */\n"
	"struct FxaaParameters { float4 metrics; float4 bounds; };\n"
	"constexpr sampler fxaa_linear(filter::linear, address::clamp_to_edge);\n"
	"constant float EDGE_THRESHOLD = 0.125;\n"
	"constant float EDGE_THRESHOLD_MINIMUM = 0.0312;\n"
	"constant float SUBPIXEL_QUALITY = 0.75;\n"
	"constant int STEPS = 12;\n"
	"constant float STEP_LENGTHS[12] = { 1.0, 1.0, 1.0, 1.0, 1.0, 1.5, 2.0, 2.0, 2.0, 2.0, 4.0, 8.0 };\n"
	"static float3 color_at(texture2d<float> color_texture, float4 bounds, float2 position)\n"
	"{\n"
	"\treturn color_texture.sample(fxaa_linear, clamp(position, bounds.xy, bounds.zw), level(0.0)).rgb;\n"
	"}\n"
	"static float luma_at(texture2d<float> color_texture, float4 bounds, float2 position)\n"
	"{\n"
	"\treturn dot(color_at(color_texture, bounds, position), float3(0.299, 0.587, 0.114));\n"
	"}\n"
	"#define color_at(position) color_at(color_texture, p.bounds, position)\n"
	"#define luma_at(position) luma_at(color_texture, p.bounds, position)\n"
	"/* FXAA at position (texture coordinates): false where there is no edge,\n"
	"and the texture's own color stands; else the blended color */\n"
	"static bool fxaa_at(texture2d<float> color_texture, FxaaParameters p, float2 position, thread float3 &blended)\n"
	"{\n"
	"\tfloat4 metrics = p.metrics;\n"
	"\tfloat luma = luma_at(position);\n"
	"\tfloat up = luma_at(position + float2(0.0, -metrics.y));\n"
	"\tfloat down = luma_at(position + float2(0.0, metrics.y));\n"
	"\tfloat left = luma_at(position + float2(-metrics.x, 0.0));\n"
	"\tfloat right = luma_at(position + float2(metrics.x, 0.0));\n"
	"\tfloat highest = max(luma, max(max(up, down), max(left, right)));\n"
	"\tfloat range = highest - min(luma, min(min(up, down), min(left, right)));\n"
	"\n"
	"\t/* no edge: the target has the pixel already */\n"
	"\tif (range < max(EDGE_THRESHOLD_MINIMUM, highest * EDGE_THRESHOLD))\n"
	"\t\treturn false;\n"
	"\tfloat up_left = luma_at(position + float2(-metrics.x, -metrics.y));\n"
	"\tfloat up_right = luma_at(position + float2(metrics.x, -metrics.y));\n"
	"\tfloat down_left = luma_at(position + float2(-metrics.x, metrics.y));\n"
	"\tfloat down_right = luma_at(position + float2(metrics.x, metrics.y));\n"
	"\n"
	"\t/* how much the pixel stands out from its neighborhood (a feature\n"
	"\tthinner than a pixel) */\n"
	"\tfloat average = (2.0 * (up + down + left + right) + up_left + up_right + down_left + down_right) / 12.0;\n"
	"\tfloat subpixel = smoothstep(0.0, 1.0, clamp(abs(average - luma) / range, 0.0, 1.0));\n"
	"\tsubpixel = subpixel * subpixel * SUBPIXEL_QUALITY;\n"
	"\n"
	"\t/* an edge along the rows where the luma changes more from row to row\n"
	"\tthan from column to column; across it, the side it changes more to */\n"
	"\tbool horizontal = abs(up_left + down_left - 2.0 * left) + 2.0 * abs(up + down - 2.0 * luma) +\n"
	"\t\tabs(up_right + down_right - 2.0 * right) >=\n"
	"\t\tabs(up_left + up_right - 2.0 * up) + 2.0 * abs(left + right - 2.0 * luma) +\n"
	"\t\tabs(down_left + down_right - 2.0 * down);\n"
	"\tfloat before = horizontal ? up : left;\n"
	"\tfloat after = horizontal ? down : right;\n"
	"\tbool before_steeper = abs(before - luma) >= abs(after - luma);\n"
	"\tfloat gradient = 0.25 * max(abs(before - luma), abs(after - luma));\n"
	"\tfloat edge_luma = 0.5 * ((before_steeper ? before : after) + luma);\n"
	"\tfloat2 across = (horizontal ? float2(0.0, metrics.y) : float2(metrics.x, 0.0)) * (before_steeper ? -1.0 : 1.0);\n"
	"\tfloat2 along = horizontal ? float2(metrics.x, 0.0) : float2(0.0, metrics.y);\n"
	"\n"
	"\t/* along the edge, half a pixel across, to where its luma ends either way */\n"
	"\tfloat2 end_before = position + 0.5 * across - along;\n"
	"\tfloat2 end_after = position + 0.5 * across + along;\n"
	"\tfloat luma_before = luma_at(end_before) - edge_luma;\n"
	"\tfloat luma_after = luma_at(end_after) - edge_luma;\n"
	"\tbool reached_before = abs(luma_before) >= gradient;\n"
	"\tbool reached_after = abs(luma_after) >= gradient;\n"
	"\tfor (int index = 1; index < STEPS && !(reached_before && reached_after); index++)\n"
	"\t{\n"
	"\t\tif (!reached_before)\n"
	"\t\t{\n"
	"\t\t\tend_before -= along * STEP_LENGTHS[index];\n"
	"\t\t\tluma_before = luma_at(end_before) - edge_luma;\n"
	"\t\t\treached_before = abs(luma_before) >= gradient;\n"
	"\t\t}\n"
	"\t\tif (!reached_after)\n"
	"\t\t{\n"
	"\t\t\tend_after += along * STEP_LENGTHS[index];\n"
	"\t\t\tluma_after = luma_at(end_after) - edge_luma;\n"
	"\t\t\treached_after = abs(luma_after) >= gradient;\n"
	"\t\t}\n"
	"\t}\n"
	"\n"
	"\t/* blended across the edge the more, the nearer the pixel is to an end;\n"
	"\tonly where the luma at that end changes the way the pixel's does */\n"
	"\tfloat distance_before = horizontal ? position.x - end_before.x : position.y - end_before.y;\n"
	"\tfloat distance_after = horizontal ? end_after.x - position.x : end_after.y - position.y;\n"
	"\tfloat pixel_offset = 0.5 - min(distance_before, distance_after) / (distance_before + distance_after);\n"
	"\tbool varies = ((distance_before < distance_after ? luma_before : luma_after) < 0.0) != (luma < edge_luma);\n"
	"\tblended = color_at(position + max(varies ? pixel_offset : 0.0, subpixel) * across);\n"
	"\treturn true;\n"
	"}\n"
	"fragment float4 fxaa_fragment(PostOut in [[stage_in]], texture2d<float> color_texture [[texture(0)]],\n"
	"\tconstant FxaaParameters &p [[buffer(0)]])\n"
	"{\n"
	"\tfloat3 blended;\n"
	"\tif (!fxaa_at(color_texture, p, in.position.xy * p.metrics.xy, blended))\n"
	"\t\tdiscard_fragment();\n"
	"\treturn float4(blended, 1.0);\n"
	"}\n"
	"/* gpu_upscale with FXAA folded in (display.native_hud): the stretch of the\n"
	"scene into the display-sized target, each of its pixels FXAA's at the\n"
	"pixel's place in the scene, or the plain bilinear sample where there is no\n"
	"edge, alpha always the sample's (the game's later draws may read it) */\n"
	"/* content: the picture's part of its texture as texture coordinates, and\n"
	"its outermost texel centers (2 for a whole texture) */\n"
	"struct UpscaleFxaaParameters { FxaaParameters fxaa; float2 target; float2 content; float2 limit; float2 pad; };\n"
	"fragment float4 upscale_fxaa_fragment(PostOut in [[stage_in]], texture2d<float> color_texture [[texture(0)]],\n"
	"\tconstant UpscaleFxaaParameters &u [[buffer(0)]])\n"
	"{\n"
	"\tFxaaParameters p = u.fxaa;\n"
	"\tfloat2 position = in.position.xy / u.target * u.content;\n"
	"\tfloat4 sampled = color_texture.sample(fxaa_linear, min(position, u.limit), level(0.0));\n"
	"\tfloat3 blended;\n"
	"\treturn fxaa_at(color_texture, p, position, blended) ? float4(blended, sampled.a) : sampled;\n"
	"}\n";

/* SMAA.hlsl's macros for Metal (SMAA_CUSTOM_SL), and the global it reads
the target's size from */
static NSString *const smaa_prelude =
	@"#pragma clang diagnostic ignored \"-Wunused-variable\"\n"
	"#pragma clang diagnostic ignored \"-Wunused-function\"\n"
	"constant float4 smaa_metrics [[function_constant(16)]];\n"
	"#define SMAA_RT_METRICS smaa_metrics\n"
	"#define SMAA_CUSTOM_SL 1\n"
	"#define SMAA_PRESET_HIGH 1\n"
	"constexpr sampler smaa_linear(filter::linear, address::clamp_to_edge);\n"
	"#define SMAATexture2D(tex) texture2d<float> tex\n"
	"#define SMAATexturePass2D(tex) tex\n"
	"#define SMAASampleLevelZero(tex, coord) tex.sample(smaa_linear, coord, level(0.0))\n"
	"#define SMAASampleLevelZeroPoint(tex, coord) tex.sample(smaa_linear, coord, level(0.0))\n"
	"#define SMAASampleLevelZeroOffset(tex, coord, offset) tex.sample(smaa_linear, coord, level(0.0), offset)\n"
	"#define SMAASample(tex, coord) tex.sample(smaa_linear, coord)\n"
	"#define SMAASamplePoint(tex, coord) tex.sample(smaa_linear, coord)\n"
	"#define SMAASampleOffset(tex, coord, offset) tex.sample(smaa_linear, coord, offset)\n"
	"#define SMAA_FLATTEN\n"
	"#define SMAA_BRANCH\n"
	"#define discard discard_fragment()\n"
	"#define lerp(a, b, t) mix(a, b, t)\n"
	"#define mad(a, b, c) fma(a, b, c)\n"
	"#define SMAAGather(tex, coord) tex.gather(smaa_linear, coord)\n";

/* the main functions of SMAA's passes, as gpu_gl.c's */
static NSString *const smaa_mains =
	@"fragment float4 smaa_edges_fragment(PostOut in [[stage_in]], texture2d<float> color_texture [[texture(0)]])\n"
	"{\n"
	"\tfloat2 texcoord = in.position.xy * SMAA_RT_METRICS.xy;\n"
	"\tfloat4 offset[3];\n"
	"\tSMAAEdgeDetectionVS(texcoord, offset);\n"
	"\treturn float4(SMAALumaEdgeDetectionPS(texcoord, offset, color_texture), 0.0, 0.0);\n"
	"}\n"
	"fragment float4 smaa_weights_fragment(PostOut in [[stage_in]], texture2d<float> edges_texture [[texture(0)]],\n"
	"\ttexture2d<float> area_texture [[texture(1)]], texture2d<float> search_texture [[texture(2)]])\n"
	"{\n"
	"\tfloat2 texcoord = in.position.xy * SMAA_RT_METRICS.xy;\n"
	"\tfloat2 pixcoord;\n"
	"\tfloat4 offset[3];\n"
	"\tSMAABlendingWeightCalculationVS(texcoord, pixcoord, offset);\n"
	"\treturn SMAABlendingWeightCalculationPS(texcoord, pixcoord, offset, edges_texture, area_texture,\n"
	"\t\tsearch_texture, float4(0.0));\n"
	"}\n"
	"fragment float4 smaa_blend_fragment(PostOut in [[stage_in]], texture2d<float> color_texture [[texture(0)]],\n"
	"\ttexture2d<float> weights_texture [[texture(1)]])\n"
	"{\n"
	"\tfloat2 texcoord = in.position.xy * SMAA_RT_METRICS.xy;\n"
	"\tfloat4 offset;\n"
	"\tSMAANeighborhoodBlendingVS(texcoord, offset);\n"
	"\treturn SMAANeighborhoodBlendingPS(texcoord, offset, color_texture, weights_texture);\n"
	"}\n";

/* SMAA.hlsl's text with what MSL lacks rewritten: out and inout parameters
as references in the thread address space, array parameters as pointers,
and the calls that pass a swizzle to an inout parameter (which a reference
cannot bind) through a temporary. nil if a rewrite no longer finds its text
(another SMAA.hlsl than port/third_party/smaa's) */
static NSString *smaa_metal_text(const char *hlsl)
{
	static NSString *const rewrites[][2] =
	{
		{ @"    SMAAMovc(cond.xy, variable.xy, value.xy);\n    SMAAMovc(cond.zw, variable.zw, value.zw);\n",
			@"    variable = select(variable, value, cond);\n" },
		{ @"SMAADetectHorizontalCornerPattern(SMAATexturePass2D(edgesTex), weights.rg, coords.xyzy, d);",
			@"{ float2 corner = weights.rg; SMAADetectHorizontalCornerPattern(SMAATexturePass2D(edgesTex), corner, coords.xyzy, d); weights.rg = corner; }" },
		{ @"SMAADetectVerticalCornerPattern(SMAATexturePass2D(edgesTex), weights.ba, coords.xyxz, d);",
			@"{ float2 corner = weights.ba; SMAADetectVerticalCornerPattern(SMAATexturePass2D(edgesTex), corner, coords.xyxz, d); weights.ba = corner; }" },
		{ @"out float4 offset[3]", @"thread float4 *offset" },
		{ @"float4 offset[3]", @"thread float4 *offset" },
		{ @"inout float2 ", @"thread float2 &" },
		{ @"inout float4 ", @"thread float4 &" },
		{ @"out float2 ", @"thread float2 &" },
		{ @"out float4 ", @"thread float4 &" },
	};
	NSMutableString *text = [NSMutableString stringWithUTF8String:hlsl];
	unsigned long index;

	if (!text)
		return nil;
	for (index = 0; index < sizeof(rewrites) / sizeof(rewrites[0]); index++)
	{
		if (![text replaceOccurrencesOfString:rewrites[index][0] withString:rewrites[index][1] options:NSLiteralSearch
			range:NSMakeRange(0, text.length)])
		{
			platform_log("Metal: SMAA.hlsl has no \"%s\" to rewrite for MSL", rewrites[index][0].UTF8String);
			return nil;
		}
	}
	return text;
}

enum { POST_FXAA, POST_SMAA_EDGES, POST_SMAA_WEIGHTS, POST_SMAA_BLEND, POST_PROGRAMS };

static struct
{
	id<MTLFunction> vertex;
	/* FXAA's function; and SMAA's library, whose functions are made for
	each size of target */
	id<MTLFunction> fxaa, upscale_fxaa;
	id<MTLLibrary> smaa;
	/* FXAA's pipeline, and SMAA's for each size ("WxH", the pass and the target's format), as made for BGRA8
	targets (the programs' readiness); post_format_pipeline makes them for the target's own format */
	id<MTLRenderPipelineState> fxaa_pipeline;
	/* gpu_upscale's with FXAA folded in: all four channels written */
	id<MTLRenderPipelineState> upscale_fxaa_pipeline;
	NSMutableDictionary<NSString *, id<MTLRenderPipelineState>> *smaa_pipelines, *format_pipelines;
	/* FXAA's, and SMAA's, programs or textures could not be made */
	BOOL failed[2];
	/* the target's pixels before the pass, and SMAA's edges and blending
	weights, at the target's size, and the same for the size used before it:
	a stereo frame's eyes and the zoomed picture differ, and scoping must not
	remake these and SMAA's pipelines at each toggle */
	id<MTLTexture> color, edges, weights;
	id<MTLTexture> other_color, other_edges, other_weights;
	/* SMAA's lookup textures */
	id<MTLTexture> area, search;
} post;

static id<MTLRenderPipelineState> post_pipeline(id<MTLFunction> fragment, MTLPixelFormat format, BOOL color_only)
{
	MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
	NSError *error = nil;
	id<MTLRenderPipelineState> pipeline;

	descriptor.vertexFunction = post.vertex;
	descriptor.fragmentFunction = fragment;
	descriptor.colorAttachments[0].pixelFormat = format;
	if (color_only)
		descriptor.colorAttachments[0].writeMask = MTLColorWriteMaskRed | MTLColorWriteMaskGreen | MTLColorWriteMaskBlue;
	pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "anti-aliasing", &error);
	if (!pipeline)
		platform_log("Metal: cannot make an anti-aliasing pipeline: %s", error.localizedDescription.UTF8String);
	return pipeline;
}

/* a post pipeline (FXAA's, or gpu_upscale's with FXAA) for a target's format, made the first time */
static id<MTLRenderPipelineState> post_format_pipeline(id<MTLFunction> fragment, MTLPixelFormat format, BOOL color_only)
{
	NSString *key = [NSString stringWithFormat:@"%@/%lu/%d", fragment.name, (unsigned long)format, color_only ? 1 : 0];
	id<MTLRenderPipelineState> pipeline = post.format_pipelines[key];

	if (!pipeline && fragment && (pipeline = post_pipeline(fragment, format, color_only)))
	{
		if (!post.format_pipelines)
			post.format_pipelines = [NSMutableDictionary dictionary];
		post.format_pipelines[key] = pipeline;
	}
	return pipeline;
}

/* SMAA's pipeline for a pass, a size of target and its format, made the first time */
static id<MTLRenderPipelineState> smaa_pipeline(int which, unsigned long width, unsigned long height, MTLPixelFormat format)
{
	static NSString *const names[POST_PROGRAMS] =
		{ nil, @"smaa_edges_fragment", @"smaa_weights_fragment", @"smaa_blend_fragment" };
	NSString *key = [NSString stringWithFormat:@"%lux%lu/%d/%lu", width, height, which, (unsigned long)format];
	id<MTLRenderPipelineState> pipeline = post.smaa_pipelines[key];

	if (!pipeline)
	{
		MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
		float metrics[4] = { 1.0f / (float)width, 1.0f / (float)height, (float)width, (float)height };
		NSError *error = nil;
		id<MTLFunction> fragment;

		[values setConstantValue:metrics type:MTLDataTypeFloat4 atIndex:16];
		fragment = metal_compile_function(post.smaa, names[which], values, "anti-aliasing", &error);
		if (!fragment)
		{
			platform_log("Metal: cannot make SMAA's %s: %s", names[which].UTF8String, error.localizedDescription.UTF8String);
			return nil;
		}
		pipeline = post_pipeline(fragment, which == POST_SMAA_EDGES ? MTLPixelFormatRG8Unorm :
			which == POST_SMAA_WEIGHTS ? MTLPixelFormatRGBA8Unorm : format, which == POST_SMAA_BLEND);
		if (!pipeline)
			return nil;
		post.smaa_pipelines[key] = pipeline;
		platform_log("Metal: SMAA's %s made for %lux%lu", names[which].UTF8String, width, height);
	}
	return pipeline;
}

static id<MTLTexture> post_texture(MTLPixelFormat format, unsigned long width, unsigned long height, BOOL target)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format
		width:width height:height mipmapped:NO];

	descriptor.usage = MTLTextureUsageShaderRead | (target ? MTLTextureUsageRenderTarget : 0);
	descriptor.storageMode = target ? MTLStorageModePrivate : MTLStorageModeShared;
	return [device newTextureWithDescriptor:descriptor];
}

static uint32_t gpu_metal_anti_alias_prepare(uint32_t method, const char *smaa_shader, const void *area_texels,
	const void *search_texels)
{
	@autoreleasepool
	{
		BOOL smaa = method == GPU_ANTI_ALIAS_SMAA;
		NSError *error = nil;

		if (post.failed[smaa])
			return 0;
		if (!post.vertex)
		{
			id<MTLLibrary> library = metal_compile_library(device, [post_source stringByAppendingString:fxaa_source], pixel_compile_options, "anti-aliasing", &error);

			post.vertex = [library newFunctionWithName:@"post_vertex"];
			post.fxaa = [library newFunctionWithName:@"fxaa_fragment"];
			post.upscale_fxaa = [library newFunctionWithName:@"upscale_fxaa_fragment"];
			if (!post.vertex || !post.fxaa)
			{
				platform_log("Metal: cannot compile FXAA: %s", error.localizedDescription.UTF8String);
				post.failed[0] = post.failed[1] = YES;
				return 0;
			}
			post.smaa_pipelines = [NSMutableDictionary dictionary];
		}
		if (!smaa)
		{
			if (!post.fxaa_pipeline && !(post.fxaa_pipeline = post_format_pipeline(post.fxaa, MTLPixelFormatBGRA8Unorm, YES)))
				post.failed[0] = YES;
			if (!post.failed[0] && !post.upscale_fxaa_pipeline)
				post.upscale_fxaa_pipeline = post_format_pipeline(post.upscale_fxaa, MTLPixelFormatBGRA8Unorm, NO);
			return post.failed[0] ? 0 : 1;
		}
		if (!post.smaa)
		{
			NSString *text = smaa_shader ? smaa_metal_text(smaa_shader) : nil;

			if (text)
				post.smaa = metal_compile_library(device, [NSString stringWithFormat:@"%@%@%@\n%@", post_source, smaa_prelude, text, smaa_mains], pixel_compile_options, "anti-aliasing", &error);
			if (!post.smaa)
			{
				platform_log("Metal: cannot compile SMAA: %s", error ? error.localizedDescription.UTF8String : "no shader");
				post.failed[1] = YES;
				return 0;
			}
			post.area = post_texture(MTLPixelFormatRG8Unorm, 160, 560, NO);
			[post.area replaceRegion:MTLRegionMake2D(0, 0, 160, 560) mipmapLevel:0 withBytes:area_texels bytesPerRow:160 * 2];
			post.search = post_texture(MTLPixelFormatR8Unorm, 64, 16, NO);
			[post.search replaceRegion:MTLRegionMake2D(0, 0, 64, 16) mipmapLevel:0 withBytes:search_texels bytesPerRow:64];
		}
		return 1;
	}
}

/* a pass over the rectangle of target: its pipeline's fragment function
reads the textures given, from 0 */
static void post_pass(id<MTLTexture> target, BOOL clear, id<MTLRenderPipelineState> pipeline, MTLScissorRect rect,
	NSArray<id<MTLTexture>> *textures, const void *parameters, size_t size, NSString *label)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLRenderCommandEncoder> post_encoder;
	NSUInteger index;

	pass.colorAttachments[0].texture = target;
	pass.colorAttachments[0].loadAction = clear ? MTLLoadActionClear : MTLLoadActionLoad;
	pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 0.0);
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	pass_traffic_count(pass);
	id<MTLCommandBuffer> perf_commands = command_buffer();
	uint32_t perf_token = host_perf_metal_prepare(perf_commands, pass, 1, perf_group);
	post_encoder = [perf_commands renderCommandEncoderWithDescriptor:pass];
	host_perf_metal_begin(perf_token, post_encoder);
	if (metal_debug)
		post_encoder.label = label;
	if (pass_log)
		[pass_log appendFormat:@"\n  %@: %lux%lu at %lu,%lu of %lux%lu", label, (unsigned long)rect.width,
			(unsigned long)rect.height, (unsigned long)rect.x, (unsigned long)rect.y, (unsigned long)target.width,
			(unsigned long)target.height];
	[post_encoder setRenderPipelineState:pipeline];
	[post_encoder setViewport:(MTLViewport){ (double)rect.x, (double)rect.y, (double)rect.width, (double)rect.height,
		0.0, 1.0 }];
	[post_encoder setScissorRect:rect];
	for (index = 0; index < textures.count; index++)
		[post_encoder setFragmentTexture:textures[index] atIndex:index];
	if (parameters)
		[post_encoder setFragmentBytes:parameters length:size atIndex:0];
	[post_encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
	host_perf_metal_end(perf_token, post_encoder);
	[post_encoder endEncoding];
}

/* ---------- display.ambient_occlusion (debug.ssao overrides): screen-space ambient occlusion (host_ssao_apply)

The front end calls host_ssao_apply right after the level's lightmap pass (d3d8_device.c,
halo_ssao_after_lightmaps), with the scene's color and depth targets, the view's rectangle and its camera. The
scene's pass ends (color and depth-stencil stored), one compute encoder runs four dispatches, and the pass opens
again (loaded) with a full-screen draw first that multiplies the occlusion into the pixels:

1. prepare (half resolution): one depth and stencil sample of each 2x2 block, in a rotating order, as view-space
   depth and a class: 0 sky or nothing, 1 the level (stencil 0x10, which the lightmap pass writes), 2 an object,
   3 the first-person weapon or body (stencil 1 or 4)
2. gather (half resolution): ground-truth AO (Jimenez et al. 2016, after XeGTAO's form) with normals rebuilt from
   depth; a level pixel takes occlusion from objects fully and from the level at debug.ssao_static_weight (its
   lightmaps hold the level's own); an object pixel from everything
3. blur (half resolution): a 4x4 depth-aware box over the 4x4 noise pattern
4. upsample (full resolution): the half-resolution neighbor nearest in depth, raised to debug.ssao_strength

Then the composite: dst *= ao on the level's pixels (stencil 0x10, not 1), dst *= mix(1, ao, objects) on the
objects' (stencil 0x10, 1 and 4 clear); depth untouched. Modes (debug.ssao): 1 on, 2 the AO term in place of the
pixels, 3 the rebuilt normals, 4 the classes and depth, 5 the pass break alone (end and reopen, nothing else). */

static NSString *const ssao_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"\n"
	"struct ssao_parameters\n"
	"{\n"
	"\tuint ox, oy, w, h, hw, hh;\n"
	"\tfloat pad0, z_far, p00, p11, p20, p21;\n"
	"\tfloat radius, strength, objects, static_weight, max_pixels, fade_distance;\n"
	"\tuint slices, steps, mode, scale;\n"
	"\tfloat level_floor, object_floor, depth_p22, depth_p32;\n"
	"};\n"
	"\n"
	DEPTH_VIEW_DISTANCE_MSL
	"static float linear_z(float stored, constant ssao_parameters &p)\n"
	"{\n"
	"\treturn depth_view_distance(stored, p.depth_p22, p.depth_p32);\n"
	"}\n"
	"\n"
	"static int classify(float stored, uint stencil, float z, constant ssao_parameters &p)\n"
	"{\n"
	"\tif (stencil & 5u)\n"
	"\t\treturn 3;\n"
	"\tif (stored <= 1.0e-7 || z >= 0.98 * p.z_far)\n"
	"\t\treturn 0;\n"
	"\treturn (stencil & " HALO_STENCIL_LEVEL_MSL ") ? 1 : 2;\n"
	"}\n"
	"\n"
	"/* the half-resolution depth texel: view depth with the class in its sign, positive for the level, negative for\n"
	"an object, 0 for sky or first-person (neither occludes nor receives) */\n"
	"static float half_encode(float z, int cls)\n"
	"{\n"
	"\treturn cls == 1 ? z : cls == 2 ? -z : 0.0;\n"
	"}\n"
	"\n"
	"static float2 half_decode(float v)\n"
	"{\n"
	"\treturn float2(abs(v), v > 0.0 ? 1.0 : v < 0.0 ? 2.0 : 0.0);\n"
	"}\n"
	"\n"
	"/* the full-resolution pixel (in the rectangle) a low-resolution texel took: at half resolution (scale 2) (0,0),\n"
	"(1,1), (1,0), (0,1) of its 2x2 block in turn; at quarter resolution the same pattern around the 4x4 block's center */\n"
	"static int2 half_pick(int2 h, uint scale)\n"
	"{\n"
	"\treturn h * int(scale) + int(scale / 2u) - 1 + int2((h.x ^ h.y) & 1, h.x & 1);\n"
	"}\n"
	"\n"
	"static float3 view_position(float2 pixel, float z, constant ssao_parameters &p)\n"
	"{\n"
	"\tfloat2 ndc = float2(pixel.x / float(p.w) * 2.0 - 1.0, 1.0 - pixel.y / float(p.h) * 2.0);\n"
	"\treturn float3((ndc.x + p.p20) / p.p00 * z, (ndc.y + p.p21) / p.p11 * z, z);\n"
	"}\n"
	"\n"
	"kernel void ssao_prepare(depth2d<float, access::read> depth [[texture(0)]],\n"
	"\ttexture2d<uint, access::read> stencil [[texture(1)]],\n"
	"\ttexture2d<float, access::write> half_out [[texture(2)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= p.hw || gid.y >= p.hh)\n"
	"\t\treturn;\n"
	"\tint2 local = min(half_pick(int2(gid), p.scale), int2(p.w - 1, p.h - 1));\n"
	"\tuint2 full = uint2(local) + uint2(p.ox, p.oy);\n"
	"\tfloat stored = depth.read(full);\n"
	"\tuint st = stencil.read(full).r;\n"
	"\tfloat z = linear_z(stored, p);\n"
	"\tint cls = classify(stored, st, z, p);\n"
	"\thalf_out.write(float4(half_encode(z, cls)), gid);\n"
	"}\n"
	"\n"
	"/* a half-resolution texel's view position and class; outside the view, class 0 */\n"
	"static float3 half_position(texture2d<float, access::read> t, int2 c, constant ssao_parameters &p, thread int &cls)\n"
	"{\n"
	"\tif (c.x < 0 || c.y < 0 || c.x >= int(p.hw) || c.y >= int(p.hh))\n"
	"\t{\n"
	"\t\tcls = 0;\n"
	"\t\treturn float3(0.0);\n"
	"\t}\n"
	"\tfloat2 v = half_decode(t.read(uint2(c)).r);\n"
	"\tcls = int(v.y);\n"
	"\treturn view_position(float2(min(half_pick(c, p.scale), int2(p.w - 1, p.h - 1))) + 0.5, v.x, p);\n"
	"}\n"
	"\n"
	"/* acos to about 1e-4 (Eberly), for the horizon angles */\n"
	"static float fast_acos(float x)\n"
	"{\n"
	"\tfloat a = abs(x);\n"
	"\tfloat r = (-0.0187293 * a + 0.0742610) * a - 0.2121144;\n"
	"\tr = (r * a + 1.5707288) * sqrt(max(1.0 - a, 0.0));\n"
	"\treturn x < 0.0 ? 3.14159265 - r : r;\n"
	"}\n"
	"\n"
	"constant uint bayer4[16] = { 0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5 };\n"
	"\n"
	"/* threadgroups are 8x8 and a SIMD group 32 lanes: 8 wide, 4 tall. The normal's four neighbors come from the\n"
	"neighboring lanes; only lanes on a SIMD group's edge read the texture */\n"
	"kernel void ssao_gather(texture2d<float, access::read> half_in [[texture(0)]],\n"
	"\ttexture2d<float, access::write> ao_out [[texture(1)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]],\n"
	"\tuint2 tid [[thread_position_in_threadgroup]], ushort lane [[thread_index_in_simdgroup]])\n"
	"{\n"
	"\tint2 c = int2(gid);\n"
	"\tint cls;\n"
	"\tfloat3 P = half_position(half_in, c, p, cls);\n"
	"\tfloat clsf = float(cls);\n"
	"\tfloat3 Pl = simd_shuffle(P, ushort(max(int(lane) - 1, 0)));\n"
	"\tfloat3 Pr = simd_shuffle(P, ushort(min(int(lane) + 1, 31)));\n"
	"\tfloat3 Pu = simd_shuffle(P, ushort(max(int(lane) - 8, 0)));\n"
	"\tfloat3 Pd = simd_shuffle(P, ushort(min(int(lane) + 8, 31)));\n"
	"\tint cl = int(simd_shuffle(clsf, ushort(max(int(lane) - 1, 0))));\n"
	"\tint cr = int(simd_shuffle(clsf, ushort(min(int(lane) + 1, 31))));\n"
	"\tint cu = int(simd_shuffle(clsf, ushort(max(int(lane) - 8, 0))));\n"
	"\tint cd = int(simd_shuffle(clsf, ushort(min(int(lane) + 8, 31))));\n"
	"\tif (gid.x >= p.hw || gid.y >= p.hh)\n"
	"\t\treturn;\n"
	"\tif (tid.x == 0)\n"
	"\t\tPl = half_position(half_in, c + int2(-1, 0), p, cl);\n"
	"\tif (tid.x == 7)\n"
	"\t\tPr = half_position(half_in, c + int2(1, 0), p, cr);\n"
	"\tif ((tid.y & 3) == 0)\n"
	"\t\tPu = half_position(half_in, c + int2(0, -1), p, cu);\n"
	"\tif ((tid.y & 3) == 3)\n"
	"\t\tPd = half_position(half_in, c + int2(0, 1), p, cd);\n"
	"\tif (cls == 0)\n"
	"\t{\n"
	"\t\tao_out.write(float4(1.0), gid);\n"
	"\t\treturn;\n"
	"\t}\n"
	"\tfloat z = P.z;\n"
	"\tfloat3 V = normalize(-P);\n"
	"\t/* neighbors of another class (an object's edge against the level) would bend the normal across the edge */\n"
	"\tfloat el = cl != cls ? 1.0e9 : abs(z - Pl.z), er = cr != cls ? 1.0e9 : abs(Pr.z - z);\n"
	"\tfloat eu = cu != cls ? 1.0e9 : abs(z - Pu.z), ed = cd != cls ? 1.0e9 : abs(Pd.z - z);\n"
	"\tfloat3 dx = er < el ? Pr - P : P - Pl;\n"
	"\tfloat3 dy = ed < eu ? Pd - P : P - Pu;\n"
	"\tfloat3 N = normalize(cross(dx, dy));\n"
	"\tif (!all(isfinite(N)))\n"
	"\t\tN = V;\n"
	"\tif (dot(N, V) < 0.0)\n"
	"\t\tN = -N;\n"
	"\n"
	"\tfloat pixels_per_unit = p.p11 * float(p.hh) * 0.5 / z;\n"
	"\tfloat radius_pixels = min(p.radius * pixels_per_unit, p.max_pixels * float(p.hh));\n"
	"\tif (radius_pixels < 1.0 || z >= p.fade_distance)\n"
	"\t{\n"
	"\t\tao_out.write(float4(1.0), gid);\n"
	"\t\treturn;\n"
	"\t}\n"
	"\tfloat radius = radius_pixels / pixels_per_unit;\n"
	"\tfloat falloff_range = 0.6 * radius;\n"
	"\tfloat falloff_mul = -1.0 / falloff_range;\n"
	"\tfloat falloff_add = (radius - falloff_range) / falloff_range + 1.0;\n"
	"\tuint index = (gid.x & 3u) + 4u * (gid.y & 3u);\n"
	"\tfloat noise_slice = (float(bayer4[index]) + 0.5) / 16.0;\n"
	"\tfloat noise_step = (float(bayer4[(index * 5u + 3u) & 15u]) + 0.5) / 16.0;\n"
	"\t/* two horizons a side: from objects only, and from everything; a level pixel blends their visibilities by\n"
	"\tstatic_weight (its lightmap holds the level's own occlusion), an object pixel takes everything's */\n"
	"\tfloat visibility_objects = 0.0, visibility_all = 0.0, unoccluded = 0.0;\n"
	"\tconst float half_pi = 1.5707963;\n"
	"\n"
	"\tfor (uint s = 0; s < p.slices; s++)\n"
	"\t{\n"
	"\t\tfloat phi = (float(s) + noise_slice) / float(p.slices) * 3.14159265;\n"
	"\t\tfloat cos_phi = cos(phi), sin_phi = sin(phi);\n"
	"\t\tfloat2 omega = float2(cos_phi, -sin_phi);\n"
	"\t\tfloat3 direction = float3(cos_phi, sin_phi, 0.0);\n"
	"\t\tfloat3 ortho = direction - dot(direction, V) * V;\n"
	"\t\tfloat3 axis = normalize(cross(ortho, V));\n"
	"\t\tfloat3 projected = N - axis * dot(N, axis);\n"
	"\t\tfloat projected_length = length(projected);\n"
	"\t\tfloat sign_n = dot(ortho, projected) < 0.0 ? -1.0 : 1.0;\n"
	"\t\tfloat cos_n = saturate(dot(projected, V) / max(projected_length, 1.0e-6));\n"
	"\t\tfloat n = sign_n * fast_acos(cos_n);\n"
	"\t\tfloat sin_n = sin(n);\n"
	"\t\tfloat low0 = -sin_n, low1 = sin_n;\n"
	"\t\tfloat horizon0 = low0, horizon1 = low1, object0 = low0, object1 = low1;\n"
	"\t\t/* the slice's integral with nothing in the way: 1 only on average over slice angles, so dividing by it\n"
	"\t\tkeeps open ground at exactly 1 at every pixel instead of clamping the values above 1 away */\n"
	"\t\tunoccluded += projected_length * (cos_n + n * sin_n);\n"
	"\n"
	"\t\tfor (uint k = 0; k < p.steps; k++)\n"
	"\t\t{\n"
	"\t\t\tfloat t = (float(k) + noise_step) / float(p.steps);\n"
	"\t\t\tint2 offset = int2(round(omega * max(t * t * radius_pixels, float(k) + 1.0)));\n"
	"\n"
	"\t\t\tfor (int side = 0; side < 2; side++)\n"
	"\t\t\t{\n"
	"\t\t\t\tint qc;\n"
	"\t\t\t\tfloat3 S = half_position(half_in, side == 0 ? c + offset : c - offset, p, qc);\n"
	"\t\t\t\tif (qc == 0)\n"
	"\t\t\t\t\tcontinue;\n"
	"\t\t\t\tfloat3 D = S - P;\n"
	"\t\t\t\tfloat dist = length(D);\n"
	"\t\t\t\tfloat shc = dot(D, V) / max(dist, 1.0e-6);\n"
	"\t\t\t\t/* the falloff is over the 3D distance, so an occluder far in front (a marine against a distant\n"
	"\t\t\t\twall) does not darken what is behind it */\n"
	"\t\t\t\tfloat weight = saturate(dist * falloff_mul + falloff_add);\n"
	"\t\t\t\tfloat low = side == 0 ? low0 : low1;\n"
	"\t\t\t\tfloat h = mix(low, shc, weight);\n"
	"\t\t\t\tif (side == 0)\n"
	"\t\t\t\t{\n"
	"\t\t\t\t\thorizon0 = max(horizon0, h);\n"
	"\t\t\t\t\tif (qc == 2)\n"
	"\t\t\t\t\t\tobject0 = max(object0, h);\n"
	"\t\t\t\t}\n"
	"\t\t\t\telse\n"
	"\t\t\t\t{\n"
	"\t\t\t\t\thorizon1 = max(horizon1, h);\n"
	"\t\t\t\t\tif (qc == 2)\n"
	"\t\t\t\t\t\tobject1 = max(object1, h);\n"
	"\t\t\t\t}\n"
	"\t\t\t}\n"
	"\t\t}\n"
	"\t\t/* objects first; a level pixel with no static weight needs nothing else */\n"
	"\t\tfor (int which = 1; which >= 0; which--)\n"
	"\t\t{\n"
	"\t\t\tfloat h0 = -fast_acos(clamp(which ? object1 : horizon1, -1.0, 1.0));\n"
	"\t\t\tfloat h1 = fast_acos(clamp(which ? object0 : horizon0, -1.0, 1.0));\n"
	"\t\t\th0 = n + clamp(h0 - n, -half_pi, half_pi);\n"
	"\t\t\th1 = n + clamp(h1 - n, -half_pi, half_pi);\n"
	"\t\t\tfloat arc0 = (cos_n + 2.0 * h0 * sin_n - cos(2.0 * h0 - n)) * 0.25;\n"
	"\t\t\tfloat arc1 = (cos_n + 2.0 * h1 * sin_n - cos(2.0 * h1 - n)) * 0.25;\n"
	"\t\t\tfloat slice = projected_length * (arc0 + arc1);\n"
	"\t\t\tif (which)\n"
	"\t\t\t\tvisibility_objects += slice;\n"
	"\t\t\telse\n"
	"\t\t\t\tvisibility_all += slice;\n"
	"\t\t\tif (which && cls == 1 && p.static_weight <= 0.0)\n"
	"\t\t\t{\n"
	"\t\t\t\tvisibility_all += slice;\n"
	"\t\t\t\tbreak;\n"
	"\t\t\t}\n"
	"\t\t}\n"
	"\t}\n"
	"\tvisibility_all = saturate(visibility_all / max(unoccluded, 1.0e-4));\n"
	"\tvisibility_objects = saturate(visibility_objects / max(unoccluded, 1.0e-4));\n"
	"\tfloat visibility = cls == 1 ? min(visibility_objects, mix(visibility_objects, visibility_all, p.static_weight)) :\n"
	"\t\tvisibility_all;\n"
	"\tvisibility = mix(visibility, 1.0, smoothstep(0.6 * p.fade_distance, p.fade_distance, z));\n"
	"\tao_out.write(float4(visibility), gid);\n"
	"}\n"
	"\n"
	"kernel void ssao_blur(texture2d<float, access::read> half_in [[texture(0)]],\n"
	"\ttexture2d<float, access::read> ao_in [[texture(1)]],\n"
	"\ttexture2d<float, access::write> ao_out [[texture(2)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= p.hw || gid.y >= p.hh)\n"
	"\t\treturn;\n"
	"\tfloat2 center = half_decode(half_in.read(gid).r);\n"
	"\tif (center.y == 0.0)\n"
	"\t{\n"
	"\t\tao_out.write(float4(1.0), gid);\n"
	"\t\treturn;\n"
	"\t}\n"
	"\tfloat sum = 0.0, weights = 0.0;\n"
	"\tfloat tolerance = 0.03 * center.x + 0.04;\n"
	"\tfor (int y = -1; y <= 2; y++)\n"
	"\t\tfor (int x = -1; x <= 2; x++)\n"
	"\t\t{\n"
	"\t\t\tint2 q = clamp(int2(gid) + int2(x, y), int2(0), int2(p.hw - 1, p.hh - 1));\n"
	"\t\t\tfloat2 v = half_decode(half_in.read(uint2(q)).r);\n"
	"\t\t\tif (v.y == 0.0)\n"
	"\t\t\t\tcontinue;\n"
	"\t\t\tfloat w = saturate(1.0 - abs(v.x - center.x) / tolerance);\n"
	"\t\t\tsum += w * ao_in.read(uint2(q)).r;\n"
	"\t\t\tweights += w;\n"
	"\t\t}\n"
	"\tao_out.write(float4(weights > 0.0 ? sum / weights : 1.0), gid);\n"
	"}\n"
	"\n"
	"kernel void ssao_upsample(depth2d<float, access::read> depth [[texture(0)]],\n"
	"\ttexture2d<uint, access::read> stencil [[texture(1)]],\n"
	"\ttexture2d<float, access::read> half_in [[texture(2)]],\n"
	"\ttexture2d<float, access::read> ao_in [[texture(3)]],\n"
	"\ttexture2d<float, access::write> full_out [[texture(4)]],\n"
	"\ttexture2d<float, access::write> debug_out [[texture(5)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= p.w || gid.y >= p.h)\n"
	"\t\treturn;\n"
	"\tuint2 full = gid + uint2(p.ox, p.oy);\n"
	"\tfloat stored = depth.read(full);\n"
	"\tuint st = stencil.read(full).r;\n"
	"\tfloat z = linear_z(stored, p);\n"
	"\tint cls = classify(stored, st, z, p);\n"
	"\tfloat ao = 1.0;\n"
	"\tif (cls == 1 || cls == 2)\n"
	"\t{\n"
	"\t\tint2 base = (int2(gid) + 1) / 2 - 1;\n"
	"\t\tfloat best = 1.0e30;\n"
	"\t\tfor (int y = 0; y < 2; y++)\n"
	"\t\t\tfor (int x = 0; x < 2; x++)\n"
	"\t\t\t{\n"
	"\t\t\t\tint2 q = clamp(base + int2(x, y), int2(0), int2(p.hw - 1, p.hh - 1));\n"
	"\t\t\t\tfloat2 v = half_decode(half_in.read(uint2(q)).r);\n"
	"\t\t\t\tint qc = int(v.y);\n"
	"\t\t\t\t/* the same class first (object AO stays off the level beside it), then the nearest depth */\n"
	"\t\t\t\tfloat e = (qc == 0 || qc == 3) ? 1.0e20 : abs(v.x - z) + (qc != cls ? 1.0e10 : 0.0);\n"
	"\t\t\t\tif (e < best)\n"
	"\t\t\t\t{\n"
	"\t\t\t\t\tbest = e;\n"
	"\t\t\t\t\tao = ao_in.read(uint2(q)).r;\n"
	"\t\t\t\t}\n"
	"\t\t\t}\n"
	"\t\tao = max(pow(saturate(ao), p.strength), cls == 1 ? p.level_floor : p.object_floor);\n"
	"\t}\n"
	"\tif (p.mode == 3 || p.mode == 4)\n"
	"\t{\n"
	"\t\tfloat4 color = float4(0.0, 0.0, 0.0, 1.0);\n"
	"\t\tif (p.mode == 3 && (cls == 1 || cls == 2))\n"
	"\t\t{\n"
	"\t\t\tint2 l = clamp(int2(full) + int2(-1, 0), int2(p.ox, p.oy), int2(p.ox + p.w - 1, p.oy + p.h - 1));\n"
	"\t\t\tint2 r = clamp(int2(full) + int2(1, 0), int2(p.ox, p.oy), int2(p.ox + p.w - 1, p.oy + p.h - 1));\n"
	"\t\t\tint2 u = clamp(int2(full) + int2(0, -1), int2(p.ox, p.oy), int2(p.ox + p.w - 1, p.oy + p.h - 1));\n"
	"\t\t\tint2 d = clamp(int2(full) + int2(0, 1), int2(p.ox, p.oy), int2(p.ox + p.w - 1, p.oy + p.h - 1));\n"
	"\t\t\tfloat2 pc = float2(gid) + 0.5;\n"
	"\t\t\tfloat3 P = view_position(pc, z, p);\n"
	"\t\t\tfloat3 Pl = view_position(pc + float2(-1, 0), linear_z(depth.read(uint2(l)), p), p);\n"
	"\t\t\tfloat3 Pr = view_position(pc + float2(1, 0), linear_z(depth.read(uint2(r)), p), p);\n"
	"\t\t\tfloat3 Pu = view_position(pc + float2(0, -1), linear_z(depth.read(uint2(u)), p), p);\n"
	"\t\t\tfloat3 Pd = view_position(pc + float2(0, 1), linear_z(depth.read(uint2(d)), p), p);\n"
	"\t\t\tfloat3 dx = abs(Pr.z - z) < abs(z - Pl.z) ? Pr - P : P - Pl;\n"
	"\t\t\tfloat3 dy = abs(Pd.z - z) < abs(z - Pu.z) ? Pd - P : P - Pu;\n"
	"\t\t\tfloat3 N = normalize(cross(dx, dy));\n"
	"\t\t\tif (dot(N, -P) < 0.0)\n"
	"\t\t\t\tN = -N;\n"
	"\t\t\tcolor.rgb = N * 0.5 + 0.5;\n"
	"\t\t}\n"
	"\t\telse if (p.mode == 4)\n"
	"\t\t{\n"
	"\t\t\tfloat shade = 1.0 - saturate(log2(max(z, 0.01) + 1.0) / 8.0);\n"
	"\t\t\tcolor.rgb = cls == 1 ? float3(0.0, shade, 0.0) : cls == 2 ? float3(shade, 0.0, 0.0) :\n"
	"\t\t\t\tcls == 3 ? float3(0.0, 0.0, 1.0) : float3(0.0);\n"
	"\t\t}\n"
	"\t\tdebug_out.write(color, gid);\n"
	"\t}\n"
	"\tfull_out.write(float4(ao), gid);\n"
	"}\n"
	"\n"
	"/* debug.ssao_gather_v1: the first spike's preparation and gather (RG32Float depth and class), for timing against\n"
	"the current ones */\n"
	"/* the full-resolution pixel (in the rectangle) a half-resolution texel took */\n"
	"static int2 half_pick_v1(int2 h)\n"
	"{\n"
	"\tconst int2 picks[4] = { int2(0, 0), int2(1, 1), int2(1, 0), int2(0, 1) };\n"
	"\treturn h * 2 + picks[(h.x & 1) + 2 * (h.y & 1)];\n"
	"}\n"
	"\n"
	"static float3 view_position_v1(float2 pixel, float z, constant ssao_parameters &p)\n"
	"{\n"
	"\tfloat2 ndc = float2(pixel.x / float(p.w) * 2.0 - 1.0, 1.0 - pixel.y / float(p.h) * 2.0);\n"
	"\treturn float3((ndc.x + p.p20) / p.p00 * z, (ndc.y + p.p21) / p.p11 * z, z);\n"
	"}\n"
	"\n"
	"kernel void ssao_prepare_v1(depth2d<float, access::read> depth [[texture(0)]],\n"
	"\ttexture2d<uint, access::read> stencil [[texture(1)]],\n"
	"\ttexture2d<float, access::write> half_out [[texture(2)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= p.hw || gid.y >= p.hh)\n"
	"\t\treturn;\n"
	"\tint2 local = min(half_pick_v1(int2(gid)), int2(p.w - 1, p.h - 1));\n"
	"\tuint2 full = uint2(local) + uint2(p.ox, p.oy);\n"
	"\tfloat stored = depth.read(full);\n"
	"\tuint st = stencil.read(full).r;\n"
	"\tfloat z = linear_z(stored, p);\n"
	"\thalf_out.write(float4(z, float(classify(stored, st, z, p)), 0.0, 0.0), gid);\n"
	"}\n"
	"\n"
	"static float2 half_read_v1(texture2d<float, access::read> t, int2 c, constant ssao_parameters &p)\n"
	"{\n"
	"\tc = clamp(c, int2(0), int2(p.hw - 1, p.hh - 1));\n"
	"\treturn t.read(uint2(c)).rg;\n"
	"}\n"
	"\n"
	"static float3 half_position_v1(texture2d<float, access::read> t, int2 c, constant ssao_parameters &p, thread int &cls)\n"
	"{\n"
	"\tc = clamp(c, int2(0), int2(p.hw - 1, p.hh - 1));\n"
	"\tfloat2 v = t.read(uint2(c)).rg;\n"
	"\tcls = int(v.y + 0.5);\n"
	"\treturn view_position_v1(float2(min(half_pick_v1(c), int2(p.w - 1, p.h - 1))) + 0.5, v.x, p);\n"
	"}\n"
	"\n"
	"constant uint bayer4_v1[16] = { 0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5 };\n"
	"\n"
	"kernel void ssao_gather_v1(texture2d<float, access::read> half_in [[texture(0)]],\n"
	"\ttexture2d<float, access::write> ao_out [[texture(1)]],\n"
	"\tconstant ssao_parameters &p [[buffer(0)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= p.hw || gid.y >= p.hh)\n"
	"\t\treturn;\n"
	"\tint2 c = int2(gid);\n"
	"\tint cls, cl, cr, cu, cd;\n"
	"\tfloat3 P = half_position_v1(half_in, c, p, cls);\n"
	"\tif (cls == 0 || cls == 3)\n"
	"\t{\n"
	"\t\tao_out.write(float4(1.0), gid);\n"
	"\t\treturn;\n"
	"\t}\n"
	"\tfloat z = P.z;\n"
	"\tfloat3 V = normalize(-P);\n"
	"\tfloat3 Pl = half_position_v1(half_in, c + int2(-1, 0), p, cl);\n"
	"\tfloat3 Pr = half_position_v1(half_in, c + int2(1, 0), p, cr);\n"
	"\tfloat3 Pu = half_position_v1(half_in, c + int2(0, -1), p, cu);\n"
	"\tfloat3 Pd = half_position_v1(half_in, c + int2(0, 1), p, cd);\n"
	"\t/* neighbors of another class (an object's edge against the level) would bend the normal across the edge */\n"
	"\tfloat el = cl != cls ? 1.0e9 : abs(z - Pl.z), er = cr != cls ? 1.0e9 : abs(Pr.z - z);\n"
	"\tfloat eu = cu != cls ? 1.0e9 : abs(z - Pu.z), ed = cd != cls ? 1.0e9 : abs(Pd.z - z);\n"
	"\tfloat3 dx = er < el ? Pr - P : P - Pl;\n"
	"\tfloat3 dy = ed < eu ? Pd - P : P - Pu;\n"
	"\tfloat3 N = normalize(cross(dx, dy));\n"
	"\tif (!all(isfinite(N)))\n"
	"\t\tN = V;\n"
	"\tif (dot(N, V) < 0.0)\n"
	"\t\tN = -N;\n"
	"\n"
	"\tfloat pixels_per_unit = p.p11 * float(p.hh) * 0.5 / z;\n"
	"\t/* (max_pixels: a fraction of the view's height, in half-resolution pixels) */\n"
	"\tfloat radius_pixels = min(p.radius * pixels_per_unit, p.max_pixels * float(p.hh));\n"
	"\tif (radius_pixels < 1.0 || z >= p.fade_distance)\n"
	"\t{\n"
	"\t\tao_out.write(float4(1.0), gid);\n"
	"\t\treturn;\n"
	"\t}\n"
	"\t/* the radius in world units the steps reach (smaller when clamped on screen) */\n"
	"\tfloat radius = radius_pixels / pixels_per_unit;\n"
	"\tfloat falloff_range = 0.6 * radius;\n"
	"\tfloat falloff_mul = -1.0 / falloff_range;\n"
	"\tfloat falloff_add = (radius - falloff_range) / falloff_range + 1.0;\n"
	"\tuint index = (gid.x & 3u) + 4u * (gid.y & 3u);\n"
	"\tfloat noise_slice = (float(bayer4_v1[index]) + 0.5) / 16.0;\n"
	"\tfloat noise_step = (float(bayer4_v1[(index * 5u + 3u) & 15u]) + 0.5) / 16.0;\n"
	"\t/* two horizons a side: from objects only, and from everything; a level pixel blends their visibilities by\n"
	"\tstatic_weight (its lightmap holds the level's own occlusion), an object pixel takes everything's */\n"
	"\tfloat visibility_objects = 0.0, visibility_all = 0.0, unoccluded = 0.0;\n"
	"\tconst float half_pi = 1.5707963;\n"
	"\n"
	"\tfor (uint s = 0; s < p.slices; s++)\n"
	"\t{\n"
	"\t\tfloat phi = (float(s) + noise_slice) / float(p.slices) * 3.14159265;\n"
	"\t\tfloat2 omega = float2(cos(phi), -sin(phi));\n"
	"\t\tfloat3 direction = float3(cos(phi), sin(phi), 0.0);\n"
	"\t\tfloat3 ortho = direction - dot(direction, V) * V;\n"
	"\t\tfloat3 axis = normalize(cross(ortho, V));\n"
	"\t\tfloat3 projected = N - axis * dot(N, axis);\n"
	"\t\tfloat projected_length = length(projected);\n"
	"\t\tfloat sign_n = dot(ortho, projected) < 0.0 ? -1.0 : 1.0;\n"
	"\t\tfloat cos_n = saturate(dot(projected, V) / max(projected_length, 1.0e-6));\n"
	"\t\tfloat n = sign_n * acos(cos_n);\n"
	"\t\tfloat low0 = cos(n + half_pi), low1 = cos(n - half_pi);\n"
	"\t\tfloat horizon0 = low0, horizon1 = low1, object0 = low0, object1 = low1;\n"
	"\t\t/* the slice's integral with nothing in the way: 1 only on average over slice angles, so dividing by it\n"
	"\t\tkeeps open ground at exactly 1 at every pixel instead of clamping the values above 1 away */\n"
	"\t\tunoccluded += projected_length * (cos_n + n * sin(n));\n"
	"\n"
	"\t\tfor (uint k = 0; k < p.steps; k++)\n"
	"\t\t{\n"
	"\t\t\tfloat t = (float(k) + noise_step) / float(p.steps);\n"
	"\t\t\tint2 offset = int2(round(omega * max(t * t * radius_pixels, float(k) + 1.0)));\n"
	"\n"
	"\t\t\tfor (int side = 0; side < 2; side++)\n"
	"\t\t\t{\n"
	"\t\t\t\tint2 q = side == 0 ? c + offset : c - offset;\n"
	"\t\t\t\tif (q.x < 0 || q.y < 0 || q.x >= int(p.hw) || q.y >= int(p.hh))\n"
	"\t\t\t\t\tcontinue;\n"
	"\t\t\t\tint qc;\n"
	"\t\t\t\tfloat3 S = half_position_v1(half_in, q, p, qc);\n"
	"\t\t\t\tif (qc == 0 || qc == 3)\n"
	"\t\t\t\t\tcontinue;\n"
	"\t\t\t\tfloat3 D = S - P;\n"
	"\t\t\t\tfloat dist = length(D);\n"
	"\t\t\t\tfloat shc = dot(D / max(dist, 1.0e-6), V);\n"
	"\t\t\t\t/* the falloff is over the 3D distance, so an occluder far in front (a marine against a distant\n"
	"\t\t\t\twall) does not darken what is behind it */\n"
	"\t\t\t\tfloat weight = saturate(dist * falloff_mul + falloff_add);\n"
	"\t\t\t\tif (side == 0)\n"
	"\t\t\t\t{\n"
	"\t\t\t\t\thorizon0 = max(horizon0, mix(low0, shc, weight));\n"
	"\t\t\t\t\tif (qc == 2)\n"
	"\t\t\t\t\t\tobject0 = max(object0, mix(low0, shc, weight));\n"
	"\t\t\t\t}\n"
	"\t\t\t\telse\n"
	"\t\t\t\t{\n"
	"\t\t\t\t\thorizon1 = max(horizon1, mix(low1, shc, weight));\n"
	"\t\t\t\t\tif (qc == 2)\n"
	"\t\t\t\t\t\tobject1 = max(object1, mix(low1, shc, weight));\n"
	"\t\t\t\t}\n"
	"\t\t\t}\n"
	"\t\t}\n"
	"\t\tfor (int which = 0; which < 2; which++)\n"
	"\t\t{\n"
	"\t\t\tfloat h0 = -acos(clamp(which ? object1 : horizon1, -1.0, 1.0));\n"
	"\t\t\tfloat h1 = acos(clamp(which ? object0 : horizon0, -1.0, 1.0));\n"
	"\t\t\th0 = n + clamp(h0 - n, -half_pi, half_pi);\n"
	"\t\t\th1 = n + clamp(h1 - n, -half_pi, half_pi);\n"
	"\t\t\tfloat arc0 = (cos_n + 2.0 * h0 * sin(n) - cos(2.0 * h0 - n)) * 0.25;\n"
	"\t\t\tfloat arc1 = (cos_n + 2.0 * h1 * sin(n) - cos(2.0 * h1 - n)) * 0.25;\n"
	"\t\t\tfloat slice = projected_length * (arc0 + arc1);\n"
	"\t\t\tif (which)\n"
	"\t\t\t\tvisibility_objects += slice;\n"
	"\t\t\telse\n"
	"\t\t\t\tvisibility_all += slice;\n"
	"\t\t}\n"
	"\t}\n"
	"\tvisibility_all = saturate(visibility_all / max(unoccluded, 1.0e-4));\n"
	"\tvisibility_objects = saturate(visibility_objects / max(unoccluded, 1.0e-4));\n"
	"\tfloat visibility = cls == 1 ? min(visibility_objects, mix(visibility_objects, visibility_all, p.static_weight)) :\n"
	"\t\tvisibility_all;\n"
	"\tvisibility = mix(visibility, 1.0, smoothstep(0.6 * p.fade_distance, p.fade_distance, z));\n"
	"\tao_out.write(float4(visibility), gid);\n"
	"}\n"
	"\n"
	"\n"
	"struct ssao_vertex_out\n"
	"{\n"
	"\tfloat4 position [[position]];\n"
	"};\n"
	"\n"
	"vertex ssao_vertex_out ssao_vertex(uint id [[vertex_id]])\n"
	"{\n"
	"\tssao_vertex_out out;\n"
	"\tfloat2 uv = float2((id << 1) & 2, id & 2);\n"
	"\tout.position = float4(uv * 2.0 - 1.0, 0.0, 1.0);\n"
	"\treturn out;\n"
	"}\n"
	"\n"
	"struct ssao_composite_parameters\n"
	"{\n"
	"\tuint ox, oy, w, h;\n"
	"\tfloat amount;\n"
	"\t/* the low-resolution path (debug.ssao_path 1, 2): the texture's size, the power and the floor, and the scale */\n"
	"\tfloat half_w, half_h, strength, floor;\n"
	"\tfloat inverse_scale;\n"
	"\tuint pad[2];\n"
	"};\n"
	"\n"
	"fragment float4 ssao_composite(ssao_vertex_out in [[stage_in]], texture2d<float, access::read> ao [[texture(0)]],\n"
	"\tconstant ssao_composite_parameters &c [[buffer(0)]])\n"
	"{\n"
	"\tuint2 q = min(uint2(in.position.xy) - uint2(c.ox, c.oy), uint2(c.w - 1, c.h - 1));\n"
	"\tfloat a = mix(1.0, ao.read(q).r, c.amount);\n"
	"\treturn float4(a, a, a, 1.0);\n"
	"}\n"
	"\n"
	"fragment float4 ssao_debug(ssao_vertex_out in [[stage_in]], texture2d<float, access::read> image [[texture(0)]],\n"
	"\tconstant ssao_composite_parameters &c [[buffer(0)]])\n"
	"{\n"
	"\tuint2 q = min(uint2(in.position.xy) - uint2(c.ox, c.oy), uint2(c.w - 1, c.h - 1));\n"
	"\treturn float4(image.read(q).rgb, 1.0);\n"
	"}\n"
	"\n"
	"/* debug.ssao_path 1 and 2: the half-resolution AO sampled bilinearly, no full-resolution upsample */\n"
	"fragment float4 ssao_composite_half(ssao_vertex_out in [[stage_in]], texture2d<float> ao [[texture(0)]],\n"
	"\tsampler linear_clamp [[sampler(0)]], constant ssao_composite_parameters &c [[buffer(0)]])\n"
	"{\n"
	"\tfloat2 q = (in.position.xy - float2(c.ox, c.oy)) * c.inverse_scale;\n"
	"\tfloat a = ao.sample(linear_clamp, q / float2(c.half_w, c.half_h)).r;\n"
	"\ta = max(pow(saturate(a), c.strength), c.floor);\n"
	"\ta = mix(1.0, a, c.amount);\n"
	"\treturn float4(a, a, a, 1.0);\n"
	"}\n";

struct ssao_parameters
{
	uint32_t ox, oy, w, h, hw, hh;
	float pad0, z_far, p00, p11, p20, p21;
	float radius, strength, objects, static_weight, max_pixels, fade_distance;
	uint32_t slices, steps, mode, scale;
	float level_floor, object_floor, depth_p22, depth_p32;
};

struct ssao_composite_parameters
{
	uint32_t ox, oy, w, h;
	float amount;
	float half_w, half_h, strength, floor;
	float inverse_scale;
	uint32_t pad[2];
};

static struct
{
	BOOL tried, failed;
	id<MTLComputePipelineState> prepare, gather, blur, upsample, prepare_v1, gather_v1;
	id<MTLRenderPipelineState> multiply, replace, debug, multiply_half;
	/* the composites' library and the color format they were made for (ssao_composites) */
	id<MTLLibrary> library;
	MTLPixelFormat color_format;
	id<MTLSamplerState> linear_clamp;
	id<MTLDepthStencilState> level, objects, everything;
	/* half resolution: depth with the class in its sign (R32Float), raw and blurred AO (R16Float); full: AO (R8), the
	debug image */
	id<MTLTexture> half_depth, raw, blurred, full, debug_image, half_v1;
	/* the stencil view and the depth-stencil texture it views */
	id<MTLTexture> stencil_view;
	unsigned long passes;
} ssao;

/* ssao_gather trades its neighbors' positions with simd_shuffle, a SIMD-scoped permute: Apple GPU family 6 (A13) and
later, and Macs. Earlier GPUs draw without ambient occlusion (gpu_capabilities.ambient_occlusion). */
static BOOL ssao_supported(void)
{
	return metal_pass(METAL_PASS_AMBIENT_OCCLUSION);
}

/* soft particle edges (host_soft_depth_prepare) take the Metal gate's answer for the pass (the SOFT_PARTICLES row in
metal_gate.h holds the floor and the reason); gpu_capabilities.soft_particles tells the front end and the reports */
static BOOL soft_particles_supported(void)
{
	return metal_pass(METAL_PASS_SOFT_PARTICLES);
}

/* the composite pipelines for a scene target's format (BGRA8, or RGBA16Unorm with display.scene_precision 16), made
again when the format changes (a graphics mode switch); NO if one cannot be made */
static BOOL ssao_composites(MTLPixelFormat format)
{
	NSError *error = nil;
	id<MTLLibrary> library = ssao.library;
	MTLRenderPipelineDescriptor *pipeline;

	if (ssao.color_format == format && ssao.replace)
		return YES;
	ssao.color_format = format;
	pipeline = [MTLRenderPipelineDescriptor new];
	pipeline.vertexFunction = [library newFunctionWithName:@"ssao_vertex"];
	pipeline.fragmentFunction = [library newFunctionWithName:@"ssao_composite"];
	pipeline.colorAttachments[0].pixelFormat = format;
	pipeline.colorAttachments[0].writeMask = MTLColorWriteMaskRed | MTLColorWriteMaskGreen | MTLColorWriteMaskBlue;
	pipeline.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	pipeline.stencilAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	ssao.replace = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "ambient-occlusion", &error);
	pipeline.colorAttachments[0].blendingEnabled = YES;
	pipeline.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
	pipeline.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorZero;
	pipeline.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorSourceColor;
	pipeline.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
	pipeline.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorZero;
	pipeline.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorOne;
	ssao.multiply = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "ambient-occlusion", &error);
	pipeline.fragmentFunction = [library newFunctionWithName:@"ssao_composite_half"];
	ssao.multiply_half = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "ambient-occlusion", &error);
	pipeline.colorAttachments[0].blendingEnabled = NO;
	pipeline.fragmentFunction = [library newFunctionWithName:@"ssao_debug"];
	ssao.debug = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "ambient-occlusion", &error);
	if (!ssao.replace || !ssao.multiply || !ssao.debug || !ssao.multiply_half)
	{
		platform_log("ssao: a composite pipeline cannot be made for %s: %s", pixel_format_name(format),
			error ? error.localizedDescription.UTF8String : "?");
		ssao.replace = nil;
		return NO;
	}
	return YES;
}

static BOOL ssao_programs(void)
{
	NSError *error = nil;
	id<MTLLibrary> library;
	MTLDepthStencilDescriptor *state;

	if (ssao.tried)
		return !ssao.failed;
	ssao.tried = YES;
	ssao.failed = YES;
	if (!ssao_supported())
	{
		platform_log("ssao: this GPU has no SIMD-group permutes (Apple GPU family 6), so there is no ambient occlusion");
		return NO;
	}
	library = metal_compile_library(device, ssao_source, nil, "ambient-occlusion", &error);
	if (!library)
	{
		platform_log("ssao: the shaders do not compile: %s", error.localizedDescription.UTF8String);
		return NO;
	}
	ssao.prepare = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_prepare"], "ambient-occlusion", &error);
	ssao.gather = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_gather"], "ambient-occlusion", &error);
	ssao.blur = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_blur"], "ambient-occlusion", &error);
	ssao.upsample = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_upsample"], "ambient-occlusion", &error);
	ssao.prepare_v1 = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_prepare_v1"], "ambient-occlusion", &error);
	ssao.gather_v1 = metal_compile_compute_pipeline(device, [library newFunctionWithName:@"ssao_gather_v1"], "ambient-occlusion", &error);
	ssao.library = library;
	ssao_composites(MTLPixelFormatBGRA8Unorm);
	{
		MTLSamplerDescriptor *sampler = [MTLSamplerDescriptor new];

		sampler.minFilter = sampler.magFilter = MTLSamplerMinMagFilterLinear;
		sampler.sAddressMode = sampler.tAddressMode = MTLSamplerAddressModeClampToEdge;
		ssao.linear_clamp = [device newSamplerStateWithDescriptor:sampler];
	}
	if (!ssao.prepare || !ssao.gather || !ssao.blur || !ssao.upsample || !ssao.prepare_v1 || !ssao.gather_v1 || !ssao.replace || !ssao.multiply || !ssao.debug ||
		!ssao.multiply_half)
	{
		platform_log("ssao: a pipeline cannot be made: %s", error ? error.localizedDescription.UTF8String : "?");
		return NO;
	}
	state = [MTLDepthStencilDescriptor new];
	state.depthCompareFunction = MTLCompareFunctionAlways;
	state.depthWriteEnabled = NO;
	ssao.everything = [device newDepthStencilStateWithDescriptor:state];
	ssao.level = level_stencil_state(device, state, HALO_STENCIL_LEVEL_ONLY_READ);
	/* (the level's mark, neither the game's nor an object's: objects that sit on the level) */
	ssao.objects = level_stencil_state(device, state, HALO_STENCIL_LEVEL_ONLY_READ | HALO_STENCIL_OBJECT);
	ssao.failed = NO;
	platform_log("ssao: programs ready");
	return YES;
}


/* HALO_SSAO_TIMING in the app's environment (cost runs): each dispatch in an encoder of its own with GPU timestamps
at its start and end (MTLCounterSamplingPointAtStageBoundary); every 300 passes the medians are logged */
#include <mach/mach_time.h>
enum { SSAO_TIMING_STAGES = 4, SSAO_TIMING_RING = 4, SSAO_TIMING_WINDOW = 300 };
static struct
{
	int state; /* 0 unread, 1 on, -1 off or unsupported */
	id<MTLCounterSampleBuffer> buffers[SSAO_TIMING_RING];
	unsigned next;
	MTLTimestamp cpu0, gpu0;
	double ns_per_tick;
	float samples[SSAO_TIMING_STAGES + 1][SSAO_TIMING_WINDOW];
	unsigned count, windows;
	dispatch_queue_t queue;
} ssao_timing;

static BOOL ssao_timing_on(void)
{
	if (!ssao_timing.state)
	{
		id<MTLCounterSet> timestamps = nil;

		ssao_timing.state = -1;
		if (!host_development_getenv("HALO_SSAO_TIMING") || !metal_feature(METAL_FEATURE_COUNTER_SAMPLING_STAGE))
			return NO;
		for (id<MTLCounterSet> set in device.counterSets)
			if ([set.name isEqualToString:MTLCommonCounterSetTimestamp])
				timestamps = set;
		if (!timestamps)
			return NO;
		MTLCounterSampleBufferDescriptor *descriptor = [MTLCounterSampleBufferDescriptor new];
		descriptor.counterSet = timestamps;
		descriptor.storageMode = MTLStorageModeShared;
		descriptor.sampleCount = SSAO_TIMING_STAGES * 2;
		for (unsigned i = 0; i < SSAO_TIMING_RING; i++)
			if (!(ssao_timing.buffers[i] = [device newCounterSampleBufferWithDescriptor:descriptor error:nil]))
				return NO;
		[device sampleTimestamps:&ssao_timing.cpu0 gpuTimestamp:&ssao_timing.gpu0];
		ssao_timing.queue = dispatch_queue_create("ssao timing", DISPATCH_QUEUE_SERIAL);
		ssao_timing.state = 1;
		platform_log("ssao: timing each dispatch (HALO_SSAO_TIMING)");
	}
	return ssao_timing.state > 0;
}

static int ssao_float_order(const void *a, const void *b)
{
	float x = *(const float *)a, y = *(const float *)b;
	return x < y ? -1 : x > y;
}

static void ssao_timing_resolve(id<MTLCounterSampleBuffer> buffer, unsigned stages)
{
	NSData *data = [buffer resolveCounterRange:NSMakeRange(0, SSAO_TIMING_STAGES * 2)];
	const MTLCounterResultTimestamp *t = data.bytes;
	float total = 0.0f;

	if (!t || data.length < sizeof(*t) * SSAO_TIMING_STAGES * 2)
		return;
	if (ssao_timing.ns_per_tick <= 0.0)
	{
		MTLTimestamp cpu, gpu;
		mach_timebase_info_data_t timebase;

		[device sampleTimestamps:&cpu gpuTimestamp:&gpu];
		mach_timebase_info(&timebase);
		if (gpu <= ssao_timing.gpu0 + 1000000)
			return;
		/* (the CPU timestamps are already nanoseconds) */
		(void)timebase;
		ssao_timing.ns_per_tick = (double)(cpu - ssao_timing.cpu0) / (double)(gpu - ssao_timing.gpu0);
	}
	for (unsigned stage = 0; stage < SSAO_TIMING_STAGES; stage++)
	{
		MTLTimestamp start = t[stage * 2].timestamp, end = t[stage * 2 + 1].timestamp;
		float ms = stage < stages && end > start && start != MTLCounterErrorValue && end != MTLCounterErrorValue ?
			(float)((double)(end - start) * ssao_timing.ns_per_tick * 1.0e-6) : 0.0f;

		ssao_timing.samples[stage][ssao_timing.count] = ms;
		total += ms;
	}
	ssao_timing.samples[SSAO_TIMING_STAGES][ssao_timing.count] = total;
	if (++ssao_timing.count == SSAO_TIMING_WINDOW)
	{
		float median[SSAO_TIMING_STAGES + 1];

		for (unsigned i = 0; i <= SSAO_TIMING_STAGES; i++)
		{
			qsort(ssao_timing.samples[i], SSAO_TIMING_WINDOW, sizeof(float), ssao_float_order);
			median[i] = ssao_timing.samples[i][SSAO_TIMING_WINDOW / 2];
		}
		platform_log("ssao-time: window %u: prepare %.3f gather %.3f blur %.3f upsample %.3f total %.3f ms (medians "
			"of %u passes)", ssao_timing.windows++, median[0], median[1], median[2], median[3], median[4],
			(unsigned)SSAO_TIMING_WINDOW);
		ssao_timing.count = 0;
	}
}

/* a compute encoder for one stage; with timing, its own encoder with the stage's samples */
static id<MTLComputeCommandEncoder> ssao_encoder(id<MTLComputeCommandEncoder> shared, id<MTLCounterSampleBuffer> timing,
	unsigned stage)
{
	MTLComputePassDescriptor *pass;

	if (!timing)
		return shared;
	pass = [MTLComputePassDescriptor computePassDescriptor];
	pass.sampleBufferAttachments[0].sampleBuffer = timing;
	pass.sampleBufferAttachments[0].startOfEncoderSampleIndex = stage * 2;
	pass.sampleBufferAttachments[0].endOfEncoderSampleIndex = stage * 2 + 1;
	return [command_buffer() computeCommandEncoderWithDescriptor:pass];
}

/* (the guest's host_ssao_apply with no values: a level's warm-up, which needs only the programs, before any render
target exists) */
static void gpu_metal_ssao_warm(void)
{
	@autoreleasepool
	{
		ssao_programs();
	}
}

static void gpu_metal_ssao_apply(gpu_texture color, gpu_texture depth, const float *values, uint32_t count)
{
	@autoreleasepool
	{
		MetalTexture *color_record = texture_record(color), *depth_record = texture_record(depth);
		struct ssao_parameters p;
		struct ssao_composite_parameters c;
		MTLScissorRect area;
		struct gpu_rect rect;
		unsigned long width, height;
		id<MTLComputeCommandEncoder> compute;
		int mode;
		static BOOL refused_logged;

		if (count < 18 || !color_record || !color_record->texture || !depth_record || !depth_record->texture ||
			!gpu_format_color_target(color_record->description.format) ||
			depth_record->description.format != GPU_FORMAT_DEPTH_STENCIL || color_record->samples ||
			depth_record->samples || foveation_map(color_record) || foveation_map(depth_record) ||
			!(depth_record->texture.usage & MTLTextureUsagePixelFormatView) || !ssao_programs() ||
			!ssao_composites(color_record->texture.pixelFormat))
		{
			if (!refused_logged)
				platform_log("ssao: skipped (targets %s, stencil view %s)", color_record && depth_record ? "ok" : "missing",
					depth_record && depth_record->texture && (depth_record->texture.usage & MTLTextureUsagePixelFormatView) ?
					"ok" : "not available: debug.ssao was off at launch");
			refused_logged = YES;
			return;
		}
		mode = (int)values[14];
		/* debug.ssao_path: 0 full-resolution upsample, 1 the blurred half-resolution AO sampled bilinearly in the
		composite, 2 the raw half-resolution AO (no blur); modes 2-4 always take path 0 */
		int path = count >= 23 && mode == 1 ? (int)values[22] : 0;
		/* debug.ssao_stop (cost bisection): 1 prepare only, 2 prepare and gather, 3 every dispatch; none of them
		composite; 0 everything */
		int stop = count >= 24 && mode == 1 ? (int)values[23] : 0;
		/* debug.ssao_gather_v1: the first spike's preparation and gather, for timing */
		int gather_v1 = count >= 26 && mode == 1 && values[25] != 0.0f;
		width = color_record->content_width ? color_record->content_width : color_record->texture.width;
		height = color_record->content_height ? color_record->content_height : color_record->texture.height;
		width = MIN(width, depth_record->texture.width);
		height = MIN(height, depth_record->texture.height);
		rect.x = (int32_t)values[0];
		rect.y = (int32_t)values[1];
		rect.width = (int32_t)values[2];
		rect.height = (int32_t)values[3];
		if (!clamp_rect(&rect, width, height, &area) || area.width < 4 || area.height < 4)
			return;
		pass_end();
		if (pass_log)
			[pass_log appendFormat:@"\n  ssao (mode %d): %lux%lu at %lu,%lu", mode, (unsigned long)area.width,
				(unsigned long)area.height, (unsigned long)area.x, (unsigned long)area.y];
		if (mode != 5)
		{
			memset(&p, 0, sizeof(p));
			p.ox = (uint32_t)area.x;
			p.oy = (uint32_t)area.y;
			p.w = (uint32_t)area.width;
			p.h = (uint32_t)area.height;
			/* debug.ssao_scale: 2 half resolution, 4 quarter (the low-resolution paths only) */
			p.scale = count >= 27 && values[26] == 4.0f && path != 0 ? 4 : 2;
			p.hw = (p.w + p.scale - 1) / p.scale;
			p.hh = (p.h + p.scale - 1) / p.scale;
			/* the projection's own depth row, when given, else the frustum's: what the depth was made with (depth_decode.h) */
			depth_row_from_view(values[4], values[5], count >= 22 ? values[20] : 1.0f, count >= 22 ? values[21] : 0.0f,
				&p.depth_p22, &p.depth_p32);
			p.z_far = p.depth_p32 / (p.depth_p22 + 1.0f);
			p.p00 = values[6];
			p.p11 = values[7];
			p.p20 = values[8];
			p.p21 = values[9];
			p.radius = values[10] > 0.0f ? values[10] : 0.6f;
			p.strength = values[11] > 0.0f ? values[11] : 1.0f;
			p.objects = values[12];
			p.static_weight = values[13];
			/* low: one direction, three steps a side; high: two directions, four; the 4x4 pattern turns them per
			pixel and the blur averages the turns (debug.ssao_steps overrides the steps) */
			p.slices = values[15] != 0.0f ? 2 : 1;
			p.steps = values[15] != 0.0f ? 4 : 3;
			if (count >= 25 && values[24] >= 1.0f)
				p.steps = (uint32_t)values[24];
			p.max_pixels = values[16] > 0.0f ? values[16] : 0.12f;
			p.fade_distance = values[17] > 0.0f ? values[17] : 70.0f;
			p.level_floor = count > 18 ? values[18] : 0.35f;
			p.object_floor = count > 19 ? values[19] : 0.6f;
			p.mode = (uint32_t)mode;
			ssao.half_depth = work_texture(ssao.half_depth, MTLPixelFormatR32Float, p.hw, p.hh);
			ssao.raw = work_texture(ssao.raw, MTLPixelFormatR16Float, p.hw, p.hh);
			if (gather_v1)
				ssao.half_v1 = work_texture(ssao.half_v1, MTLPixelFormatRG32Float, p.hw, p.hh);
			ssao.blurred = work_texture(ssao.blurred, MTLPixelFormatR16Float, p.hw, p.hh);
			ssao.full = work_texture(ssao.full, MTLPixelFormatR8Unorm, p.w, p.h);
			if (mode == 3 || mode == 4)
				ssao.debug_image = work_texture(ssao.debug_image, MTLPixelFormatRGBA8Unorm, p.w, p.h);
			else if (!ssao.debug_image)
				ssao.debug_image = work_texture(nil, MTLPixelFormatRGBA8Unorm, 1, 1);
			ssao.stencil_view = level_stencil_view(depth_record->texture);
			{
				id<MTLCounterSampleBuffer> timing = nil;
				unsigned stages = 0;

				if (ssao_timing_on())
				{
					timing = ssao_timing.buffers[ssao_timing.next++ % SSAO_TIMING_RING];
					compute = nil;
				}
				else
					compute = [command_buffer() computeCommandEncoder];
#define SSAO_STAGE(index, body) do { id<MTLComputeCommandEncoder> e = ssao_encoder(compute, timing, index); \
	[e setBytes:&p length:sizeof(p) atIndex:0]; body; if (timing) [e endEncoding]; stages = (index) + 1; } while (0)
				SSAO_STAGE(0, {
					[e setTexture:depth_record->texture atIndex:0];
					[e setTexture:ssao.stencil_view atIndex:1];
					[e setTexture:ssao.half_depth atIndex:2];
					compute_dispatch(e, ssao.prepare, p.hw, p.hh);
					if (gather_v1)
					{
						[e setTexture:ssao.half_v1 atIndex:2];
						compute_dispatch(e, ssao.prepare_v1, p.hw, p.hh);
					} });
				if (stop != 1)
				{
					SSAO_STAGE(1, {
						[e setTexture:gather_v1 ? ssao.half_v1 : ssao.half_depth atIndex:0];
						[e setTexture:ssao.raw atIndex:1];
						compute_dispatch(e, gather_v1 ? ssao.gather_v1 : ssao.gather, p.hw, p.hh); });
					if (path != 2 && stop != 2)
						SSAO_STAGE(2, {
							[e setTexture:ssao.half_depth atIndex:0];
							[e setTexture:ssao.raw atIndex:1];
							[e setTexture:ssao.blurred atIndex:2];
							compute_dispatch(e, ssao.blur, p.hw, p.hh); });
					if (path == 0 && stop != 2)
						SSAO_STAGE(3, {
							[e setTexture:depth_record->texture atIndex:0];
							[e setTexture:ssao.stencil_view atIndex:1];
							[e setTexture:ssao.half_depth atIndex:2];
							[e setTexture:ssao.blurred atIndex:3];
							[e setTexture:ssao.full atIndex:4];
							[e setTexture:ssao.debug_image atIndex:5];
							compute_dispatch(e, ssao.upsample, p.w, p.h); });
				}
#undef SSAO_STAGE
				if (!timing)
				{
					if (metal_debug)
						compute.label = @"ssao";
					[compute endEncoding];
				}
				else
				{
					id<MTLCounterSampleBuffer> resolved = timing;
					unsigned resolved_stages = stages;

					[command_buffer() addCompletedHandler:^(id<MTLCommandBuffer> done)
					{
						(void)done;
						dispatch_async(ssao_timing.queue, ^{ ssao_timing_resolve(resolved, resolved_stages); });
					}];
				}
			}
		}
		/* the scene's pass again, loaded, with the composite first */
		if (!pass_begin(color, depth, NULL) || !encoder)
			return;
		if (mode != 5 && !stop)
		{
			c.ox = (uint32_t)area.x;
			c.oy = (uint32_t)area.y;
			c.w = (uint32_t)area.width;
			c.h = (uint32_t)area.height;
			c.pad[0] = c.pad[1] = 0;
			c.inverse_scale = 1.0f / (float)p.scale;
			[encoder setViewport:(MTLViewport){ (double)area.x, (double)area.y, (double)area.width, (double)area.height,
				0.0, 1.0 }];
			[encoder setScissorRect:area];
			[encoder setCullMode:MTLCullModeNone];
			if (mode == 3 || mode == 4)
			{
				c.amount = 1.0f;
				[encoder setRenderPipelineState:ssao.debug];
				[encoder setDepthStencilState:ssao.everything];
				[encoder setFragmentTexture:ssao.debug_image atIndex:0];
				[encoder setFragmentBytes:&c length:sizeof(c) atIndex:0];
				[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
			}
			else
			{
				[encoder setRenderPipelineState:path ? ssao.multiply_half : mode == 2 ? ssao.replace : ssao.multiply];
				[encoder setFragmentTexture:path == 0 ? ssao.full : path == 1 ? ssao.blurred : ssao.raw atIndex:0];
				[encoder setFragmentSamplerState:ssao.linear_clamp atIndex:0];
				c.half_w = (float)(path == 1 ? ssao.blurred : ssao.raw).width;
				c.half_h = (float)(path == 1 ? ssao.blurred : ssao.raw).height;
				c.strength = p.strength;
				c.floor = p.level_floor;
				c.amount = 1.0f;
				[encoder setDepthStencilState:ssao.level];
				[encoder setStencilReferenceValue:HALO_STENCIL_LEVEL];
				[encoder setFragmentBytes:&c length:sizeof(c) atIndex:0];
				[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
				c.amount = values[12];
				c.floor = p.object_floor;
				[encoder setDepthStencilState:ssao.objects];
				[encoder setStencilReferenceValue:0];
				[encoder setFragmentBytes:&c length:sizeof(c) atIndex:0];
				[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
			}
		}
		/* the game's next draw sets everything again */
		metal_state_reset(&state_cache);
		if (!ssao.passes++)
			platform_log("ssao: first pass, mode %d, %lux%lu at %lu,%lu", mode, (unsigned long)area.width,
				(unsigned long)area.height, (unsigned long)area.x, (unsigned long)area.y);
	}
}

static void gpu_metal_anti_alias(uint32_t method, gpu_texture target, const struct gpu_rect *rect)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(target);
		BOOL smaa = method == GPU_ANTI_ALIAS_SMAA, foveated = NO;
		unsigned long width, height;
		MTLScissorRect area;
		struct gpu_rect physical_rect;
		id<MTLBlitCommandEncoder> blit;

		if (!record || !record->texture || !gpu_format_color_target(record->description.format) ||
			(smaa ? !post.smaa : !post.fxaa_pipeline || !post_format_pipeline(post.fxaa, record->texture.pixelFormat, YES)))
		{
			static BOOL skipped_logged;

			if (!skipped_logged)
			{
				skipped_logged = YES;
				platform_log("Metal: the anti-aliasing pass was skipped (target %s, format %d, programs %s)",
					record && record->texture ? "ok" : "missing", record ? (int)record->description.format : -1,
					(smaa ? post.smaa != nil : post.fxaa_pipeline != nil) ? "ready" : "missing");
			}
			return;
		}
		width = record->texture.width;
		height = record->texture.height;
		/* a foveated target (a stereo eye, or debug.rate_map_test): the rect
		is in the map's screen units, and the picture is its physical pixels
		in the texture's top left; past them the texture holds an earlier
		frame (a higher render quality's), which the pass must neither filter
		nor read. So the rect becomes the physical pixels it covers, at most
		the map's physical size */
		{
			MTLSize screen, physical;
			id<MTLRasterizationRateMap> map = foveation_map(record);

			if (map && foveation_sizes(record, &screen, &physical))
			{
				MTLCoordinate2D low = [map mapScreenToPhysicalCoordinates:MTLCoordinate2DMake((float)rect->x,
					(float)rect->y) forLayer:0];
				MTLCoordinate2D high = [map mapScreenToPhysicalCoordinates:MTLCoordinate2DMake(
					(float)(rect->x + rect->width), (float)(rect->y + rect->height)) forLayer:0];

				physical_rect.x = (int32_t)floorf(low.x);
				physical_rect.y = (int32_t)floorf(low.y);
				physical_rect.width = (int32_t)ceilf(high.x) - physical_rect.x;
				physical_rect.height = (int32_t)ceilf(high.y) - physical_rect.y;
				rect = &physical_rect;
				foveated = YES;
				if (physical.width < width)
					width = physical.width;
				if (physical.height < height)
					height = physical.height;
			}
		}
		if (!clamp_rect(rect, width, height, &area))
			return;
		/* (the post textures, and SMAA's pipelines, stay sized to the texture) */
		width = record->texture.width;
		height = record->texture.height;
		pass_end();
		if (!post.color || post.color.width != width || post.color.height != height ||
			post.color.pixelFormat != record->texture.pixelFormat)
		{
			id<MTLTexture> color = post.color, edges = post.edges, weights = post.weights;

			post.color = post.other_color;
			post.edges = post.other_edges;
			post.weights = post.other_weights;
			post.other_color = color;
			post.other_edges = edges;
			post.other_weights = weights;
			if (!post.color || post.color.width != width || post.color.height != height ||
				post.color.pixelFormat != record->texture.pixelFormat)
			{
				if (post.color)
				{
					/* SMAA's pipelines are specialized for one size: the size
					leaving goes, so a live resize keeps at most two sets */
					NSString *prefix = [NSString stringWithFormat:@"%lux%lu/",
						(unsigned long)post.color.width, (unsigned long)post.color.height];

					for (NSString *key in post.smaa_pipelines.allKeys)
						if ([key hasPrefix:prefix])
							[post.smaa_pipelines removeObjectForKey:key];
				}
				post.color = post_texture(record->texture.pixelFormat, width, height, YES);
				post.edges = post.weights = nil;
			}
		}
		if (smaa && !post.edges)
		{
			post.edges = post_texture(MTLPixelFormatRG8Unorm, width, height, YES);
			post.weights = post_texture(MTLPixelFormatRGBA8Unorm, width, height, YES);
		}
		/* the target's pixels, read while the target is drawn into */
		blit = [command_buffer() blitCommandEncoder];
		if (metal_debug)
			blit.label = @"anti-aliasing copy";
		[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0
			sourceOrigin:MTLOriginMake(area.x, area.y, 0) sourceSize:MTLSizeMake(area.width, area.height, 1)
			toTexture:post.color destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(area.x, area.y, 0)];
		/* dynamic resolution's pool: past the content's right and bottom edges
		post.color holds an earlier, larger frame, which SMAA's passes would
		read as edges; repeat the edge texels there, as a whole texture's clamp
		would (only for a pooled target, or a foveated one past its physical
		pixels: a split-screen view's neighbor stays) */
		if (record->content_width || foveated)
		{
			NSUInteger right = area.x + area.width, bottom = area.y + area.height, band;

			for (band = 0; band < 4 && right + band < width; band++)
				[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(right - 1, area.y, 0)
					sourceSize:MTLSizeMake(1, area.height, 1) toTexture:post.color destinationSlice:0 destinationLevel:0
					destinationOrigin:MTLOriginMake(right + band, area.y, 0)];
			for (band = 0; band < 4 && bottom + band < height; band++)
				[blit copyFromTexture:record->texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(area.x, bottom - 1, 0)
					sourceSize:MTLSizeMake(area.width, 1, 1) toTexture:post.color destinationSlice:0 destinationLevel:0
					destinationOrigin:MTLOriginMake(area.x, bottom + band, 0)];
		}
		[blit endEncoding];
		use_texture(record);
		if (!smaa)
		{
			struct { float metrics[4], bounds[4]; } parameters =
			{
				{ 1.0f / (float)width, 1.0f / (float)height, (float)width, (float)height },
				/* (split screen: no texel of the next window is read) */
				{ ((float)area.x + 0.5f) / (float)width, ((float)area.y + 0.5f) / (float)height,
					((float)(area.x + area.width) - 0.5f) / (float)width, ((float)(area.y + area.height) - 0.5f) / (float)height },
			};

			post_pass(record->texture, NO, post_format_pipeline(post.fxaa, record->texture.pixelFormat, YES), area,
				@[ post.color ], &parameters, sizeof(parameters), @"FXAA");
			return;
		}
		{
			id<MTLRenderPipelineState> edges = smaa_pipeline(POST_SMAA_EDGES, width, height, record->texture.pixelFormat);
			id<MTLRenderPipelineState> weights = smaa_pipeline(POST_SMAA_WEIGHTS, width, height, record->texture.pixelFormat);
			id<MTLRenderPipelineState> blend = smaa_pipeline(POST_SMAA_BLEND, width, height, record->texture.pixelFormat);

			if (!edges || !weights || !blend)
			{
				post.failed[1] = YES;
				post.smaa = nil;
				return;
			}
			/* the intermediates emptied, all of them, so that no edge of
			another window's pass is found: SMAA's passes write only where
			there is an edge */
			post_pass(post.edges, YES, edges, area, @[ post.color ], NULL, 0, @"SMAA edges");
			post_pass(post.weights, YES, weights, area, @[ post.edges, post.area, post.search ], NULL, 0, @"SMAA weights");
			post_pass(record->texture, NO, blend, area, @[ post.color, post.weights ], NULL, 0, @"SMAA blend");
		}
	}
}

/* ---------- frames */

/* the game's KickPushBuffer: committing here would split render passes */
static void gpu_metal_flush(void)
{
}

/* the back buffer scaled to width x height by MetalFX when it's smaller and
display.upscaler asks for it, else the back buffer itself */
static id<MTLTexture> upscale_into(id<MTLTexture> back_buffer, NSUInteger content_width, NSUInteger content_height,
	long width, long height, id<MTLTexture> output);

static unsigned scene_upscale_path(long source_width, long source_height, long output_width, long output_height, int metalfx_encoded)
{
	if (source_width <= 0 || source_height <= 0 || output_width <= 0 || output_height <= 0) return HOST_UPSCALER_UNKNOWN;
	if (metalfx_encoded) return HOST_UPSCALER_METALFX;
	return source_width != output_width || source_height != output_height ? HOST_UPSCALER_BILINEAR : HOST_UPSCALER_NONE;
}

static id<MTLTexture> upscale(id<MTLTexture> back_buffer, long width, long height)
{
	return upscale_into(back_buffer, back_buffer.width, back_buffer.height, width, height, nil);
}

/* MetalFX's upscale as a command buffer of its own while dynamic resolution
collects its inputs: MetalFX owns its encoders, so no counter sample can
bracket it (host_perf_metal.h), but a command buffer's GPU span can. The
scene's work goes ahead in the buffer before it. */
static void scaler_timing_begin(void)
{
	if (!host_perf_hooks_dynamic_enabled())
		return;
	commit(NO);
	command_buffer();
	host_perf_metal_upscale_expected();
}

static void scaler_timing_end(void)
{
	uint64_t frame = host_perf_hooks_frame_id();

	if (!host_perf_hooks_dynamic_enabled() || !commands || !frame)
		return;
	[commands addCompletedHandler:^(id<MTLCommandBuffer> completed)
	{
		int valid = completed.status == MTLCommandBufferStatusCompleted && completed.GPUStartTime > 0.0 &&
			completed.GPUEndTime > completed.GPUStartTime;

		host_perf_metal_upscale_time(frame, completed.GPUStartTime, completed.GPUEndTime, valid);
	}];
}

#ifdef HAVE_METALFX
/* The scene's scaler: the picture (content_width x content_height at the top
left of color, which dynamic resolution allocates at its ceiling) into
output. The spatial scaler is built once per allocation and output size and
takes the content size on every encode, so a change of dynamic resolution's
level never rebuilds it. A temporal scaler takes the same content rectangle,
with the scene's depth, motion and jitter, in this one place. */
static void scene_scaler_encode(id<MTLTexture> color, NSUInteger content_width, NSUInteger content_height,
	id<MTLTexture> output) API_AVAILABLE(ios(16.0), tvos(27.1), visionos(1.0))
{
	/* MetalFX reads a few texels past the content's right and bottom edges
	(the Mac runner showed the last 4 output columns differing from a
	whole-texture picture): a band of the edge texels repeated past them
	gives it what a whole texture's clamp would have */
	if (content_width < color.width || content_height < color.height)
	{
		/* (gpu_metal_upscale has ended the scene's pass; the rows copy the
		columns' band too, so they go in an encoder after the columns') */
		id<MTLBlitCommandEncoder> blit = [command_buffer() blitCommandEncoder];
		NSUInteger band;

		for (band = 0; band < 4 && content_width + band < color.width; band++)
			[blit copyFromTexture:color sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(content_width - 1, 0, 0)
				sourceSize:MTLSizeMake(1, content_height, 1) toTexture:color destinationSlice:0 destinationLevel:0
				destinationOrigin:MTLOriginMake(content_width + band, 0, 0)];
		[blit endEncoding];
		blit = [command_buffer() blitCommandEncoder];
		for (band = 0; band < 4 && content_height + band < color.height; band++)
			[blit copyFromTexture:color sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, content_height - 1, 0)
				sourceSize:MTLSizeMake(content_width + 4 < color.width ? content_width + 4 : color.width, 1, 1)
				toTexture:color destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0, content_height + band, 0)];
		[blit endEncoding];
	}
	upscaler.colorTexture = color;
	upscaler.outputTexture = output;
	upscaler.inputContentWidth = content_width;
	upscaler.inputContentHeight = content_height;
	scaler_timing_begin();
	[upscaler encodeToCommandBuffer:command_buffer()];
	scaler_timing_end();
}
#endif

#ifdef HAVE_METALFX
/* a scene format MetalFX's spatial scaler refused, and scaler_input's RGBA16Float copy of the picture for it */
static MTLPixelFormat metalfx_refused_format = MTLPixelFormatInvalid;
static id<MTLTexture> scaler_float;

/* (scale: 1 copies the picture as it is; HDR light sources' scene goes in times 1 / HDR_RANGE, hdr_picture_scale) */
static id<MTLTexture> scaler_input(id<MTLTexture> picture, float scale)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLRenderCommandEncoder> encoder;
	int32_t offset[4] = { 0, 0, 0, 0 };

	if (!scaler_float || scaler_float.width != picture.width || scaler_float.height != picture.height)
	{
		MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA16Float
			width:picture.width height:picture.height mipmapped:NO];

		descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
		descriptor.storageMode = MTLStorageModePrivate;
		scaler_float = [device newTextureWithDescriptor:descriptor];
	}
	pass.colorAttachments[0].texture = scaler_float;
	pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	encoder = [command_buffer() renderCommandEncoderWithDescriptor:pass];
	if (metal_debug)
		encoder.label = @"MetalFX input";
	if (scale == 1.0f)
	{
		[encoder setRenderPipelineState:quad_pipeline(copy_function, MTLPixelFormatRGBA16Float)];
		[encoder setFragmentTexture:picture atIndex:0];
		[encoder setFragmentBytes:offset length:sizeof(offset) atIndex:0];
	}
	else
	{
		/* (present_fragment's limit with no cap: the picture times scale, same size, texel centers) */
		float parameters[4] = { HDR_NO_CAP, 0.0f, scale, 0.0f };

		[encoder setRenderPipelineState:quad_pipeline(present_fragment, MTLPixelFormatRGBA16Float)];
		[encoder setFragmentTexture:picture atIndex:0];
		[encoder setFragmentSamplerState:present_sampler atIndex:0];
		[encoder setFragmentBytes:parameters length:sizeof(parameters) atIndex:1];
	}
	[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
	[encoder endEncoding];
	/* (a picture scaled down says so, should it reach a pass without MetalFX) */
	hdr_picture_scale_set(scaler_float, 1.0f / scale);
	return scaler_float;
}
#endif

#ifdef HAVE_METALFX
/* no scaler on this device or this system: said once, and display.upscaler's request is dropped, so that
anti-aliasing folds into the bilinear scale again instead of running as a pass of its own (gpu_present) */
static void metalfx_unavailable(void)
{
	platform_log("Metal: MetalFX's spatial scaler is unavailable; the picture is scaled bilinearly");
	GPU_VALIDATION_REPORT(GPU_VALIDATION_UPSCALER_UNAVAILABLE, 0, "Metal: MetalFX's spatial scaler is unavailable; "
		"the picture is scaled bilinearly");
	metalfx_wanted = NO;
}
#endif

/* (output: a texture of that size to scale into in place of the scaler's
own, if its usage allows; the result says which was written. The picture is
content_width x content_height at the back buffer's top left: the whole of
it but under dynamic resolution) */
static id<MTLTexture> upscale_into(id<MTLTexture> back_buffer, NSUInteger content_width, NSUInteger content_height,
	long width, long height, id<MTLTexture> output)
{
#ifdef HAVE_METALFX
	if (@available(iOS 16.0, tvOS 27.1, visionOS 1.0, *))
	{
		BOOL hdr_scene = NO;

		if (!metalfx_wanted || (long)content_width >= width || (long)content_height >= height)
			return back_buffer;
		/* a scene format the scaler refused (display.scene_precision's RGBA16Unorm: MetalFX does not document it)
		is converted to RGBA16Float first, which it takes */
		if (metalfx_refused_format != MTLPixelFormatInvalid && back_buffer.pixelFormat == metalfx_refused_format)
			back_buffer = scaler_input(back_buffer, 1.0f);
		/* HDR light sources: MetalFX's Perceptual mode takes [0, 1], so the float scene goes in divided by HDR_RANGE and
		the passes that read the output scale it back (hdr_cap_parameters) */
		if (back_buffer.pixelFormat == MTLPixelFormatRGBA16Float && layer_format_asked == MTLPixelFormatRGBA16Float)
		{
			back_buffer = scaler_input(back_buffer, 1.0f / HDR_RANGE);
			hdr_scene = YES;
		}
		if (!upscaler || upscaler.inputWidth != back_buffer.width || upscaler.inputHeight != back_buffer.height ||
			upscaler.outputWidth != (NSUInteger)width || upscaler.outputHeight != (NSUInteger)height ||
			upscaler.colorTextureFormat != back_buffer.pixelFormat)
		{
			MTLFXSpatialScalerDescriptor *descriptor = [MTLFXSpatialScalerDescriptor new];
			MTLTextureDescriptor *output;

			descriptor.inputWidth = back_buffer.width;
			descriptor.inputHeight = back_buffer.height;
			descriptor.outputWidth = (NSUInteger)width;
			descriptor.outputHeight = (NSUInteger)height;
			descriptor.colorTextureFormat = back_buffer.pixelFormat;
			descriptor.outputTextureFormat = back_buffer.pixelFormat;
			/* the game's colors are display-encoded, not linear */
			descriptor.colorProcessingMode = MTLFXSpatialScalerColorProcessingModePerceptual;
			upscaler = metal_pass(METAL_PASS_METALFX_SPATIAL) ? [descriptor newSpatialScalerWithDevice:device] : nil;
			if (!upscaler && metal_pass(METAL_PASS_METALFX_SPATIAL) && back_buffer.pixelFormat != MTLPixelFormatBGRA8Unorm &&
				back_buffer.pixelFormat != MTLPixelFormatRGBA16Float)
			{
				platform_log("Metal: MetalFX's spatial scaler refuses %s; the picture is converted to rgba16f for it",
					pixel_format_name(back_buffer.pixelFormat));
				metalfx_refused_format = back_buffer.pixelFormat;
				back_buffer = scaler_input(back_buffer, 1.0f);
				descriptor.colorTextureFormat = back_buffer.pixelFormat;
				descriptor.outputTextureFormat = back_buffer.pixelFormat;
				upscaler = [descriptor newSpatialScalerWithDevice:device];
			}
			if (!upscaler)
			{
				metalfx_unavailable();
				return back_buffer;
			}
			output = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:back_buffer.pixelFormat
				width:(NSUInteger)width height:(NSUInteger)height mipmapped:NO];
			output.storageMode = MTLStorageModePrivate;
			output.usage = upscaler.outputTextureUsage | MTLTextureUsageShaderRead;
			upscaled = [device newTextureWithDescriptor:output];
			if (!upscaled)
			{
				static BOOL logged;

				/* no memory for the scaler's output: the scaler goes with it, so the next frame that needs one asks
				for both again (kept, it matched every later frame and they were scaled into nothing), and this
				frame's picture is scaled bilinearly */
				if (!logged)
					platform_log("Metal: no memory for MetalFX's %ldx%ld output; the picture is scaled bilinearly until "
						"there is (reported once)", width, height);
				logged = YES;
				upscaler = nil;
				return back_buffer;
			}
			platform_log("Metal: MetalFX scales %lux%lu up to %ldx%ld", (unsigned long)back_buffer.width,
				(unsigned long)back_buffer.height, width, height);
		}
		/* (with the HDR scene scaled down, never straight into the caller's texture: the HUD draws there next, and only
		the pass that copies the scaler's own texture over scales the picture back up, hdr_cap_parameters) */
		if (hdr_scene || !output || (output.usage & upscaler.outputTextureUsage) != upscaler.outputTextureUsage ||
			output.pixelFormat != upscaled.pixelFormat || (long)output.width != width || (long)output.height != height)
			output = upscaled;
		/* With timing, MetalFX runs in its own command buffer and is measured
		(scaler_timing_begin); otherwise no complete S/U/H reading exists */
		if (!host_perf_hooks_dynamic_enabled())
			host_perf_metal_unavailable(HOST_PERF_UPSCALE);
		scene_scaler_encode(back_buffer, content_width, content_height, output);
		hdr_picture_scale_set(output, hdr_scene ? HDR_RANGE : 1.0f);
		return output;
	}
	/* (a system older than MetalFX's first, an Apple TV below tvOS 27.1) */
	else if (metalfx_wanted)
		metalfx_unavailable();
#endif
	(void)content_width;
	(void)content_height;
	(void)width;
	(void)height;
	(void)output;
	return back_buffer;
}

/* the back buffer letterboxed into the drawable, as gpu_gl.c's gpu_present,
without its vertical flip: GL's window shows row 0 at the bottom, Metal's
drawable at the top */
/* foveation_resolve's shaders, compiled when first needed: the decoder is
Metal 2.3's, and a GPU without rate maps never needs them */
static NSString *const resolve_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct PresentOut { float4 position [[position]]; float2 coordinates; };\n"
	"struct FoveationSizes { float2 screen; float2 physical; float2 allocated; };\n"
	/* a screen point (the normalized coordinate times the screen size, inside
	it) where the map put it, half a texel inside its physical region: the
	targets are allocated larger, and past the region they are stale */
	"static float2 foveated_at(float2 coordinates, constant rasterization_rate_map_data &map,\n"
	"\tconstant FoveationSizes &f)\n"
	"{\n"
	"\trasterization_rate_map_decoder decoder(map);\n"
	"\tfloat2 screen = clamp(coordinates * f.screen, float2(0.0), f.screen - 1.0 / 256.0);\n"
	"\tfloat2 physical = clamp(decoder.map_screen_to_physical_coordinates(screen), float2(0.5), f.physical - 0.5);\n"
	"\treturn physical / f.allocated;\n"
	"}\n"
	"fragment float4 resolve_color(PresentOut in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"\tsampler linear [[sampler(0)]], constant rasterization_rate_map_data &map [[buffer(0)]],\n"
	"\tconstant FoveationSizes &f [[buffer(1)]])\n"
	"{\n"
	"\treturn picture.sample(linear, foveated_at(in.coordinates, map, f));\n"
	"}\n"
	"fragment float resolve_depth(PresentOut in [[stage_in]], depth2d<float> depth [[texture(0)]],\n"
	"\tsampler nearest [[sampler(0)]], constant rasterization_rate_map_data &map [[buffer(0)]],\n"
	"\tconstant FoveationSizes &f [[buffer(1)]])\n"
	"{\n"
	"\treturn depth.sample(nearest, foveated_at(in.coordinates, map, f));\n"
	"}\n";

struct foveation_sizes_uniform
{
	float screen[2], physical[2], allocated[2];
};

static id<MTLRenderPipelineState> resolve_color_pipeline, resolve_depth_pipeline;
static id<MTLSamplerState> resolve_nearest;
/* foveation_resolve's outputs, by kind, size and eye */
static NSMutableDictionary<NSString *, id<MTLTexture>> *resolve_outputs;

/* a foveated target drawn unfoveated at width x height, at its screen
shape, into a new texture: BGRA8 for a color target, R32Float for a depth
target's depth (as stored, reversed). Encoded in the open command buffer,
after the open pass; nil if the target isn't foveated this frame */
static id<MTLTexture> foveation_resolve(MetalTexture *record, NSUInteger width, NSUInteger height)
{
	MTLSize screen, physical;
	BOOL depth = record && record->description.format == GPU_FORMAT_DEPTH_STENCIL;
	MTLTextureDescriptor *descriptor;
	MTLRenderPassDescriptor *pass;
	id<MTLRenderCommandEncoder> resolve;
	id<MTLTexture> output;
	struct foveation_sizes_uniform sizes;

	if (!record || !record->texture || !foveation_sizes(record, &screen, &physical) || !width || !height)
		return nil;
	if (!resolve_color_pipeline)
	{
		NSError *error = nil;
		id<MTLLibrary> library = metal_compile_library(device, resolve_source, nil, "multisample-resolve", &error);
		MTLRenderPipelineDescriptor *pipeline = [MTLRenderPipelineDescriptor new];
		MTLSamplerDescriptor *nearest = [MTLSamplerDescriptor new];

		if (library)
		{
			pipeline.vertexFunction = present_vertex;
			pipeline.fragmentFunction = [library newFunctionWithName:@"resolve_color"];
			pipeline.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
			resolve_color_pipeline = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "multisample-resolve", &error);
			pipeline.fragmentFunction = [library newFunctionWithName:@"resolve_depth"];
			pipeline.colorAttachments[0].pixelFormat = MTLPixelFormatR32Float;
			if (resolve_color_pipeline)
				resolve_depth_pipeline = metal_compile_render_pipeline(device, pipeline, MTLPipelineOptionNone, nil, "multisample-resolve", &error);
		}
		if (!resolve_color_pipeline || !resolve_depth_pipeline)
		{
			platform_log("Metal: the foveation resolve's shaders failed: %s", error.description.UTF8String);
			resolve_color_pipeline = resolve_depth_pipeline = nil;
			return nil;
		}
		resolve_nearest = [device newSamplerStateWithDescriptor:nearest];
	}
	/* one output per kind, size and eye, kept: the HEAD-mode menu over the
	film resolves an eye every frame, about 13 MB at quality 0.6. The two
	eyes of one frame get their own; a later frame's resolve is queued after
	the command buffers that read this one's */
	{
		NSString *key = [NSString stringWithFormat:@"%d %lux%lu %u", depth, (unsigned long)width,
			(unsigned long)height, record->description.foveated_eye];

		output = resolve_outputs[key];
		if (!output)
		{
			descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:depth ? MTLPixelFormatR32Float :
				MTLPixelFormatBGRA8Unorm width:width height:height mipmapped:NO];
			descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
			descriptor.storageMode = MTLStorageModePrivate;
			output = [device newTextureWithDescriptor:descriptor];
			/* (the sizes move while the render quality eases: a few at most) */
			if (!resolve_outputs || resolve_outputs.count >= 8)
				resolve_outputs = [NSMutableDictionary dictionary];
			resolve_outputs[key] = output;
		}
	}
	sizes = (struct foveation_sizes_uniform){ { (float)screen.width, (float)screen.height },
		{ (float)physical.width, (float)physical.height },
		{ (float)record->texture.width, (float)record->texture.height } };
	pass_end();
	pass = [MTLRenderPassDescriptor renderPassDescriptor];
	pass.colorAttachments[0].texture = output;
	pass.colorAttachments[0].loadAction = MTLLoadActionDontCare;
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	id<MTLCommandBuffer> perf_commands = command_buffer();
	uint32_t perf_token = host_perf_metal_prepare(perf_commands, pass, 1, perf_group);
	resolve = [perf_commands renderCommandEncoderWithDescriptor:pass];
	host_perf_metal_begin(perf_token, resolve);
	if (metal_debug)
		resolve.label = [NSString stringWithFormat:@"foveation resolve of %lux%lu", (unsigned long)screen.width,
			(unsigned long)screen.height];
	[resolve setRenderPipelineState:depth ? resolve_depth_pipeline : resolve_color_pipeline];
	[resolve setViewport:(MTLViewport){ 0.0, 0.0, (double)width, (double)height, 0.0, 1.0 }];
	[resolve setFragmentTexture:record->texture atIndex:0];
	[resolve setFragmentSamplerState:depth ? resolve_nearest : present_sampler atIndex:0];
	[resolve setFragmentBuffer:foveation_parameters(record) offset:0 atIndex:0];
	[resolve setFragmentBytes:&sizes length:sizeof(sizes) atIndex:1];
	[resolve drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
	host_perf_metal_end(perf_token, resolve);
	[resolve endEncoding];
	use_texture(record);
	return output;
}

/* a foveated target resolved at its screen shape inside its allocated size,
for a picture drawn whole somewhere else (the film's screen, the UI's
quad); an unfoveated one as it is */
static id<MTLTexture> foveation_picture(MetalTexture *record)
{
	MTLSize screen, physical;
	NSUInteger width, height;
	id<MTLTexture> resolved;

	if (!foveation_sizes(record, &screen, &physical))
		return record->texture;
	width = record->texture.width;
	height = width * screen.height / screen.width;
	if (height > record->texture.height)
	{
		height = record->texture.height;
		width = height * screen.width / screen.height;
	}
	resolved = foveation_resolve(record, width, height);
	return resolved ? resolved : record->texture;
}

/* At each frame's last commit. Under display.async_shaders: the frame's skipped
draws into the launch's totals, and the launch's line once its first
compiles are done (no frame waited for any of them: these are what the
draws skipped meanwhile, and the slowest compile, which a frame would have
waited for). After it, a line every 600 frames when more draws were skipped
(a map's load, a new effect) */
static void async_frame_end(void)
{
	static int reports;
	unsigned long skipped, outstanding;
	int broken;

	/* (every frame, whatever display.async_shaders is: the listed pipelines for the formats in force, the compile
	ledger's frame count, and its summary when one is due) */
	warm_formats_check();
	{
		char summary[256];

		if (metal_ledger_frame(&compile_ledger, summary, sizeof(summary)))
		{
			static unsigned long tabled;
			unsigned long total = 0;
			int phase;

			compile_ledger_log(summary);
			/* (the launch's table by requester, again whenever it has grown) */
			for (phase = 0; phase < METAL_LEDGER_PHASES; phase++)
				total += metal_ledger_total(&compile_ledger, phase);
			if (total != tabled)
			{
				static char table[METAL_LEDGER_CLASSES * METAL_LEDGER_PHASES * 160];

				tabled = total;
				metal_ledger_table(&compile_ledger, table, sizeof(table));
				compile_ledger_log(table);
			}
		}
	}
	if (!async_compiles)
		return;
	skipped = metal_skip_frame_end(&skip_frame, &broken);
	outstanding = atomic_load(&compiles_outstanding);
	/* (a few lines while draws keep skipping, a frame in every 300) */
	skipping_frames = skipped ? skipping_frames + 1 : 0;
	if (skipping_frames % 300 == 299 && reports < 6)
	{
		reports++;
		platform_log("Metal: async shaders: frame %lu, %.1f s in: %lu frames in a row have skipped draws (%lu in this "
			"one); %lu compiles running, %zu pipelines claimed and not yet made", frames,
			CACurrentMediaTime() - compile_started, skipping_frames, skipped, outstanding,
			metal_compile_pending(&pipeline_table));
	}
	if (metal_compile_frame_end(&compile_totals, skipped, frame_held, outstanding))
	{
		pthread_mutex_lock(&compile_totals.lock);
		platform_log("Metal: async shaders: the first compiles are done at frame %lu, %.1f s in: %lu draws skipped in "
			"%lu frames (%lu held in the window) while %lu compiles ran on workers; the slowest, a %s, took %.0f ms",
			frames, CACurrentMediaTime() - compile_started, compile_totals.draws_skipped, compile_totals.frames_skipping,
			compile_totals.frames_held, compile_totals.compiles, compile_kind_name(compile_totals.slowest_kind),
			compile_totals.slowest * 1e3);
		pthread_mutex_unlock(&compile_totals.lock);
	}
	else if (frames % 600 == 599)
	{
		pthread_mutex_lock(&compile_totals.lock);
		if (compile_totals.summarized && compile_totals.draws_skipped != compile_totals.reported_skips)
		{
			platform_log("Metal: async shaders: so far %lu draws skipped in %lu frames (%lu held in the window), %lu "
				"compiles on workers; the slowest, a %s, took %.0f ms", compile_totals.draws_skipped,
				compile_totals.frames_skipping, compile_totals.frames_held, compile_totals.compiles,
				compile_kind_name(compile_totals.slowest_kind), compile_totals.slowest * 1e3);
			compile_totals.reported_skips = compile_totals.draws_skipped;
		}
		pthread_mutex_unlock(&compile_totals.lock);
	}
	frame_held = NO;
}

/* display.native_hud (gpu.h): the scene's picture into the display-sized
back buffer, where the HUD draws next. The quad goes in the pass the HUD's
draws then continue (pass_begin finds it open), so the two cost one pass; an
area that is the whole target makes the pass's load action a clear. The
scene's pass ends here, and its depth and stencil are not stored: the draws
that follow bind none, and the next scene clears its own. */
static void gpu_metal_upscale(gpu_texture source, gpu_texture destination, const struct gpu_rect *area, uint32_t anti_alias)
{
	@autoreleasepool
	{
		MetalTexture *source_record = texture_record(source), *destination_record = texture_record(destination);
		id<MTLTexture> picture, target;
		MTLScissorRect scissor;
		struct gpu_clear whole_clear;
		BOOL whole, scaled = NO, fxaa;
		struct gpu_rect scene;
		/* the picture's part of the source (dynamic resolution's content) */
		NSUInteger content_width, content_height;

		frame_begin();
		if (!source_record || !source_record->texture || !destination_record || !destination_record->texture)
			return;
		picture = source_record->texture;
		target = destination_record->texture;
		texture_content(source_record, picture, &content_width, &content_height);
		if (!clamp_rect(area, target.width, target.height, &scissor))
			return;
		whole = scissor.x == 0 && scissor.y == 0 && scissor.width == target.width && scissor.height == target.height;
		/* FXAA (display.anti_aliasing): in the quad's own shader, unless
		MetalFX scales this picture (it reads the scene itself) or the
		folded pipeline is missing; then as its own pass first, over the
		matching rectangle of the scene */
		scene.x = (int32_t)((unsigned long)scissor.x * content_width / target.width);
		scene.y = (int32_t)((unsigned long)scissor.y * content_height / target.height);
		scene.width = (int32_t)((unsigned long)(scissor.x + scissor.width) * content_width / target.width) - scene.x;
		scene.height = (int32_t)((unsigned long)(scissor.y + scissor.height) * content_height / target.height) - scene.y;
		fxaa = anti_alias == GPU_ANTI_ALIAS_FXAA && post.upscale_fxaa_pipeline &&
			post_format_pipeline(post.upscale_fxaa, target.pixelFormat, NO) &&
			!(whole && metalfx_wanted && (content_width < target.width || content_height < target.height));
		if (anti_alias == GPU_ANTI_ALIAS_FXAA && !fxaa)
			gpu_metal_anti_alias(GPU_ANTI_ALIAS_FXAA, source, &scene);
		command_buffer();
		/* (only the scene's own pass: another target's depth is its own affair) */
#if HALO_TURN_WARP_HOST
		/* display.turn_warp: the scene and its depth, for the re-aim */
		float warp_overscan = host_turn_warp_presenting() && whole ? host_turn_warp_overscan() : 1.0f;
		/* (the scene is drawn: what follows into it is not a scene draw) */
		if (whole)
		{
			warp_scene_last = host_turn_warp_presenting() && host_turn_warp_reaims() ? picture : nil;
			warp_scene_drawing = NO;
		}
		if (host_turn_warp_presenting() && whole)
			host_turn_warp_scene(picture, encoder && pass_color == source ? pass_depth_texture :
				warp_depth_color == source ? warp_depth_texture : nil,
				(float)content_width / (float)picture.width, (float)content_height / (float)picture.height);
#endif
		if (encoder && pass_color == source)
			pass_finish(YES);
		else
			pass_end();
		use_texture(source_record);
        perf_scene_width = (unsigned)picture.width;
        perf_scene_height = (unsigned)picture.height;
        perf_scene_lines = (unsigned)content_height;
        if (++perf_scene_views > 1) {
            /* The next view's scene can follow the first view's HUD. Phase 2
             * refuses this mixed ordering until view boundaries are explicit. */
            host_perf_metal_unavailable(HOST_PERF_SCENE);
            host_perf_metal_unavailable(HOST_PERF_UPSCALE);
            host_perf_metal_unavailable(HOST_PERF_HUD);
            static BOOL perf_multiview_noted;
            if (host_perf_hooks_dynamic_enabled() && !perf_multiview_noted) {
                platform_log("DRS shadow: multiple scene views are not measured in phase 2");
                perf_multiview_noted = YES;
            }
        }
        perf_group = HOST_PERF_UPSCALE;
		/* display.upscaler = "metalfx", which scales whole pictures only:
		straight into the target if it can be the scaler's output, else into
		the scaler's own texture, which the quad copies. A re-aimed frame's
		scene (display.turn_warp) is wider than the target shows: the scaler
		writes its own texture and the quad crops its middle, so the early
		return below is never taken on a re-aimed frame (widened or not yet)
		and the bare copy is always made */
		if (whole)
		{
			id<MTLTexture> scaler_output = target;
#if HALO_TURN_WARP_HOST
			/* (every re-aimed frame, widened or not: its bare picture is what confirms the crop to the game) */
			if (host_turn_warp_presenting() && host_turn_warp_reaims())
				scaler_output = nil;
#endif
			picture = upscale_into(picture, content_width, content_height, (long)target.width, (long)target.height,
				scaler_output);
			if (pass_log && picture != source_record->texture)
				[pass_log appendFormat:@"\n  upscale: MetalFX, texture %u %lux%lu into %s %lux%lu", source,
					(unsigned long)source_record->texture.width, (unsigned long)source_record->texture.height,
					picture == target ? "the target" : "its own texture", (unsigned long)target.width,
					(unsigned long)target.height];
			/* (scaled straight into the target: there is no quad to draw,
			and the pass the HUD continues loads what the scaler wrote) */
			if (picture == target)
				scaled = YES;
		}
		/* the frame so far is committed, so that a pass that interrupts the
		one opened here can run between the two (native_pass) */
		commit(NO);
		/* (again, for the new command buffer: this marks the scene as used
		in it, so the next view's scene is never taken for a pass that may
		run ahead) */
		use_texture(source_record);
		memset(&whole_clear, 0, sizeof(whole_clear));
		whole_clear.flags = GPU_CLEAR_COLOR;
        /* MetalFX can write the destination directly: this encoder contains
         * only HUD work, with no empty upscale interval to split. */
        if (scaled) perf_group = HOST_PERF_HUD;
		if (!pass_begin(destination, 0, whole && !scaled ? &whole_clear : NULL))
			return;
		unsigned observed_path = picture ? scene_upscale_path((long)content_width, (long)content_height,
			(long)scissor.width, (long)scissor.height, picture != source_record->texture) : HOST_UPSCALER_UNKNOWN;
		if (observed_path != HOST_UPSCALER_NONE) frame_upscale_paths |= observed_path;
		native_pass.color = destination;
		if (scaled)
			return;
		if (pass_log)
			[pass_log appendFormat:@"; upscale: texture %u %lux%lu into %lux%lu at %lu,%lu", source,
				(unsigned long)picture.width, (unsigned long)picture.height, (unsigned long)scissor.width,
				(unsigned long)scissor.height, (unsigned long)scissor.x, (unsigned long)scissor.y];
		[encoder setRenderPipelineState:fxaa ? post_format_pipeline(post.upscale_fxaa, target.pixelFormat, NO) :
			quad_pipeline(upscale_function, target.pixelFormat)];
		[encoder setCullMode:MTLCullModeNone];
		[encoder setDepthBias:0.0f slopeScale:0.0f clamp:0.0f];
		[encoder setViewport:(MTLViewport){ 0.0, 0.0, (double)target.width, (double)target.height, 0.0, 1.0 }];
#if HALO_TURN_WARP_HOST
		/* (the scene is drawn wider than it is shown: its middle fills the picture) */
		if (warp_overscan != 1.0f)
			[encoder setViewport:(MTLViewport){ -0.5 * (warp_overscan - 1.0) * target.width,
				-0.5 * (warp_overscan - 1.0) * target.height, warp_overscan * target.width, warp_overscan * target.height,
				0.0, 1.0 }];
#endif
		[encoder setScissorRect:scissor];
		[encoder setFragmentTexture:picture atIndex:0];
		[encoder setFragmentSamplerState:present_sampler atIndex:0];
		if (visibility.entry_open)
			[encoder setVisibilityResultMode:MTLVisibilityResultModeDisabled offset:0];
		/* the picture's part of its texture, as texture coordinates, and its
		outermost texel centers; the whole texture's leave the quad's
		coordinates exactly as they were (MetalFX's own texture is whole) */
		BOOL part = picture == source_record->texture &&
			(content_width != picture.width || content_height != picture.height);
		float content[4] = { 1.0f, 1.0f, 2.0f, 2.0f };
		if (part)
		{
			content[0] = (float)content_width / (float)picture.width;
			content[1] = (float)content_height / (float)picture.height;
			content[2] = ((float)content_width - 0.5f) / (float)picture.width;
			content[3] = ((float)content_height - 0.5f) / (float)picture.height;
		}
		if (fxaa)
		{
			float width = (float)picture.width, height = (float)picture.height;
			/* the scene's texels, the view's outermost texel centers (split
			screen: no texel of the next view is read), the target's size and
			the picture's part of its texture */
			struct { float metrics[4], bounds[4], target[2], content[2], limit[2], pad[2]; } parameters =
			{
				{ 1.0f / width, 1.0f / height, width, height },
				{ ((float)scene.x + 0.5f) / width, ((float)scene.y + 0.5f) / height,
					((float)(scene.x + scene.width) - 0.5f) / width, ((float)(scene.y + scene.height) - 0.5f) / height },
				{ (float)target.width, (float)target.height }, { content[0], content[1] }, { content[2], content[3] },
				{ 0.0f, 0.0f },
			};

			[encoder setFragmentBytes:&parameters length:sizeof(parameters) atIndex:0];
			/* (post_vertex: one triangle over the viewport) */
			[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
		}
		else
		{
			[encoder setFragmentBytes:content length:sizeof(content) atIndex:0];
			{ float cap[4]; hdr_cap_parameters(target.pixelFormat, picture, cap); [encoder setFragmentBytes:cap length:sizeof(cap) atIndex:1]; }
			[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
		}
		pass_commands++;
		visibility.entry_open = 0;
#if HALO_TURN_WARP_HOST
		/* display.turn_warp: the picture before the HUD, at the display's size, so the HUD is exactly what the
		finished picture adds to it */
		if (host_turn_warp_presenting() && whole && host_turn_warp_reaims())
		{
			pass_end();
			host_turn_warp_before_hud(commands, target);
			if (!pass_begin(destination, 0, NULL))
				return;
			native_pass.color = destination;
		}
#endif
        perf_group = HOST_PERF_HUD;
        /* The HUD shares the upscale's encoder: a second encoder would store and
         * reload the whole display target every frame. Draw-boundary devices
         * time the two apart; stage-only devices count this encoder as upscale
         * (the planner only uses the sum of the two). */
        perf_pass_token = host_perf_metal_switch(perf_pass_token, encoder, HOST_PERF_HUD);
		/* the next draw sets everything again */
		metal_state_reset(&state_cache);
	}
}

/* the built-in layer's format, changed on the main thread when a frame's picture asks for another
(output_format_for): drawables taken after the change carry the new format, and the present pass's pipeline follows
the drawable's (quad_pipeline), so no frame mismatches. A format the layer refuses (an exception, or another format
read back) is logged once and never asked for again; that layer stays BGRA8, so no platform ships 8-bit silently. */

static void layer_format_follow(MTLPixelFormat wanted)
{
	CAMetalLayer *target = layer;

	if (atomic_load(&layer_formats_refused) & layer_format_bit(wanted))
		wanted = MTLPixelFormatBGRA8Unorm;
	if (wanted == layer_format_asked || !target)
		return;
	layer_format_asked = wanted;
	atomic_store(&layer_format_reported, (uint32_t)wanted);
	layer_format_set(target, wanted, &layer_formats_refused, "layer");
}

/* The present pass's state as a session judges it (the drawable's format, the picture's, the dither), logged from
the pass itself whenever the tuple (output, layer, drawable format, picture format, dither state) differs from the
last one stated, so the first frame, the precision and dither knobs, a recreated layer, an external display and a
refused format all show the state in force. Render thread. */
static void present_state_log(void *output_layer, MTLPixelFormat drawable, MTLPixelFormat picture,
	enum present_dither_state dither)
{
	static void *last_layer;
	static int last_output = -1;
	static MTLPixelFormat last_drawable, last_picture;
	static enum present_dither_state last_dither;

	if (output_layer == last_layer && perf_output == last_output && drawable == last_drawable &&
		picture == last_picture && dither == last_dither)
		return;
	last_layer = output_layer;
	last_output = perf_output;
	last_drawable = drawable;
	last_picture = picture;
	last_dither = dither;
	platform_log("Metal: present: drawable %s, picture %s, present dither %s (output %d, layer %p)",
		pixel_format_name(drawable), pixel_format_name(picture), present_dither_state_name(dither), perf_output,
		output_layer);
}

static uint32_t present_frame(gpu_texture back_buffer)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(back_buffer);
		/* (the frame's slot first: frame_begin resets perf_group, and a frame whose first command is its present
		would otherwise lose the HUD group set here) */
		frame_begin();
		hdr_limit_ease();
        perf_group = HOST_PERF_HUD;
        static BOOL perf_capability_noted;
        if (host_perf_hooks_dynamic_enabled()) {
            /* the scene's allocation is the ceiling (dynamic resolution's pool
             * is allocated there), its content this frame's lines; the floor
             * is display.dynamic_resolution_floor's */
            /* at a ceiling the display's own size the pool is presented itself, with no upscale (and the
             * HUD drawn into it, counted with the scene): still one measured scene */
            BOOL pool_presented = !perf_scene_views && record && record->pooled;
            host_perf_hooks_dynamic_config(1,
                (int)(perf_scene_width ?: (record ? record->description.width : 0)),
                (int)(perf_scene_height ?: (record ? record->description.height : 0)),
                (int)(perf_scene_lines ?: (pool_presented ? (record->content_height ?: record->description.height) : 0)),
                0, (int)NSProcessInfo.processInfo.thermalState,
                (perf_scene_height != 0 && perf_scene_views == 1) || pool_presented);
        }
        if (host_perf_hooks_dynamic_enabled() && !perf_capability_noted) {
            if (!host_perf_metal_stage_supported())
                platform_log("DRS: no stage-boundary GPU timing; the planner uses command-buffer GPU spans (coarse)");
            else if (!metal_feature(METAL_FEATURE_COUNTER_SAMPLING_DRAW))
                platform_log("DRS shadow: sampling separate upscale and HUD stages");
            perf_capability_noted = YES;
        }
		id<CAMetalDrawable> drawable;
		/* Benchmarks and map import: the frame goes into target, with no
		drawable, Present or display wait (host_benchmark_offscreen.h) */
		BOOL offscreen = render_offscreen_active();
		/* debug.benchmark_virtual_display: a presented run's frame goes to the virtual display's texture */
		BOOL virtual_frame = HALO_FRAME_PACING && !offscreen && atomic_load(&virtual_display_on);
		int virtual_texture = -1;
#if HALO_TURN_WARP_HOST
		/* display.turn_warp: the frame goes into a texture that the display link's thread shows */
		BOOL warp_frame = host_turn_warp_presenting() && !offscreen && !virtual_frame;
#else
		const BOOL warp_frame = NO;
#endif
		/* the next frame's visibility answers: from frames before in pipelined offscreen runs and on the virtual
		display; otherwise waited for (the fixed timestep) or the latest (real time) */
		gpu_metal_visibility_latency_set((offscreen && host_benchmark_offscreen_pipelined()) || virtual_frame ?
			VISIBILITY_HISTORY - 1 : 0);
		id<MTLTexture> target = nil;
		CFTimeInterval waited;
		uint32_t next_frame_due = 0;
		BOOL unsynced;
		int presentation_transition = frame_log.skip_transition;
		/* the frame's dealings with the pacer (host_frame_pacer.h), which
		decides when it may start toward the display and how long it stays */
		struct frame_pacer_frame paced;

		gpu_metal_presentation_attempt(frame_context.scene_class == 2, presentation_transition);
		command_buffer();
		pass_finish(YES);
#if TARGET_OS_VISION
		/* head-tracked stereo without eyes this frame (the main menu, a
		load): the picture goes on the UI's quad, level in front of the head
		(host_stereo_present_ui), not the theater screen */
		if (record && record->texture && host_theater_active() && host_stereo_ui_ready())
		{
			use_texture(record);
			commit(YES);
			host_stereo_present_ui(queue, record->texture, nil, stereo_cut_brightness(HOST_STEREO_VIEW_UI, 0, 0));
			stereo_pacing_count(HOST_COMPOSITOR_VIEW_UI_QUAD, record->texture);
			frames++;
			pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
			return 0;
		}
		/* theater mode: the picture, at the screen's size (sharp enough for its
		angle, host_theater_picture_size), goes on the screen
		in the immersive space, whose frames pace the game; the window isn't
		drawn meanwhile */
		if (record && record->texture && host_theater_active())
		{
			int screen_width, screen_height;
			long window_width, window_height, width, height;
			id<MTLTexture> picture;

			host_theater_picture_size(&screen_width, &screen_height);
			window_width = screen_width;
			window_height = screen_height;
			width = window_width;
			height = window_width * (long)record->description.height / (long)record->description.width;

			if (height > window_height)
			{
				height = window_height;
				width = window_height * (long)record->description.width / (long)record->description.height;
			}
			id<MTLTexture> source_picture = foveation_picture(record);
			picture = upscale(source_picture, width, height);
			unsigned observed_path = picture ? scene_upscale_path((long)source_picture.width, (long)source_picture.height,
				width, height, picture != source_picture) : HOST_UPSCALER_UNKNOWN;
			if (observed_path != HOST_UPSCALER_NONE) frame_upscale_paths |= observed_path;
			use_texture(record);
			commit(YES);
			host_theater_present(queue, picture);
			/* (the picture the GPU shaded, before the upscale to the screen's size) */
			stereo_pacing_count(HOST_COMPOSITOR_VIEW_THEATER_SCREEN, source_picture);
			frames++;
			pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
			return 0;
		}
#endif
		/* display.async_shaders: a frame with a pass that drew nothing (its
		pipelines all still compiling) isn't shown; the window keeps the last
		whole one (metal_hold_frame) */
		frame_held = async_compiles && metal_hold_frame(&window_hold, metal_skip_frame_broken(&skip_frame), HOLD_LIMIT);
		if (async_compiles && start_hold.armed)
		{
			/* the level's first frames: one that skips a draw for a pipeline still compiling is not shown */
			if (metal_start_hold_frame(&start_hold, skip_frame.skipped, CACurrentMediaTime(),
				START_HOLD_WINDOW_SECONDS, START_HOLD_LIMIT))
				frame_held = YES;
			if (!start_hold.armed)
				platform_log("Metal: the level's first %.1f s (%u frames): %u held for pipelines still compiling, %u shown with "
					"draws skipped", start_hold.elapsed, start_hold.frames, start_hold.held, start_hold.shown);
		}
		/* display.scene_precision: the built-in display's layer follows the picture's precision */
		if (record && record->texture && perf_output == 1)
			layer_format_follow(output_format_for(record->texture.pixelFormat));
		unsynced = frame_rate_sync();
		gpu_metal_presentation_configure(layer);
#if !TARGET_OS_VISION
		gpu_metal_frame_deadline_end();
#endif
		waited = CACurrentMediaTime();
		/* display.frame_rate's cap; its sleep counts as waiting, not as the
		frame's CPU time, and the pacer is told of it (frame_pacer.h, "the game's own hold"). A re-aimed frame is
		handed over first and waits after (host_turn_warp_wait, below): it is not shown an interval late for the wait's
		sake */
#if HALO_TURN_WARP_HOST
		if (!warp_frame)
#endif
		if (!offscreen)
			frame_pacer_frame_held(host_frame_rate_limit());
		/* (a frame that gave up waiting for a frame in flight's slot isn't
		shown, and the window keeps the frame it has: host_frame_pacer.h) */
		BOOL gave_up = !frame_pacer_frame_begin(&paced, frames, pacing.work_started,
			!frame_held && !unsynced && !offscreen && !warp_frame);
		if (offscreen)
		{
			drawable = nil;
			target = frame_held ? nil : offscreen_target();
		}
		else if (virtual_frame)
		{
			drawable = nil;
			virtual_texture = frame_held || gave_up ? -1 : virtual_display_take();
			target = virtual_texture >= 0 ? virtual_display.textures[virtual_texture] : nil;
		}
		else
#if HALO_TURN_WARP_HOST
		if (warp_frame)
		{
			drawable = nil;
			target = frame_held || gave_up ? nil : host_turn_warp_target(layer);
		}
		else
#endif
#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
		if (system_frames.active)
			drawable = frame_held || gave_up ? nil : system_frame_take();
		else
#endif
		drawable = frame_held || gave_up ? nil :
			[layer nextDrawable];
		/* (a held frame waits a refresh, as the drawable would have, so the
		game doesn't spin through frames of skipped draws, taking a core from
		the compiles) */
		if (frame_held && !offscreen)
		{
			CFTimeInterval period;

			os_unfair_lock_lock(&pacing_lock);
			period = refresh_period;
			os_unfair_lock_unlock(&pacing_lock);
			usleep((useconds_t)((period >= 1.0 / 240.0 && period <= 1.0 / 20.0 ? period : 1.0 / 60.0) * 1e6));
		}
		frame_waits_add_display(CACurrentMediaTime() - waited);
		if (drawable)
			target = drawable.texture;
		/* nil in the background (or held, or unsynchronized with none ready):
		the frame still commits, so its slot is freed */
		if (target && record && record->texture)
		{
			MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
			long window_width = (long)target.width, window_height = (long)target.height;
			long width = window_width, height = window_width * (long)record->description.height / (long)record->description.width;
			id<MTLRenderCommandEncoder> present;
			id<MTLTexture> picture;

			if (height > window_height)
			{
				height = window_height;
				width = window_height * (long)record->description.width / (long)record->description.height;
			}
#if !TARGET_OS_VISION
			{
				/* (a picture within a pixel of its place is copied, not
				resampled: display.native_hud's back buffer, halo_display.h) */
				struct halo_display_size place = halo_display_present_size(window_width, window_height,
					(long)record->description.width, (long)record->description.height);

				width = place.width;
				height = place.height;
			}
#endif
			/* (debug.rate_map_test: the back buffer resolved first) */
			id<MTLTexture> source_picture = foveation_picture(record);
#if HALO_DUO_DUAL
			struct host_duo_dual_snapshot duo_state = {0};
			id<CAMetalDrawable> duo_cover = nil;
			BOOL duo_whole = NO;
			BOOL duo_active = NO;
			/* (display.two_screens off: one load and nothing else, once a frame has seen the layout taken down) */
			static BOOL duo_up;
			if (duo_up || atomic_load_explicit(&host_duo_dual_on, memory_order_relaxed))
			{
				duo_active = duo_prepare(&duo_state, &duo_cover, &duo_whole, target,
					!offscreen && !virtual_frame && drawable != nil);
				duo_up = duo_state.enabled || duo_layout_active;
			}
			if (duo_active)
			{
				struct host_duo_dual_snapshot current;
				host_duo_dual_snapshot(&current);
				if (!current.enabled || !current.want_layout || current.generation != duo_state.generation ||
					current.simulate != duo_state.simulate)
				{
					duo_active = NO;
					duo_cover = nil;
					duo_whole = NO;
					duo_layout_active = 0;
					host_duo_dual_presenting(NULL, 0, NULL, 0);
					host_logf(HOST_LOG_INFO, "duo dual: layout inactive (scene or policy changed) t=%.3f",
						CACurrentMediaTime());
				}
			}
			/* Sampling each viewport uses the original final frame, including its HUD. */
			/* (the crops are drawn straight from the frame, each at its display's size: no upscale pass for either) */
			picture = duo_active ? source_picture : upscale(source_picture, width, height);
#else
			picture = upscale(source_picture, width, height);
#endif
			unsigned observed_path = picture ? scene_upscale_path((long)source_picture.width, (long)source_picture.height,
				width, height, picture != source_picture) : HOST_UPSCALER_UNKNOWN;
			if (observed_path != HOST_UPSCALER_NONE) frame_upscale_paths |= observed_path;
			pass.colorAttachments[0].texture = target;
			pass.colorAttachments[0].loadAction = MTLLoadActionClear;
			pass.colorAttachments[0].storeAction = MTLStoreActionStore;
			pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 1.0);
#if HALO_FRAME_PACING
			frame_load_draw(picture);
#endif
			uint32_t perf_token = host_perf_metal_prepare(commands, pass, 1, HOST_PERF_HUD);
			present = [commands renderCommandEncoderWithDescriptor:pass];
			host_perf_metal_begin(perf_token, present);
			if (metal_debug)
				present.label = @"present";
			if (pass_log)
				[pass_log appendFormat:@"\n  present: texture %u %lux%lu into %ldx%ld of drawable %ldx%ld %s/%s", back_buffer,
					(unsigned long)picture.width, (unsigned long)picture.height, width, height, window_width, window_height,
					load_name(pass.colorAttachments[0].loadAction), store_name(pass.colorAttachments[0].storeAction)];
			enum present_dither_state dither_state = present_state(picture, target.pixelFormat);

			present_state_log(drawable ? (__bridge void *)drawable.layer : NULL, target.pixelFormat, picture.pixelFormat,
				dither_state);
#if HALO_DUO_DUAL
			if (duo_active)
				duo_draw_inner(present, picture, target, &duo_state);
			else
#endif
				present_quad(present, picture, NULL, (MTLViewport){ (double)((window_width - width) / 2),
					(double)((window_height - height) / 2), (double)width, (double)height, 0.0, 1.0 }, target.pixelFormat,
					dither_state);
			host_perf_metal_end(perf_token, present);
			[present endEncoding];
#if HALO_DUO_DUAL
			if (duo_cover)
				duo_draw_cover(duo_cover, picture, &duo_state, duo_whole);
#endif
			use_texture(record);
			{
				CFTimeInterval hold;

				host_perf_hooks_context(6, (uint64_t)target.width);
				host_perf_hooks_context(7, (uint64_t)target.height);
				host_perf_hooks_context(9, perf_output);
				frame_log.width = (unsigned)picture.width;
				frame_log.height = (unsigned)picture.height;
				if (!offscreen)
					frame_context_wait(frame_pacer_aimed(&paced));
				/* (the frame's waits for the display, for the pacer's cost of it: pacing_schedule clears them) */
				frame_display_waited = frame_waits_display(host_gpu_present_called());
#if HALO_TURN_WARP_HOST
				pacing_warp_frame = warp_frame && target != nil;
#endif
				hold = pacing_schedule(drawable != nil || virtual_texture >= 0, &next_frame_due);
				/* (offscreen: nothing is shown, so nothing is paced or presented) */
#if HALO_FRAME_PACING
				if (!offscreen && virtual_texture >= 0)
				{
					/* the virtual display shows it, as presentDrawable:afterMinimumDuration: and the presented
					handler would */
					int perf = host_perf_hooks_dynamic_enabled();
					uint64_t perf_frame = perf ? host_perf_hooks_frame_id() : 0;

					if (hold == 0.0)
						hold = frame_pacer_present(&paced);
					if (virtual_display_present(commands, virtual_texture, hold, &paced, perf, perf_frame,
						perf_presentation_budget))
						frame_pacer_frame_handed(&paced);
					virtual_texture = -1;
				}
				else
#endif
#if HALO_TURN_WARP_HOST
				if (warp_frame)
				{
					host_turn_warp_submit(commands, labs(width - window_width) <= 2 && labs(height - window_height) <= 2, picture);
					/* (the next frame's scene draws until its upscale) */
					warp_scene_drawing = YES;
				}
				else
#endif
				if (!offscreen)
				{
					gpu_metal_presentation_observe(drawable, CACurrentMediaTime(), frame_context.scene_class == 2,
						presentation_transition);
#if !TARGET_OS_SIMULATOR
					/* (debug.latency_log only: the frame timeline row's shown time) */
					if (host_frame_timeline_logging())
					{
						uint64_t timeline_frame = host_frame_timeline_frame_id();

						[drawable addPresentedHandler:^(id<MTLDrawable> shown) {
							host_frame_timeline_shown(timeline_frame, shown.presentedTime);
						}];
#if HALO_DUO_DUAL
						if (duo_layout_active) duo_pair_note(drawable, 0);
#endif
					}
#endif
#if !TARGET_OS_SIMULATOR
                    /* (shadow mode only: no block or callback per frame otherwise) */
                    if (host_perf_hooks_dynamic_enabled())
                    {
                        uint64_t perf_shown_frame = host_perf_hooks_frame_id();
                        uint64_t perf_shown_budget = perf_presentation_budget;
                        [drawable addPresentedHandler:^(id<MTLDrawable> shown) {
                            host_perf_metal_presented(perf_shown_frame,
                                shown.presentedTime > 0.0 ? (uint64_t)(shown.presentedTime * 1e6) : 0, perf_shown_budget);
                        }];
                    }
#endif

#if HALO_FRAME_PACING
					/* (display.frame_pacing's own holds are whole refreshes
					already; otherwise the pacer says) */
					if (hold == 0.0)
						hold = frame_pacer_present(&paced);
					if (frame_pacer_watches(&paced))
					{
#if TARGET_OS_SIMULATOR
						/* the iOS and tvOS simulators' MTLDrawable has no presented
						handler and no presentedTime: the pacer is told now, with no
						time (it holds no slots there, host_frame_pacer.c) */
						frame_pacer_presented(&paced, 0.0);
#else
						struct frame_pacer_frame shown_frame = paced;

						[drawable addPresentedHandler:^(id<MTLDrawable> shown)
						{
							frame_pacer_presented(&shown_frame, shown.presentedTime);
						}];
#endif
						frame_pacer_frame_handed(&paced);
					}
#endif
					host_present_stall_note();
#if TARGET_OS_SIMULATOR
					(void)hold;
					[commands presentDrawable:drawable];
#else
					if (hold > 0.0)
						[commands presentDrawable:drawable afterMinimumDuration:hold];
					else
						[commands presentDrawable:drawable];
#endif
				}
			}
		}
		else
		{
			/* (a frame not shown isn't scheduled, but its waits are still its own: its row gets its display wait,
			and nothing lands on the next frame's) */
			host_frame_timeline_waits(frame_waits_take(host_gpu_present_called()).display, -1.0);
			host_benchmark_frame_unshown(drawable || offscreen || virtual_texture >= 0 ? 1 : 0);
		}
		/* (a virtual display's texture the frame had no picture for goes back) */
		if (virtual_texture >= 0)
		{
			os_unfair_lock_lock(&virtual_display.lock);
			virtual_display.texture_free[virtual_texture] = 1;
			os_unfair_lock_unlock(&virtual_display.lock);
			dispatch_semaphore_signal(virtual_display.free_count);
			virtual_texture = -1;
		}
		/* (a frame with nothing to show: its slot goes back now) */
		frame_pacer_frame_dropped(&paced);
		BOOL main_shown = drawable && record && record->texture && !frame_held;
		drawable = nil;
		commit(YES);
#if HALO_TURN_WARP_HOST
		if (warp_frame)
			host_turn_warp_wait();
#endif
		companion_present(main_shown);
		os_unfair_lock_lock(&compile_stats_lock);
		if (metal_debug && (compile_stats.count[COMPILE_LIBRARY] || compile_stats.count[COMPILE_SPECIALIZE] ||
			compile_stats.count[COMPILE_PIPELINE] || compile_stats.count[COMPILE_GENERIC]))
			platform_log("Metal: frame %lu compiled %lu libraries (%.1f ms, longest %.1f), specialized %lu vertex "
				"functions (%.1f ms, longest %.1f), made %lu pipelines (%.1f ms, longest %.1f), specialized %lu generic "
				"pixel functions (%.1f ms, longest %.1f)", frames,
				compile_stats.count[COMPILE_LIBRARY], compile_stats.seconds[COMPILE_LIBRARY] * 1e3,
				compile_stats.longest[COMPILE_LIBRARY] * 1e3, compile_stats.count[COMPILE_SPECIALIZE],
				compile_stats.seconds[COMPILE_SPECIALIZE] * 1e3, compile_stats.longest[COMPILE_SPECIALIZE] * 1e3,
				compile_stats.count[COMPILE_PIPELINE], compile_stats.seconds[COMPILE_PIPELINE] * 1e3,
				compile_stats.longest[COMPILE_PIPELINE] * 1e3, compile_stats.count[COMPILE_GENERIC],
				compile_stats.seconds[COMPILE_GENERIC] * 1e3, compile_stats.longest[COMPILE_GENERIC] * 1e3);
		memset(compile_stats.count, 0, sizeof(compile_stats.count));
		memset(compile_stats.seconds, 0, sizeof(compile_stats.seconds));
		memset(compile_stats.longest, 0, sizeof(compile_stats.longest));
		os_unfair_lock_unlock(&compile_stats_lock);
		frames++;
		if (pass_log)
		{
			platform_log("Metal: frame %lu runs, in order:%s", frames - 1, pass_log.UTF8String);
			pass_log = nil;
		}
		if (metal_debug && frames % 600 == 300)
			pass_log = [NSMutableString string];
		if (frames % 600 == 0 && renames)
		{
			platform_log("Metal: %lu renames in the last 600 frames", renames);
			renames = 0;
		}
		if (frames % 600 == 0 && state_cache.draws)
		{
			platform_log("Metal: %.1f draws a frame make %.1f encoder calls each and skip %.1f (state cache %s)",
				(double)state_cache.draws / 600.0, (double)state_cache.issued / state_cache.draws,
				(double)state_cache.skipped / state_cache.draws, state_cache.enabled ? "on" : "off");
			if (metal_debug)
				platform_log("Metal: %.1f pipeline changes a frame, %.1f of them with the same shaders",
					(double)pipeline_changes.changes / 600.0, (double)pipeline_changes.same_shaders / 600.0);
			pipeline_changes.changes = pipeline_changes.same_shaders = 0;
			os_unfair_lock_lock(&compile_stats_lock);
			if (metal_debug)
				platform_log("Metal: so far %lu shader libraries (%.0f ms), %lu vertex specializations (%.0f ms), "
					"%lu pipelines (%.0f ms), %lu generic pixel specializations (%.0f ms) made while drawing; the compile "
					"ledger has %lu requests in play and %lu in the menu", compile_stats.total_count[COMPILE_LIBRARY],
					compile_stats.total_seconds[COMPILE_LIBRARY] * 1e3, compile_stats.total_count[COMPILE_SPECIALIZE],
					compile_stats.total_seconds[COMPILE_SPECIALIZE] * 1e3, compile_stats.total_count[COMPILE_PIPELINE],
					compile_stats.total_seconds[COMPILE_PIPELINE] * 1e3, compile_stats.total_count[COMPILE_GENERIC],
					compile_stats.total_seconds[COMPILE_GENERIC] * 1e3, metal_ledger_total(&compile_ledger, METAL_LEDGER_PLAY),
					metal_ledger_total(&compile_ledger, METAL_LEDGER_MENU));
			os_unfair_lock_unlock(&compile_stats_lock);
			metal_state_take_counts(&state_cache);
		}
		if (frames % 600 == 0)
		{
			platform_log("Metal: a frame has %.1f render passes, which load %.0f MB and store %.0f MB",
				(double)pass_traffic.passes / 600.0, pass_traffic.loaded / 600.0 / 1e6, pass_traffic.stored / 600.0 / 1e6);
			memset(&pass_traffic, 0, sizeof(pass_traffic));
			if (native_pass.parks || native_pass.in_order)
				platform_log("Metal: the HUD's or the scene's pass was set aside %.1f times a frame for a pass that ran "
					"ahead of it, and ended early %.1f times a frame", native_pass.parks / 600.0, native_pass.in_order / 600.0);
			native_pass.parks = native_pass.in_order = 0;
		}
#if !TARGET_OS_VISION
		frame_deadline_begin(offscreen);
#endif
		pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
#if HALO_TURN_WARP_HOST
		/* everything above was this frame's; the next one learns here whether the presenter gave up */
		if (host_turn_warp_frame_end())
		{
#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
			/* skipped at startup, when the presenter's own display link paced the layer */
			if (!system_frames.active)
				system_frames_start();
#endif
		}
#endif
		return next_frame_due;
	}
}

/* a stereo frame: in head-tracked stereo (display.stereo = "head") each eye's
picture and depth, and the HUD, go to the Compositor's frame that
host_stereo_frame opened at the frame's begin (host_stereo.m); in stereo on
the screen (display.stereo = "screen") each eye's picture, with the HUD over
it, goes on the theater screen for its view (host_theater_present_eyes);
without a frame (the space closed, another mode) eye 0 goes through the mono
path.

A cutscene (present->cinematic, the 3D film) is on the screen in any mode,
and the script fade (present->fade) tints the space around the screen. A cut
between any two of the full view, the screen and HEAD mode's UI quad (a
cutscene starting or ending in HEAD mode, a load starting or ending, a menu
over the film) goes to black and fades back in over HOST_STEREO_CUT_SECONDS,
unless a script fade already covers it (present->cut_covered,
stereo.c's halo_stereo_cut_covered). */
#if TARGET_OS_VISION
/* what the last stereo frame showed (host_stereo_hud.h's cut, which also
covers the UI's quad), and the frames of the cut's fade still to come */
static struct host_stereo_cut stereo_cut = HOST_STEREO_CUT_INITIAL;

static const char *stereo_view_name(int view)
{
	return view == HOST_STEREO_VIEW_SCREEN ? "the screen" : view == HOST_STEREO_VIEW_UI ? "the UI's quad" : "the full view";
}

/* Stereo's frame times, for the benchmarks (avp-benchmark.sh reads the
"frames shown for" line, as pacing_schedule's): the Compositor paces stereo,
so its frames are measured by their presentation times, and a frame's CPU
time is the time since the last present less the time spent waiting for the
Compositor's frame. The refresh period is the shortest interval between
presentations over the report's frames divided by the repeat count plus one
(an on-time frame's), or 90 Hz's when that falls outside 60 to 120 Hz.
Every 600 stereo frames.

Both times lag by a frame, deliberately: the GPU time is what completed
since the last count (the game's command buffers and the presenters',
gpu_metal_count_gpu_time), and completion handlers land after the next frame
has begun, as in pacing_schedule; the CPU time leaves out this frame's
presenter encode, which comes after the count, and includes the last one's.
Over a report each frame is counted once, so the medians are right. */
static struct
{
	CFTimeInterval last_presentation;
	CFTimeInterval shortest;
	uint64_t gpu_counted;
	CFTimeInterval intervals[PACING_TIMED_FRAMES];
	double cpu_times[PACING_TIMED_FRAMES], gpu_times[PACING_TIMED_FRAMES];
	/* how long after the Compositor's rendering deadline each frame was counted (negative: before it), and how
	long before the presentation that deadline was */
	double lateness[PACING_TIMED_FRAMES];
	double deadline_lead;
	/* the display's refresh period as the last report measured it (90 Hz's before the first), and whether it was
	measured (not 90 Hz's for want of a period in range) */
	CFTimeInterval period;
	int period_measured;
	uint64_t gpu_used, gpu_refused;
	unsigned long timed, frames, late;
	/* the cadence line: whether each frame ran a tick, its tick and render seconds (the render: its CPU time less
	the tick's), and the distance from its opening (its poses) to the presentation */
	char ticked[PACING_TIMED_FRAMES];
	double tick_times[PACING_TIMED_FRAMES], render_times[PACING_TIMED_FRAMES];
	double pose_leads[PACING_TIMED_FRAMES];
} stereo_pacing;

/* the brightness of a frame showing view (enum host_stereo_view): coming up
from black over HOST_STEREO_CUT_SECONDS after a cut no script fade covers;
black while requested (stereo's cut over a seat's exit glide) */
static float stereo_cut_brightness(int view, int covered, int requested)
{
	int last = stereo_cut.shown, switched;
	/* a frame stays up for the repeat count plus one refreshes of the display, so the fade lasts the same time at
	every refresh rate and repeat count */
	float frame_seconds = (float)((host_theater_frame_repeat() + 1) * stereo_cadence_period(stereo_pacing.period));
	float brightness = host_stereo_cut_brightness(&stereo_cut, view, covered, requested, frame_seconds,
		&switched);

	if (switched)
		platform_log("stereo: from %s to %s through black", stereo_view_name(last), stereo_view_name(view));
	return brightness;
}

/* the cadence line's percentiles over the frames that did (ticked 1) or did not (0) run a tick; -1: all frames */
static void stereo_cadence_percentiles(const double *times, int ticked, double *median, double *high)
{
	static double picked[PACING_TIMED_FRAMES];
	unsigned long index, count = 0;

	for (index = 0; index < stereo_pacing.timed; index++)
		if (ticked < 0 || stereo_pacing.ticked[index] == ticked)
			picked[count++] = times[index];
	pacing_percentiles(picked, count, median, high);
}

/* "stereo: cadence" (the headset cadence measurements): frames with and without a tick against the refreshes
since the previous presentation, so the report says whether the tick frames are the ones that miss. Late, and late
by the frame's own work, are host_stereo_cadence.h's rules at the asked repeat count REPEAT; a late frame whose own
work fit its slot was paced by the system and is counted apart. (The previous record is the previous frame except
after a load or the background, which the record skips.) */
static void stereo_cadence_report(CFTimeInterval period, int repeat)
{
	unsigned long shown[2][4] = { { 0 } }, paced = 0, index;
	double tick_median, tick_high, render_tick_median, render_tick_high, render_median, render_high;
	double pose_median, pose_high;

	for (index = 0; index < stereo_pacing.timed; index++)
	{
		long up = stereo_cadence_refreshes(stereo_pacing.intervals[index], period, 3);

		shown[stereo_pacing.ticked[index] ? 1 : 0][up]++;
		if (index > 0 && stereo_cadence_classify(up, repeat, period, stereo_pacing.tick_times[index],
			stereo_pacing.render_times[index - 1], stereo_pacing.gpu_times[index - 1]) == STEREO_CADENCE_LATE_SYSTEM)
			paced++;
	}
	stereo_cadence_percentiles(stereo_pacing.tick_times, 1, &tick_median, &tick_high);
	stereo_cadence_percentiles(stereo_pacing.render_times, 1, &render_tick_median, &render_tick_high);
	stereo_cadence_percentiles(stereo_pacing.render_times, 0, &render_median, &render_high);
	stereo_cadence_percentiles(stereo_pacing.pose_leads, -1, &pose_median, &pose_high);
	platform_log("stereo: cadence: tick frames arrived 1/2/3+ refreshes after the previous %lu/%lu/%lu, other frames "
		"%lu/%lu/%lu, %lu of the late ones paced by the Compositor; tick %.1f ms (95th %.1f), render %.1f ms (95th %.1f) with a "
		"tick and %.1f ms (95th %.1f) without; pose to presentation %.1f ms (95th %.1f)", shown[1][1], shown[1][2],
		shown[1][3], shown[0][1], shown[0][2], shown[0][3], paced, tick_median, tick_high, render_tick_median,
		render_tick_high, render_median, render_high, pose_median, pose_high);
}

/* One Compositor-paced frame's measurements. Every present path that hands a picture to the Compositor calls this
once for its frame, with the view it showed (host_stereo_measure.h): the eyes and the screens are a benchmark run's
frames (host_benchmark_frame, which also feeds the overlay and the performance reports), the UI's quad is not and
feeds only those two. picture is what the GPU shaded for the view (an eye, or the theater's picture), for the run's
render size.

The mono entry's paths call it after their present, which is where the theater screen's picture opens its
Compositor frame; the stereo entry's call it before the presenter's encode, as they always have. Where the
Compositor's wait fell (the game's render span or the present) is the theater code's to say, since a mono present
can also show a frame the game's frame begin already opened. */
static void stereo_pacing_count(int view, id<MTLTexture> picture)
{
	int wait_in_render = 0;
	double waited_for_frame = host_theater_take_waited(&wait_in_render);
	struct host_stereo_measure_in reading = { view, CACurrentMediaTime(), pacing.work_started,
		host_theater_last_presentation_time(), stereo_pacing.last_presentation, waited_for_frame, wait_in_render,
		-1.0, -1.0, -1.0 };
	int ticks = 0;
	uint64_t gpu_total = atomic_load(&pacing_gpu_nanoseconds);
	double translation_cpu;

	host_frame_cpu_split(&reading.simulation, &reading.render, &translation_cpu, &ticks);
	reading.translation = translation_cpu;
	struct host_stereo_measure_out measured = host_stereo_measure(&reading);
	CFTimeInterval now = reading.now, waited = reading.waited, presentation = reading.presentation;
	CFTimeInterval interval = measured.interval;
	double cpu = measured.cpu;
	double perf_cpu = cpu - (host_perf_hooks_dynamic_enabled() ? perf_gpu_waited : 0.0);
	double frame_gpu_waited = perf_gpu_waited;
	perf_gpu_waited = 0.0;
	double gpu = (double)(gpu_total - stereo_pacing.gpu_counted) / 1e9;
	BOOL gpu_measured = gpu_metal_gpu_spans(&stereo_pacing.gpu_used, &stereo_pacing.gpu_refused);
	/* (taken on every frame, so a menu's waits do not land on the run's first frame) */
	double worker_waited = host_benchmark_worker_waited_take();

	host_perf_hooks_pacing(waited > 0.0 ? (uint64_t)(waited * 1e6) : 0);
	stereo_pacing.gpu_counted = gpu_total;
	if (presentation > 0.0)
		stereo_pacing.last_presentation = presentation;
	if (measured.run_frame)
	{
		/* the device benchmark (host_benchmark.m): every Compositor frame while a run's window is open. It feeds
		the overlay (host_frame_counter_sample) and the performance reports' CPU time itself. */
		host_benchmark_compositor_frame(view, picture ? (int)picture.width : 0, picture ? (int)picture.height : 0);
		host_benchmark_upscaler(metalfx_requested ? "metalfx" : "bilinear", frame_upscale_paths ?: HOST_UPSCALER_NONE);
		host_benchmark_frame(interval, cpu > 0.0 ? cpu : -1.0, gpu_measured ? gpu : -1.0,
			stereo_cadence_period(stereo_pacing.period), reading.simulation, measured.render,
			reading.translation, ticks);
		host_benchmark_frame_waits(frame_gpu_waited, worker_waited);
		host_benchmark_frame_probe();
	}
	else
		/* Reuse stereo pacing samples for the opt-in host overlay, without GPU queries. */
		host_frame_counter_sample(interval, cpu, gpu);
	/* (after host_benchmark_frame, whose own figure is the frame's whole CPU time: dynamic resolution's shadow
	mode leaves out the frame's waits for the GPU) */
	host_perf_hooks_cpu(perf_cpu >= 0.0 ? (uint64_t)(perf_cpu * 1e6) : UINT64_MAX);
	host_stereo_ab_sample(gpu);
	/* (the log's reports below stay the eyes' frames, as the scripts that read them expect) */
	if (view != HOST_COMPOSITOR_VIEW_FULL && view != HOST_COMPOSITOR_VIEW_STEREO_SCREEN)
		return;
	/* the frame's tick, and its render (its CPU time less the tick), for the trigger and the cadence line */
	double tick = ticks > 0 && reading.simulation > 0.0 ? reading.simulation : 0.0;
	double render = cpu > tick ? cpu - tick : 0.0;

	/* the steady-cadence trigger, log only: every frame of the eyes, loads included (a load is a hitch to it). Its
	previous frame is the previous one it was fed; the cadence line's is the previous record, which skips loads */
	if (view == HOST_COMPOSITOR_VIEW_FULL && interval > 0.0 && cpu > 0.0)
		host_stereo_cadence_frame(ticks > 0, interval, tick, render, gpu,
			stereo_pacing.period_measured ? stereo_pacing.period : 0.0);
	/* a quarter second or more is a load or the background, not a frame */
	if (interval > 0.0 && interval < 0.25 && cpu > 0.0 && stereo_pacing.timed < PACING_TIMED_FRAMES)
	{
		if (stereo_pacing.shortest <= 0.0 || interval < stereo_pacing.shortest)
			stereo_pacing.shortest = interval;
		stereo_pacing.intervals[stereo_pacing.timed] = interval;
		stereo_pacing.cpu_times[stereo_pacing.timed] = cpu;
		stereo_pacing.gpu_times[stereo_pacing.timed] = gpu;
		{
			CFTimeInterval input = host_theater_opened_time();

			stereo_pacing.ticked[stereo_pacing.timed] = ticks > 0;
			stereo_pacing.tick_times[stereo_pacing.timed] = tick;
			stereo_pacing.render_times[stereo_pacing.timed] = render;
			stereo_pacing.pose_leads[stereo_pacing.timed] = input > 0.0 && presentation > input ? presentation - input : 0.0;
		}
		{
			CFTimeInterval deadline = host_theater_rendering_deadline();

			stereo_pacing.lateness[stereo_pacing.timed] = deadline > 0.0 ? now - deadline : 0.0;
			if (deadline > 0.0)
			{
				stereo_pacing.deadline_lead = presentation - deadline;
				if (now > deadline)
					stereo_pacing.late++;
			}
		}
		stereo_pacing.timed++;
	}
	if (++stereo_pacing.frames % 600 == 0 && stereo_pacing.timed)
	{
		int repeat = host_theater_frame_repeat();
		double measured = stereo_cadence_measured_period(stereo_pacing.shortest, repeat);
		CFTimeInterval period = stereo_cadence_period(measured);
		unsigned long shown[6] = { 0 };
		double cpu_median, cpu_high, gpu_median, gpu_high;
		unsigned long index;

		stereo_pacing.period_measured = measured > 0.0;
		stereo_pacing.period = period;
		for (index = 0; index < stereo_pacing.timed; index++)
		{
			shown[stereo_cadence_refreshes(stereo_pacing.intervals[index], period, 5)]++;
		}
		/* (before the percentiles below sort the CPU times out of frame order) */
		stereo_cadence_report(period, repeat);
		host_stereo_cadence_report();
		pacing_percentiles(stereo_pacing.cpu_times, stereo_pacing.timed, &cpu_median, &cpu_high);
		pacing_percentiles(stereo_pacing.gpu_times, stereo_pacing.timed, &gpu_median, &gpu_high);
		/* the system's state with every report: the Compositor ran whole stretches at 45 Hz with the GPU well under
		the 90 Hz budget, a state that crossed relaunches and came and went in a launch, and a report without its
		thermal state cannot be judged afterwards */
		{
			static const char *names[] = { "nominal", "fair", "serious", "critical" };
			int thermal = (int)NSProcessInfo.processInfo.thermalState;
			int low_power = NSProcessInfo.processInfo.lowPowerModeEnabled ? 1 : 0;

			platform_log("stereo: thermal state %s, Low Power Mode %s, presentations %.1f ms apart at the shortest",
				thermal >= 0 && thermal < 4 ? names[thermal] : "unknown", low_power ? "on" : "off",
				stereo_pacing.shortest * 1000.0);
		}
		platform_log("stereo: frames shown for 1/2/3/4/5+ refreshes at %.1f Hz: %lu/%lu/%lu/%lu/%lu (repeat count %d); "
			"frame CPU %.1f ms, GPU %.1f ms (medians; 95th %.1f, %.1f)", 1.0 / period, shown[1], shown[2], shown[3],
			shown[4], shown[5], repeat, cpu_median, gpu_median, cpu_high, gpu_high);
		/* its own line: avp-benchmark.sh reads the one above. The count comes before the presenter's encode and the
		end of the submission, so the real margin is a little smaller than this. */
		{
			double late_median, late_high;
			unsigned long timed = stereo_pacing.timed;

			pacing_percentiles(stereo_pacing.lateness, timed, &late_median, &late_high);
			platform_log("stereo: rendering deadline: frames counted %.1f ms before it (median; 95th %.1f), %lu of %lu "
				"after it; the deadline is %.1f ms before the presentation", -late_median, -late_high,
				stereo_pacing.late, timed, stereo_pacing.deadline_lead * 1000.0);
		}
		stereo_pacing.late = 0;
		stereo_pacing.timed = 0;
		stereo_pacing.shortest = 0.0;
	}
}
#endif

static uint32_t present_stereo_frame(const struct gpu_stereo_present *present)
{
    /* Vision Pro DRS remains an experiment; clear a preceding mono frame's eligibility. */
    if (host_perf_hooks_dynamic_enabled())
        host_perf_hooks_dynamic_config(1, 0, 0, 0, 0, (int)NSProcessInfo.processInfo.thermalState, 0);
#if TARGET_OS_VISION
	@autoreleasepool
	{
		MetalTexture *color[2] = { texture_record(present->eye_color[0]), texture_record(present->eye_color[1]) };
		MetalTexture *depth[2] = { texture_record(present->eye_depth[0]), texture_record(present->eye_depth[1]) };
		MetalTexture *hud = present->hud ? texture_record(present->hud) : nil;
		MetalTexture *zoom = present->zoom ? texture_record(present->zoom) : nil;
		BOOL on_screen = present->mode == HALO_STEREO_SCREEN || present->cinematic;
		host_perf_hooks_context(9, 2);
		if (color[0] && color[0]->texture) {
			host_perf_hooks_context(6, (uint64_t)color[0]->texture.width);
			host_perf_hooks_context(7, (uint64_t)color[0]->texture.height);
		}
		/* Compositor timing is asynchronous; an unobserved target stays unknown. */

		if (!on_screen && present->mode == HALO_STEREO_HEAD && color[0] && color[0]->texture && color[1] &&
			color[1]->texture && depth[0] && depth[0]->texture && depth[1] && depth[1]->texture && host_stereo_ready())
		{
			int eye;

			command_buffer();
			/* the eyes' depth is read after the frame, so it's stored */
			pass_end();
			for (eye = 0; eye < 2; eye++)
			{
				use_texture(color[eye]);
				use_texture(depth[eye]);
			}
			/* the HUD layer, the crosshairs' layer and the HUD groups'
			targets (host_stereo_hud.h) */
			MetalTexture *hud_records[HOST_STEREO_HUD_LAYER_COUNT] = { hud };
			__unsafe_unretained id<MTLTexture> hud_layers[HOST_STEREO_HUD_LAYER_COUNT] = { nil };
			int layer;

			hud_records[HOST_STEREO_HUD_LAYER_RETICLE] = present->reticle_layer ?
				texture_record(present->reticle_layer) : nil;
			for (layer = 0; layer < HALO_HUD_GROUP_COUNT; layer++)
				hud_records[HOST_STEREO_HUD_LAYER_GROUP + layer] = present->hud_group[layer] ?
					texture_record(present->hud_group[layer]) : nil;
			hud_records[HOST_STEREO_HUD_LAYER_UI] = present->ui ? texture_record(present->ui) : nil;
			for (layer = 0; layer < HOST_STEREO_HUD_LAYER_COUNT; layer++)
				if (hud_records[layer] && hud_records[layer]->texture)
				{
					use_texture(hud_records[layer]);
					hud_layers[layer] = hud_records[layer]->texture;
				}
			if (zoom && zoom->texture)
				use_texture(zoom);
			commit(YES);
			stereo_pacing_count(HOST_COMPOSITOR_VIEW_FULL, color[0]->texture);
			struct host_stereo_hud_aim aim = { present->reticle_world != 0, present->reticle_distance,
				present->reticle_dim != 0, present->laser != 0,
				{ present->laser_from[0], present->laser_from[1], present->laser_from[2] }, present->laser_opacity,
				zoom != nil };
			host_stereo_present(queue, color[0]->texture, color[1]->texture, depth[0]->texture, depth[1]->texture,
				hud_layers, present->hud_group_extent, present->hud_aspect, present->hud_ui, present->reticle, &aim,
				present->hud_tangents, zoom ? zoom->texture : nil, present->zoom_tangents, present->near_meters,
				present->far_meters, stereo_cut_brightness(HOST_STEREO_VIEW_FULL, present->cut_covered ||
				present->expanding, present->cut_requested),
				present->vignette, present->ui_dim, present->expanding, present->expansion, present->expansion_bars,
				present->fade, present->cutscene, present->cutscene_forward, present->cutscene_up,
				present->cutscene_tangents, present->cutscene_dim, present->seat_look_dim, present->seat_look_blur);
			frames++;
			pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
			return 0;
		}
		/* HEAD mode with a menu over the film (the main menu's scripted
		scene, the pause menu in a cutscene): the left eye's picture with the
		menu on the UI's quad, as a frame without eyes, not on the screen */
		if (on_screen && present->hud_ui && color[0] &&
			color[0]->texture && hud && hud->texture && host_stereo_ui_ready())
		{
			id<MTLTexture> picture;

			command_buffer();
			pass_end();
			/* (a foveated eye at its screen shape) */
			picture = foveation_picture(color[0]);
			use_texture(color[0]);
			use_texture(hud);
			commit(YES);
			stereo_pacing_count(HOST_COMPOSITOR_VIEW_UI_QUAD, picture);
			host_stereo_present_ui(queue, picture, hud->texture,
				stereo_cut_brightness(HOST_STEREO_VIEW_UI, present->cut_covered, 0));
			frames++;
			pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
			return 0;
		}
		if (on_screen && color[0] && color[0]->texture && color[1] &&
			color[1]->texture && host_stereo_ready())
		{
			id<MTLTexture> left, right;

			command_buffer();
			pass_end();
			/* (foveated eyes at their screen shape) */
			left = foveation_picture(color[0]);
			right = foveation_picture(color[1]);
			use_texture(color[0]);
			use_texture(color[1]);
			if (hud && hud->texture)
				use_texture(hud);
			commit(YES);
			stereo_pacing_count(HOST_COMPOSITOR_VIEW_STEREO_SCREEN, color[0]->texture);
			host_theater_present_eyes(queue, left, right, hud ? hud->texture : nil,
				present->fade, stereo_cut_brightness(HOST_STEREO_VIEW_SCREEN, present->cut_covered, 0));
			frames++;
			pacing.work_started = CACurrentMediaTime();
		perf_gpu_waited = 0.0;
			return 0;
		}
		stereo_cut_brightness(HOST_STEREO_VIEW_NONE, 0, 0);
	}
#endif
	/* (the window: eye 0, or a zoomed frame's picture in its place) */
	return present_frame(present->zoom ? present->zoom : present->eye_color[0]);
}

/* the frame's streams are read by the command buffers up to the one carrying its present, which every present path
commits: the producer may reuse their set once that one completes */
static void stamp_streams(void)
{
#ifdef HALO_DEVELOPMENT_HOOKS
	/* (every present path ends its frame with commit(YES); one that did not would stamp too early a serial) */
	if (frame_started)
		host_crash("Metal: a present returned with its frame still open");
#endif
	gpu_stream_ring_presented(&producer_streams, frame_end_serial);
}

static uint32_t gpu_metal_present(gpu_texture back_buffer)
{
	uint32_t next_frame_due = present_frame(back_buffer);

	stamp_streams();
	return next_frame_due;
}

static uint32_t gpu_metal_present_stereo(const struct gpu_stereo_present *present)
{
	uint32_t next_frame_due = present_stereo_frame(present);

	stamp_streams();
	return next_frame_due;
}

static uint32_t gpu_metal_call_count_take(void)
{
	return 0;
}

/* ---------- initialization */

static void gpu_metal_initialize(uint32_t flags, struct gpu_capabilities *capabilities)
{
	@autoreleasepool
	{
		NSError *error = nil;
		id<MTLLibrary> utilities;
		MTLRenderPipelineDescriptor *present_descriptor = [MTLRenderPipelineDescriptor new];
		MTLSamplerDescriptor *linear = [MTLSamplerDescriptor new];

		memset(capabilities, 0, sizeof(*capabilities));
		scene_formats_read();
		metal_debug = (flags & GPU_INITIALIZE_DEBUG) != 0;
		visibility_wait = fixed_timestep_launch = (flags & GPU_INITIALIZE_FIXED_TIMESTEP) != 0;
		metalfx_requested = metalfx_wanted = (flags & GPU_INITIALIZE_METALFX) != 0;
		metal_state_initialize(&state_cache, !(flags & GPU_INITIALIZE_NO_STATE_CACHE));
		specialize_off = (flags & GPU_INITIALIZE_NO_SPECIALIZE) != 0;
		async_compiles = (flags & GPU_INITIALIZE_ASYNC_SHADERS) != 0;
		compile_started = CACurrentMediaTime();
		metal_compile_totals_initialize(&compile_totals);
		built_count = built_taken = 0;
		platform_log(async_compiles ? "Metal: shaders and pipelines compile on worker threads (display.async_shaders); "
			"a draw whose pipeline isn't ready is skipped" : "Metal: shaders and pipelines compile on the game thread at "
			"their first use");
		if (specialize_off)
			platform_log("Metal: vertex shaders are not specialized (debug.metal_specialize)");
#ifndef HAVE_METALFX
		if (metalfx_wanted)
		{
			platform_log("Metal: this build has no MetalFX; the picture is scaled bilinearly");
			GPU_VALIDATION_REPORT(GPU_VALIDATION_UPSCALER_UNAVAILABLE, 1, "Metal: this build has no MetalFX; the picture is "
				"scaled bilinearly");
		}
		metalfx_wanted = NO;
#endif
		pacing_start(flags);
		frame_pacer_start((flags & GPU_INITIALIZE_FIXED_TIMESTEP) != 0);
#if HALO_FRAME_PACING
		frame_load_passes = (long)host_config_real("debug.frame_load_gpu", 0.0);
#endif
		host_main_sync(^{ layer = (__bridge CAMetalLayer *)host_sdl_metal_layer(); });
#ifdef HALO_DEVELOPMENT_HOOKS
		metal_cold_start();
#endif
		device = MTLCreateSystemDefaultDevice();
		if (!layer || !device)
			host_fatal_text(host_player_text_filled(_text_fatal_metal_unavailable,
				PLAYER_TEXT_STRING("layer", ([NSString stringWithFormat:@"%p", layer].UTF8String)),
				PLAYER_TEXT_STRING("device", ([NSString stringWithFormat:@"%p", device].UTF8String))).UTF8String,
				"Metal is unavailable (layer %p, device %p)", (__bridge void *)layer, (__bridge void *)device);
		host_perf_metal_initialize(device);
		queue = [device newCommandQueue];
#if HALO_TURN_WARP_HOST
		/* for debug.turn_warp_queue "game": the re-aim may use this queue in place of one of its own */
		host_turn_warp_game_queue(queue);
#endif
		/* (after the device: the archive is the device's, and named by its GPU) */
		if (!(flags & GPU_INITIALIZE_NO_PIPELINE_ARCHIVE))
			archive_open();
#if TARGET_OS_VISION
		/* frames go to the immersive space whenever it's open: Enter VR opens
		it while the game runs, and display.immersive opens it now */
		host_theater_warm(device);
		host_theater_start((flags & GPU_INITIALIZE_IMMERSIVE) != 0);
#endif
		__block MTLPixelFormat layer_format;
		host_turn_warp_pause();
		host_main_sync(^{
			/* SDL's view sets the layer's scale and drawableSize (from layoutSubviews) */
			layer.device = device;
			layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
			layer.framebufferOnly = YES;
			hdr_watch_start();
			layer_format = layer.pixelFormat;
			gpu_metal_presentation_configure(layer);
#if TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
			{
				/* the built-in output cap (a tvOS profile's display.output_height or debug.output_height;
				   host_output_cap.h, host_main.m): the layer's scale is
				   lowered so SDL's view, which sets the drawable to bounds times scale at each layout, keeps the
				   capped size; the system scales the drawable to the TV */
				int capped_width, capped_height;

				if (host_sdl_output_cap(&capped_width, &capped_height))
				{
					if (output_cap_layer(layer, capped_width, capped_height))
					{
						layer.drawableSize = CGSizeMake(capped_width, capped_height);
						platform_log("Metal: built-in output capped: drawable %dx%d (layer scale %.4f)", capped_width,
							capped_height, (double)layer.contentsScale);
					}
				}
			}
#endif
		});
		host_turn_warp_resume();
		textures = [MetalTable new];
		buffers = [MetalTable new];
		producer_streams_initialize();
		shaders = [MetalTable new];
		frame_slots = dispatch_semaphore_create(FRAMES);
		clear_pipelines = [NSMutableDictionary dictionary];
		clear_depth_states = [NSMutableDictionary dictionary];
		utilities = metal_compile_library(device, utility_source, nil, "utilities", &error);
		if (!utilities)
			host_fatal_text(host_player_text_filled(_text_fatal_metal_shaders,
				PLAYER_TEXT_STRING("error", error.description.UTF8String)).UTF8String,
				"Metal: cannot compile the backend's own shaders: %s", error.description.UTF8String);
		clear_vertex = [utilities newFunctionWithName:@"clear_vertex"];
		clear_fragment = [utilities newFunctionWithName:@"clear_fragment"];
		present_vertex = [utilities newFunctionWithName:@"present_vertex"];
		present_fragment = quad_function(utilities, @"present_fragment");
		fill_fragment = [utilities newFunctionWithName:@"fill_fragment"];
		fill_pipelines = [NSMutableDictionary dictionary];
		companion_function = quad_function(utilities, @"companion_fragment");
#if HALO_DUO_DUAL
		duo_function = quad_function(utilities, @"duo_fragment");
#endif
		upscale_function = quad_function(utilities, @"upscale_fragment");
		present_dither_function = quad_function(utilities, @"present_dither_fragment");
		copy_function = quad_function(utilities, @"copy_fragment");
		/* (the present and upscale pipelines for today's formats now, so a broken one stops the game at launch) */
		quad_pipeline(present_fragment, layer_format);
		quad_pipeline(upscale_function, MTLPixelFormatBGRA8Unorm);
		quad_pipeline(companion_function, MTLPixelFormatBGRA8Unorm);
		crt_function = quad_function(utilities, @"crt_fragment");
		present_descriptor.vertexFunction = present_vertex;
		present_descriptor.fragmentFunction = crt_function;
		present_descriptor.colorAttachments[0].pixelFormat = layer_format;
		/* (no CRT is no reason to stop the game) */
		if (!metal_compile_render_pipeline(device, present_descriptor, MTLPipelineOptionNone, nil, "utilities", &error))
		{
			platform_log("Metal: cannot create the CRT pipeline: %s", error.description.UTF8String);
			[quad_functions removeObject:crt_function];
			crt_function = nil;
		}
		{
			MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG8Unorm
				width:BLUE_NOISE_SIZE height:BLUE_NOISE_SIZE mipmapped:NO];

			descriptor.usage = MTLTextureUsageShaderRead;
			dither_noise = [device newTextureWithDescriptor:descriptor];
			[dither_noise replaceRegion:MTLRegionMake2D(0, 0, BLUE_NOISE_SIZE, BLUE_NOISE_SIZE) mipmapLevel:0
				withBytes:blue_noise_rg bytesPerRow:BLUE_NOISE_SIZE * 2];
		}
		linear.minFilter = MTLSamplerMinMagFilterLinear;
		linear.magFilter = MTLSamplerMinMagFilterLinear;
		present_sampler = [device newSamplerStateWithDescriptor:linear];
		metal_compile_table_initialize(&pipeline_table);
		depth_states = [NSMutableDictionary dictionary];
		samplers = [NSMutableDictionary dictionary];
		scratch_colors = [NSMutableDictionary dictionary];
		test_maps = [NSMutableDictionary dictionary];
		{
			rate_map_test = host_config_boolean("debug.rate_map_test", 0);
			companion_statistics = host_config_boolean("debug.gpu_stats", 0);
		}
		compile_options = [MTLCompileOptions new];
		/* vertex shaders: no fast math. The GLSL is highp, and the compiler
		mustn't reorder its arithmetic; invariance keeps a position computed in
		two passes identical, as GLSL's invariant gl_Position does */
		if (@available(iOS 18.0, tvOS 18.0, visionOS 2.0, macOS 15.0, *))
			compile_options.mathMode = MTLMathModeSafe;
		else
			compile_options.fastMathEnabled = NO;
		compile_options.preserveInvariance = YES;
		/* pixel shaders: relaxed math, which may reassociate, contract into
		fused multiply-adds and divide by reciprocals, but keeps infinities and
		NaNs. The scene's pixel shaders are bound by ALU work, and under
		exact IEEE arithmetic they took about twice the GPU time of the same
		shaders under ANGLE, which compiles with fast math. No pixel shader
		writes depth, so positions and depth tests are untouched. Before iOS
		18 the only other choice is fast math, which also drops infinities and
		NaNs, so there pixel shaders keep the vertex shaders' options. */
		pixel_compile_options = [compile_options copy];
		/* (relaxed math needs GPU family Apple4, an A11, or a Mac: an A8 or A9
		keeps the vertex shaders' options) */
		if (@available(iOS 18.0, tvOS 18.0, visionOS 2.0, macOS 15.0, *))
		{
			/* HALO_METAL_PIXEL_MATH in the app's environment, or a file named
			metal-pixel-math in the data folder (as tools make stderr.log), names
			the mode for one run: safe, relaxed or fast. For comparing pictures
			and measuring; a GPU without relaxed math compiles relaxed as safe. */
			BOOL relaxed_available = metal_feature(METAL_FEATURE_RELAXED_MATH);
			char wanted[16] = "";
			const char *math = host_development_getenv("HALO_METAL_PIXEL_MATH");
			FILE *file = math ? NULL : fopen("metal-pixel-math", "r");

			if (math)
				snprintf(wanted, sizeof(wanted), "%s", math);
			else if (file)
			{
				if (fscanf(file, "%15s", wanted) != 1)
					wanted[0] = 0;
				fclose(file);
			}
			if (!strcmp(wanted, "fast"))
				pixel_compile_options.mathMode = MTLMathModeFast;
			else if (!strcmp(wanted, "safe"))
				pixel_compile_options.mathMode = MTLMathModeSafe;
			else if (relaxed_available)
				pixel_compile_options.mathMode = MTLMathModeRelaxed;
			/* An A8 (below family Apple3; the Apple TV HD) is bound by its GPU:
			fast math took b30 from 26 to 31 frames a second at a 540 render
			height there, and its frames differ from safe math's by one or two
			levels in under 7% of the pixels (three pixels of 518,400 by more),
			as they do on a Mac. An A9 or A10 keeps safe math until measured. */
			else if (metal_gate_family() < 3)
				pixel_compile_options.mathMode = MTLMathModeFast;
			if (wanted[0] || !relaxed_available)
				platform_log("Metal: pixel shaders compile with %s math%s",
					pixel_compile_options.mathMode == MTLMathModeFast ? "fast" :
					pixel_compile_options.mathMode == MTLMathModeRelaxed ? "relaxed" : "safe",
					relaxed_available ? "" : " (this GPU has no relaxed math)");
		}
		{
			static const uint8_t black[4] = { 0, 0, 0, 0xff };
			MTLTextureType types[4] = { MTLTextureType2D, MTLTextureType2D, MTLTextureType3D, MTLTextureTypeCube };
			int type, face;

			for (type = 0; type < 4; type++)
			{
				MTLTextureDescriptor *descriptor = [MTLTextureDescriptor new];

				descriptor.textureType = types[type];
				descriptor.pixelFormat = MTLPixelFormatBGRA8Unorm;
				descriptor.width = descriptor.height = descriptor.depth = 1;
				descriptor.storageMode = MTLStorageModeShared;
				empty_textures[type] = [device newTextureWithDescriptor:descriptor];
				for (face = 0; face < (types[type] == MTLTextureTypeCube ? 6 : 1); face++)
					[empty_textures[type] replaceRegion:MTLRegionMake3D(0, 0, 0, 1, 1, 1) mipmapLevel:0 slice:face
						withBytes:black bytesPerRow:4 bytesPerImage:4];
			}
		}
		empty_sampler = [device newSamplerStateWithDescriptor:[MTLSamplerDescriptor new]];
		empty_buffer = [device newBufferWithLength:64 options:MTLResourceStorageModeShared];
		visibility_buffer = [device newBufferWithLength:VISIBILITY_ENTRIES * sizeof(uint64_t)
			options:MTLResourceStorageModeShared];
		visibility.pending = [NSMutableData data];
		/* the class shows whether Metal's API validation wraps the device
		(MTLDebugDevice; tools/mac_run.py run --metal-validation) */
		platform_log("Metal on %s (%s)", device.name.UTF8String, NSStringFromClass([device class]).UTF8String);
		{
			/* what this GPU may do, resolved once (metal_gate.h) */
			char block[1024];

			metal_gate_describe(metal_gate(), block, sizeof(block));
			platform_log("%s", block);
			metal_gate_describe_features(metal_gate(), block, sizeof(block));
			platform_log("%s", block);
		}
		compressed_textures = astc_textures = NO;
		if (flags & GPU_INITIALIZE_COMPRESSED_TEXTURES)
		{
			char astc[16];

			host_config_string("debug.texture_astc", "auto", astc, sizeof(astc));
			/* (metal_gate.m answers no for BC before iOS and tvOS 16.4, which cannot ask) */
			compressed_textures = metal_feature(METAL_FEATURE_BC_TEXTURES);
			/* astc_policy.h: "auto" converts only without BC, behind VISR_ASTC_AUTOMATIC. */
			astc_textures = astc_policy_converts(astc, compressed_textures) &&
				metal_feature(METAL_FEATURE_ASTC_TEXTURES);
			/* Force the no-BC path on an Apple silicon Mac for screenshot comparisons. */
			if (!strcmp(astc, "force"))
				compressed_textures = NO;
			platform_log("Metal: compressed textures %s", compressed_textures ? "upload as BC1-3" :
				astc_textures ? "rewrite eligible DXT as ASTC 4x4" : "are decoded to BGRA8");
		}

		/* the upscaled textures' records: BC7 where the GPU has BC formats
		(not with debug.texture_astc = "force", which tests the no-BC path on
		a Mac), else ASTC 4x4 where it has ASTC (Apple2 and later; Macs from
		Apple silicon) */
		{
			char astc[16];
			BOOL bc = NO;

			host_config_string("debug.texture_astc", "auto", astc, sizeof(astc));
			bc = metal_feature(METAL_FEATURE_BC_TEXTURES) && strcmp(astc, "force");
			upscaled_format = bc ? GPU_FORMAT_BC7 : metal_feature(METAL_FEATURE_ASTC_TEXTURES) ?
				GPU_FORMAT_ASTC4X4 : 0;
			platform_log("Metal: upscaled textures' records are %s", upscaled_format == GPU_FORMAT_BC7 ? "BC7" :
				upscaled_format ? "ASTC 4x4" : "not drawable here");
		}

		/* the vertex shaders fetch their own attributes (nv2a_msl.c's
		fetch_attribute), BGRA8 as readily as RGBA8, so the front end needn't
		swizzle colored streams as it uploads them and can draw them from the
		mirror; debug.metal_vertex_bgra = false reports what GL does */
		capabilities->vertex_bgra = (flags & GPU_INITIALIZE_NO_VERTEX_BGRA) ? 0 : 1;
		/* indexed draws take the packet's base vertex (gpu_metal_draw), so the
		front end needn't rebase a draw's indices and can draw them from the
		mirror, on a GPU that has base vertex drawing: family Apple3 (an A9)
		and later, and every Mac. An A8 (the Apple TV HD, family Apple2)
		doesn't, and nor does a simulator that reports no such family;
		there, and with debug.metal_base_vertex = false, this reports what
		GL does. (vertex_bgra needs no such test: it is the shaders' own
		fetch, not a vertex descriptor's format.) */
		base_vertex_draws = !(flags & GPU_INITIALIZE_NO_BASE_VERTEX) &&
			metal_feature(METAL_FEATURE_BASE_VERTEX_DRAWS);
		if (!base_vertex_draws && !(flags & GPU_INITIALIZE_NO_BASE_VERTEX))
			platform_log("Metal: this GPU has no base vertex drawing (below family Apple3); indices are rebased per draw");
		capabilities->base_vertex = base_vertex_draws ? 1 : 0;
		/* the rest is what GL reports on Apple's OpenGL ES 3.0 (gpu_gl.c's
		gpu_gl_initialize), so the front end behaves as it does under GL */
		capabilities->triangle_fans = 1;
		capabilities->line_loops = 1;
		capabilities->sampler_lod_bias = 0;
#if HALO_FRAME_PACING && !TARGET_OS_SIMULATOR
		system_frames_start();
#endif
		visibility_counts = metal_feature(METAL_FEATURE_COUNTING_OCCLUSION);
		{
			/* debug.visibility_any_sample: the yes-or-no answer everywhere, to compare */
			if (host_config_boolean("debug.visibility_any_sample", 0))
				visibility_counts = NO;
		}
		capabilities->occlusion_mode = visibility_counts ? GPU_OCCLUSION_EXACT : GPU_OCCLUSION_ANY_SAMPLE;
		capabilities->s3tc = compressed_textures ? 1 : 0;
		capabilities->astc = astc_textures ? 1 : 0;
		capabilities->upscaled_format = upscaled_format;
		/* border colors stay inside the backend: the front end doesn't read
		border_clamp, and a GL run and a Metal run report the same line */
		border_colors = metal_feature(METAL_FEATURE_BORDER_COLOR);
		capabilities->border_clamp = 0;
		capabilities->ambient_occlusion = ssao_supported() ? 1 : 0;
		capabilities->soft_particles = soft_particles_supported() ? 1 : 0;
		/* 8192 on an A8 (the Apple TV HD), the one Apple GPU family below Apple3 that still runs; at most 16384,
		which is all the front end asks for, though Apple10 and later take 32768 */
		capabilities->max_texture_size = MIN(metal_limit(METAL_LIMIT_TEXTURE_2D_SIZE), 16384);
		/* multisampling's most samples a pixel, which every target format
		takes (display.anti_aliasing); 1 where the GPU cannot resolve depth
		and stencil, whatever counts its textures take */
		{
			uint32_t samples;

			capabilities->max_samples = 1;
			for (samples = metal_pass(METAL_PASS_MSAA) ? 8 : 1; samples >= 2; samples /= 2)
			{
				if ([device supportsTextureSampleCount:samples])
				{
					capabilities->max_samples = (uint8_t)samples;
					break;
				}
			}
			platform_log("Metal: multisampling up to %u samples a pixel", (unsigned)capabilities->max_samples);
		}
		capabilities->shader_language = GPU_SHADER_LANGUAGE_MSL;
		capabilities->shader_es = 0;
		capabilities->clip_y_flip = 0;
#if !TARGET_OS_VISION
		/* (not on visionOS: the theater screen, the UI's quad and the
		Compositor's presenters place and scale the HUD themselves) */
		capabilities->upscale = 1;
		capabilities->upscale_anti_alias = 1;
#endif
		capabilities->clip_z_remap = 0;
		GPU_CAPABILITIES_LOG(platform_log, capabilities);
	}
}

/* ---------- soft particle edges (display.soft_particles; d3d8_device.c's halo_soft_particles_prepare)

Before a view's transparent geometry the front end hands over its depth target: the pass ends, a compute pass turns
every pixel's reversed depth into its view distance (R32Float, the target's size), and until host_soft_depth_finish
every draw binds it as fragment texture 8, with the depth row p22, p32, 1 / fade distance and the texture's scale (1, or 2 at
half resolution: debug.soft_particle_scale) as fragment buffer 5. A pixel the
level did not draw (no stencil 0x10: an object, the sky) is stored as far away, so particles fade against the level
alone. The next
draw reopens the pass, its depth loaded, as after any pass break. */
static NSString *const soft_depth_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	DEPTH_VIEW_DISTANCE_MSL
	"kernel void soft_depth_linearize(depth2d<float, access::read> depth [[texture(0)]],\n"
	"\ttexture2d<float, access::write> distances [[texture(1)]], texture2d<uint, access::read> stencil [[texture(2)]],\n"
	"\tconstant float4 &p [[buffer(0)]], constant uint2 &size [[buffer(1)]], uint2 gid [[thread_position_in_grid]])\n"
	"{\n"
	"\tif (gid.x >= size.x || gid.y >= size.y || gid.x >= distances.get_width() || gid.y >= distances.get_height())\n"
	"\t\treturn;\n"
	"\tuint scale = uint(p.w);\n"
	"\tuint2 last = uint2(depth.get_width() - 1, depth.get_height() - 1);\n"
	"\tfloat nearest = 1.0e30;\n"
	"\tfor (uint y = 0; y < scale; y++)\n"
	"\t\tfor (uint x = 0; x < scale; x++)\n"
	"\t\t{\n"
	"\t\t\tuint2 c = min(gid * scale + uint2(x, y), last);\n"
	"\t\t\tif (!(stencil.read(c).r & " HALO_STENCIL_LEVEL_MSL "))\n"
	"\t\t\t{\n"
	"\t\t\t\tdistances.write(float4(1.0e30), gid);\n"
	"\t\t\t\treturn;\n"
	"\t\t\t}\n"
	"\t\t\tfloat stored = depth.read(c);\n"
	"\t\t\tnearest = min(nearest, depth_view_distance(stored, p.x, p.y));\n"
	"\t\t}\n"
	"\tdistances.write(float4(nearest), gid);\n"
	"}\n";

static BOOL soft_depth_program(void)
{
	NSError *error = nil;
	id<MTLLibrary> library;
	id<MTLFunction> function;

	/* every entry (the level warm-up, soft_depth_usable, the prepare) goes through here: off where the GPU faults */
	if (!soft_particles_supported())
		return NO;
	if (soft.tried)
		return !soft.failed;
	soft.tried = YES;
	soft.failed = YES;
	library = metal_compile_library(device, soft_depth_source, nil, "soft-particles", &error);
	function = library ? [library newFunctionWithName:@"soft_depth_linearize"] : nil;
	soft.linearize = function ? metal_compile_compute_pipeline(device, function, "soft-particles", &error) : nil;
	if (!soft.linearize)
	{
		platform_log("soft particles: the depth program failed: %s",
			error ? error.localizedDescription.UTF8String : "no function");
		return NO;
	}
	soft.failed = NO;
	return YES;
}

/* (the guest's host_soft_depth_prepare with no values: a level's warm-up, which compiles the program and leaves the
current view's soft-depth state alone) */
static uint32_t gpu_metal_soft_depth_warm(void)
{
	@autoreleasepool
	{
		return soft_depth_program();
	}
}

/* the depth target and values soft_depth_prepare can use: what it checks before it allocates anything, and what
soft_depth_ready answers */
static BOOL soft_depth_usable(MetalTexture *record, uint32_t count)
{
	return count >= 5 && record && record->texture && record->description.format == GPU_FORMAT_DEPTH_STENCIL &&
		!record->samples && !foveation_map(record) && (record->texture.usage & MTLTextureUsagePixelFormatView) &&
		soft_depth_program();
}

static uint32_t gpu_metal_soft_depth_ready(gpu_texture depth, const float *values, uint32_t count)
{
	(void)values;
	@autoreleasepool
	{
		return soft_depth_usable(texture_record(depth), count);
	}
}

static uint32_t gpu_metal_soft_depth_prepare(gpu_texture depth, const float *values, uint32_t count)
{
	@autoreleasepool
	{
		MetalTexture *record = texture_record(depth);
		id<MTLComputeCommandEncoder> compute;
		MTLTextureDescriptor *descriptor;
		float depth_p22, depth_p32;
		unsigned long width, height, soft_scale;
		NSUInteger content_width, content_height;

		soft.active = NO;
		if (!soft_depth_usable(record, count))
			return 0;
		/* the level's stencil mark, shared with SSAO */
		soft.stencil_view = level_stencil_view(record->texture);
		if (!soft.stencil_view)
			return 0;
		/* debug.soft_particle_scale: 2 keeps the distances at half resolution, the nearest level surface of each 2x2
		block, or far away when any of its pixels is not the level, so an object's edge never fades a glow drawn over
		it (the particles' shader reads them at half its coordinates); 1 full resolution */
		soft_scale = count >= 6 && values[5] >= 2.0f ? 2 : 1;
		width = (record->texture.width + soft_scale - 1) / soft_scale;
		height = (record->texture.height + soft_scale - 1) / soft_scale;
		if (!soft.distances || soft.distances.width != width || soft.distances.height != height)
		{
			descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR32Float width:width
				height:height mipmapped:NO];
			descriptor.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
			descriptor.storageMode = MTLStorageModePrivate;
			soft.distances = [device newTextureWithDescriptor:descriptor];
			soft.distances.label = @"soft particle distances";
		}
		if (!soft.distances)
			return 0;
		/* the depth row the depth was made with: the projection's own, when given (depth_decode.h) */
		depth_row_from_view(values[0], values[1], values[2], values[3], &depth_p22, &depth_p32);
		soft.parameters[0] = depth_p22;
		soft.parameters[1] = depth_p32;
		soft.parameters[2] = values[4] > 0.0f ? 1.0f / values[4] : 1.0e6f;
		soft.parameters[3] = (float)soft_scale;
		/* a pooled depth target: the texture keeps the allocation's size, and only the scene inside it is computed */
		texture_content(record, record->texture, &content_width, &content_height);
		width = (content_width + soft_scale - 1) / soft_scale;
		height = (content_height + soft_scale - 1) / soft_scale;
		pass_end();
		if (pass_log)
			[pass_log appendFormat:@"\n  soft particle distances: %lux%lu", width, height];
		compute = [command_buffer() computeCommandEncoder];
		compute.label = @"soft particle distances";
		[compute setComputePipelineState:soft.linearize];
		[compute setTexture:record->texture atIndex:0];
		[compute setTexture:soft.distances atIndex:1];
		[compute setTexture:soft.stencil_view atIndex:2];
		[compute setBytes:soft.parameters length:sizeof(soft.parameters) atIndex:0];
		{
			/* the scene's part of the target: whole threadgroups run past it, and those threads write nothing */
			uint32_t size[2] = { (uint32_t)width, (uint32_t)height };

			[compute setBytes:size length:sizeof(size) atIndex:1];
		}
		metal_dispatch_grid(compute, MTLSizeMake(width, height, 1), MTLSizeMake(16, 16, 1));
		[compute endEncoding];
		soft.active = YES;
		return 1;
	}
}

static void gpu_metal_soft_depth_finish(void)
{
	soft.active = NO;
}

/* ---------- flashlight shadow maps (display.flashlight_shadows; d3d8_device.c's halo_light_map_key)

The map is a depth target the game drew this frame's casters into; the light draws that follow and whose shader
reads it (nv2a_psh.c's light map block) get it and its values. A count of 0 ends it. */
static void gpu_metal_light_map_bind(gpu_texture map, const float *values, uint32_t count)
{
	MetalTexture *record = map ? texture_record(map) : nil;

	if (!count || !values || !record || !record->texture)
	{
		light_map.active = NO;
		light_map.texture = nil;
		return;
	}
	memset(light_map.values, 0, sizeof(light_map.values));
	memcpy(light_map.values, values, (count < GPU_METAL_LIGHT_MAP_FLOATS ? count : GPU_METAL_LIGHT_MAP_FLOATS) *
		sizeof(float));
	light_map.texture = record->texture;
	light_map.active = YES;
}

#define GPU_METAL_FUNCTION(type, name, parameters, arguments) .name = gpu_metal_##name,
#define GPU_METAL_PROCEDURE(name, parameters, arguments) .name = gpu_metal_##name,
const struct gpu_backend gpu_backend_metal = { GPU_BACKEND_FUNCTIONS(GPU_METAL_FUNCTION, GPU_METAL_PROCEDURE) };

/* The drawable the game's picture is fit into, which the game's view shows stretched to its bounds: the game's layer
   (the companion mirror draws into it too), read where the presenter reads it. 0x0 when there is none yet. Every
   pointer source (touches, the mouse, scripted taps) maps through this one. */
void host_picture_drawable(float *width, float *height) {
    CAMetalLayer *layer = (__bridge CAMetalLayer *)host_sdl_metal_layer();
    CGSize drawable = [layer isKindOfClass:CAMetalLayer.class] ? layer.drawableSize : CGSizeZero;
    *width = (float)drawable.width;
    *height = (float)drawable.height;
}
