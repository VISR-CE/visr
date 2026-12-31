/* iOS host services for the ILP32 guest in a native address arena. */
#ifndef HALO_IOS_HOST_H
#define HALO_IOS_HOST_H
#include "host.h"
#include <stdint.h>
extern uintptr_t host_arena;
extern uint64_t host_arena_size;   /* 4 GiB, or the shorter reservation used when that is refused */
extern int host_arena_try_full;    /* tests set 0 to take the shorter reservation */
extern int host_arena_force_unaligned; /* tests set 1 to place it off every multiple of 4 GiB */
/* A guest pointer is an offset into the arena, which need not start at a multiple of 4 GiB. */
static inline void *host_pointer(uint64_t p) { return p ? (void *)(host_arena + (uint32_t)p) : NULL; }
static inline uint32_t guest_pointer(const void *p) { return p ? (uint32_t)((uintptr_t)p - host_arena) : 0; }
uint32_t host_ios_default_framebuffer(void);
struct SDL_Window;
struct SDL_Gamepad;
/* the guest's window (host_sdl.c), for the GPU backend's present (gpu_gl.c) */
struct SDL_Window *host_sdl_window(void);
/* Raw SDL pixels: live on main, cached after each main-thread event pump for workers. */
void host_sdl_window_pixels(struct SDL_Window *window, int *width, int *height);
void host_sdl_refresh_window_cache(void);
/* the native Mac app's menu bar items (host_macos_menu.m): the guest's F12 (Release or
Capture Mouse) or F1 (Back) pressed for it; the argument is a host_macos_shortcut */
void host_sdl_request_key(int shortcut);
/* host_main.m: watch for SDL's window left minimized by a scene that went
away (theater mode's put-away window) and restore it */
void host_extra_scene_restore_watch(void);
/* a message box over the game (host_sdl.c; the guest's SDL_ShowSimpleMessageBox
comes here too) */
int host_sdl_show_simple_message_box(unsigned int flags, const char *title, const char *message);
/* a message with one or two buttons over the game, theater mode too
(host_share.m): the index pressed, or -1 with no window scene or off the main
thread (the caller then shows SDL's box), or HOST_ALERT_UNANSWERED
(host_alert_wait.h) when its window's scene went away first, which no caller
may take for a yes; waits */
int host_alert(const char *title, const char *message, const char *first, const char *second);
/* a share sheet is up over the game (host_share.m): the game's input waits */
int host_window_up(void);
#if defined(__OBJC__) && !HALO_NATIVE_MAC
@class UIWindow;
/* a window of its own at the alert level on the game's scene, shown and key */
UIWindow *host_present_window(void);
/* nonzero for a window of host_present_window's (theater mode leaves those be) */
int host_is_present_window(UIWindow *window);
void host_dismiss_window(UIWindow *window);
void host_dismiss_share_sheet(void);
void host_present_input_update(void);
int host_invite_card_up(void);
#endif
/* the CAMetalLayer of a Metal window's view (host_sdl.c), or NULL */
void *host_sdl_metal_layer(void);
/* the drawable the game's picture is fit into on its view, in pixels (0x0: none yet; gpu_metal.m) */
void host_picture_drawable(float *width, float *height);
/* a render capture build: who is recording or replaying, as "key=value" lines (model, os, gpu, build, commit), for a
capture's header and a replay's result.txt (host_main.m) */
void host_render_identity(char *text, size_t size);
/* the present pass's dither on or off as the game runs (debug.present_dither, the knob chord; gpu_metal.m) */
void host_present_dither_set(int on);
/* HDR light sources: 1 when the built-in output can show the float scene above white (gpu_metal.m, hdr_light.h) */
int host_hdr_output(void);
/* the built-in output's present limit in linear light (gpu_metal.m) */
float host_hdr_limit(void);
/* HDR light sources as they are in force now, for performance reports (gpu_metal.m): whether the presented layer is
float, its pixel format's name, the display's current headroom and the present limit (both multiples of SDR white) */
void host_hdr_state(int *active, const char **layer_format, float *headroom, float *limit);
void host_ios_touch_initialize(void);
void host_ios_prepare_assets(const char *documents);
/* The import window stays up while the guest prepares pictures in flat offscreen frames. */
int host_map_pictures_import_stage(void);
/* A launch with a stale or missing picture starts the same stage from the main menu: 1 once it is up, 0 where the
   host has none (tvOS, visionOS). */
