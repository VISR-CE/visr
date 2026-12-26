#pragma once
/* Native host services; SDL owns the Cocoa window and Metal view. */
const char *host_macos_data_root(void);
void host_macos_install(void);
void host_macos_window_ready(void *sdl_window);
/* Keeps the layer of SDL's Metal view at the view's size and scale, in SDL's place (it is told not to). Main thread only. */
void host_macos_metal_view_ready(void *sdl_window, void *metal_view);
double host_macos_refresh_rate(void);
/* Native screen pixels, available before SDL creates the game window. Main thread only. */
void host_macos_screen_size(int *width, int *height);
#ifdef HALO_DEVELOPMENT_HOOKS
struct photo_overlay_state;
/* Photo mode's guides, landmark count and reticle over the game view (development builds only); any thread. */
void host_macos_photo_overlay(const struct photo_overlay_state *state);
#endif
#ifdef __OBJC__
@class CADisplayLink;
@class NSWindow;
/* Create on the main thread; caller schedules and invalidates on its pacing thread. */
CADisplayLink *host_macos_display_link(id target, SEL selector);
/* the window the game draws in, or nil. Main thread only */
NSWindow *host_macos_game_window(void);
#endif
