/*
HALO_VIEW_DISPLAY.H

The display a player's view is shown on, when each of two views has a display
of its own (the iPhone Duo's two-screen play, port/ios/host/host_duo_dual.m):
shared by the host, which measures it, and the guest, which lays the view out
for it.
*/

#ifndef HALO_VIEW_DISPLAY_H
#define HALO_VIEW_DISPLAY_H

#include <string.h>

/* display.two_screens says never: "off", or "false", which the host has always taken for it (an environment's value is
not checked against the setting's choices). The one reading of it, the host's (host_duo_dual_mode) and the game's
(halo_two_screens_on) */
static inline int halo_two_screens_off(const char *value)
{
	return !strcmp(value, "off") || !strcmp(value, "false");
}

struct halo_view_display
{
	float aspect;       /* width over height */
	float height_points;
	float height_pixels;
	/* left, right, top, bottom: what a camera hole, a rounded corner or the
	system covers, as fractions of the display, read at run time */
	float insets[4];
};

/* Which view the outer display shows: player 2's. Player 1 keeps the game's own screen (the upright half in the laptop
L), the one they were on before player 2 joined; view 0 is always player 1's (compute_window_bounds). A closed Duo's
one view, player 1's, is on the cover by itself (halo_view_display_closed). */
enum { HALO_VIEW_COVER = 1, HALO_VIEW_INNER = 1 - HALO_VIEW_COVER };

#ifdef __cplusplus
extern "C" {
#endif
/* the host's (the presenter decides it on its own thread, at any moment): both
views' displays (two of them), read together. FALSE, out unchanged, while the views share one
display (always, off the Duo) */
_Bool host_duo_dual_view_displays(struct halo_view_display *out);
/* the host's: the cover's part of those insets, while the cover is given the picture: one view of it, or the whole
frame (menus, loading, cinematics), which then keeps clear of both displays. FALSE, out unchanged, otherwise */
_Bool host_duo_dual_cover_insets(float *out);
/* the host's: a closed Duo with two local players (any thread) */
_Bool host_duo_dual_closed(void);
#define HALO_VIEW_HOLES 4
/* the host's: what the system says covers part of player 1's display (a camera hole), x0, y0, x1, y1 in fractions of
it: the cover while it has a view, a closed Duo's screen, else none. How many */
int host_duo_dual_holes(float *out); /* HALO_VIEW_HOLES of them */
/* the guest's: the set every reader of a frame sees, taken from the host once,
before the frame's windows are shaped (main.c), so the windows, the HUD and the
divider of one frame cannot disagree */
void halo_view_displays_latch(void);
/* display.two_screens is on (game thread): read again only when a setting changes, so a frame may ask. While it is off
the game makes no call to the host for the feature. */
_Bool halo_two_screens_on(void);
/* the same frame's answer of host_duo_dual_closed */
_Bool halo_view_display_closed(void);
/* THE answer to "does each view have a display of its own": the frame draws two views and the host shows each on its
own display. Latched with the rest, so every reader of a frame agrees: the windows, the frame's size, the HUD, the
divider, the menus' form and the pointer. Nothing asks this another way (the players, the windows or the host again:
tools/test_duo_views_separate.py refuses it) */
_Bool halo_views_separate(void);
/* a view's own display, only while halo_views_separate(); view 0 is the first local player's */
_Bool halo_view_display(int view, struct halo_view_display *out);
/* the holes in a view's display, as that frame's */
int halo_view_display_holes(int view, float (*out)[4]);
/* the frame is the two views stacked, its edges theirs (d3d8_device.c): only ever while halo_views_separate(), and not
then under a loading screen or a hand-set frame size. A fact about the frame's rectangle, for what places or sizes
something against it (compute_window_bounds, hud_split_hud_scale), never a way to ask whether the views are separate */
unsigned char halo_screen_of_views(void);
/* what the host's two displays cover, while it shows two (a whole frame on both, the menus', or a view on each), each
   side of insets raised to it where that is deeper; never the cover's while it shows the whole frame (it fits that frame itself) */
void halo_view_frame_insets(float insets[4]);
#ifdef __cplusplus
}
#endif

#endif
