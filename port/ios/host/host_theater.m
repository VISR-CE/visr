/* Theater mode (display.immersive, visionOS 26 and later): the game's
picture on a screen standing in the room, drawn into an immersive space's
Compositor Services layer (Theater.swift opens it). The game renders as it does
in the window; gpu_present hands the finished picture here instead of to the
window's drawable. Each eye sees the screen through its own pose and
projection, so the room reads in stereo while the picture is flat; the screen
is fixed in the room (ARKit's device anchor), placed in front of the player
where they first look when the space opens. Without a device anchor (the
simulator) the screen follows the head. The Compositor's frame is shared with
head-tracked stereo (host_stereo.m), which opens it at the game's frame begin
to read the eyes' poses and presents it full view. */
#import <ARKit/ARKit.h>
#import <CompositorServices/CompositorServices.h>
#import <Metal/Metal.h>
#import <UIKit/UIKit.h>
#include <simd/simd.h>
#include <SDL3/SDL.h>
#include "host_config.h"
#include "host_theater.h"
#include "host_scene_role.h"
#include "host_launch_gate.h"
#include "host_lifecycle_state.h"
#include "host_foveation_scale.h"
#include "host_stereo.h"
#include "host_stereo_entry.h"
#include "host.h"
#include "ios_host.h"
#include "host_auto_pause.h"
#include "host_main_thread.h"
#include "host_game_thread.h"
#include "host_renderer_latch.h"
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>
#include <pthread.h>
#include <os/lock.h>
#include "metal_compile_calls.h"
#include "presenter_prepare.h"
#include "host_development_env.h"

/* about what the Vision Pro's displays resolve at the center of the view: a
picture with more pixels per degree than this is wasted work (MetalFX's cost
grows with its output) */
#define PIXELS_PER_DEGREE 40.0
/* the screen's shape: the game's widescreen layout */
#define SCREEN_ASPECT (16.0 / 9.0)

/* config.toml's display.theater_*: the screen's angle across, in degrees, and
its distance and width in meters; whether it stands in the dark */
static double screen_degrees = 60.0;
static float screen_distance = 4.0f, screen_width = 4.6f;
static int environment_dark;

static cp_layer_renderer_t layer_renderer;
/* whether a layer renderer is set: the thread that runs the Compositor loop writes it with layer_renderer, and the
main thread's work (the ornament button, the launch gate) and the chord read it instead of the pointer */
static _Atomic int renderer_open;
/* the thread that runs the Compositor loop (set at its first frame begin): the game thread, or the main thread
with debug.game_thread off. Frames are ended on it only */
static pthread_t loop_thread;
static _Atomic int loop_thread_known;
static int on_loop_thread(void)
{
	return atomic_load(&loop_thread_known) && pthread_equal(loop_thread, pthread_self());
}
static ar_session_t session;
static ar_world_tracking_provider_t world_tracking;
static BOOL screen_placed;
static simd_float4x4 origin_from_screen;
static id<MTLRenderPipelineState> pipeline, hud_pipeline, fade_pipeline;
static MTLPixelFormat pipeline_color, pipeline_depth;
static id<MTLDepthStencilState> depth_state, depth_fade;
static id<MTLSamplerState> sampler;
static unsigned long theater_frames;
/* stereo frames on the screen since the space opened (the once-only log) */
static unsigned long screen_presents;

/* The Compositor's frame, open from host_theater_frame_begin (at the game's
frame begin in head-tracked stereo, host_stereo.m; else at the present) to
host_theater_frame_end after the present, with each drawable's device anchor
queried at its presentation time */
#define MAXIMUM_DRAWABLES 4
static cp_frame_t open_frame;
static size_t open_count;
static cp_drawable_t open_drawables[MAXIMUM_DRAWABLES];
static simd_float4x4 open_origin_from_device[MAXIMUM_DRAWABLES];
static BOOL open_anchored[MAXIMUM_DRAWABLES];

/* for stereo's frame times (gpu_metal.m): the seconds spent waiting for
the Compositor's frames since the last take, and the open frame's
presentation time */
static CFTimeInterval frame_waited;
/* whether the latest of those waits began a frame at the game's frame begin (fresh), inside its render span */
static int frame_waited_in_render;
static CFTimeInterval open_presentation;
/* when the Compositor wants the open frame submitted by (CACurrentMediaTime's clock) */
static CFTimeInterval open_deadline;
/* host_theater_set_frame_repeat's count until the next frame opens; -1 for none */
static _Atomic int repeat_pending = -1;
/* the next count applied is the space opening's (its log line says so by leaving out "live") */
static _Atomic int repeat_opening;
static void frame_repeat_apply(void);
/* when the open frame's wait ended and it opened, which is when its poses are read (the same clock): measured,
not the predicted optimal input time, so a frame opened late shows in the lead */
static CFTimeInterval open_input;

/* presents a drawable with nothing drawn into it */
static void drawable_present_blank(id<MTLCommandQueue> queue, cp_drawable_t drawable)
{
	id<MTLCommandBuffer> commands = [queue commandBuffer];

	for (size_t texture = 0; texture < cp_drawable_get_texture_count(drawable); texture++)
	{
		MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
		id<MTLTexture> color = cp_drawable_get_color_texture(drawable, texture);
		id<MTLTexture> depth = cp_drawable_get_depth_texture(drawable, texture);

		pass.colorAttachments[0].texture = color;
		pass.colorAttachments[0].loadAction = MTLLoadActionClear;
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 0.0);
		pass.depthAttachment.texture = depth;
		pass.depthAttachment.loadAction = MTLLoadActionClear;
		pass.depthAttachment.storeAction = MTLStoreActionStore;
		pass.depthAttachment.clearDepth = 0.0;
		if (depth.pixelFormat == MTLPixelFormatDepth32Float_Stencil8)
		{
			pass.stencilAttachment.texture = depth;
			pass.stencilAttachment.loadAction = MTLLoadActionClear;
			pass.stencilAttachment.storeAction = MTLStoreActionDontCare;
		}
		/* (a layered drawable's views are its slices) */
		if (color.textureType == MTLTextureType2DArray)
			pass.renderTargetArrayLength = color.arrayLength;
		[[commands renderCommandEncoderWithDescriptor:pass] endEncoding];
	}
	cp_drawable_encode_present(drawable, commands);
	[commands commit];
}

/* Every way the open frame is given up comes here, because the Compositor allows only two. It has three frames, and
taking one that was never ended aborts the app; so does ending one with a drawable that was never presented. So a frame
given up early has its drawables presented blank and is ended. Only a frame of a closed space is left as it is: its
renderer is never asked for a frame again. */
static void frame_finish(void)
{
	static atomic_int waits_logged;
	static id<MTLCommandQueue> blank_queue;

	if (!open_frame)
		return;
	int closed = !layer_renderer || cp_layer_renderer_get_state(layer_renderer) == cp_layer_renderer_state_invalidated;
	int unpresented = 0;
	for (size_t index = 0; index < open_count; index++)
	{
		if (cp_drawable_get_state(open_drawables[index]) == cp_drawable_state_presenting)
			continue;
		unpresented = 1;
		if (closed)
			break;
		if (!blank_queue)
			blank_queue = [cp_layer_renderer_get_device(layer_renderer) newCommandQueue];
		drawable_present_blank(blank_queue, open_drawables[index]);
	}
	if (!closed || !unpresented)
		cp_frame_end_submission(open_frame);
	/* (the frame was host_main_thread.h's no-wait zone on this thread; a wait made on main inside one is logged once) */
	host_main_wait_allow_in(HOST_MAIN_WAIT_OPEN_FRAME);
	open_frame = NULL;
	open_count = 0;
	if (host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) && !atomic_exchange(&waits_logged, 1))
		host_logf(HOST_LOG_ERROR, "theater: host_main_sync inside an open frame (%lu so far): the wait on the main "
			"thread adds to the frame's latency", host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME));
}

/* the layer's nearest allowed near plane (Theater.swift), 0 until it says */
/* (the main thread writes it, the loop thread reads it) */
static _Atomic float minimum_near;

void host_theater_set_minimum_near(float meters)
{
	atomic_store(&minimum_near, meters);
	host_logf(HOST_LOG_INFO, "theater: the nearest near plane the layer allows is %.3f m", meters);
}

float host_theater_minimum_near(void)
{
	float near = atomic_load(&minimum_near);

	return near > 0.0f ? near : 0.1f;
}

void host_theater_log_c(const char *message)
{
	host_logf(HOST_LOG_INFO, "%s", message);
}

