/*
UI_SURFACE.C

The display a screen is laid out for. While each of two views has a display of
its own (halo_view_display.h), a view's menus, dialogs and keyboard lay out in
480 lines of that display's shape, clear of what it covers, and the whole
layout is scaled into the view, as the HUD's is (hud_full_layout_begin,
rasterizer_hud_layout_viewport). Anywhere else the surface is the screen. The
device holds the surface (halo_ui_surface_set), so that everything that asks
where the screen is (halo_screen_menu_screen_rect and the rest) is answered
from the one in use.
*/

#include "cseries/cseries.h"
#include "math/real_math.h"
#include "game/game.h"
#include "game/players.h"
#include "main/main.h"
#include "networking/network_game_globals.h"
#include "rasterizer/rasterizer.h"
#include <xtl.h>
#include "rasterizer/xbox/rasterizer_xbox.h"
#include "render/render.h"
#include "halo_ui_surface.h"
#ifdef HALO_IOS
#include "halo_view_display.h"
#include "halo_player_text.h"

_Bool host_duo_dual_notice_take(void);
long game_time_get(void);
void console_notice_in(union real_argb_color const *color, const char *format, ...);
#endif

boolean main_port_main_menu_loaded(void);   /* (main.c) */
boolean game_time_get_paused(void);
short players_port_local_player_count(void);

enum
{
	_rasterizer_target_render_primary = 0
};

static rectangle2d render_viewport, render_window, rasterizer_viewport, rasterizer_window;
static unsigned char held;

/* FALSE: the view shares the screen's display, or its shape cannot hold the
menus' 640 columns in 480 lines */
static boolean surface_of_view(short view, struct halo_ui_surface *surface)
{
#ifdef HALO_IOS
	struct halo_view_display display;
	rectangle2d bounds[2], window;
	short index;

	if (!halo_view_display(view, &display))
		return FALSE;
	surface->width = fast_ftol(480.0f * display.aspect * 0.5f + 0.5f) * 2;
	if (surface->width < 640)
		return FALSE;
	surface->lines = 0.0f;
	for (index = 0; index < 2; index++)
	{
		compute_window_bounds(index, 2, &bounds[index], &window);
		surface->lines = MAX(surface->lines, (float)(bounds[index].y1 - bounds[index].y0));
	}
	memcpy(surface->insets, display.insets, sizeof(surface->insets));
	surface->height_points = display.height_points;
	surface->x = bounds[view].x0;
	surface->y = bounds[view].y0;
	surface->columns = bounds[view].x1 - bounds[view].x0;
	surface->rows = bounds[view].y1 - bounds[view].y0;
	return surface->columns > 0 && surface->rows > 0;
#else
	(void)view;
	(void)surface;
	return FALSE;
#endif
}

boolean halo_ui_view_surface(short view, struct halo_ui_surface *surface)
{
	return surface_of_view(view, surface);
}

boolean halo_duo_closed(void)
{
#ifdef HALO_IOS
	return halo_view_display_closed() && game_time_initialized() && game_in_progress() && !main_port_main_menu_loaded() &&
		players_port_local_player_count() == 2;
#else
	return FALSE;
#endif
}

short halo_viewed_player_count(void)
{
	return halo_duo_closed() ? 1 : local_player_count();
}

boolean halo_duo_closed_holds(void)
{
	return halo_duo_closed() && !network_game_is_shared();
}

/* (whoever paused it: a game paused before the Duo closed waits behind the same notice) */
boolean halo_duo_closed_paused(void)
{
	return halo_duo_closed_holds() && game_time_get_paused();
}

boolean halo_ui_menus_hear_input(void)
{
	return !halo_duo_closed_paused();
}

short halo_ui_player_of_view(short view)
{
	short index;

	if (view < 0)
		return NONE;
	for (index = local_player_get_next(NONE); index != NONE && view > 0; view--)
		index = local_player_get_next(index);
	return index;
}

unsigned halo_duo_neutral_ports(void)
{
	short first, second;

	if (!halo_duo_closed())
		return 0;
	/* (a local player's index is its controller's: create_local_players, network_game_spawn_player) */
	first = halo_ui_player_of_view(0);
	second = halo_ui_player_of_view(1);
	return (second == NONE ? 0 : 1u << second) | (first != NONE && halo_duo_closed_paused() ? 1u << first : 0);
}

short halo_ui_view_of_player(short local_player_index)
{
	short view = 0, index;

	if (local_player_index == NONE)
		return NONE;
	for (index = local_player_get_next(NONE); index != NONE && index != local_player_index; index = local_player_get_next(index))
		view++;
	return index == NONE ? NONE : view;
}

