/* The display a screen is laid out for (port/linux/game/ui_surface.c, port/linux/src/d3d8_device.c). */
#ifndef HALO_UI_SURFACE_H
#define HALO_UI_SURFACE_H

/* the Xbox's 7.5% title-safe inset: columns of 640 at the left and the right, lines of 480 at the top and the bottom */
#define HALO_TITLE_SAFE_X 48
#define HALO_TITLE_SAFE_Y 36

struct halo_ui_surface
{
	long width;           /* columns to its 480 lines */
	float insets[4];      /* left, right, top, bottom, fractions: what the display covers */
	float height_points;  /* 0: not known */
	float lines;          /* of the frame's 480, the taller of the views: text has one scale in a frame */
	float x, y, columns, rows; /* the view's rectangle in the frame */
};

/* the surface in use; NULL: the screen */
void halo_ui_surface_set(struct halo_ui_surface const *surface);
/* inside a span with a surface of its own: what is being drawn now is laid out for a view's own display, a question
about the draw in hand (the pointer is the whole frame's, so nothing drawn there takes it; the keyboard is drawn on its
player's display alone). Whether the views have displays of their own is halo_views_separate() */
unsigned char halo_ui_surface_active(void);

union rectangle2d;
/* a view's UI span, in place of halo_screen_ui_offset(TRUE) and (FALSE): TRUE, with *bounds the layout's rectangle, when
the view has a display of its own. NONE, or any other view: the screen, as before */
unsigned char halo_screen_ui_begin(short view, union rectangle2d *bounds);
void halo_screen_ui_end(void);
/* the split-screen view whose menus are drawn next (its index, how many views the frame has, and its
rectangle in the frame's units), so they fit it and not the screen; view NONE and an empty rectangle, no view (d3d8_device.c, menu_view_geometry) */
void halo_screen_menu_view(int view, int views, int x0, int y0, int x1, int y1);
/* the overlays drawn once over the whole frame (titles, the timer, notices): drawn again in each view that has a display
of its own, in its layout; FALSE, nothing changed, for any other */
unsigned char halo_screen_overlay_begin(short view);
void halo_screen_overlay_end(void);
/* the columns of the screen the UI is laid out for now */
long halo_ui_surface_width(void);
/* a view's own, while each view has a display of its own (halo_views_separate) */
unsigned char halo_ui_view_surface(short view, struct halo_ui_surface *surface);
/* a game of two local players on a closed Duo (host_duo_dual.m): the first player's view has the cover, the second's none */
unsigned char halo_duo_closed(void);
/* the local players whose views are drawn: the first alone while it is closed, or all of them. What lays out or draws
for a view asks this; local_player_count() is who plays */
short halo_viewed_player_count(void);
/* whether that game waits for the Duo to open: one with another machine in it goes on, and split screen multiplayer, a
network game of this machine alone, waits as a campaign does */
unsigned char halo_duo_closed_holds(void);
/* and whether it is paused now */
unsigned char halo_duo_closed_paused(void);
/* whether the menus get the players' input: not while a closed Duo's game waits behind its notice, where a menu may be up
unseen, ready for when the Duo opens */
unsigned char halo_ui_menus_hear_input(void);
/* the controllers the game must not hear, a bit a port: the player's whose view nobody sees, and everybody's in the pause */
unsigned halo_duo_neutral_ports(void);
#ifdef HALO_IOS
/* (menu_invite_poll, every pump) says once that two-screen play was refused the camera */
void duo_notice_poll(void);
#endif
/* the view a local player is shown in, NONE for nobody's */
short halo_ui_view_of_player(short local_player_index);
/* and the local player a view is: view 0 the first, view 1 the second; NONE where there is none */
short halo_ui_player_of_view(short view);

#endif