/* Foveation (display.foveation, HEAD mode): what Theater.swift's
makeConfiguration chose for the layer, and the quality the layer renderer
is set to when it attaches */
static _Atomic int foveation_enabled;
static _Atomic float foveation_quality, foveation_default;
/* the loop thread's copies, which the getter hands out; the main thread writes the _new ones under the lock and the
renderer's adoption copies them, so a reopening never changes what a running renderer's frames read */
static char foveation_layout[16], foveation_offered[64];
static char foveation_layout_new[16], foveation_offered_new[64];
static pthread_mutex_t foveation_lock = PTHREAD_MUTEX_INITIALIZER;
/* the layer's state as last logged with foveation on: a layer that never
reaches running is the sign the configuration was rejected */
static int logged_state = -1;

int host_theater_foveation(void)
{
	if (!host_config_boolean("display.foveation", 1))
		return 0;
	/* (as the space opens: the mode the player asked for, Enter VR's too) */
	return host_stereo_mode_requested() == HALO_STEREO_HEAD;
}

float host_theater_render_quality(void)
{
	double quality = host_config_real("display.render_quality", 0.6);

	return !(quality > 0.0) ? 0.0f : quality > 1.0 ? 1.0f : (float)quality;
}

/* A negative value queries the requested target, which the layer may still be approaching. */
static float runtime_quality = -1.0f;
float host_theater_runtime_quality(float quality)
{
	static int unavailable_logged;
	if (quality < 0.0f)
		return runtime_quality >= 0.0f ? runtime_quality : host_theater_render_quality();
	if (layer_renderer && foveation_enabled)
	{
		if (@available(visionOS 26.0, *))
		{
			runtime_quality = fminf(foveation_quality, fmaxf(0.0f, quality));
			cp_layer_renderer_set_render_quality(layer_renderer, runtime_quality);
			host_logf(HOST_LOG_INFO, "theater: runtime render quality set to %.3f; layer reports %.3f (maximum %.3f)",
				runtime_quality, cp_layer_renderer_get_render_quality(layer_renderer), foveation_quality);
			return runtime_quality;
		}
	}
	if (!unavailable_logged++)
		host_logf(HOST_LOG_INFO, "theater: runtime render quality is unavailable without a foveated layer");
	return host_theater_runtime_quality(-1.0f);
}

static const char *layout_name(int layout)
{
	return layout == cp_layer_renderer_layout_dedicated ? "dedicated" :
		layout == cp_layer_renderer_layout_shared ? "shared" :
		layout == cp_layer_renderer_layout_layered ? "layered" : "unknown";
}

void host_theater_set_foveation(int enabled, int supported, int layout, float quality, float default_quality,
	const char *offered)
{
	foveation_enabled = enabled;
	foveation_quality = quality;
	foveation_default = default_quality;
	pthread_mutex_lock(&foveation_lock);
	snprintf(foveation_layout_new, sizeof(foveation_layout_new), "%s", layout_name(layout));
	snprintf(foveation_offered_new, sizeof(foveation_offered_new), "%s", offered ? offered : "");
	pthread_mutex_unlock(&foveation_lock);
	if (enabled)
		host_logf(HOST_LOG_INFO, "theater: foveation on at a maximum render quality of %.2f (the device's default "
			"%.2f), layout %s (offered with foveation: %s)", quality, default_quality, layout_name(layout),
			offered ? offered : "");
	else if (!supported)
		host_logf(HOST_LOG_INFO, "theater: display.foveation is on, but the layer doesn't support foveation; "
			"it stays off");
	else
		host_logf(HOST_LOG_INFO, "theater: display.foveation is on, but foveation offers neither the dedicated "
			"nor the layered layout (offered: %s); it stays off", offered ? offered : "");
}

int host_theater_foveation_state(float *quality, float *runtime, float *default_quality, const char **layout,
	const char **offered)
{
	if (!foveation_enabled || !layer_renderer)
		return 0;
	if (quality)
		*quality = foveation_quality;
	if (runtime)
	{
		*runtime = -1.0f;
		if (@available(visionOS 26.0, *))
			*runtime = cp_layer_renderer_get_render_quality(layer_renderer);
	}
	if (default_quality)
		*default_quality = foveation_default;
	if (layout)
		*layout = foveation_layout;
	if (offered)
		*offered = foveation_offered;
	return 1;
}

static const char *state_name(cp_layer_renderer_state state)
{
	return state == cp_layer_renderer_state_paused ? "paused" :
		state == cp_layer_renderer_state_running ? "running" :
		state == cp_layer_renderer_state_invalidated ? "invalidated" : "unknown";
}

/* with foveation on, each change of the layer's state */
static void foveation_state_logged(void)
{
	if (!foveation_enabled || !layer_renderer)
		return;
	cp_layer_renderer_state state = cp_layer_renderer_get_state(layer_renderer);
	if ((int)state == logged_state)
		return;
	logged_state = (int)state;
	if (@available(visionOS 26.0, *))
		host_logf(HOST_LOG_INFO, "theater: with foveation, the layer is %s (render quality %.3f)", state_name(state),
			cp_layer_renderer_get_render_quality(layer_renderer));
}

id<MTLRasterizationRateMap> host_theater_view_rate_map(cp_drawable_t drawable, cp_view_texture_map_t map)
{
	size_t count = cp_drawable_get_rasterization_rate_map_count(drawable);
	size_t texture = cp_view_texture_map_get_texture_index(map);

	if (count == 0)
		return nil;
	return cp_drawable_get_rasterization_rate_map(drawable, texture < count ? texture : 0);
}

/* hides or shows the game's window (SDL's), which would stand in front of
the screen while the space is open: its frames go to the screen meanwhile.
An alert or share sheet's window (host_share.m) is left as it is: the space
can open while one is up, waiting for the player, and one put away stays
hidden. Shown again, the game's window becomes the key window unless an
alert or sheet is still up: one put away while it was hidden could not give
it back (host_dismiss_window), and without a key window a keyboard's keys
go nowhere */
static void window_hidden(BOOL hidden)
{
	host_main_async(^{
		BOOL present_up = NO;
		UIWindow *game = (__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(host_sdl_window()),
			SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER, NULL);

		for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
		{
			if (![scene isKindOfClass:UIWindowScene.class])
				continue;
			for (UIWindow *window in ((UIWindowScene *)scene).windows)
			{
				if (!host_is_present_window(window))
					window.hidden = hidden;
				else if (!window.hidden)
					present_up = YES;
			}
		}
		if (!hidden && !present_up && game && !game.isKeyWindow)
			[game makeKeyWindow];
	});
}

void host_theater_load_settings(void)
{
	char environment[32];

	screen_degrees = host_config_real("display.theater_width", 60.0);
	if (screen_degrees < 20.0)
		screen_degrees = 20.0;
	if (screen_degrees > 100.0)
		screen_degrees = 100.0;
	screen_distance = (float)host_config_real("display.theater_distance", 4.0);
	if (screen_distance < 1.0f)
		screen_distance = 1.0f;
	screen_width = 2.0f * screen_distance * tanf((float)(screen_degrees * M_PI / 360.0));
	host_config_string("display.theater_environment", "passthrough", environment, sizeof(environment));
	environment_dark = !strcmp(environment, "dark");
	host_logf(HOST_LOG_INFO, "theater: a %.0f-degree screen (%.1f m wide) %.1f m away, %s around it",
		screen_degrees, screen_width, screen_distance, environment_dark ? "dark" : "the room");
}

int host_theater_dark(void)
{
	return environment_dark;
}

void host_theater_picture_size(int *width, int *height)
{
	*width = (int)lround(screen_degrees * PIXELS_PER_DEGREE) & ~1;
	*height = (int)lround(*width / SCREEN_ASPECT) & ~1;
}

/* Entering and leaving VR while the game runs. While the space is closed,
an ornament below the game's window holds an Enter VR button
(Theater.swift's host_theater_ornament); the window's bar is hidden while
the space is open. The Digital Crown closes the space, as the system does
for any immersive space, and the first time a player enters VR a hint in
the space says so (host_stereo_hint_arm). Back and Start held together on
a controller switch either way (host_theater_chord). Entering from the
button or the chord is head-tracked stereo unless display.stereo names
another mode (halo_stereo_mode_entered); leaving returns the game to its
window in display.stereo's mode. display.immersive only says whether the
game starts in the space, and nothing here writes a setting. Without
visionOS 26 there is no space, and no button. */

/* the game's window: SDL's, in SDL's window scene */
static UIWindow *game_window(void)
{
	for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
	{
		if (![scene isKindOfClass:UIWindowScene.class] ||
			![NSStringFromClass([(NSObject *)scene.delegate class]) isEqualToString:@"SDLUIKitSceneDelegate"])
			continue;
		for (UIWindow *window in ((UIWindowScene *)scene).windows)
			if (window.rootViewController)
				return window;
	}
	return nil;
}