int host_map_pictures_begin_refresh(void);
void host_map_pictures_import_progress(int done, int total, const char *name);
void host_map_pictures_import_done(int rendered, int cached, int failed);
int host_map_framings_feed_path(const char *key, char *path, unsigned int size);
/* tvOS: receive the player's XISO over the local network into <documents>/maps. */
void host_tv_import(const char *documents);
void host_ios_touch_attach(struct SDL_Window *window);
void host_ios_touch_reset(void);
/* the menus' pointer (host_sdl.c keeps its state; host_menu_pointer.m adds fingers): what the Taptic Engine does
   for the menus, and what the touch controls do when a menu comes up or goes away */
struct host_ui_pointer;
struct host_menu_pointer;
struct host_menu_pointer *host_menu_pointer_shared(void);
/* what the pointer's points are on: the game's window, its size in points (the picture's place in it is asked here) */
void host_menu_pointer_note_window(float width, float height);
/* host_menu_pointer.m: fingers on the game's view drive the menus; the touch controls call this when they attach */
void host_menu_pointer_attach(void *root_view);
/* host_touch.m: whether a replay holds the touch controls, and a menu coming up or going away */
int host_ios_touch_blocked(void);
void host_ios_touch_menu_changed(int menus);
/* a map is running with no menu, movie, loading bar or cutscene over it: the only time the touch controls show
(host_touch.m; the guest's VISR_TOUCH_GAMEPLAY hint, host_sdl.c) */
void host_ios_touch_gameplay_changed(int gameplay);
/* a replay holds the controls: the menus take no pointer (host_touch.m, the Mac host) */
void host_menu_pointer_block(int blocked);
void host_ui_pointer_install(void (*feedback)(int), void (*menus_changed)(int));
/* look and pinch on the Vision Pro's menus (host_sdl.c, host_menu_gaze.h): a presenter notes where it drew the
menus' surface this frame (frame_to_origin a column-major 4x4 from the surface's frame to the space's; its center
and half extents in that frame; the eyes' position in the space's frame), and Theater.swift hands over each
spatial event (phase: 0 active, 1 ended, 2 canceled; ray: origin then direction; hand: the pinch's position; all
in the space's frame, meters) */
void host_menu_gaze_note_surface(const float frame_to_origin[16], const float center[3], const float x_axis[3],
    const float y_axis[3], const float eye[3]);
void host_menu_gaze_spatial_event(intptr_t id, int phase, int has_ray, const float *ray, int has_hand,
    const float *hand);
void host_touch_replay_active(int active);
/* Presses Start for the host; 1 if it pressed (0 under a replay, and where there is no such press). */
int host_ios_touch_pause(void);
/* whether this iOS binary runs on a Mac ("Designed for iPad"), where there is a mouse to hold */
int host_ios_app_on_mac(void);
/* debug.frame_counter (host_frame_counter.m): a label in the window's corner
showing wall time and rendered frames, plus existing frame/CPU/GPU timings;
these are not simulation ticks or replay time */
/* the app in the background (host_lifecycle.m): the game's audio pauses and
the game holds at its next Present until the app is back, since iOS ends an
app that submits GPU work in the background and a closed visionOS window only
backgrounds the app */
void host_lifecycle_install(void);
/* The pause for a player taken away from a game (host_auto_pause.h): the game reports each
   frame what Start would do (0, HOST_AUTO_PAUSE_MENU or HOST_AUTO_PAUSE_STOPS), and a request for at least
   one of those presses Start at most once per pause; 1 if Start was pressed. A player who is away
   (who: a HOST_AUTO_PAUSE_AWAY_ bit) keeps a refused request until a frame grants it or they are back. */
