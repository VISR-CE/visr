/*
GUEST_HOST.H

The host services the guest imports (the guest's view; the host defines
them in port/ios/host). Every name here must also be listed in
port/ios/host_imports.list, which generates the import stubs.

Parameter types follow the rules in halo_guest_abi.h: 32-bit values are
int or unsigned int, 64-bit values long long, and pointers are passed as
they are. The GPU backend's (host_gpu_*) are gpu.h's own: fixed-width
types, and structs both sides lay out alike (tools/ios_test.py pins the
layouts).
*/

#ifndef __GUEST_HOST_H
#define __GUEST_HOST_H

#include <stdbool.h>

#include "gpu.h"
#include "../../game_perf_graphics.h"
#include "../../shader_observations.h"
#include "halo_stereo.h"
#include "photo_overlay.h"
#include "halo_spatial.h"
#include "halo_host_pointer.h"

/* Whether the current output is an external display (context values are never saved). */
int host_device_profile_pending(char *values, unsigned long capacity, char *version, unsigned long size);
void host_device_profile_applied(int point, int networked, int changed, int metalfx, int frame_rate);
int host_external_active(void);
/* iOS/iPadOS only; other Apple hosts keep landscape display limits. */
int host_display_supports_portrait(void);
/* Fractions of the window: left, right, top, bottom; zero on an external display. */
void host_external_safe_insets(float *insets);
/* allow_pause: what a Start press would do now (0 nothing wanted, 1 open the pause menu over a game that goes on,
2 open it and stop the game; port/ios/host/host_auto_pause.h) */
void host_external_commit(int allow_pause);
/* dynamic resolution (port/ios/host/host_perf_hooks.c): asked between frames
(d3d8_device.c's screen_mode_choose) with the lines the scene would render at
without it, or 0 when this frame cannot scale (refused: d3d8_device.c's
dynamic_resolution_refused). The lines the next frames' scene renders at, from
the floor to the ceiling; 0 when dynamic resolution is off, and the targets
stay as before. -1 asks only whether it is on: 1 or 0 */
int host_dynamic_resolution_lines(int ceiling_lines);
void host_dynamic_resolution_scene(int enabled, int floor_lines);
/* the frames in flight in force while the frame rate is 30 or lower (port/ios/host/host_frame_pacer.c): 1 or 2, 0 for display.frames_in_flight's */
void host_frames_in_flight_scene(int at_30);
/* display.late_start and display.late_start_rate in force for the workload context and scene class (port/ios/host/host_frame_pacer.c): mode 0 unset, 1 false, 2 true, 3 extended, 4 extended_all */
void host_late_start_scene(int mode, int rate);
/* the game held its frame this many seconds for its own frame rate, since the frame's start: a wait, not the frame's work (port/ios/host/host_frame_pacer.c) */
void host_frame_held(double seconds);
/* that hold ended BLANKS vertical blanks after the hold before (0: the first); a render capture records it (port/ios/host/host_gpu_dispatch.c) */
void host_frame_hold_blanks(int blanks);
/* display.encode_thread in force for the workload context: 1 thread, 0 off; the host switches at the next frame start (port/ios/host/host_gpu_dispatch.c) */
void host_encode_thread_scene(int thread);

/* Only gameplay touch controls are suppressed; native dialogs remain interactive. */
void host_touch_replay_active(int active);

/* ---------- process */

/* 1 when the host target was built with development hooks, otherwise 0. */
int host_development_hooks(void);
int host_photo_mode_available(void);
/* struct photo_overlay_state (photo_overlay.h) crosses as it is: every field is four bytes on both ABIs. */
void host_photo_mode_overlay(const struct photo_overlay_state *state);
/* Map pictures: 1 holds off App Nap and idle display sleep until 0. */
void host_map_pictures_keep_awake(int on);
/* Persisted disc-import stage; progress and completion are posted from the game thread. */
int host_map_pictures_import_stage(void);
int host_map_pictures_begin_refresh(void);
void host_map_pictures_import_progress(int done, int total, const char *name);
void host_map_pictures_import_done(int rendered, int cached, int failed);
/* The framings feed's verified map-framings.json for a custom map's "blake2b:" key: 1 with its path, else 0. */
int host_map_framings_feed_path(const char *key, char *path, unsigned int size);