static BOOL ornament_shown;
/* the space was asked to open and hasn't attached (or failed) yet: set on the main thread, cleared where the
renderer is taken up */
static _Atomic int space_opening;
/* the opening came from Enter VR: the stereo mode is entered, and is entered again if the space attaches after
its opening was given up (space_open) */
static _Atomic int opening_enters;
/* host_theater_launch_settled: the first level is ready. Until then the guest
may hold the main thread for seconds (a map's first load), and with the space
open and the window put away visionOS kills the app for an unresponsive
scene; the space's opening and the window's parking wait for it in this gate
(host_launch_gate.h), touched only on the main thread */
static struct host_launch_gate launch_gate;
/* a waiting opening came from Enter VR, which marks the stereo mode entered
when the opening goes ahead */
static BOOL launch_enter_waiting;
static struct host_stereo_chord chord;

/* SDL's UIWindow for the game, whatever scene holds it (none while parked) */
static UIWindow *sdl_window(void)
{
	SDL_Window *window = host_sdl_window();

	return window ? (__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),
		SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER, NULL) : nil;
}

/* the window's Enter VR ornament, shown while the game is in its window */
static void enter_ornament_shown(BOOL shown)
{
	host_main_async(^{
		if (@available(visionOS 26.0, *))
		{
			UIViewController *controller = sdl_window().rootViewController;

			if (!controller || shown == ornament_shown)
				return;
			host_theater_ornament((__bridge void *)controller, shown);
			ornament_shown = shown;
		}
	});
}

/* While VR is open the game's window is dismissed, as visionOS apps put
their windows away in a full space: a hidden UIWindow still leaves its
scene's window bar floating in the space, and UIKit has no way to hide it.
SDL's UIWindow is kept (parked_window) and its scene closed; host_main.m's
disconnect observer doesn't quit for it (host_theater_window_parked). When
the space closes, a new window scene is requested; SDL's delegate connects
it (its second start of the game is ignored, host_main.m), and the parked
UIWindow moves into it at its old size, with SDL's launch window hidden. */
static UIWindow *parked_window;
static CGSize parked_size;
static BOOL window_restoring;
/* how long a request for the window's scene may go unanswered, and the wait that counts (main thread only) */
#define WINDOW_ANSWER_SECONDS 5.0
static unsigned window_wait;
/* the same for the space's opening, in ticks of answer_wait, whose clock is the time the app is active */
#define ANSWER_TICK_SECONDS 0.5
#define SPACE_ANSWER_TICKS 20
static unsigned opening_wait;
static id scene_connect_observer;

int host_theater_window_parked(void)
{
	return parked_window != nil;
}

/* The headset off. The immersive space's layer pauses then while no scene changes state, so the game would play on
unseen (host_lifecycle_state.h). layer_renderer belongs to the game's thread; the main thread, which decides the hold,
reads this second reference. */
static os_unfair_lock layer_seen_lock = OS_UNFAIR_LOCK_INIT;
static cp_layer_renderer_t layer_seen;
/* whether the paused layer may hold the game: not a network game, which goes on for the others. The game's thread
writes it, since only that one may ask the network game. */
static _Atomic int layer_pause_holds;

/* the one way layer_renderer changes */
static void layer_renderer_set(cp_layer_renderer_t renderer)
{
	layer_renderer = renderer;
	os_unfair_lock_lock(&layer_seen_lock);
	layer_seen = renderer;
	os_unfair_lock_unlock(&layer_seen_lock);
}

int host_theater_layer_state(void)
{
	os_unfair_lock_lock(&layer_seen_lock);
	cp_layer_renderer_t renderer = layer_seen;
	os_unfair_lock_unlock(&layer_seen_lock);

	/* (with the window still there, its own scene says whether the player sees the game) */
	if (!renderer || !host_theater_window_parked())
		return HOST_LIFECYCLE_LAYER_NONE;
	if (cp_layer_renderer_get_state(renderer) != cp_layer_renderer_state_paused)
		return HOST_LIFECYCLE_LAYER_LIVE;
	return atomic_load(&layer_pause_holds) ? HOST_LIFECYCLE_LAYER_PAUSED : HOST_LIFECYCLE_LAYER_NONE;
}

/* as the game last said, before its latest frame (host_stereo_network_game) */
static _Atomic int in_network_game;

void host_theater_network_game(int in_one)
{
	atomic_store(&in_network_game, in_one != 0);
}

/* (the game's thread) the layer's pause was told to the gate and not yet taken back */
static int layer_away;

/* the game's thread, each frame the open layer doesn't run */
static void layer_pause_tell(void)
{
	static CFTimeInterval told;
	CFTimeInterval now = CACurrentMediaTime();

	if (cp_layer_renderer_get_state(layer_renderer) != cp_layer_renderer_state_paused ||
		now - told < HOST_LIFECYCLE_LAYER_RECHECK_MS / 1000.0)
		return;
	told = now;
	atomic_store(&layer_pause_holds, !atomic_load(&in_network_game));
	/* the headset came off, or the system took the room: a local game is paused when it is back,
	   and one that cannot pause yet is paused by its first frame that can while the layer is still paused */
	layer_away = 1;
	host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_LAYER);
	host_lifecycle_layer_paused();
}

/* the game's thread, a frame the layer runs: one branch, nothing else, while the player is there */
static inline void layer_pause_over(void)
{
	if (!layer_away)
		return;
	layer_away = 0;
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_LAYER);
}

static void window_adopt(UIWindowScene *scene)
{
	UIWindow *window = parked_window;

	if (!window)
		return;
	parked_window = nil;
	window_restoring = NO;
	for (UIWindow *other in scene.windows)
		if (other != window)
			other.hidden = YES;
	window.windowScene = scene;
	window.hidden = NO;
	[window makeKeyAndVisible];
	if (@available(visionOS 26.0, *))
		if (parked_size.width > 0.0 && parked_size.height > 0.0)
			[scene requestGeometryUpdateWithPreferences:[[UIWindowSceneGeometryPreferencesVision alloc]
				initWithSize:parked_size] errorHandler:nil];
	host_logf(HOST_LOG_INFO, "theater: the game's window is back in a new window scene (%.0fx%.0f)",
		parked_size.width, parked_size.height);
	/* (ornaments set while the window had no scene don't come with it) */
	if (@available(visionOS 26.0, *))
	{
		host_theater_ornament((__bridge void *)window.rootViewController, 0);
		ornament_shown = NO;
		enter_ornament_shown(YES);
	}
	host_extra_scene_restore_watch();
}

/* the one gate for what must wait for host_theater_launch_settled: YES (the
caller returns) and the action marked pending while the launch is unsettled.
Main thread only, as the gate is */
static BOOL launch_unsettled_defer(unsigned action, const char *what)
{
	BOOL waiting = host_launch_gate_pending(&launch_gate, action);

	if (!host_launch_gate_defer(&launch_gate, action))
		return NO;
	if (!waiting)
		host_logf(HOST_LOG_INFO, "theater: %s waits for the first level to be ready", what);
	return YES;
}

/* The theater's UIKit work below runs on the main thread and nothing waits for it: host_main_async runs it at once
when the caller is the main thread (the game on main, as it always ran), and queues it when the caller is the game
thread, which may hold a Compositor frame open and must not wait for UIKit inside one. */
static void scenes_close(BOOL (*which)(UIScene *), const char *what);

static BOOL scene_is_window(UIScene *scene)
{
	return [scene isKindOfClass:UIWindowScene.class] && !scene_is_space(scene);
}

/* a scene for the window that is put away, as window_unpark asks for. The controller's chord can open VR again before
it connects: the window then stays put away and the scene closes, or the game's window would sit in the space for as
long as VR is open. A later turn closes it (it is still connecting), and VR may have closed again by then */
static void window_scene_arrived(UIWindowScene *scene)
{
	if (!atomic_load(&renderer_open))
	{
		window_adopt(scene);
		return;
	}
	dispatch_async(dispatch_get_main_queue(), ^{
		if (!atomic_load(&renderer_open))
		{
			window_adopt(scene);
			return;
		}
		window_restoring = NO;
		scenes_close(scene_is_window, "the game's window scene, which came after VR opened again");
		host_extra_scene_restore_watch();
	});
}

/* While the window is put away, every window scene that connects is dealt with here, whether or not one is awaited:
the system can grant a request it refused or left unanswered before, and nobody else would close that scene over VR */
static void window_scene_watch(void)
{
	if (scene_connect_observer)
		return;
	scene_connect_observer = [NSNotificationCenter.defaultCenter addObserverForName:UISceneWillConnectNotification
		object:nil queue:nil usingBlock:^(NSNotification *notification) {
			UIScene *scene = notification.object;

			if (parked_window && scene_is_window(scene))
				window_scene_arrived((UIWindowScene *)scene);
		}];
}