void host_lifecycle_pause_frame(int allow_pause);
int host_lifecycle_pause_request(int at_least);
int host_lifecycle_pause_away(int who, int at_least);
void host_lifecycle_pause_back(int who);
/* before_waiting (may be NULL): runs once when the hold is about to wait (with the encode thread, the queue's drain,
so the frame's records reach the GPU before the wait and not during it) */
void host_lifecycle_hold(void (*before_waiting)(void));
/* host_theater.m, visionOS: the space's layer is paused, as with the headset off, so look whether the game should hold.
Again and again for as long as it is: the hold starts once the pause has lasted */
void host_lifecycle_layer_paused(void);
/* 1 while the app is in the background (host_lifecycle_hold would hold) */
int host_lifecycle_in_background(void);
/* 1 while the game holds as if in the background though the app has been active for a while: a freeze, which the
present stall watchdog reports; any thread */
int host_lifecycle_held_on_screen(void);
/* gpu_metal.m (display.frame_deadline): the frame's work has ended; nothing on a Vision Pro */
void gpu_metal_frame_deadline_end(void);
/* the calling thread is about to run UIKit's own loop: leave the frame workgroup, join again at the next frame */
void gpu_metal_frame_deadline_leave(void);
/* a UIKit dialog is up over the game while frames go on (held 1) or has gone (0): out of the frame workgroup meanwhile */
void gpu_metal_frame_deadline_hold(int held);
void host_sdl_audio_pause(int paused);
/* the runner's pinned display (HALO_HOST_DISPLAY, host_main.m): the drawable size the guest is told */
void host_sdl_pin_window_pixels(int width, int height);
/* a tvOS profile's built-in output cap (display.output_height, host_output_cap.h): pinned as above, and the
   size gpu_metal.m gives the layer's drawable; host_sdl_output_cap is 0 when there is none */
void host_sdl_cap_output(int width, int height);
void host_sdl_uncap_output(void);
int host_sdl_output_cap(int *width, int *height);
/* the built-in output's own size, before any cap, and the cap last asked for (0: none), whether or not it lowered
   the drawable: a cap at or above the panel's height is asked for and changes nothing */
void host_sdl_output_native(int width, int height, int requested_cap);
void host_sdl_native_output(int *width, int *height);
int host_sdl_output_cap_requested(void);
/* host_gpu_dispatch.c, the Metal backend's side operations (gpu_backend.h): a built-in output cap (0: none) or
   upscaler (0 bilinear, 1 MetalFX) to change to as the game runs, the cap between frames (host_external_commit), a cap
   below zero forgetting one still waiting; 1 once nothing asked for is still waiting. The benchmark's display
   variants use them (host_benchmark.m). Game thread. */
void host_gpu_request_output_cap(int cap);
void host_gpu_output_cap_commit(void);
int host_gpu_output_cap_settled(void);
/* Game-thread query after GPU initialization, including validation wrappers. */
int host_gpu_metal_active(void);
/* 1 when the encode queue is in front of the Metal backend now (it is chosen before the backend's initialize and may
change at a frame start after a map load: host_encode_thread_scene) */
int host_gpu_encode_queue_on(void);
/* debug.stereo_replay: the guest's imports for d3d8_device.c's halo_stereo_replay_* (guest_host.h), on the encode
queue's spans (gpu_queue.h) */
uint32_t host_stereo_replay_begin(void);
void host_stereo_replay_eye(uint32_t eye);
void host_stereo_replay_constants(uint32_t first, uint32_t count, const void *values);
void host_stereo_replay_constants_end(uint32_t first, uint32_t count);
uint32_t host_stereo_replay_end(uint32_t count, const uint32_t *from, const uint32_t *to);
void host_stereo_replay_live_end(void);
int host_gpu_encode_queue_possible(void);
/* the encode thread was switched on or off: a development build's one-thread check starts again */
void gpu_metal_encode_owner_reset(void);
/* the frame deadline workgroup around a switch of the encode thread (gpu_metal.m): before it, on the game thread, and as
the encode thread ends, on that thread */
void gpu_metal_frame_deadline_before_switch(void);
void gpu_metal_frame_deadline_encode_thread_ending(void);
/* with debug.encode_thread = "thread", when the game thread last called its present (CACurrentMediaTime's clock): the
encode thread's frame-slot wait after it is a wait at the present barrier (frame_waits.h). -1 without the encode
thread, where the game thread encodes the frame itself. */
double host_gpu_present_called(void);
/* 1 with the encode thread in force now (debug.encode_thread, else display.encode_thread for the workload context): the
frame pacer's default frames in flight */
int host_gpu_encode_thread_on(void);
/* a guest import: display.encode_thread as the game resolved it for the workload context (1 thread, 0 off); the mode
changes at the next frame start (host_gpu_dispatch.c) */
void host_encode_thread_scene(int thread);
void host_gpu_set_upscaler(int metalfx);
void host_gpu_set_crt(int enabled);
int host_gpu_upscaler(void);
/* display.frame_rate (host_gpu_dispatch.c), any cap or "unlimited" in the Mac
app, a cap under the display's rate on an iPhone, an iPad or an Apple TV:
whether frames come as fast as they are drawn; the cap, 0 for none; and the
wait that holds the cap, called once a frame before it is shown, which
returns the seconds it slept */
int host_frame_rate_unlimited(void);
double host_frame_rate_cap(void);
/* Effective game setting at a safe point: 0 display, -1 unlimited, 1..1000 cap. */
void host_frame_rate_profile(int rate);
/* the most frames a second for the frames from now on: a scene class's rate from the device profile
   (gpu_frame_context, gpu_metal.m) when one is in force, else host_frame_rate_cap's; 0 for none. What the
   frame pacer spaces frames for and judges them against (host_frame_pacer.c) */
