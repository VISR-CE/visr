/* Theater mode (display.immersive, visionOS): host_theater.m and Theater.swift */
#pragma once

#include <stdint.h>

#ifdef __OBJC__
#import <Metal/Metal.h>
/* draws picture on the theater screen for the Compositor's open frame (or the
next one) */
void host_theater_present(id<MTLCommandQueue> queue, id<MTLTexture> picture);
/* stereo on the screen (display.stereo = "screen", and the cutscenes' 3D
film in any mode): each eye's picture on the screen for its view (view 0 the
left eye), the HUD (nil: none) blended over each, for the frame
host_stereo_frame opened. The screen's depth is the Compositor's, as in
mono: the picture is on a flat surface in the room. The script fade (RGB and
intensity) tints the space around the screen: in the dark it's the
surroundings' color times the intensity; in the room, the color over it at
that opacity. Brightness (0 to 1) dims the picture toward black, for the
fade of a cut to or from the screen */
void host_theater_present_eyes(id<MTLCommandQueue> queue, id<MTLTexture> left, id<MTLTexture> right,
	id<MTLTexture> hud, const float fade[4], float brightness);
/* gpu_metal.m: counts a presenter's command buffer's GPU time with the
game's (pacing_gpu_nanoseconds), before it commits */
void gpu_metal_count_gpu_time(id<MTLCommandBuffer> commands);
#endif

#if defined(__OBJC__) && !defined(__swift__)
#import <CompositorServices/CompositorServices.h>
#import <ARKit/ARKit.h>
#include <simd/simd.h>
/* The Compositor's frame, shared by the theater screen and head-tracked
stereo (host_stereo.m). host_theater_frame_begin opens the next frame: it
waits for the frame and its optimal input time, then queries the drawables
and each one's device anchor at its presentation time; 0 without a frame
(the space isn't open, or the frame was canceled). Fresh (at the game's
frame begin), it first ends any frame still open unpresented; otherwise (a
present) it takes the open frame if there is one.
host_theater_frame_ready says whether the open frame can still be drawn,
dropping it if the space closed meanwhile. A present draws each drawable
and calls host_theater_frame_end. */
int host_theater_frame_begin(int fresh);
/* the game's thread: whether it is in a network game or its lobby, which the headset coming off never holds */
void host_theater_network_game(int in_one);
int host_theater_frame_ready(void);
size_t host_theater_drawable_count(void);
/* the open frame's drawable, where the device was (identity when not
anchored) and whether ARKit placed it; either pointer may be NULL */
cp_drawable_t host_theater_drawable(size_t index, simd_float4x4 *origin_from_device, int *anchored);
void host_theater_frame_end(void);
ar_session_t host_theater_session(void);
void host_theater_session_run(ar_data_provider_t accessory_tracking);
void host_theater_session_restart(void);
void host_spatial_frame(cp_drawable_t drawable, const simd_float4x4 *origin_from_device);
/* ends the open frame with its drawables from first on presented empty,
cleared to nothing (depth 0, transparent): while a presenter's pipelines are
still building on a worker, rather than wait for Metal's compiler */
void host_theater_frame_end_empty(id<MTLCommandQueue> queue, size_t first);
/* the rate map a drawable's view renders through (map is the view's texture
map), or nil when the layer isn't foveated: the map at the view's texture
index (dedicated: one per view), else the first (layered: one map whose
layers are the views) */
id<MTLRasterizationRateMap> host_theater_view_rate_map(cp_drawable_t drawable, cp_view_texture_map_t map);
/* the layer's foveation as Theater.swift configured it: 0 when off; else 1,
with the configured render quality, the layer's runtime quality (which
eases toward the configured one), the device's default quality, the
layout's name and the layouts offered with foveation (any pointer may be
NULL) */
int host_theater_foveation_state(float *quality, float *runtime, float *default_quality, const char **layout,
	const char **offered);