/* performs a Linux system call on the guest's behalf, converting the
structures whose layout differs; returns the raw result (-errno on failure) */
long long host_syscall(long long number, long long a, long long b, long long c,
	long long d, long long e, long long f);

/* Stable runtime log priorities; translated by the native host. */
void host_log(int priority, const char *text);
void host_abort(const char *reason) __attribute__((noreturn));
/* the game halted (halt_and_catch_fire, source/main/main.c) with messages, its
recent errors: a native crash with them as the reason, unless debug.halt_screen
asks for the game's halt screen, when it returns 0 (port/ios/host/host_crash.h) */
int host_guest_halt(const char *messages);
/* a level failed to load (main_new_map, source/main/main.c): a message for the
player, as host_fatal shows, not a crash; messages are the game's recent errors */
void host_map_load_failed(const char *map_name, const char *messages) __attribute__((noreturn));
void host_exit(int code) __attribute__((noreturn));
/* 1 after main_game_render finishes, 0 before main_pregame_render draws.
   The host waits for the following presentation before accepting trial data. */
void host_data_updates_frame_ready(int ready);
/* display.turn_warp, the turn-warp presenter (port/ios/host/host_turn_warp.h) */
int host_turn_warp_active(void);
int host_auto_pause_start(void);
void host_auto_pause_start_does(int allow_pause);
int host_turn_warp_presenting(void);
void host_turn_warp_guard(float free_ticks, int cut, int carried);
void host_turn_warp_bars(float fraction);
float host_turn_warp_take(void);
float host_turn_warp_rate(void);
float host_turn_warp_take_pitch(float scale);
float host_turn_warp_rate_pitch(void);
void host_turn_warp_position(float x, float y, float z, float yaw, float added_pitch, int tick, float p22, float p32);
void host_turn_warp_mouse_take(float yaw_per_pixel, float pitch_per_pixel, float unread_x, float unread_y);
void host_turn_warp_held(int held);
void host_turn_warp_look(const float *values, int count);
float host_turn_warp_overscan_drawn(void);
int host_turn_warp_option(int which);
void host_turn_warp_label(char *text, unsigned long size);
float host_turn_warp_age(void);
float host_turn_warp_shown_in(void);
float host_turn_warp_middle(float x, float y, float z, int tick, float *added);
void host_turn_warp_camera(float pitch, float added_yaw, float tangent_x, float tangent_y);
/* the benchmark's CPU split (host_benchmark.h): main_loop's marks around its
ticks (0 and 1, with how many ran) and its render (2 and 3), and the D3D8
device's translation time within the render (4, in nanoseconds) */
void host_frame_cpu_phase(int phase, int ticks);
void host_perf_hooks_loading(int loading);
void host_perf_reports_activate(const char *map_name, int suppressed);
void host_perf_reports_identity(const char *resolved_path);
void host_perf_reports_graphics_snapshot(const struct game_perf_graphics_snapshot *snapshot);

/* 1 once for each memory warning since the last call, else 0 (the texture
   cache drops what was not drawn lately), and the memory left to the app in
   MB (-1: not known) */
int host_memory_pressure_poll(void);
int host_memory_available_megabytes(void);

int host_external_cycle(int direction);
int host_external_force(const char *mode);
void host_external_mode_label(char *text, unsigned long size);

/* ---------- the device benchmark (port/ios/host/host_benchmark.m; the guest's
side is port/linux/src/benchmark_suite.c) */