double host_frame_rate_target(void);
/* the frames a second that frames aim for when the game follows the display (display.frame_rate "display"): the
   display's rate, halved where Low Power Mode is on; 0 when unknown */
double host_frame_rate_display_target(void);
/* whether Low Power Mode's frame rate is in force for the frames from now on (low_power.h, host_gpu_dispatch.c:
   host_frame_rate_cap and host_frame_rate_target then hold its halved rate) */
int host_frame_rate_low_power(void);
/* host_frame_rate_target in frames a second, the display's rate (as Low Power Mode leaves it) where that is 0; 0 when
   unknown. What performance reports and benchmark runs record as the frame rate target */
double host_frame_rate_effective(void);
void host_frame_rate_scene(double rate);
double host_frame_rate_limit(void);
/* a benchmark case's display.frame_rate for the runs from now on (frames a second, as the configuration's would be
   taken on this device), or 0 to go back to the configuration's */
void host_frame_rate_override(double rate);
/* 1 while a benchmark case's rate is in force (the profile's scene-class and workload rates then do not apply) */
int host_frame_rate_overridden(void);
void host_frame_counter_start(int fixed_timestep, int metal);
void host_frame_counter_show(unsigned long frame);
void host_frame_counter_stop(void);
void host_frame_counter_sample(double interval, double cpu, double gpu);
int host_ios_gamepads(uint32_t *out, int capacity);
void host_spatial_rumble_hold(int hold);
int host_spatial_sense_menus_held(void);
int host_spatial_owns_sense_controllers(void);
int host_sdl_controller_aim_owns(uint32_t id);
int host_ios_gamepad_type(struct SDL_Gamepad *pad);
/* The physical pad merged behind touch/remote, or NULL for touch alone. */
struct SDL_Gamepad *host_ios_gamepad_physical(struct SDL_Gamepad *pad);
/* The same pad's SDL id whether or not touch glyphs are up, or 0 for touch/remote alone. */
uint32_t host_ios_gamepad_id(struct SDL_Gamepad *pad);
int host_ios_gamepad_axis(struct SDL_Gamepad *pad, int axis);
int host_ios_gamepad_button(struct SDL_Gamepad *pad, int button);
void host_ios_touch_frame(void);
int host_linux_errno(int native_errno);
/* posix_net.c: the system link interface's address and netmask, network byte order; 0 if none */
int host_ranked_interface(uint32_t *address, uint32_t *netmask);
void host_install_signal_handlers(void);
uint32_t host_guest_invoke(uintptr_t function, uint32_t a, uint32_t b, uint32_t c, uint32_t d, uintptr_t arena);
uint32_t host_guest_on_stack(uintptr_t function, uint32_t argument, uintptr_t arena, void *stack_top);
/* host_tv.m: a menu's text field asked for with tvOS's dialog (on: shown,
with its title, text and whether it is a password's; off: dismissed; 0 if
it cannot be shown yet, to be asked again), and its text once it is done: 1
and the text, 2 if canceled, 0 while neither (each result is given once) */
int host_tv_text_prompt(int on, const char *title, const char *text, int masked);
int host_tv_text_result(char *buffer, uint32_t size);
void host_tv_text_prompt_tick(void);
#endif