static void window_park(void)
{
	host_main_async(^{
		if (launch_unsettled_defer(HOST_LAUNCH_PARK, "putting the game's window away"))
			return;
		window_hidden(YES);
		UIWindow *window = sdl_window();
		UIWindowScene *scene = window.windowScene;

		/* its scene closes next, or is closed already, and is never active again: that is not the player leaving
		(host_auto_pause.h) */
		host_lifecycle_scene_inactive(1);
		if (parked_window || !window || !scene)
			return;
		parked_window = window;
		parked_size = scene.coordinateSpace.bounds.size;
		host_logf(HOST_LOG_INFO, "theater: putting the game's window away while VR is open (%.0fx%.0f)",
			parked_size.width, parked_size.height);
		[UIApplication.sharedApplication requestSceneSessionDestruction:scene.session options:nil
			errorHandler:^(NSError *error) {
				host_logf(HOST_LOG_WARN, "theater: the game's window didn't close: " HOST_LOG_FAILURE,
					HOST_LOG_FAILURE_OF(error));
			}];
		window_scene_watch();
		host_extra_scene_restore_watch();
	});
}

/* the system may never answer a request for a scene: `over` runs once `ticks` have passed with the app active, unless
`counter` has moved on, which each new wait on it does. Only active time counts: with the app suspended, behind a
system prompt or with the headset off nothing is answered. Main thread only */
static void answer_wait_tick(const unsigned *counter, unsigned wait, int left, void (^over)(void))
{
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(ANSWER_TICK_SECONDS * NSEC_PER_SEC)),
		dispatch_get_main_queue(), ^{
			int remaining = left - (UIApplication.sharedApplication.applicationState == UIApplicationStateActive);

			if (wait != *counter)
				return;
			if (remaining > 0)
				answer_wait_tick(counter, wait, remaining, over);
			else
				over();
		});
}
static void answer_wait(unsigned *counter, int ticks, void (^over)(void))
{
	answer_wait_tick(counter, ++*counter, ticks, over);
}

/* the player has VR, or is about to: the window isn't needed until it closes or fails to open, and both call
window_unpark again */
static BOOL vr_open_or_opening(void)
{
	return atomic_load(&renderer_open) || atomic_load(&space_opening);
}

/* no scene for the game's window, by the system's answer or for want of one */
static void window_refused(NSError *error)
{
	if (vr_open_or_opening())
	{
		window_restoring = NO;
		host_logf(HOST_LOG_WARN, "theater: no window scene for the game's window, but VR is open again: "
			HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
		return;
	}
	/* no window to come back to: as when the player closes the game's
	window (host_main.m), the game ends; it saves at checkpoints */
	host_logf(HOST_LOG_WARN, "theater: no window scene for the game's window, quitting: " HOST_LOG_FAILURE,
		HOST_LOG_FAILURE_OF(error));
	host_exit(0);
}

static void window_request(BOOL last);

/* the system may never answer a request, which would leave the player with neither VR nor a window: it is asked once
more, and then that counts as a refusal. While VR is open the request stays out (its scene may still come, and
window_scene_arrived closes it) and window_unpark starts a new wait. A wait that ends far too late means the app was
suspended, not that the system had its time to answer: it starts over */
static void window_wait_start(BOOL last)
{
	unsigned wait = ++window_wait;
	CFAbsoluteTime due = CFAbsoluteTimeGetCurrent() + WINDOW_ANSWER_SECONDS;

	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(WINDOW_ANSWER_SECONDS * NSEC_PER_SEC)),
		dispatch_get_main_queue(), ^{
			if (wait != window_wait || !window_restoring || vr_open_or_opening())
				return;
			if (CFAbsoluteTimeGetCurrent() > due + WINDOW_ANSWER_SECONDS)
				window_wait_start(last);
			else if (last)
				window_refused([NSError errorWithDomain:NSPOSIXErrorDomain code:ETIMEDOUT userInfo:nil]);
			else
				window_request(YES);
		});
}

static void window_request(BOOL last)
{
	unsigned wait;

	host_logf(HOST_LOG_INFO, "theater: asking for a window scene for the game's window%s", last ? " once more" : "");
	window_wait_start(last);
	wait = window_wait;
	[UIApplication.sharedApplication requestSceneSessionActivation:nil userActivity:nil options:nil
		errorHandler:^(NSError *error) {
			host_main_async(^{
				/* (an answer to an earlier request, or one that comes after the window is back, says nothing) */
				if (wait == window_wait && window_restoring)
					window_refused(error);
			});
		}];
}

static void window_unpark(void)
{
	host_main_async(^{
		if (!parked_window)
			return;
		if (window_restoring)
		{
			window_wait_start(NO);
			return;
		}
		window_restoring = YES;
		window_request(NO);
	});
}

/* the space did not open, by the system's answer or for want of one */
static void space_open_over(void)
{
	atomic_store(&space_opening, 0);
	host_stereo_set_entered(0);
	enter_ornament_shown(YES);
	/* (the window is still away when VR was opened again before it came back) */
	window_unpark();
}
/* the space attached, on whichever thread CompositorServices tells it */
static void space_attached(void)
{
	atomic_store(&space_opening, 0);
	/* (an opening that was given up took the stereo mode back, and has attached after all) */
	if (atomic_load(&renderer_open) && atomic_exchange(&opening_enters, 0))
		host_main_async(^{
			if (atomic_load(&renderer_open))
				host_stereo_set_entered(1);
		});
}

/* entering: Enter VR, which marks the stereo mode entered once the opening
goes ahead (a launch with display.immersive doesn't) */
static void space_open(BOOL entering)
{
	/* (Enter VR comes from the ornament button on the main thread and from the game's chord; UIKit's activation is
	the main thread's alone) */
	host_main_async(^{
		if (launch_unsettled_defer(HOST_LAUNCH_OPEN, "opening the immersive space"))
		{
			launch_enter_waiting |= entering;
			return;
		}
		if (entering)
		{
			host_stereo_set_entered(1);
			if (!atomic_load(&renderer_open))
				atomic_store(&opening_enters, 1);
		}
		if (atomic_load(&space_opening) || atomic_load(&renderer_open))
			return;
		atomic_store(&space_opening, 1);
		/* (an opening nobody answers would leave the player with neither VR nor the window, and Enter VR dead) */
		answer_wait(&opening_wait, SPACE_ANSWER_TICKS, ^{
			if (!atomic_load(&space_opening) || atomic_load(&renderer_open))
				return;
			host_logf(HOST_LOG_WARN, "theater: no answer to opening the immersive space; back to the window");
			space_open_over();
		});
		host_theater_open();
	});
}
void host_theater_open_failed(void)
{
	atomic_store(&opening_enters, 0);
	space_open_over();
}

static void scenes_close(BOOL (*which)(UIScene *), const char *what)
{
	host_main_async(^{
		for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
		{
			if (!which(scene))
				continue;
			host_logf(HOST_LOG_INFO, "theater: closing %s", what);
			[UIApplication.sharedApplication requestSceneSessionDestruction:scene.session options:nil errorHandler:^(NSError *error) {
				host_logf(HOST_LOG_WARN, "theater: %s didn't close: " HOST_LOG_FAILURE, what, HOST_LOG_FAILURE_OF(error));
			}];
		}
	});
}

void host_theater_close(void)
{
	host_logf(HOST_LOG_INFO, "theater: leaving VR");
	/* an opening or parking still waiting for the launch to settle is dropped */
	host_main_async(^{
		host_launch_gate_cancel(&launch_gate, HOST_LAUNCH_OPEN | HOST_LAUNCH_PARK);
		launch_enter_waiting = NO;
	});
	scenes_close(scene_is_space, "the immersive space");
}

void host_theater_launch_settled(void)
{
	/* always a later turn of the main queue, never inline: called on the main
	thread (the guest's, mid-frame) the waiting work must not run inside the
	frame that settled the launch */
	dispatch_async(dispatch_get_main_queue(), ^{
		unsigned run = host_launch_gate_settle(&launch_gate);
		BOOL entering = launch_enter_waiting;

		launch_enter_waiting = NO;
		if (!run)
			return;
		host_logf(HOST_LOG_INFO, "theater: the first level is ready; doing what waited for it");
		if (run & HOST_LAUNCH_OPEN)
			space_open(entering);
		/* a park waits for the space it makes room for */
		if ((run & HOST_LAUNCH_PARK) && atomic_load(&renderer_open))
			window_park();
	});
}

void host_theater_start(int open)
{
	host_theater_load_settings();
	enter_ornament_shown(YES);
	if (open)
		space_open(NO);
}

void host_theater_chord(int held)
{
	if (!host_stereo_chord_step(&chord, held, CACurrentMediaTime()))
		return;
	int open = atomic_load(&renderer_open);

	host_logf(HOST_LOG_INFO, "theater: Back and Start held: %s", open ? "leaving VR" : "entering VR");
	if (open)
		host_theater_close();
	else
		host_theater_enter();
}

/* debug.test_theater_reopen (host_sdl.c) */
void host_theater_test_toggle(void)
{
	if (atomic_load(&renderer_open))
	{
		host_logf(HOST_LOG_INFO, "debug.test_theater_reopen: leaving VR as the Digital Crown would");
		host_theater_close();
		return;
	}
	__block BOOL shown;
	host_main_sync(^{ shown=ornament_shown; });
	host_logf(HOST_LOG_INFO, "debug.test_theater_reopen: %s", shown ? "pressing Enter VR" :
		"no Enter VR button; entering anyway");
	host_theater_enter();
}