/* starts a suite ("quick" or "full"), or carries on the one the journal says
was cut off, on a device whose display has drawable_lines lines and whose
settings in force are the rest; 0 if the benchmark cannot run now (the log
says why) */
int host_benchmark_start(const char *mode, int drawable_lines, int base_lines, int anisotropy, int shadow_size,
	int model_lod_max);
/* the next run as text ("scene=a10-crew map=a10 difficulty=hard recording=a10-bench
lead=0 seconds=0 lines=540 anisotropy=4 shadow=256 lod=1"), after the pause
between runs; 0 once the suite is over and its report written */
/* 3 waits for an output switch; 4 asks the guest to restart with its committed output sizing. */
int host_benchmark_next(char *text, unsigned int size);
/* The game's map-load workload decision (halo_workload_decide), retained for the run record. */
void host_benchmark_workload(int variable);
void host_benchmark_phase(int phase);
/* the measured window opens (1) or closes (0); the render size it drew at */
void host_benchmark_window(int open, int width, int height, int opened_tick);
/* Bounded resolved graphics JSON, published only during an open measured window. */
void host_benchmark_graphics(const char *json);
/* how closely the run's replay followed its take (benchmark_replay.h), as JSON; before host_benchmark_end */
void host_benchmark_replay(const char *json);
/* the run is over: a status by name (benchmark_plan.h) and a note for the report */
void host_benchmark_end(const char *status, const char *note);
/* A fatal guest assertion seals the active run and writes a failed partial report immediately. */
void host_benchmark_fault(const char *note);
/* debug.benchmark_offscreen: the setting, and whether debug.benchmark_suite
names a suite; 1 when the host honors it (host_benchmark.h) */
int host_benchmark_offscreen_request(int setting, int suite_named);
/* a presented run inside an offscreen suite, and the game after it: the frames shown in real time (on) or
not; 1 when the guest's clock follows (host_benchmark.h) */
int host_benchmark_presented(int on);
/* debug.fixed_timestep: the microseconds a frame's end waited for the game's workers to go idle (worker_wait_ms) */
void host_benchmark_worker_wait(uint32_t microseconds);
/* the host's errno on this thread, after a call to a host function */
int host_errno(void);

/* ---------- threads

The guest's thread pointer (its struct pthread) is kept by the host for
each thread. */

unsigned int host_get_tp(void);
void host_set_tp(unsigned int thread);
/* starts a host thread with a stack in guest memory that calls the image's
__guest_thread_start(thread); returns 0 or an errno value */
int host_thread_create(unsigned int thread, unsigned int stack_size);
/* lowers only the calling speculative worker to background QoS */
void host_thread_background(void);

/* ---------- the app's memory (port/ios/host/host_memory.c)

For the replacement textures' budget (port/linux/src/texture_replacement_cache.h). */

/* the device's memory, in MB; 0 where the system doesn't say (the memory left
to the app is host_memory_available_megabytes, above) */
unsigned int host_memory_physical_megabytes(void);

/* ---------- memory write tracking (port/linux/src/memory_watch.c) */

void host_memory_watch_initialize(void);
void host_memory_watch_protect(unsigned int address, unsigned int size);
unsigned int host_memory_watch_generation(unsigned int address, unsigned int size);
unsigned int host_memory_watch_serial(void);
void host_memory_watch_prepare_write(unsigned int address, unsigned int size);
void host_memory_watch_forget(unsigned int address, unsigned int size);

/* ---------- SDL (guest/runtime/guest_sdl.c)

Window, context, gamepad and audio stream objects are small integer
handles on this side. */

