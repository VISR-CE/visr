/* HUD elements clear of a hole in the display (port/linux/game/hud_clear.c) */
#ifndef HALO_HUD_CLEAR_H
#define HALO_HUD_CLEAR_H

#include "halo_view_display.h"

/* the elements outside the HUD's own groups (halo_stereo.h) */
enum halo_hud_clear_element
{
	HALO_HUD_CLEAR_SCORE,      /* the game engine's scores and timers */
	HALO_HUD_CLEAR_TITLES,     /* a cinematic's titles */
	HALO_HUD_CLEAR_SPLIT,      /* interface_splitscreen_render */
	HALO_HUD_CLEAR_TIMER,
	HALO_HUD_CLEAR_DOWNLOAD,   /* a map's download */
	HALO_HUD_CLEAR_NOTICES,
	HALO_HUD_CLEAR_COUNT
};

/* debug.hud_hole_rule: how a view's elements keep clear of a hole. But for each, a view's upper elements and its lower
ones are each a row that stays level (hud_clear.c) */
enum halo_hud_clear_rule
{
	HALO_HUD_CLEAR_EACH,   /* "each": each element for itself, the shortest way (the first rule, kept for comparison) */
	HALO_HUD_CLEAR_DOWN,   /* "down": the hole's row moves toward the view's middle, past the hole */
	HALO_HUD_CLEAR_SIDE,   /* "side": the element that meets the hole moves along its row, past the hole */
	HALO_HUD_CLEAR_IN,     /* "in": the row's left and right elements move toward each other by the same */
	HALO_HUD_CLEAR_RULES,
	HALO_HUD_CLEAR_RULE_DEFAULT = HALO_HUD_CLEAR_SIDE
};
/* the rule of that name; the default's for any other */
int halo_hud_clear_rule_named(char const *name);

struct halo_hud_clear_layout
{
	int rule;        /* enum halo_hud_clear_rule */
	float gap;       /* kept between an element that moves and a hole */
	float safe[4];   /* the view's rectangle less what its display covers at its edges: no element moves out of it */
};

/* how far an element moves, in both axes (one of them 0), to be clear of the holes and in bounds; 0, 0: it meets none,
or has nowhere to go. All are x0, y0, x1, y1 */
void halo_hud_clear_shift(float const element[4], float const bounds[4], float const (*holes)[4], int count, float out[2]);
/* how far each of a view's n elements moves under the layout's rule (NULL: each's); an element not drawn is all 0 */
void halo_hud_clear_shifts(struct halo_hud_clear_layout const *layout, float const (*elements)[4], int n,
	float const bounds[4], float const (*holes)[4], int count, float (*out)[2]);
/* a view's HUD from here: its rectangle in frame units, its display's holes in fractions of it, and the layout
(hud_hole_layout; NULL: each's rule) */
void halo_hud_clear_begin(int view, float const bounds[4], float const (*holes)[4], int count,
	struct halo_hud_clear_layout const *layout);
void halo_hud_clear_end(void);
/* what draws from here is this element, or (-1) the HUD's group */
void halo_hud_clear_element(int element);
/* whether hud_calculate_point's last corner was the view's center (the crosshairs, the scope): what is anchored there does
not move */
void halo_hud_clear_centered(int centered);
/* d3d8_device.c: what draws now is moved by this, and measured; 0: neither */
int halo_hud_clear_drawing(float shift[2]);
void halo_hud_clear_drew(float x0, float y0, float x1, float y1);
/* hud_draw.c: the holes in a view's display (halo_view_display_holes), where one can have any */
int hud_view_holes(short view, float (*holes)[4]);
/* hud_draw.c: the layout of a view's elements about its display's holes, for the view's rectangle in frame units */
void hud_hole_layout(short view, float const bounds[4], struct halo_hud_clear_layout *layout);
/* hud_draw.c: how far a view's crosshairs reach up or down from its center, a fraction of its height, as its HUD last
drew them (negative: none drawn yet); a view's HUD marks its frame with the two others */
float hud_reticle_reach(short view);
void hud_reticle_frame_begin(void);
void hud_reticle_frame_end(void);

#endif