/* for stereo's frame times (gpu_metal.m): the seconds the game spent
waiting for the Compositor's frames (host_theater_frame_begin) since the
last call, and in *in_render (may be NULL) whether that wait opened a
frame at the game's frame begin, inside its render span, and not inside
a present; the open frame's presentation time and the time the Compositor
wants it submitted by, its rendering deadline (CACurrentMediaTime's clock,
0 without a frame); the presentation time of the last frame opened, which
a path that opens and ends its frame inside its present reads afterwards
(0 before any); and the layer's frame repeat count */
double host_theater_take_waited(int *in_render);
double host_theater_presentation_time(void);
double host_theater_last_presentation_time(void);
double host_theater_rendering_deadline(void);
/* when the open frame's wait ended and it opened, which is when its poses are read (the same clock; 0 without a frame) */
double host_theater_opened_time(void);
int host_theater_frame_repeat(void);
/* sets the layer's frame repeat count (clamped to 0..3) as the next frame opens, from any thread, and logs the count
the Compositor reports. Only the repeat count's owner calls it (host_stereo_repeat_refresh), at each space opening
and each debug.knob_cycle cadence change */
void host_theater_set_frame_repeat(int repeat);
/* the screen's pose in the room for the open frame's drawable (placed first
if a present hasn't placed it yet) and its half width and half height in
meters, at the picture's shape (host_theater_picture_size); the screen's
center is its origin, x right, y up and z toward the viewer */
void host_theater_screen(size_t index, simd_float4x4 *origin_from_screen, simd_float2 *half_size);
/* the script fade's tint around the screen as the theater draws it, for a
target (decode_srgb: an sRGB one): the color to write, opaque over the dark
surroundings, premultiplied at the fade's opacity over the room; alpha 0
without a fade. And the depth of that tint's surface (a little behind the
screen) for a view's projection */
simd_float4 host_theater_fade_tint(const float fade[4], uint32_t decode_srgb);
float host_theater_fade_depth(simd_float4x4 projection);
#endif

/* look and pinch on the Vision Pro's menus (host_sdl.c, host_menu_gaze.h): a presenter notes where it drew the
menus' surface this frame (frame_to_origin a column-major 4x4 from the surface's frame to the space's; its center
and half extents in that frame; the eyes' position in the space's frame), and Theater.swift hands over each
spatial event (phase: 0 active, 1 ended, 2 canceled; ray: origin then direction; hand: the pinch's position; all
in the space's frame, meters) */
void host_menu_gaze_note_surface(const float frame_to_origin[16], const float center[3], const float x_axis[3],
	const float y_axis[3], const float eye[3]);
void host_menu_gaze_spatial_event(intptr_t id, int phase, int has_ray, const float *ray, int has_hand,
	const float *hand);

/* The immersive scene lets the system show hands again when aiming stops. */
void host_theater_set_upper_limbs(int32_t visible);
/* each event poll (host_sdl.c): whether a controller has Back and Start down
together; held for HOST_STEREO_CHORD_SECONDS, enters VR from the window or leaves
it, once for each hold */
void host_theater_chord(int held);
/* The system's recenter phases share a yaw correction with the controllers. */
void host_stereo_world_recenter(int active);