int host_sdl_init(unsigned int flags);
int host_sdl_set_hint(const char *name, const char *value);
void host_sdl_get_error(char *buffer, unsigned int size);
long long host_sdl_ticks(void);
long long host_sdl_thread_id(void);
unsigned int host_sdl_create_window(const char *title, int width, int height, long long flags);
void host_sdl_window_size_in_pixels(unsigned int window, int *width, int *height);
int host_sdl_menu_height_points(void);
/* Current native Mac display maximum; 0 keeps other hosts' menu behavior. */
int host_sdl_display_max_fps(void);
/* What frames aim for when following the display: its refresh rate, halved in Low Power Mode; 0 when unknown. */
int host_sdl_display_target_fps(void);
int host_sdl_set_relative_mouse(unsigned int window, int enabled);
int host_sdl_gl_set_attribute(int attribute, int value);
unsigned int host_sdl_gl_create_context(unsigned int window);
int host_sdl_gl_make_current(unsigned int window, unsigned int context);
int host_sdl_gl_set_swap_interval(int interval);
int host_sdl_gl_swap_window(unsigned int window);
int host_sdl_poll_event(void *event);
int host_sdl_set_clipboard_text(const char *text);
void host_sdl_get_clipboard_text(char *buffer, unsigned int size);
/* the system's keyboard up for a menu's text field (its title, its text,
and the kind of text it takes, halo_text_field.h), or put away (xinput_sdl.c's
platform_text_field). On a phone, a tablet or a headset its keys come as key
events; an Apple TV asks with a dialog of its own (host_tv.m), whose text
host_sdl_text_result gives once it is done: 1 and the text, 2 if it was
canceled, 3 for touch Done, 4 for touch Return, 0 while there is none.
touch is the guest's answer to whether the menus' input is a finger
(platform_text_touch): then a phone or a tablet asks with its own prompt,
whose text host_sdl_text_result gives too. The host takes that answer and
never works it out again from the attached devices, which can disagree with
the input the menus show */
void host_sdl_text_input(int on, const char *title, const char *text, int kind, int touch);
int host_sdl_text_result(char *buffer, unsigned int size);

/* ---------- fingers and pointer devices in the menus (d3d8_device.c's halo_ui_pointer_update)

struct host_ui_pointer crosses as it is (halo_host_pointer.h asserts its size). */

/* fills what the host's fingers and pointer devices did since the last call;
active stays 0 where the host has none */
void host_ui_pointer_read(struct host_ui_pointer *pointer);
/* the menus acted on the pointer: a host_ui_pointer_feedback_kind, for the Taptic Engine */
void host_ui_pointer_feedback(int kind);
/* the keyboard's keys by name (the controls' bindings, xinput_sdl.c) */
void host_sdl_scancode_name(int scancode, char *buffer, unsigned int size);
int host_sdl_scancode_from_name(const char *name);
int host_sdl_show_toast(const char *message, int duration, int gravity, int x, int y);
int host_sdl_show_simple_message_box(unsigned int flags, const char *title, const char *message);
/* a message with one or two buttons (first, then second, or NULL): the
index of the one pressed, or -1 */
int host_sdl_show_message_box(unsigned int flags, const char *title, const char *message, const char *first,
	const char *second);
int host_sdl_get_gamepads(unsigned int *ids, int capacity);
/* the game thread's controller reads (xinput_sdl.c) bring SDL's controller state up to date first */
void host_sdl_update_joysticks(void);
int host_menu_keyboard(void);
int host_menu_touch(void);
int host_menu_controller(void);
unsigned int host_sdl_open_gamepad(unsigned int id);
unsigned int host_sdl_gamepad_from_id(unsigned int id);
int host_sdl_gamepad_axis(unsigned int gamepad, int axis);
int host_sdl_gamepad_button(unsigned int gamepad, int button);
int host_sdl_gamepad_type(unsigned int gamepad);
unsigned int host_sdl_gamepad_id(unsigned int gamepad);
int host_sdl_gamepad_glyph(unsigned int gamepad, int physical, const char *family, char *label, unsigned int size, int player, int menus);
int host_controller_glyph_raster(int kind, const char *label, int width, int height, unsigned char *pixels);
int host_sdl_rumble_gamepad(unsigned int gamepad, unsigned int low, unsigned int high, unsigned int milliseconds);
/* callback: void (*)(void *userdata, unsigned int stream, int additional, int total),
called on the audio thread */
unsigned int host_sdl_open_audio_stream(unsigned int device, const void *spec, unsigned int callback, unsigned int userdata);
int host_sdl_put_audio_stream_data(unsigned int stream, const void *data, int length);
int host_sdl_resume_audio_stream_device(unsigned int stream);
void host_sdl_destroy_audio_stream(unsigned int stream);
/* a count that moves each time a sound device that would not open is worth another try */
int host_sdl_audio_open_chances(void);