/* Both presenters' pipelines, built before a frame needs them (presenter_prepare.h): at launch for the formats the
app asks the layer for (host_theater_layer_formats), and when a space opens for the layer's own, which are the same
unless the system does not offer them. warm_device
is the game's, from the launch. */
static id<MTLDevice> warm_device;
static struct presenter_formats warm_formats;
static void presenters_warm(MTLPixelFormat color, MTLPixelFormat depth, int asker);

void host_theater_warm(id<MTLDevice> device)
{
	warm_device = device;
	warm_formats = presenter_formats_at_launch();
	presenters_warm((MTLPixelFormat)warm_formats.color, (MTLPixelFormat)warm_formats.depth, PRESENTER_BUILD_FOR_LAUNCH);
}

void host_theater_layer_formats(uint32_t *color, uint32_t *depth)
{
	*color = (uint32_t)PRESENTER_COLOR_FORMAT;
	*depth = (uint32_t)PRESENTER_DEPTH_FORMAT;
}

/* The CompositorLayer's content closure runs on the main thread. With the game thread it only publishes the
renderer, retained, and the loop thread takes it up at a frame boundary (host_theater_adopt_pending, from the event
poll and the game's own frame begin; host_theater_active when the old renderer is already invalid): the renderer,
the open frame, the presenters' pipelines, ARKit and the window's parking are the loop thread's. With the game on
main the renderer is taken up here, at once, as it always was. */
static host_renderer_latch pending_renderer;

static void host_theater_adopt(void *renderer);

void host_theater_attach(void *renderer)
{
	void *old;

	if (!host_game_thread_enabled() || !renderer)
	{
		host_theater_adopt(renderer);
		return;
	}
	old = host_renderer_latch_publish(&pending_renderer, (void *)CFRetain(renderer));
	if (old)
		CFRelease(old);
}

/* the loop thread's, between frames (never while a frame is open) */
void host_theater_adopt_pending(void)
{
	void *kept;

	if (!(kept = host_renderer_latch_take(&pending_renderer, open_frame != NULL)))
		return;
	host_theater_adopt(kept);
	CFRelease(kept);
}

static void host_theater_adopt(void *renderer)
{
#if TARGET_OS_VISION
	/* (before the layer renderer is set: no frame presents without it, so none reads the pipelines as a worker
	starts on them) */
	if (renderer && warm_device)
	{
		if (@available(visionOS 26.0, *))
		{
			cp_layer_renderer_configuration_t configuration =
				cp_layer_renderer_get_configuration((__bridge cp_layer_renderer_t)renderer);
			MTLPixelFormat color = cp_layer_renderer_configuration_get_color_format(configuration);
			MTLPixelFormat depth = cp_layer_renderer_configuration_get_depth_format(configuration);

			host_logf(HOST_LOG_INFO, "theater: the layer's formats are %lu and %lu%s", (unsigned long)color,
				(unsigned long)depth, presenter_formats_keep(&warm_formats, color, depth) ?
				", not the launch's: the presenters' pipelines build again" : ", the launch's");
			presenters_warm(color, depth, PRESENTER_BUILD_FOR_SPACE);
		}
	}
#endif
	layer_renderer_set((__bridge cp_layer_renderer_t)renderer);
	pthread_mutex_lock(&foveation_lock);
	memcpy(foveation_layout, foveation_layout_new, sizeof(foveation_layout));
	memcpy(foveation_offered, foveation_offered_new, sizeof(foveation_offered));
	pthread_mutex_unlock(&foveation_lock);
	atomic_store(&renderer_open, renderer != NULL);
	runtime_quality = -1.0f;
	screen_placed = NO;
	space_attached();
	enter_ornament_shown(NO);
	/* (hides the window too, once it goes ahead) */
	window_park();
	host_stereo_hint_arm();
	/* the once-only logs, theater's and stereo's, repeat for each opening */
	theater_frames = 0;
	screen_presents = 0;
	/* (only with a layer renderer, which the opening's count is applied to; otherwise the next knob press would log
	as the opening's) */
	if (renderer)
		atomic_store(&repeat_opening, 1);
	host_stereo_space_opened(renderer);
	host_logf(HOST_LOG_INFO, "theater: the immersive space is open");
	/* the render quality, after the configuration's maximum: the runtime
	value eases toward it. A quality the configuration rejected can't be
	caught in makeConfiguration; it shows as a layer that never reaches
	running (foveation_state_logged) */
	logged_state = -1;
	if (foveation_enabled)
	{
		if (@available(visionOS 26.0, *))
		{
			/* display.render_scale lowers the quality below the configuration's maximum
			(host_foveation_scale.h): the Compositor fixes the views' logical size */
			double scale = host_config_real("display.render_scale", 1.0);
			float quality = host_foveation_scaled_quality(foveation_quality, (float)scale);

			/* Session-only override; ordinary launches retain display.render_scale's mapping. */
			const char *ab_quality = host_development_getenv("HALO_AB_RENDER_QUALITY");
			if (ab_quality && *ab_quality)
				quality = fminf(foveation_quality, fmaxf(0.0f, strtof(ab_quality, NULL)));
			runtime_quality = quality;
			cp_layer_renderer_set_render_quality(layer_renderer, quality);
			host_logf(HOST_LOG_INFO, "theater: the render quality is set to %.3f (display.render_scale %.2f of the "
				"maximum %.3f); the layer is %s, its render "
				"quality %.3f for now", quality, scale, foveation_quality, state_name(cp_layer_renderer_get_state(layer_renderer)),
				cp_layer_renderer_get_render_quality(layer_renderer));
		}
		foveation_state_logged();
	}
	if (!session && ar_world_tracking_provider_is_supported())
	{
		ar_world_tracking_configuration_t configuration = ar_world_tracking_configuration_create();

		world_tracking = ar_world_tracking_provider_create(configuration);
		session = ar_session_create();
		ar_session_run(session, ar_data_providers_create_with_data_providers(world_tracking, nil));
	}
	else if (!session)
		host_logf(HOST_LOG_INFO, "theater: no world tracking here; the screen follows the head");
}

ar_session_t host_theater_session(void)
{
	return world_tracking ? session : nil;
}

void host_theater_session_run(ar_data_provider_t accessory_tracking)
{
	if (!session || !world_tracking)
		return;
	ar_session_run(session, accessory_tracking ?
		ar_data_providers_create_with_data_providers(world_tracking, accessory_tracking, nil) :
		ar_data_providers_create_with_data_providers(world_tracking, nil));
}

void host_theater_session_restart(void)
{
	if (!session || !world_tracking)
		return;
	ar_session_stop(session);
	world_tracking = ar_world_tracking_provider_create(ar_world_tracking_configuration_create());
	session = ar_session_create();
	ar_session_run(session, ar_data_providers_create_with_data_providers(world_tracking, nil));
	host_logf(HOST_LOG_INFO, "theater: ARKit's session started again");
}

int host_theater_active(void)
{
	if (!layer_renderer)
		return 0;
	if (cp_layer_renderer_get_state(layer_renderer) == cp_layer_renderer_state_invalidated)
	{
		/* a newer renderer is already waiting (the space was closed and opened again before this thread saw the
		close): the old one's close path would put the game back in its window and undo the new opening, so the
		new renderer is taken up in its place. No present is in flight here, which the presenters' build needs
		(below). Never with the game on main, where nothing is ever left waiting */
		void *kept = host_renderer_latch_take(&pending_renderer, 0);

		if (kept)
		{
			frame_finish();
			host_theater_adopt(kept);
			CFRelease(kept);
			return 1;
		}
		host_logf(HOST_LOG_INFO, "theater: the immersive space closed; back to the window");
		frame_finish();
		/* a layer that paused and then went away never runs the frame that says the player is back */
		layer_pause_over();
		/* Ordering the presenters depend on: with no layer here, no present is in flight when the space opens
		again, and host_theater_attach starts a worker that rewrites the pipelines' globals. presenter_prepare_ready
		and presenter_prepare_warm read `built` after loading the building mark without a lock
		(presenter_prepare.h), which is safe only while that holds. So the layer goes here, before any reattach,
		and must stay ordered before that worker can run. */
		layer_renderer_set(nil);
		atomic_store(&renderer_open, 0);
		window_hidden(NO);
		/* nothing tracks the room in the window: stop ARKit until the space
		opens again (host_theater_attach starts it) */
		if (session)
		{
			ar_session_stop(session);
			session = nil;
			world_tracking = nil;
			host_logf(HOST_LOG_INFO, "theater: ARKit stopped until the space opens again");
		}
		host_stereo_set_entered(0);
		enter_ornament_shown(YES);
		window_unpark();
		return 0;
	}
	return 1;
}