/* reads display.theater_* from config.toml (host_config.c) */
void host_theater_load_settings(void);
/* display.theater_environment = "dark" */
int host_theater_dark(void);
/* the picture's size in pixels for the screen's angle */
void host_theater_picture_size(int *width, int *height);
/* opens the immersive space (Theater.swift); host_theater_open_failed is
its call back when the system refuses */
void host_theater_open(void);
void host_theater_open_failed(void);
/* once SDL's window is up (gpu_metal.m): reads display.theater_*, puts the
Enter VR ornament on the window, and with open (display.immersive) opens
the space in display.stereo's mode */
void host_theater_start(int open);
/* the launch is settled: the first ready frame is presented
(host_gpu_dispatch.c) or a render replay starts (host_render_replay.c).
Until then opening the space and putting the game's window away wait,
because a map's first load holds the main thread and visionOS kills an app
whose only scene is the space for that. Does what waited once, on a later
turn of the main queue (never inline); callable from any thread */
void host_theater_launch_settled(void);
/* the Metal pixel formats the app asks the Compositor's layer for (Theater.swift), which the presenters' pipelines
are built for at launch: MTLPixelFormat raw values */
void host_theater_layer_formats(uint32_t *color, uint32_t *depth);
#if defined(__OBJC__) && !defined(__swift__)
/* at launch, with the game's device: both presenters' pipelines (the screen's and stereo's) start building for the
layer's formats, so entering VR, at launch or in play, compiles nothing in a frame */
void host_theater_warm(id<MTLDevice> device);
#endif
/* Enter VR (the window's ornament, the controller's chord): head-tracked
stereo unless display.stereo names another mode (halo_stereo_mode_entered),
in the immersive space */
void host_theater_enter(void);
/* leaving VR from the controller's chord: closes the space as the Digital
Crown does; the game returns to its window */
void host_theater_close(void);
/* for host_theater.m: the Enter VR ornament on the game's window (a
UIViewController, unretained), shown or removed (Theater.swift) */
void host_theater_ornament(void *controller, int shown);
/* 1 while the game's window is put away because VR is open: its scene's
closing isn't the player closing the game (host_main.m) */
int host_theater_window_parked(void);
/* what the space's layer says of the player seeing the game (enum host_lifecycle_layer, host_lifecycle_state.h);
any thread */
int host_theater_layer_state(void);
/* debug.test_theater_reopen (host_sdl.c): leaves VR if the space is open,
else presses Enter VR */
void host_theater_test_toggle(void);
/* whether the space is open, so gpu_present draws there and not in the window */
int host_theater_active(void);
/* for Theater.swift: the space's layer renderer, unretained */
void host_theater_attach(void *renderer);
/* the thread that runs the Compositor loop takes up a renderer host_theater_attach left waiting (with the game
thread; nothing with a frame open, or with the game on main, where nothing is ever left waiting) */
void host_theater_adopt_pending(void);
/* ends the open frame when the caller is the thread that runs the Compositor loop; nothing on any other thread */
void host_theater_frame_end_if_owner(void);
/* a background hold's before_waiting (host_lifecycle_hold): with the game thread, ends the frame that thread holds
open, so the hold does not keep a Compositor frame open for as long as it lasts; nothing with the game on main, where
the hold keeps the frame as it always did */
void host_theater_frame_end_for_hold(void);
/* display.foveation with display.stereo = "head": whether Theater.swift's
makeConfiguration asks for foveation (it also needs the layer's support) */
int host_theater_foveation(void);
/* display.render_quality, clamped to 0..1 */
float host_theater_render_quality(void);
/* for Theater.swift: what makeConfiguration chose: foveation on or off,
whether the layer supports it, the layout (a cp_layer_renderer_layout), the
maximum render quality, the device's default quality and the layouts
offered with foveation, by name */
void host_theater_set_foveation(int enabled, int supported, int layout, float quality, float default_quality,
	const char *offered);
/* for Theater.swift: the layer's nearest allowed near plane, in meters */
void host_theater_set_minimum_near(float meters);
/* that, or 0.1 m (the simulator's reading) before the layer reports one */
float host_theater_minimum_near(void);
void host_theater_log_c(const char *message);
/* for Theater.swift: host_join_link_open, for a join link the space was opened with */
#include "host_join_link.h"
/* for Theater.swift: the button that enters the headset view, in the menus' language */
#include "../../linux/include/halo_player_text.h"
static inline const char *host_theater_enter_text(void) { return player_text(_text_headset_enter); }
static inline const char *host_theater_enter_hint(void) { return player_text(_text_headset_enter_hint); }

float host_theater_runtime_quality(float quality);