/* ---------- the GPU backend (gpu.h), which runs in the host from step 4: each
gpu_* function is the host_gpu_* import of the same signature (guest_gpu.c;
tools/ios_bridges.py maps the import back to gpu_*) */

gpu_texture host_gpu_texture_create(const struct gpu_texture_description *description);
void host_gpu_texture_upload(gpu_texture texture, uint32_t face, uint32_t level, const void *data, uint32_t size);
void host_gpu_texture_upload_rows(gpu_texture texture, uint32_t level, uint32_t y, uint32_t rows, const void *data, uint32_t size);
void host_gpu_texture_copy_level(gpu_texture source, gpu_texture destination, uint32_t level);
void host_gpu_texture_copy_rects(gpu_texture source, const struct gpu_texture_copy *copies, uint32_t count);
void host_gpu_texture_generate_mipmaps(gpu_texture texture, uint32_t base_level);
void host_gpu_texture_destroy(gpu_texture texture);
uint32_t host_gpu_texture_read(gpu_texture texture, void *pixels, uint32_t size);
void host_gpu_texture_set_content(gpu_texture texture, uint32_t width, uint32_t height);
void host_gpu_texture_multisample(gpu_texture texture, uint32_t samples);
gpu_buffer host_gpu_buffer_create(uint32_t size);
void host_gpu_buffer_write(gpu_buffer buffer, uint32_t offset, uint32_t size, const void *data, uint32_t flags);
void host_gpu_stream_reserve(uint32_t vertex_bytes, uint32_t index_bytes);
uint32_t host_gpu_stream(uint32_t kind, const void *data, uint32_t size, gpu_buffer *buffer);
gpu_shader host_gpu_shader_create(uint32_t stage, const char *source);
void host_gpu_clear(const struct gpu_clear *clear, const struct gpu_rect *rectangles, uint32_t count);
uint32_t host_gpu_draw(const struct gpu_draw *draw, const struct gpu_constant_store *constants, const struct gpu_uniforms *uniforms);
void host_gpu_visibility_begin(void);
void host_gpu_visibility_end(uint32_t slot);
uint32_t host_gpu_visibility_result(uint32_t slot, uint32_t *samples);
void host_gpu_flush(void);
void host_gpu_upscale(gpu_texture source, gpu_texture destination, const struct gpu_rect *area, uint32_t anti_alias);
uint32_t host_gpu_anti_alias_prepare(uint32_t method, const char *smaa_shader, const void *area_texels, const void *search_texels);
void host_gpu_anti_alias(uint32_t method, gpu_texture target, const struct gpu_rect *rect);
uint32_t host_gpu_vertical_blank_wait(void);
uint32_t host_gpu_companion_size(uint32_t *width, uint32_t *height);
void host_gpu_companion_set(gpu_texture target);
/* Normalized xywh player viewports for the optional Duo presenter. */
void host_duo_dual_viewports(uint32_t count, const float *rects);
void host_duo_dual_local_players(uint32_t count);
bool host_duo_dual_able(void);
bool host_duo_dual_question(void);
bool host_duo_dual_closed(void);
void host_duo_dual_answer(uint32_t yes);
bool host_duo_dual_notice_take(void);
struct halo_view_display;
bool host_duo_dual_cover_insets(float *out);
int host_duo_dual_holes(float *out);
bool host_duo_dual_view_displays(struct halo_view_display *out);
void host_gpu_frame_start(void);
uint32_t host_gpu_present(gpu_texture back_buffer);
uint32_t host_gpu_present_stereo(const struct gpu_stereo_present *present);
uint32_t host_gpu_call_count_take(void);
uint32_t host_gpu_warm_list_read(const char *name, char *text, uint32_t size);
void host_gpu_warm_begin(void);
void host_gpu_pipeline_warm(const struct gpu_pipeline_description *description);
void host_gpu_warm_end(void);
uint32_t host_gpu_pipeline_built_take(struct gpu_pipeline_description *description);
void host_gpu_frame_context(uint32_t scene_class, uint32_t frame_rate, const char *level);
uint32_t host_gpu_compiles_outstanding(void);
void host_gpu_compile_progress(uint32_t action, struct gpu_compile_progress *progress);
void host_gpu_initialize(uint32_t flags, struct gpu_capabilities *capabilities);
/* Effective presentation settings, committed between frames by halo_screen_commit. */
void host_graphics_apply(int metalfx, int crt, int frame_rate);
/* debug.ssao (spike; port/linux/src/d3d8_device.c, gpu_metal.m): ambient occlusion from the scene's depth into its
color, after the level's lightmap pass; count floats of the view's rectangle, camera and tuning */
void host_ssao_apply(gpu_texture color, gpu_texture depth, const float *parameters, uint32_t count);
/* soft particle edges (display.soft_particles; port/linux/src/d3d8_device.c, gpu_metal.m): the scene's depth kept
as view distances for the transparent geometry drawn next (count floats: near, far, the projection's depth row, the
fade distance, the distances' scale); 1 when it was. Finish ends it */
uint32_t host_soft_depth_prepare(gpu_texture depth, const float *parameters, uint32_t count);
void host_soft_depth_finish(void);
/* flashlight shadow maps (display.flashlight_shadows; port/linux/src/d3d8_device.c, gpu_metal.m): the map
and count floats for the light draws that follow (nv2a_psh.c's light map block); a count of 0 ends it */
void host_light_map_bind(gpu_texture map, const float *values, uint32_t count);
/* debug.stereo_replay (port/linux/src/d3d8_device.c's halo_stereo_replay_*, the iOS host's gpu_queue.h): begin
opens a span for eye 0's pass and answers its mode (HALO_STEREO_REPLAY_*; OFF opens none); eye marks the calls
after it for one eye (HALO_STEREO_REPLAY_EYE_*) or both; constants holds eye 1's values for count registers from
first (c[0] first) in the replay, and constants_end ends that; end closes the span with the textures eye 1's
calls use for eye 0's, answering 1 when it is replayed; live_end ends verify's live eye 1 */
uint32_t host_stereo_replay_begin(void);
void host_stereo_replay_eye(uint32_t eye);
void host_stereo_replay_constants(uint32_t first, uint32_t count, const void *values);
void host_stereo_replay_constants_end(uint32_t first, uint32_t count);
uint32_t host_stereo_replay_end(uint32_t count, const uint32_t *from, const uint32_t *to);
void host_stereo_replay_live_end(void);
/* traced object shadows (display.traced_shadows; port/linux/game/traced_shadow_casters.c, d3d8_device.c, gpu_metal.m):
whether the GPU can trace them (any_gpu: also without ray tracing hardware); one record of
port/linux/src/traced_shadows_format.h; and the traced term filtered and multiplied into the scene's color */
uint32_t host_traced_shadows_ready(uint32_t any_gpu);
void host_traced_shadows_data(uint32_t kind, uint32_t id, const void *bytes, uint32_t size);
void host_traced_shadows_resolve(gpu_texture color, gpu_texture depth, gpu_texture term, const float *values,
	uint32_t count);