static NSString *const shader_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct screen_uniforms { float4x4 clip_from_screen; float2 half_size; uint decode_srgb; float brightness; };\n"
	"struct screen_vertex { float4 position [[position]]; float2 coordinate; };\n"
	"vertex screen_vertex theater_vertex(uint index [[vertex_id]], constant screen_uniforms &u [[buffer(0)]])\n"
	"{\n"
	"	float2 corner = float2(index & 1, index >> 1);\n"
	"	screen_vertex out;\n"
	"	out.position = u.clip_from_screen * float4((corner.x * 2 - 1) * u.half_size.x, (1 - corner.y * 2) * u.half_size.y, 0, 1);\n"
	"	out.coordinate = corner;\n"
	"	return out;\n"
	"}\n"
	"fragment float4 theater_fragment(screen_vertex in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"	sampler linear [[sampler(0)]], constant screen_uniforms &u [[buffer(0)]])\n"
	"{\n"
	"	float3 color = picture.sample(linear, in.coordinate).rgb;\n"
	/* the game's colors are display-encoded; an sRGB target encodes what it's given */
	"	if (u.decode_srgb)\n"
	"		color = select(pow((color + 0.055) / 1.055, 2.4), color / 12.92, color <= 0.04045);\n"
	"	return float4(color * u.brightness, 1);\n"
	"}\n"
	/* the script fade's tint of the room around the screen: full view, at
	a depth behind the screen (fade_depth), its color premultiplied by its
	opacity */
	"struct fade_vertex_out { float4 position [[position]]; };\n"
	"vertex fade_vertex_out fade_vertex(uint index [[vertex_id]], constant float &depth [[buffer(0)]])\n"
	"{\n"
	"	float2 corner = float2(index & 1, index >> 1);\n"
	"	fade_vertex_out out;\n"
	"	out.position = float4(corner.x * 2 - 1, 1 - corner.y * 2, depth, 1);\n"
	"	return out;\n"
	"}\n"
	"fragment float4 fade_fragment(fade_vertex_out in [[stage_in]], constant float4 &color [[buffer(0)]])\n"
	"{\n"
	"	return color;\n"
	"}\n"
	/* stereo on the screen: the HUD over the eye's picture, both display-
	encoded, as the game would have blended it into its back buffer. The HUD
	layer holds premultiplied color and, in alpha, how much of the picture
	still shows (d3d8_device.c, hud_layer_blend) */
	"fragment float4 theater_hud_fragment(screen_vertex in [[stage_in]], texture2d<float> picture [[texture(0)]],\n"
	"	texture2d<float> hud [[texture(1)]], sampler linear [[sampler(0)]], constant screen_uniforms &u [[buffer(0)]])\n"
	"{\n"
	"	float4 over = hud.sample(linear, in.coordinate);\n"
	"	float3 color = saturate(over.rgb + picture.sample(linear, in.coordinate).rgb * over.a);\n"
	"	if (u.decode_srgb)\n"
	"		color = select(pow((color + 0.055) / 1.055, 2.4), color / 12.92, color <= 0.04045);\n"
	"	return float4(color * u.brightness, 1);\n"
	"}\n";

struct screen_uniforms
{
	simd_float4x4 clip_from_screen;
	simd_float2 half_size;
	uint32_t decode_srgb;
	float brightness;
};

static BOOL prepared_for(MTLPixelFormat color, MTLPixelFormat depth);

static BOOL prepare(id<MTLDevice> device, MTLPixelFormat color, MTLPixelFormat depth)
{
	if (prepared_for(color, depth))
		return YES;
	NSError *error = nil;
	id<MTLLibrary> library = metal_compile_library(device, shader_source, nil, "theater", &error);
	if (!library)
	{
		host_logf(HOST_LOG_ERROR, "theater: the screen's shaders didn't compile: %s", error.description.UTF8String);
		return NO;
	}
	MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];
	descriptor.vertexFunction = [library newFunctionWithName:@"theater_vertex"];
	descriptor.fragmentFunction = [library newFunctionWithName:@"theater_fragment"];
	descriptor.colorAttachments[0].pixelFormat = color;
	descriptor.depthAttachmentPixelFormat = depth;
	if (depth == MTLPixelFormatDepth32Float_Stencil8)
		descriptor.stencilAttachmentPixelFormat = depth;
	pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "theater", &error);
	descriptor.fragmentFunction = [library newFunctionWithName:@"theater_hud_fragment"];
	if (pipeline)
		hud_pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "theater", &error);
	descriptor.vertexFunction = [library newFunctionWithName:@"fade_vertex"];
	descriptor.fragmentFunction = [library newFunctionWithName:@"fade_fragment"];
	if (hud_pipeline)
		fade_pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "theater", &error);
	if (!pipeline || !hud_pipeline || !fade_pipeline)
	{
		host_logf(HOST_LOG_ERROR, "theater: the screen's pipeline failed: %s", error.description.UTF8String);
		pipeline = hud_pipeline = fade_pipeline = nil;
		return NO;
	}
	pipeline_color = color;
	pipeline_depth = depth;
	MTLDepthStencilDescriptor *depth_descriptor = [MTLDepthStencilDescriptor new];
	/* the Compositor's projections are reverse-Z */
	depth_descriptor.depthCompareFunction = MTLCompareFunctionGreater;
	depth_descriptor.depthWriteEnabled = YES;
	depth_state = [device newDepthStencilStateWithDescriptor:depth_descriptor];
	/* the fade's tint is drawn first, behind the screen: it doesn't test,
	and writes its depth, so the Compositor has a surface for it (depth 0, as
	the clear leaves, is nothing to show) */
	depth_descriptor.depthCompareFunction = MTLCompareFunctionAlways;
	depth_descriptor.depthWriteEnabled = YES;
	depth_fade = [device newDepthStencilStateWithDescriptor:depth_descriptor];
	MTLSamplerDescriptor *sampler_descriptor = [MTLSamplerDescriptor new];
	sampler_descriptor.minFilter = MTLSamplerMinMagFilterLinear;
	sampler_descriptor.magFilter = MTLSamplerMinMagFilterLinear;
	sampler = [device newSamplerStateWithDescriptor:sampler_descriptor];
	return YES;
}

/* how far beyond the screen the fade's tint lies, in meters */
#define FADE_BEYOND_SCREEN 2.0f

/* the depth, for a view's projection, of what lies straight ahead of it at
a distance in meters (reverse-Z: nearer is larger) */
static float fade_depth(simd_float4x4 projection, float distance)
{
	simd_float4 clip = simd_mul(projection, (simd_float4){ 0.0f, 0.0f, -distance, 1.0f });

	return clip.w > 0.0f ? simd_clamp(clip.z / clip.w, 0.0f, 1.0f) : 0.0f;
}

/* stands the screen in front of where the device looks, upright and facing it */
static void place_screen(simd_float4x4 origin_from_device)
{
	simd_float3 position = origin_from_device.columns[3].xyz;
	simd_float3 forward = -origin_from_device.columns[2].xyz;
	float yaw;

	forward.y = 0.0f;
	if (simd_length(forward) < 1e-3f)
		forward = (simd_float3){ 0.0f, 0.0f, -1.0f };
	forward = simd_normalize(forward);
	yaw = atan2f(-forward.x, -forward.z);
	origin_from_screen = (simd_float4x4){ {
		{ cosf(yaw), 0.0f, -sinf(yaw), 0.0f },
		{ 0.0f, 1.0f, 0.0f, 0.0f },
		{ sinf(yaw), 0.0f, cosf(yaw), 0.0f },
		{ position.x + forward.x * screen_distance, position.y, position.z + forward.z * screen_distance, 1.0f },
	} };
}

/* the screen's pose for the open frame's drawable: placed once in the room,
in front of the device the first time ARKit places it, and then left there;
until then (world tracking starts a few frames after the space opens, and
without it the device's pose is the identity) and where nothing tracks the
room, in front of the device every frame. A screen placed from an unplaced
device would stand where the room's origin is, and stay there */
static simd_float4x4 screen_pose(size_t index)
{
	if (!screen_placed)
	{
		place_screen(open_origin_from_device[index]);
		screen_placed = world_tracking && open_anchored[index];
		if (screen_placed)
			host_logf(HOST_LOG_INFO, "theater: the screen stands in the room, %.1f m in front of where the head was",
				screen_distance);
	}
	return origin_from_screen;
}

void host_theater_screen(size_t index, simd_float4x4 *pose, simd_float2 *half_size)
{
	int width, height;

	host_theater_picture_size(&width, &height);
	*pose = screen_pose(index);
	*half_size = (simd_float2){ screen_width / 2.0f, screen_width / 2.0f * (float)height / (float)width };
}

