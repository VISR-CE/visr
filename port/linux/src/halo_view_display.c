/*
HALO_VIEW_DISPLAY.C

The frame's view displays (halo_view_display.h). Game thread only.
*/

#include "../include/halo_view_display.h"
#include <string.h>
#ifdef HALO_ILP32
#include "port_config.h"
#endif

static struct halo_view_display displays[2];
/* presented: the host has two displays up, whatever the frame draws; separate: and the frame draws one view on each */
static _Bool presented, separate, closed;
/* source/main/main.c's: the views the frame draws */
short main_get_window_count(void);
static float holes[HALO_VIEW_HOLES][4];
static int hole_count;

#ifdef HALO_ILP32
_Bool halo_two_screens_on(void)
{
	static unsigned long read_at = (unsigned long)-1;
	static _Bool on;

	if (read_at != config_changes())
	{
		read_at = config_changes();
		on = !halo_two_screens_off(config_string("display.two_screens"));
	}
	return on;
}
#endif

void halo_view_displays_latch(void)
{
#ifdef HALO_ILP32
	if (!halo_two_screens_on())
	{
		closed = presented = separate = 0;
		hole_count = 0;
		return;
	}
	closed = host_duo_dual_closed();
	presented = host_duo_dual_view_displays(displays);
	/* (the displays first: before the game's globals exist, as the rasterizer starts, the host shows none, and the count
	would read globals that are not there yet) */
	separate = presented && main_get_window_count() == 2;
	hole_count = host_duo_dual_holes(&holes[0][0]);
#endif
}

_Bool halo_view_display_closed(void)
{
	return closed;
}

_Bool halo_views_separate(void)
{
	return separate;
}

_Bool halo_view_display(int view, struct halo_view_display *out)
{
	if (!separate || view < 0 || view > 1)
		return 0;
	*out = displays[view];
	return 1;
}

int halo_view_display_holes(int view, float (*out)[4])
{
	/* (the cover's holes: its view's while each view has a display, a closed Duo's one view's) */
	if (!(separate || closed) || view != (closed ? 0 : HALO_VIEW_COVER))
		return 0;
	memcpy(out, holes, sizeof(holes));
	return hole_count;
}

void halo_view_frame_insets(float insets[4])
{
	int view, side;

	/* (not the cover's: a whole frame it is given is laid out for the game's own screen, and the cover fits it clear of
	its own cutout, host_duo_dual_safe; a player's view never changes because another display came or went) */
	for (side = 0; side < 4; side++)
	{
		for (view = 0; presented && view < 2; view++)
			if (displays[view].insets[side] > insets[side])
				insets[side] = displays[view].insets[side];
	}
}