/* ---------- stereo (port/linux/game/stereo.c; the host's port/ios/host/host_stereo.m)

struct halo_stereo_frame crosses as it is (tools/ios_test.py pins its layout). */

/* HEAD mode, at the game's frame begin: opens the Compositor's next frame and
fills the eyes and the head's turn from it; eye_count stays 0 without one */
void host_stereo_frame(struct halo_stereo_frame *frame);
/* at the game's frame begin: 1 while the player has entered VR from the
window (Apple Vision Pro's Enter VR), when display.stereo's "off" becomes
HEAD mode (halo_stereo_mode_entered); 0 on every other platform */
int host_stereo_entered(void);
/* Negative quality queries the runtime target; nonnegative quality sets it. */
float host_stereo_render_quality(float quality);
/* debug.knob_cycle's present dither (debug.present_dither): 0 off, 1 where the frame has more bits than the layer */
void host_present_dither_set(int on);
/* HDR light sources: 1 when the built-in output can show the float scene above white (gpu_metal.m, hdr_light.h) */
int host_hdr_output(void);
/* the built-in output's present limit in linear light: min(current headroom, ceiling), 1.0 unless the layer is float */
float host_hdr_limit(void);
/* debug.knob_cycle's cadence: the Compositor's frame repeat count (0 to 3), from the next frame; logged when it lands */
void host_stereo_frame_repeat_set(int repeat);
/* the map's workload decision (halo_workload_decide) and the return to the menu: the steady-cadence trigger
(log only) evaluates only a variable (multiplayer) context, and starts again with each map */
void host_stereo_cadence_workload(int variable);
void host_stereo_network_game(int in_network_game);
void host_stereo_ab_change(const char *method, float quality, int shadows);


