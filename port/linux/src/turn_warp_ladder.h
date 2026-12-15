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
TURN_WARP_LADDER_PRESENTS presents (a pause, a menu, backoff) says nothing about the warp and changes nothing. The
ladder never steps up: a rung that did not fit once is likely not to fit again on the same map, and stepping back up and
down would show as the re-aim changing every few seconds. HALF_RATE is the bottom; there is nothing below it. A device
profile may start the ladder lower (display.turn_warp_rung) where the full re-aim is known not to fit. */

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

/* one window: GPU is the window's total warp GPU time in seconds over PRESENTS presents, PERIOD the refresh period in
seconds. Returns 1 when the rung changed */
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