/* both cameras to the surface's layout, scaled into its view */
static void surface_hold(struct halo_ui_surface const *surface, rectangle2d const *layout, rectangle2d const *window)
{
	rectangle2d view;

	render_viewport = render.camera.viewport_bounds;
	render_window = render.camera.window_bounds;
	rasterizer_viewport = global_window_parameters.camera.viewport_bounds;
	rasterizer_window = global_window_parameters.camera.window_bounds;
	view.x0 = (short)surface->x;
	view.y0 = (short)surface->y;
	view.x1 = (short)(surface->x + surface->columns);
	view.y1 = (short)(surface->y + surface->rows);
	rasterizer_hud_layout_viewport(&view);
	render.camera.viewport_bounds = global_window_parameters.camera.viewport_bounds = *layout;
	render.camera.window_bounds = global_window_parameters.camera.window_bounds = *window;
	held = TRUE;
	halo_ui_surface_set(surface);
}

static boolean surface_release(void)
{
	if (!held)
		return FALSE;
	render.camera.viewport_bounds = render_viewport;
	render.camera.window_bounds = render_window;
	global_window_parameters.camera.viewport_bounds = rasterizer_viewport;
	global_window_parameters.camera.window_bounds = rasterizer_window;
	rasterizer_hud_layout_viewport(NULL);
	held = FALSE;
	halo_ui_surface_set(NULL);
	return TRUE;
}

static void surface_layout(struct halo_ui_surface const *surface, rectangle2d *layout)
{
	layout->x0 = layout->y0 = 0;
	layout->x1 = (short)surface->width;
	layout->y1 = 480;
}

boolean halo_screen_ui_begin(short view, rectangle2d *bounds)
{
	struct halo_ui_surface surface;
	boolean own = view != NONE && !held && surface_of_view(view, &surface);

	if (own)
	{
		rectangle2d layout;

		surface_layout(&surface, &layout);
		surface_hold(&surface, &layout, &layout);
		if (bounds)
			*bounds = layout;
		halo_screen_menu_view(view, main_get_window_count(), layout.x0, layout.y0, layout.x1, layout.y1);
	}
	else if (bounds && !held)
		halo_screen_menu_view(view, main_get_window_count(), bounds->x0, bounds->y0, bounds->x1, bounds->y1);
	halo_screen_ui_offset(TRUE);
	return own;
}

void halo_screen_ui_end(void)
{
	halo_screen_menu_view(NONE, 0, 0, 0, 0, 0);
	halo_screen_ui_offset(FALSE);
	surface_release();
}

boolean halo_screen_overlay_begin(short view)
{
	struct halo_ui_surface surface;
	rectangle2d layout, window;
#ifdef HALO_IOS
	float holes[HALO_VIEW_HOLES][4];
#endif

	if (held || !surface_of_view(view, &surface))
		return FALSE;
	surface_layout(&surface, &layout);
	/* the Xbox's title-safe frame, or what the display covers where that is deeper (halo_screen_hud_frame) */
	window.x0 = (short)MAX(HALO_TITLE_SAFE_X * surface.width / 640, fast_ftol(surface.insets[0] * surface.width + 0.999f));
	window.x1 = (short)(surface.width - MAX(HALO_TITLE_SAFE_X * surface.width / 640, fast_ftol(surface.insets[1] * surface.width + 0.999f)));
	window.y0 = (short)MAX(HALO_TITLE_SAFE_Y, fast_ftol(surface.insets[2] * 480.0f + 0.999f));
	window.y1 = (short)(480 - MAX(HALO_TITLE_SAFE_Y, fast_ftol(surface.insets[3] * 480.0f + 0.999f)));
#ifdef HALO_IOS
	/* (where the display's hole is known, only what meets it moves: hud_clear.c) */
	if (halo_view_display_holes(view, holes) > 0)
	{
		window.x0 = (short)(HALO_TITLE_SAFE_X * surface.width / 640);
		window.x1 = (short)(surface.width - window.x0);
		window.y0 = HALO_TITLE_SAFE_Y;
		window.y1 = 480 - HALO_TITLE_SAFE_Y;
	}
#endif
	surface_hold(&surface, &layout, &window);
	/* (the overlays' window is the whole frame's: the render target's viewport goes to the view) */
	rasterizer_set_target(_rasterizer_target_render_primary, 0, 0, FALSE, TRUE);
	return TRUE;
}

void halo_screen_overlay_end(void)
{
	if (surface_release())
		rasterizer_set_target(_rasterizer_target_render_primary, 0, 0, FALSE, TRUE);
}

#ifdef HALO_IOS
enum { DUO_NOTICE_TICKS = 90 };   /* (not while the level loads, when nobody could read it) */

/* two-screen play was refused the camera it needs (host_duo_dual.m): told once, in a game, and in white, since it is the
player's own choice and not a failure */
void duo_notice_poll(void)
{
	if (!main_port_main_menu_loaded() && game_time_initialized() && game_in_progress() &&
		game_time_get() >= DUO_NOTICE_TICKS && host_duo_dual_notice_take())
		console_notice_in(global_real_argb_white, "%s", player_text(_text_two_screens_camera_refused));
}
#endif