/* Fixed-width spatial samples and feedback cross the host/guest boundary unchanged. */
void host_spatial_sample(int kind, struct halo_spatial_sample *sample);
void host_spatial_feedback(const struct halo_spatial_feedback *feedback);

/* ---------- Bink movies (guest_bink.c; the host's port/ios/host/host_bink.c)

One movie at a time, decoded in the host (port/runtime/bink_decoder.h, whose
functions these are). A host built without the decoder opens nothing. */

/* 32-bit members only: the same layout on both sides */
struct host_bink_information
{
	unsigned int width, height;
	unsigned int frame_count;
	unsigned int frame_rate, frame_rate_divisor;
	unsigned int audio_rate, audio_channels;
};

/* path is a host path; 1 if the movie opened */
int host_bink_open(const char *path, struct host_bink_information *information);
void host_bink_close(void);
int host_bink_decode_frame(void);
/* the last frame decoded as X8R8G8B8, into guest memory */
void host_bink_copy_frame(void *pixels, int pitch, int height);
int host_bink_audio_read(short *samples, int capacity, unsigned int until);
void host_bink_audio_skip(unsigned int position);

/* iCloud settings share the host preference; status is copied into guest memory. */
int host_sdl_cloud_saves_enabled(void);
void host_sdl_cloud_saves_set_enabled(int enabled);
void host_sdl_cloud_saves_status(char *buffer, unsigned int size);
/* The saved game's one writer (port/runtime/save_writer.h). Paths are host paths (platform_translate_path);
   session_path is any path in the session folder. checkpoint_store: the host keeps a copy of the image as the
   session's checkpoint (1; 0 when it cannot), and a target_path makes it the profile's saved game too, written
   by a host thread (NULL: it stays a checkpoint only). checkpoint_load: that copy, into image, for a revert (0:
   there is none). write_now is Save and Quit: the image is the saved game before it returns 1; 0, and the saved
   game is the one it was. */
int host_save_checkpoint_store(const void *image, unsigned int size, const char *session_path, const char *target_path);
int host_save_checkpoint_load(void *image, unsigned int size);
int host_save_write_now(const char *session_path, const char *target_path, const void *image, unsigned int size);
/* A profile is about to be deleted (XDeleteSaveGame), before its folder's files are listed: a checkpoint
   still being written to its saved game is withdrawn and waited for, so the folder can be emptied and go. */
void host_save_withdraw_folder(const char *folder_path);
/* The folder's files are about to go, one by one: the Apple TV's backup of the small files notes it, so the next
   launch does not put them back if the app ends before the backup is brought up to date. Nothing on the other
   platforms. */