int host_theater_frame_begin(int fresh)
{
	if (@available(visionOS 26.0, *))
	{
		if (open_frame && !fresh)
			return 1;
		/* a frame that began and never presented (a game frame that drew
		nothing): finished blank, so its old anchors aren't handed out */
		if (open_frame)
		{
			static unsigned long stale;

			if (stale++ == 0)
				host_logf(HOST_LOG_INFO, "theater: a frame began and never presented; it's finished blank");
			host_theater_frame_end();
		}
		/* only the game's own frame begin takes a waiting renderer up; the present's (fresh 0) is mid game frame */
		if (fresh)
			host_theater_adopt_pending();
		foveation_state_logged();
		if (!atomic_load(&loop_thread_known))
		{
			loop_thread = pthread_self();
			atomic_store(&loop_thread_known, 1);
		}
		if (!host_theater_active())
			return 0;
		if (cp_layer_renderer_get_state(layer_renderer) != cp_layer_renderer_state_running)
		{
			layer_pause_tell();
			return 0;
		}
		layer_pause_over();
		/* waits for the Compositor's next frame, which paces the game to it */
		frame_repeat_apply();
		CFTimeInterval wait_began = CACurrentMediaTime();
		cp_frame_t frame = cp_layer_renderer_query_next_frame(layer_renderer);
		if (!frame)
			return 0;
		cp_frame_timing_t timing = cp_frame_predict_timing(frame);
		if (!timing)
			return 0;
		cp_frame_start_update(frame);
		cp_frame_end_update(frame);
		/* the poses are freshest at the optimal input time */
		cp_time_wait_until(cp_frame_timing_get_optimal_input_time(timing));
		frame_waited += CACurrentMediaTime() - wait_began;
		frame_waited_in_render = fresh;
		open_presentation = cp_time_to_cf_time_interval(cp_frame_timing_get_presentation_time(timing));
		open_deadline = cp_time_to_cf_time_interval(cp_frame_timing_get_rendering_deadline(timing));
		open_input = CACurrentMediaTime();
		cp_frame_start_submission(frame);
		cp_drawable_array_t drawables = cp_frame_query_drawables(frame);
		size_t count = cp_drawable_array_get_count(drawables);
		/* none: the frame was canceled and is discarded */
		if (count == 0)
			return 0;
		if (count > MAXIMUM_DRAWABLES)
			count = MAXIMUM_DRAWABLES;
		for (size_t index = 0; index < count; index++)
		{
			cp_drawable_t drawable = cp_drawable_array_get_drawable(drawables, index);

			open_drawables[index] = drawable;
			open_origin_from_device[index] = matrix_identity_float4x4;
			open_anchored[index] = NO;
			if (world_tracking)
			{
				ar_device_anchor_t anchor = ar_device_anchor_create();
				CFTimeInterval when = cp_time_to_cf_time_interval(cp_drawable_get_frame_timing(drawable) ?
					cp_frame_timing_get_presentation_time(cp_drawable_get_frame_timing(drawable)) :
					cp_frame_timing_get_presentation_time(timing));

				if (ar_world_tracking_provider_query_device_anchor_at_timestamp(world_tracking, when, anchor) ==
					ar_device_anchor_query_status_success)
				{
					open_origin_from_device[index] = ar_anchor_get_origin_from_anchor_transform(anchor);
					cp_drawable_set_device_anchor(drawable, anchor);
					open_anchored[index] = YES;
				}
			}
		}
		open_frame = frame;
		open_count = count;
		host_main_wait_forbid_in(HOST_MAIN_WAIT_OPEN_FRAME);
		return 1;
	}
	return 0;
}

int host_theater_frame_ready(void)
{
	if (!open_frame)
		return 0;
	/* the space closing mid-frame: the frame is dropped, and
	host_theater_active returns the game to the window */
	if (!host_theater_active() || cp_layer_renderer_get_state(layer_renderer) != cp_layer_renderer_state_running)
	{
		frame_finish();
		return 0;
	}
	/* (host_theater_active may have changed renderers, which drops the frame) */
	return open_frame != NULL;
}

size_t host_theater_drawable_count(void)
{
	return open_count;
}

cp_drawable_t host_theater_drawable(size_t index, simd_float4x4 *origin_from_device, int *anchored)
{
	if (origin_from_device)
		*origin_from_device = open_origin_from_device[index];
	if (anchored)
		*anchored = open_anchored[index];
	return open_drawables[index];
}

double host_theater_take_waited(int *in_render)
{
	CFTimeInterval waited = frame_waited;

	if (in_render)
		*in_render = frame_waited_in_render;
	frame_waited = 0.0;
	frame_waited_in_render = 0;
	return waited;
}

double host_theater_presentation_time(void)
{
	return open_frame ? open_presentation : 0.0;
}

double host_theater_last_presentation_time(void)
{
	return open_presentation;
}

double host_theater_rendering_deadline(void)
{
	return open_frame ? open_deadline : 0.0;
}

double host_theater_opened_time(void)
{
	return open_frame ? open_input : 0.0;
}

void host_theater_set_frame_repeat(int repeat)
{
	atomic_store(&repeat_pending, repeat < 0 ? 0 : repeat > 3 ? 3 : repeat);
}

/* the frame thread, before it asks for the next frame */
static void frame_repeat_apply(void)
{
	int repeat = atomic_exchange(&repeat_pending, -1);
	int live;

	if (repeat < 0 || !layer_renderer)
		return;
	live = !atomic_exchange(&repeat_opening, 0);
	cp_layer_renderer_set_minimum_frame_repeat_count(layer_renderer, repeat);
	host_logf(HOST_LOG_INFO, "stereo: the frame repeat count is %d (asked %d%s): a frame every %d refresh%s",
		cp_layer_renderer_get_minimum_frame_repeat_count(layer_renderer), repeat, live ? ", live" : "", repeat + 1,
		repeat ? "es" : "");
}

int host_theater_frame_repeat(void)
{
	return layer_renderer ? cp_layer_renderer_get_minimum_frame_repeat_count(layer_renderer) : 0;
}

void host_theater_frame_end(void)
{
	frame_finish();
}

/* host_exit and host_fatal: the open frame is ended only from the thread that owns it */
void host_theater_frame_end_if_owner(void)
{
	if (on_loop_thread())
		frame_finish();
}

void host_theater_frame_end_for_hold(void)
{
	if (host_game_thread_enabled())
		host_theater_frame_end_if_owner();
}

void host_theater_frame_end_empty(id<MTLCommandQueue> queue, size_t first)
{
	for (size_t index = first; open_frame && index < open_count; index++)
		drawable_present_blank(queue, open_drawables[index]);
	host_theater_frame_end();
}

/* prepare, without a frame waiting on Metal's compiler (presenter_prepare.h): built on a worker at launch
(host_theater_warm), and again by a present whose drawable has other formats, which presents empty frames
(host_theater_frame_end_empty) until they are ready. Nothing reads the pipelines while the worker builds, and it
clears its mark last. */
static BOOL prepared_for(MTLPixelFormat color, MTLPixelFormat depth)
{
	return pipeline && pipeline_color == color && pipeline_depth == depth;
}

static struct presenter presenter = { .build = prepare, .built = prepared_for, .name = "theater: the screen's pipelines" };

static int prepare_ready(id<MTLDevice> device, MTLPixelFormat color, MTLPixelFormat depth)
{
	return presenter_prepare_ready(&presenter, gpu_metal_async_compiles(), device, color, depth);
}

static void presenters_warm(MTLPixelFormat color, MTLPixelFormat depth, int asker)
{
	presenter_prepare_warm(&presenter, warm_device, color, depth, asker);
	host_stereo_warm(warm_device, color, depth, asker);
}

/* the script fade's tint for a target, premultiplied, with the intensity in
alpha; zero without a fade. Over the room (passthrough) it is the fade's
color (display-encoded, as the game's; decoded for an sRGB target) times its
intensity, blended over the room at that opacity. Over the dark surroundings
it is opaque, the game's own blend of the color over black: the color times
the intensity in display space, then decoded, so mid-fade the surroundings
are as bright as the picture's black faded toward the same color */
static simd_float4 fade_tint(const float *fade, uint32_t decode_srgb, BOOL over_dark)
{
	simd_float3 color;
	float intensity;

	if (!fade || !(fade[3] > 0.0f))
		return (simd_float4){ 0.0f, 0.0f, 0.0f, 0.0f };
	intensity = fminf(fade[3], 1.0f);
	color = simd_clamp((simd_float3){ fade[0], fade[1], fade[2] }, 0.0f, 1.0f);
	if (over_dark)
		color *= intensity;
	if (decode_srgb)
	{
		for (int channel = 0; channel < 3; channel++)
			color[channel] = color[channel] <= 0.04045f ? color[channel] / 12.92f :
				powf((color[channel] + 0.055f) / 1.055f, 2.4f);
	}
	if (over_dark)
		return (simd_float4){ color.x, color.y, color.z, intensity };
	return (simd_float4){ color.x * intensity, color.y * intensity, color.z * intensity, intensity };
}

