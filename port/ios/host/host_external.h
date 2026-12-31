/* External output lifecycle. Scene state is owned by main; game adapters marshal to it.
   A pending output becomes current only at the guest's screen commit. */
#pragma once
#include <stddef.h>
struct host_external_snapshot {
    int external, width, height, refresh_hertz;
    unsigned generation;
    char name[128], reason[32]; /* name: the kind of display (host_report_text.h), empty for the device's own */
    struct { int width, height; } modes[64];
    int mode_count;
};
void host_external_install(void);
/* The launch menu is up: show the splash on an external display until the game attaches. */
void host_external_menu_splash(void);
void host_external_attach(void *sdl_window, int metal);
void host_external_poll(void);
void host_external_commit(int allow_pause);
/* The screen the app's own window is on: its pixel size, highest rate and panel name ("panel", "panel_cover" or
   "panel_inner", from the hinge). valid is 0 until the window exists and where there is no such window. */
struct host_device_screen { int valid; double width, height; long maximum_frames; char panel[16]; };
void host_external_device_screen(struct host_device_screen *out);
/* The display topology derived from what the system reports now (host_topology_model.h): shadow mode, for the
   report's topology block; nothing decides from it yet. */
struct host_topology;
void host_external_topology_now(struct host_topology *out);
int host_external_active(void);
int host_external_size(int *width, int *height);
/* Any thread: 1 when the game's picture is only part of its window (a folded phone's upper half), and where. */
struct host_picture_place;
int host_external_picture_place(struct host_picture_place *out);
/* the built-in display's safe-area insets as fractions of the window: left, right, top, bottom (zeros on an external display) */
void host_external_safe_insets(float *insets);
void *host_external_phone_layer(void);
/* Borrowed UIKit objects: consume screen and scene on main while the flag is on. */
/* The output screen, falling back to the device's own screen: never NULL on iPhone and iPad, so never a
   test for an external display (use host_external_active; tools/test_external_screen_boolean.py). */
void *host_external_screen(void);
/* the UIWindowScene the renderer presents in (its display's clock drives frame pacing); NULL if unknown */
void *host_external_scene(void);
double host_external_companion_dim(void);
void host_external_snapshot(struct host_external_snapshot *out);
/* The displays the system knows of, read now (main thread): the screens besides this device's, how many of them mirror
   it, the video output in the audio route ("hdmi", "airplay" or ""), whether the external scene accessory is
   available (-1 where there is none), and the use host_external_display_use makes of all that
   (host_external_session.h). */
struct host_external_displays {
    int other_screens, mirroring_screens, accessory_available, use;
    char video_route[16];
};
void host_external_displays(struct host_external_displays *out);
int host_external_cycle(int direction);
int host_external_force(const char *mode);
int host_external_ready(void);
void host_external_mode_label(char *text, size_t size);
/* host_gpu_dispatch.c, the Metal backend's output side operation (gpu_backend.h): drains the old output before
   exchanging layers. Game thread. */
int host_gpu_output(void *layer, void *screen, int width, int height);
/* Main-only layer geometry update, inside the renderer's drained output fence. */
void host_external_output_resize(void *layer, int width, int height);
/* host_sdl.c: close and reopen the output streams (and so the device) after an audio route change. */
void host_sdl_audio_route_changed(void);
/* host_sdl.c: the same on a queue of its own, after `activate` made the audio session active; `done` (or NULL) runs
   last. An `activate` that returns 0 leaves the streams as they are. With no stream open only `done` runs. `why` is a string literal.
   Returns at once: 1 when queued, 0 while another one is under way. */
int host_sdl_audio_reopen(const char *why, int (*activate)(const char *why), void (*done)(void));
/* host_sdl.c: 1 from a reopen's request to its end; takes no lock. */
int host_sdl_audio_reopening(void);
/* host_sdl.c, for the main thread's poll: these never wait. -1 while the streams are being opened, closed or reopened. */
int host_sdl_audio_any_open(void);
int host_sdl_audio_open_count(void);
int host_thread_count(void);
/* host_sdl.c: a stream that should be playing has had no callback for over 1.5 s (now: SDL_GetTicksNS); -1 as above. */
int host_sdl_audio_stalled(unsigned long long now);
/* A system interruption (a call, Siri, an alarm) holds the sound: no sound device is opened until it is over. Any thread. */
int host_external_audio_interrupted(void);
/* host_sdl.c: the last open of a sound device failed and none has worked since; takes no lock. */
int host_sdl_audio_open_refused(void);
/* host_sdl.c: a refused open is worth another try now; takes no lock. */
void host_sdl_audio_open_chance(void);
/* host_sdl.c: how many times the app has come back to the foreground; takes no lock. */
int host_sdl_audio_returns(void);
/* host_sdl.c: every stream's stall clock starts now; takes no lock. */
void host_sdl_audio_touch(void);