void host_save_folder_removing(const char *folder_path);
/* That folder is gone (a delete, or a rename's old name): the Apple TV's backup of the small files is brought up to
   date at once, on a host thread, so the next launch does not put the folder back. Nothing on the other platforms. */
void host_save_folder_removed(void);
/* 1 once a checkpoint of this run could not be made the profile's saved game (a full disk). */
int host_save_checkpoint_failed(void);
/* A profile's or a game type's file, by the same writer: data is the whole file at target_path before this
   returns 1 (through a temporary file in the session folder, synced, renamed into place); 0, and the file is
   whatever it was. copy_file is the same for a file already on the disk (from_path's bytes become to_path,
   a piece at a time, with no copy in the game's memory). file_pending brackets a write a thread of the game's is about to make (1 when it is asked
   for, -1 when the thread is done), so the host can wait for it when the app is left. */
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size);
int host_save_copy_file(const char *session_path, const char *from_path, const char *to_path);
void host_save_file_pending(int change);
/* 1 while a saved game or such a file is queued, being written or pending; it does not wait. */
int host_save_writes_pending(void);
/* config.toml's read-modify-write lock (the game and the host's Settings switch both change the file): a descriptor
   to give back to host_config_file_unlock, or -1 when there is no lock to take (the write goes ahead) */
int host_config_file_lock(const char *path);
void host_config_file_unlock(int descriptor);
/* the menus' SEND LOG row: starts the upload of the log to iCloud; the row's text (its progress, the code or why not) */
void host_sdl_send_log_start(void);
/* the About screen's website row: opens https://visr.gg/ in the default browser (not on the Apple TV) */
void host_sdl_open_website(int page);
void host_sdl_send_log_status(char *buffer, unsigned int size);
/* the app's build description (numeric version for releases), copied into guest memory: the main menu shows it */
void host_sdl_app_version(char *buffer, unsigned int size);
void host_sdl_app_build(char *buffer, unsigned int size);
/* 1 on an iPhone (the phone idiom), 0 on every other device: split screen needs a controller per extra player there */
int host_sdl_is_phone(void);
/* real game controllers connected, by GameController (no keyboard, virtual or snapshot devices) */
int host_gamepad_physical_count(void);

int host_astc_texture_key(const void *source, unsigned int format, unsigned int width, unsigned int height, unsigned int levels, unsigned int faces, unsigned int source_face_bytes, void *key);
int host_astc_texture_read(const void *key, void *bytes, unsigned int size);
unsigned long long host_astc_texture_generation(void);
/* the upscaler's record for a texture (its level-0 hash and size): level 0 as RGBA8 in rgba, which may be NULL to ask
   only for its size; returns its width in the high 32 bits and height in the low, 0 for no intact record */
unsigned long long host_texture_record_rgba(unsigned long long hash, unsigned int width, unsigned int height, void *rgba, unsigned int capacity);

/* Original-texture preparation; paths are copied by the host bridge. */
void host_astc_map_arrived(const char *path);
void host_astc_map_will_load(const char *name);
void host_astc_game_started(void);
/* The on-device upscaler (port/ios/host/host_texture_upscale.h): a pause is not gameplay; the loading screen's wait
   before a level; whether a level's textures are all ready to play upscaled. */
void host_texture_upscale_paused(int paused);
int host_texture_upscale_level_begin(const char *name);
int host_texture_upscale_level_poll(unsigned long long *done, unsigned long long *total);
void host_texture_upscale_level_end(int skipped);
int host_texture_upscale_level_ready(void);
void host_texture_cache_directory(char *text, unsigned long size);

#endif

uint32_t host_shader_observation_activate(const char *map_name, int suppressed, char *map_key, uint32_t map_key_size);
void host_shader_observation_append(uint32_t token, const struct shader_observation *descriptor);
int host_shader_observation_recording(void);
