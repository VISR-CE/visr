/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TURN_WARP_LADDER_H
#define TURN_WARP_LADDER_H

/* How much of the re-aim the presenter (host_turn_warp.m) keeps when its GPU time does not fit. The presenter draws at
every refresh, so its warp has to finish in well under a refresh period or it delays the game's own frames. Each logging
window (about 5 s), the presenter hands the window's average warp GPU time per present and the refresh period here, and
the ladder answers which rung to draw at:

- TURN_WARP_LADDER_FULL: the re-aim the device profile asked for (the grid mesh at its cell size, or per pixel);
- TURN_WARP_LADDER_ROTATION: the turn only, with no correction for the player's movement (the mesh pass and the moved
  search are skipped);
- TURN_WARP_LADDER_HALF_RATE: the turn only, presented at half the display's refresh rate.

A window is over budget when its average is more than TURN_WARP_LADDER_BUDGET of the refresh period. The ladder steps
down one rung after TURN_WARP_LADDER_OVER windows over budget in a row, so a single slow window (a map load, a hitch)
does not cost the re-aim. A window that is not over budget resets the count. A window with fewer than
TURN_WARP_LADDER_PRESENTS presents (a pause, a menu, backoff) says nothing about the warp and changes nothing. Within
a map the ladder never steps up: a rung that did not fit once is likely not to fit again on the same map, and stepping
back up and down would show as the re-aim changing every few seconds. A new map starts again from the starting rung
(turn_warp_ladder_new_map), since its cost can differ. HALF_RATE is the bottom; there is nothing below it. A device
profile may start the ladder lower (display.turn_warp_rung) where the full re-aim is known not to fit, so the device
does not spend the first windows of every map re-learning it. The budget is a share of the period the re-aim actually
presents at, which is the display link's own period: at HALF_RATE the link itself runs at half the display's rate
(turn_warp_ladder_link_rate), so its measured period is already the longer one and must not be doubled again. */

#define TURN_WARP_LADDER_BUDGET 0.5
#define TURN_WARP_LADDER_OVER 2
#define TURN_WARP_LADDER_PRESENTS 30

enum turn_warp_rung
{
	TURN_WARP_LADDER_FULL,
	TURN_WARP_LADDER_ROTATION,
	TURN_WARP_LADDER_HALF_RATE,
	TURN_WARP_LADDER_RUNGS
};

struct turn_warp_ladder
{
	enum turn_warp_rung rung;
	int over; /* windows over budget in a row at this rung */
};

static inline struct turn_warp_ladder turn_warp_ladder_start(int rung)
{
	struct turn_warp_ladder ladder = { TURN_WARP_LADDER_FULL, 0 };

	if (rung > TURN_WARP_LADDER_FULL && rung < TURN_WARP_LADDER_RUNGS)
		ladder.rung = (enum turn_warp_rung)rung;
	return ladder;
}

/* a new map: back to the starting rung, with no count carried over. Returns 1 when the rung changed */
static inline int turn_warp_ladder_new_map(struct turn_warp_ladder *ladder, int start)
{
	enum turn_warp_rung before = ladder->rung;

	*ladder = turn_warp_ladder_start(start);
	return ladder->rung != before;
}

/* the rate the display link is pinned to for RUNG on a display refreshing at up to SCREEN Hz: the display's, or half of
it at HALF_RATE, never under the game's 30 */
static inline float turn_warp_ladder_link_rate(enum turn_warp_rung rung, float screen)
{
	if (rung == TURN_WARP_LADDER_HALF_RATE)
		return screen * 0.5f > 30.0f ? screen * 0.5f : 30.0f;
	return screen;
}

/* one window: GPU is the window's total warp GPU time in seconds over PRESENTS presents, PERIOD the display link's
measured period in seconds, which already follows the rung (turn_warp_ladder_link_rate). Returns 1 when the rung changed */
static inline int turn_warp_ladder_window(struct turn_warp_ladder *ladder, double gpu, unsigned long presents, double period)
{
	if (presents < TURN_WARP_LADDER_PRESENTS || !(period > 0.0))
		return 0;
	if (gpu / (double)presents <= period * TURN_WARP_LADDER_BUDGET)
	{
		ladder->over = 0;
		return 0;
	}
	if (++ladder->over < TURN_WARP_LADDER_OVER || ladder->rung == TURN_WARP_LADDER_HALF_RATE)
		return 0;
	ladder->rung = (enum turn_warp_rung)(ladder->rung + 1);
	ladder->over = 0;
	return 1;
}

static inline const char *turn_warp_ladder_name(enum turn_warp_rung rung)
{
	switch (rung)
	{
	case TURN_WARP_LADDER_FULL: return "full";
	case TURN_WARP_LADDER_ROTATION: return "rotation only";
	case TURN_WARP_LADDER_HALF_RATE: return "rotation only at half rate";
	default: return "unknown";
	}
}

#endif
