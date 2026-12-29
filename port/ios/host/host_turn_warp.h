/* display.turn_warp: the re-aimed present (port/linux/src/turn_warp.h), the native Mac app, iPhone, iPad and Apple TV */
#ifndef HOST_TURN_WARP_H
#define HOST_TURN_WARP_H
#include <stddef.h>
#include <stdint.h>
#include <TargetConditionals.h>

/* where the re-aim is built: the native Mac app, iPhone and iPad, and Apple TV (not Catalyst or Vision Pro) */
#if HALO_NATIVE_MAC || ((TARGET_OS_IOS || TARGET_OS_TV) && !TARGET_OS_MACCATALYST && !TARGET_OS_SIMULATOR)
#define HALO_TURN_WARP_HOST 1
#else
#define HALO_TURN_WARP_HOST 0
#endif

/* for the guest (port/runtime/host_imports.list): 0 and no effect wherever display.turn_warp is off */
int host_turn_warp_active(void);
/* host_turn_warp_active() until the presenter gives up (turn_warp_pacing.h), false for the rest of the run after
   that; everything that draws, aims or paces for the presenter asks this. The answer changes only between frames
   (host_turn_warp_frame_end), so every site in one frame agrees */
int host_turn_warp_presenting(void);
/* 1 when display.turn_warp is on and SMOOTH VIEW is not running all the same: the last run with it did not end
   cleanly (the launch marker), or the presenter has given up in this run. For a settings row to say so; the setting
   itself is untouched */
int host_turn_warp_held_off(void);
/* as the app is left (host_exit, the main thread): stops the presenter and, after a clean stop, takes the launch
   marker away. Nothing where the presenter never started */
void host_turn_warp_leaving(void);
/* the ticks the prediction may carry on, and whether this tick is a jump to show as it is (turn_warp.h) */
void host_turn_warp_guard(float free_ticks, int cut, int carried);
void host_turn_warp_bars(float fraction);
/* the stick's turn since the last take, in radians (left positive); the frame being made is the one that took it */
float host_turn_warp_take(void);
/* ...and up, as of the same take; SCALE is the next frames' pitch over yaw rate, negative for an inverted stick */
float host_turn_warp_take_pitch(float scale);
float host_turn_warp_rate_pitch(void);
/* the touch controls' look stick, as it moves: AXIS 0 right and 1 up, -1 to 1. The turn warp's own look sample merges it
with the controller's right stick as the game's pad read does (host_axis_merge.h) */
void host_turn_warp_touch_look(int axis, float value);
/* the mouse: its motion in pixels as the host's events bring it (FED, at once, the
display's refreshes re-aim by it) and as the game drains it from them (DRAINED); the game's take, once a tick: radians
of facing a pixel makes (the game's own mouse mapping: sensitivity, inversion and zoom) and the pixels drained but not
yet in a take */
void host_turn_warp_mouse_fed(float x, float y);
void host_turn_warp_mouse_drained(float x, float y);
void host_turn_warp_mouse_take(float yaw_per_pixel, float pitch_per_pixel, float unread_x, float unread_y);
/* whether the game holds the view from the player at this take (a script has the camera): no input re-aims it then */
void host_turn_warp_held(int held);
void host_turn_warp_look(const float *values, int count);
float host_turn_warp_overscan_drawn(void);
int host_turn_warp_option(int which);
/* the presenter's half of the debug status line: what it shows, the screen's rate and the game's frame rate */
void host_turn_warp_label(char *text, size_t size);
/* the stick's rate at the last refresh */
float host_turn_warp_rate(void);
/* milliseconds since the take, and from now until the frame being made is first shown, as far as can be told */
float host_turn_warp_age(void);
float host_turn_warp_shown_in(void);
float host_turn_warp_middle(float x, float y, float z, int tick, float *added);
/* the frame being made: its camera's pitch, the yaw it was turned past the facing, and its half
angles' tangents, the overscan in them; it is drawn TURN_WARP_OVERSCAN wider than it is shown */
void host_turn_warp_camera(float pitch, float added_yaw, float tangent_x, float tangent_y);
/* ...and where it is: the world's position, the yaw it looks along, how far up the drawn view was pitched past the
facing, the game's tick and the depth row (depth_decode.h) */
void host_turn_warp_position(float x, float y, float z, float yaw, float added_pitch, int tick, float p22, float p32);
/* around every change to the window's layer (its size, format, color space, display sync): pause stops the presenter
asking for drawables and waits up to about 100 ms for its presents in flight to resolve, so the layer never changes
under a present; resume lets it go on. Calls nest; any thread but the presenter's */
void host_turn_warp_pause(void);
void host_turn_warp_resume(void);
/* a map is about to load: the fallback ladder starts again from its starting rung (any thread) */
void host_turn_warp_map_will_load(void);

#if defined(__OBJC__) && HALO_TURN_WARP_HOST
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
/* the game's queue, once, as the renderer makes it: the re-aim's when debug.turn_warp_queue is "game" */
void host_turn_warp_game_queue(id<MTLCommandQueue> queue);
/* the thread that draws, as each frame is presented: takes the answer the next frame gets. Returns 1 once after that
   answer has gone from yes to no and the presents already out have resolved (or a short wait for them has run
   out), so the renderer can set up what it left to the presenter */
int host_turn_warp_frame_end(void);
/* for gpu_metal.m, on the thread that draws */
void host_turn_warp_scene(id<MTLTexture> scene, id<MTLTexture> depth, float content_x, float content_y);
void host_turn_warp_before_hud(id<MTLCommandBuffer> commands, id<MTLTexture> picture);
id<MTLTexture> host_turn_warp_target(CAMetalLayer *layer);
void host_turn_warp_submit(id<MTLCommandBuffer> commands, BOOL whole, id<MTLTexture> finished);
void host_turn_warp_wait(void);
/* how much wider the frame being made is drawn than it is shown: 1 for one that is shown as it is */
float host_turn_warp_overscan(void);
int host_turn_warp_reaims(void);
/* the part of the rows of the frame being made that is drawn, about its middle (1: all of them) */
float host_turn_warp_rows(void);
#endif
#endif