simd_float4 host_theater_fade_tint(const float fade[4], uint32_t decode_srgb)
{
	simd_float4 tint = fade_tint(fade, decode_srgb, environment_dark);

	if (environment_dark && tint.w > 0.0f)
		tint.w = 1.0f;
	return tint;
}

float host_theater_fade_depth(simd_float4x4 projection)
{
	return fade_depth(projection, screen_distance + FADE_BEYOND_SCREEN);
}

/* the pictures on the screen for the open frame (or the next one): view 0's
the left one, the others the right; the HUD, if any, over each; the script
fade, if any (RGB and intensity), around the screen; the pictures at a
brightness */
static void present_pictures(id<MTLCommandQueue> queue, id<MTLTexture> left, id<MTLTexture> right,
	id<MTLTexture> hud, const float *fade, float brightness)
{
	if (@available(visionOS 26.0, *))
	{
		/* the frame stereo opened at the game's frame begin (in mono, when
		this frame presents mono after all: a menu, a load), or the next one */
		if (!host_theater_frame_begin(0) || !host_theater_frame_ready())
			return;
		/* (the pipelines building on a worker: prepare_ready) */
		if (atomic_load(&presenter.state.building))
		{
			host_theater_frame_end_empty(queue, 0);
			return;
		}
		size_t count = open_count;
		for (size_t index = 0; index < count; index++)
		{
			cp_drawable_t drawable = open_drawables[index];
			simd_float4x4 origin_from_device = open_origin_from_device[index];

			/* placed now unless stereo on the screen placed it at the frame's
			begin, to put the eyes' frusta through it */
			screen_pose(index);
			id<MTLTexture> first = cp_drawable_get_color_texture(drawable, 0);
			int ready = prepare_ready(queue.device, first.pixelFormat,
				cp_drawable_get_depth_texture(drawable, 0).pixelFormat);
			if (ready <= 0)
			{
				/* the submission has started: end it, as host_stereo_present does */
				if (ready < 0)
					host_theater_frame_end_empty(queue, index);
				else
					host_theater_frame_end();
				return;
			}
			id<MTLCommandBuffer> commands = [queue commandBuffer];
			size_t views = cp_drawable_get_view_count(drawable);
			for (size_t view_index = 0; view_index < views; view_index++)
			{
				cp_view_t view = cp_drawable_get_view(drawable, view_index);
				cp_view_texture_map_t map = cp_view_get_view_texture_map(view);
				size_t texture = cp_view_texture_map_get_texture_index(map);
				id<MTLTexture> color = cp_drawable_get_color_texture(drawable, texture);
				id<MTLTexture> depth = cp_drawable_get_depth_texture(drawable, texture);
				MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
				id<MTLTexture> picture = view_index == 0 ? left : right;
				struct screen_uniforms uniforms;
				simd_float4x4 origin_from_view = simd_mul(origin_from_device, cp_view_get_transform(view));
				simd_float4x4 projection = cp_drawable_compute_projection(drawable,
					cp_axis_direction_convention_right_up_back, view_index);

				pass.colorAttachments[0].texture = color;
				pass.colorAttachments[0].slice = cp_view_texture_map_get_slice_index(map);
				pass.colorAttachments[0].loadAction = MTLLoadActionClear;
				pass.colorAttachments[0].storeAction = MTLStoreActionStore;
				uint32_t decode_srgb = color.pixelFormat == MTLPixelFormatBGRA8Unorm_sRGB ||
					color.pixelFormat == MTLPixelFormatRGBA8Unorm_sRGB;
				/* the fade's color as the target takes it: the game's colors are
				display-encoded, an sRGB target encodes what it's given */
				simd_float4 tint = fade_tint(fade, decode_srgb, environment_dark);

				pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, environment_dark ? 1.0 : 0.0);
				pass.depthAttachment.texture = depth;
				pass.depthAttachment.slice = cp_view_texture_map_get_slice_index(map);
				pass.depthAttachment.loadAction = MTLLoadActionClear;
				pass.depthAttachment.storeAction = MTLStoreActionStore;
				pass.depthAttachment.clearDepth = 0.0;
				if (depth.pixelFormat == MTLPixelFormatDepth32Float_Stencil8)
				{
					pass.stencilAttachment.texture = depth;
					pass.stencilAttachment.slice = cp_view_texture_map_get_slice_index(map);
					pass.stencilAttachment.loadAction = MTLLoadActionClear;
					pass.stencilAttachment.storeAction = MTLStoreActionDontCare;
				}
				if (color.textureType == MTLTextureType2DArray)
					pass.renderTargetArrayLength = 1;
				/* foveated (HEAD mode's menus, loads and films): the screen and
				the fade's tint go through the view's rate map; the viewport stays
				the texture map's, the logical one in the map's screen coordinates */
				pass.rasterizationRateMap = host_theater_view_rate_map(drawable, map);
				uniforms.clip_from_screen = simd_mul(projection,
					simd_mul(simd_inverse(origin_from_view), origin_from_screen));
				uniforms.half_size = (simd_float2){ screen_width / 2.0f,
					screen_width / 2.0f * (float)picture.height / (float)picture.width };
				/* where the screen, and any menu on it, stands this frame, for a look and pinch (host_menu_gaze.h) */
				if (index == 0 && view_index == 0)
				{
					float frame[16], center[3] = { 0.0f, 0.0f, 0.0f };
					float x_axis[3] = { uniforms.half_size.x, 0.0f, 0.0f }, y_axis[3] = { 0.0f, uniforms.half_size.y, 0.0f };
					float eye[3] = { origin_from_device.columns[3].x, origin_from_device.columns[3].y,
						origin_from_device.columns[3].z };

					memcpy(frame, &origin_from_screen, sizeof(frame));
					host_menu_gaze_note_surface(frame, center, x_axis, y_axis, eye);
				}
				uniforms.decode_srgb = decode_srgb;
				uniforms.brightness = brightness;
				id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
				[encoder setViewport:cp_view_texture_map_get_viewport(map)];
				/* the room is the fade's color over it at the fade's opacity,
				premultiplied; the dark surroundings are its color times its
				intensity in display space, opaque (fade_tint). Either is a surface a little behind the
				screen, with that depth: the Compositor shows nothing where the
				depth is the clear's 0, or shows it only in patches */
				if (tint.w > 0.0f)
				{
					simd_float4 color = environment_dark ? (simd_float4){ tint.x, tint.y, tint.z, 1.0f } : tint;
					float behind = fade_depth(projection, screen_distance + FADE_BEYOND_SCREEN);

					[encoder setRenderPipelineState:fade_pipeline];
					[encoder setDepthStencilState:depth_fade];
					[encoder setVertexBytes:&behind length:sizeof(behind) atIndex:0];
					[encoder setFragmentBytes:&color length:sizeof(color) atIndex:0];
					[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
				}
				[encoder setRenderPipelineState:hud ? hud_pipeline : pipeline];
				[encoder setDepthStencilState:depth_state];
				[encoder setVertexBytes:&uniforms length:sizeof(uniforms) atIndex:0];
				[encoder setFragmentBytes:&uniforms length:sizeof(uniforms) atIndex:0];
				[encoder setFragmentTexture:picture atIndex:0];
				if (hud)
					[encoder setFragmentTexture:hud atIndex:1];
				[encoder setFragmentSamplerState:sampler atIndex:0];
				[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
				[encoder endEncoding];
			}
			cp_drawable_encode_present(drawable, commands);
			gpu_metal_count_gpu_time(commands);
			[commands commit];
		}
		host_theater_frame_end();
		if (left == right && theater_frames++ == 0)
			host_logf(HOST_LOG_INFO, "theater: first frame on the screen (%zu drawable%s)", count, count == 1 ? "" : "s");
	}
}

void host_theater_present(id<MTLCommandQueue> queue, id<MTLTexture> picture)
{
	present_pictures(queue, picture, picture, nil, NULL, 1.0f);
}

void host_theater_present_eyes(id<MTLCommandQueue> queue, id<MTLTexture> left, id<MTLTexture> right,
	id<MTLTexture> hud, const float fade[4], float brightness)
{
	static BOOL fading;

	if (screen_presents++ == 0)
		host_logf(HOST_LOG_INFO, "theater: first stereo frame on the screen: eyes %lux%lu, %s",
			(unsigned long)left.width, (unsigned long)left.height, hud ? "a HUD" : "no HUD");
	/* each script fade that reaches the room, once as it starts */
	if (fade && fade[3] > 0.0f && !fading)
		host_logf(HOST_LOG_INFO, "theater: a script fade tints the %s: %.2f %.2f %.2f at %.2f",
			environment_dark ? "dark" : "room", fade[0], fade[1], fade[2], fade[3]);
	fading = fade && fade[3] > 0.0f;
	present_pictures(queue, left, right, hud, fade, brightness);
}
