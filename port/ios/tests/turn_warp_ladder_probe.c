/* the re-aim presenter's fallback ladder (turn_warp_ladder.h): windows over budget step it down one rung after
   TURN_WARP_LADDER_OVER in a row, a window within budget resets the count, windows with too few presents change
   nothing, it never steps up within a map, a new map returns to the starting rung, and it stops at half rate. A profile's starting rung is kept, an out-of-range one falls
   back to the full re-aim */
#include "turn_warp_ladder.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define PERIOD_120 (1.0 / 120.0)
#define PRESENTS 225 /* a 5 s window at 45 presents a second */

/* one window whose average warp GPU per present is MS milliseconds */
static int window(struct turn_warp_ladder *ladder, double ms, unsigned long presents, double period)
{
	return turn_warp_ladder_window(ladder, ms * 1e-3 * (double)presents, presents, period);
}

int main(void)
{
	struct turn_warp_ladder ladder = turn_warp_ladder_start(-1);
	int windows;

	assert(ladder.rung == TURN_WARP_LADDER_FULL && ladder.over == 0);
	assert(turn_warp_ladder_start(TURN_WARP_LADDER_RUNGS).rung == TURN_WARP_LADDER_FULL);
	assert(turn_warp_ladder_start(TURN_WARP_LADDER_ROTATION).rung == TURN_WARP_LADDER_ROTATION);
	assert(turn_warp_ladder_start(TURN_WARP_LADDER_HALF_RATE).rung == TURN_WARP_LADDER_HALF_RATE);

	/* within budget (3.5 ms of a 4.17 ms half period) stays put, however long */
	for (windows = 0; windows < 100; windows++)
		assert(!window(&ladder, 3.5, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_FULL);

	/* one slow window, then a good one: the count resets and nothing steps */
	assert(!window(&ladder, 8.3, PRESENTS, PERIOD_120));
	assert(ladder.over == 1);
	assert(!window(&ladder, 3.0, PRESENTS, PERIOD_120));
	assert(ladder.over == 0 && ladder.rung == TURN_WARP_LADDER_FULL);

	/* slow windows with too few presents (a pause, a menu) say nothing, and do not break a run of slow ones */
	assert(!window(&ladder, 8.3, PRESENTS, PERIOD_120));
	assert(!window(&ladder, 50.0, TURN_WARP_LADDER_PRESENTS - 1, PERIOD_120));
	assert(ladder.over == 1);
	assert(!window(&ladder, 50.0, PRESENTS, 0.0));
	assert(ladder.over == 1);

	/* the A10X's measured 8.26 ms at 120 Hz: the second slow window steps to rotation only */
	assert(window(&ladder, 8.26, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_ROTATION && ladder.over == 0);

	/* once per TURN_WARP_LADDER_OVER windows, never twice in one */
	assert(!window(&ladder, 8.26, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_ROTATION);
	assert(window(&ladder, 8.26, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_HALF_RATE);

	/* the bottom: more slow windows change nothing; fast windows never step back up */
	for (windows = 0; windows < 20; windows++)
		assert(!window(&ladder, 20.0, PRESENTS, PERIOD_120));
	for (windows = 0; windows < 20; windows++)
		assert(!window(&ladder, 0.5, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_HALF_RATE);

	/* the Air 4's measured 6.40 ms at 60 Hz (8.33 ms budget) keeps the full re-aim */
	ladder = turn_warp_ladder_start(TURN_WARP_LADDER_FULL);
	for (windows = 0; windows < 100; windows++)
		assert(!window(&ladder, 6.40, PRESENTS, 1.0 / 60.0));
	assert(ladder.rung == TURN_WARP_LADDER_FULL);

	/* a run of over-budget windows from the top ends at half rate in exactly two steps */
	ladder = turn_warp_ladder_start(TURN_WARP_LADDER_FULL);
	{
		int steps = 0;

		for (windows = 0; windows < 50; windows++)
			steps += window(&ladder, 9.0, PRESENTS, PERIOD_120);
		assert(steps == 2 && ladder.rung == TURN_WARP_LADDER_HALF_RATE);
	}

	/* a new map goes back to the starting rung, not to the full re-aim, and carries no count over */
	ladder = turn_warp_ladder_start(TURN_WARP_LADDER_ROTATION);
	assert(!window(&ladder, 9.0, PRESENTS, PERIOD_120));
	assert(window(&ladder, 9.0, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_HALF_RATE);
	assert(turn_warp_ladder_new_map(&ladder, TURN_WARP_LADDER_ROTATION));
	assert(ladder.rung == TURN_WARP_LADDER_ROTATION && ladder.over == 0);
	assert(!window(&ladder, 9.0, PRESENTS, PERIOD_120));
	assert(ladder.over == 1);
	assert(!turn_warp_ladder_new_map(&ladder, TURN_WARP_LADDER_ROTATION));
	assert(ladder.over == 0);
	/* within the new map it still never steps up */
	for (windows = 0; windows < 20; windows++)
		assert(!window(&ladder, 0.5, PRESENTS, PERIOD_120));
	assert(ladder.rung == TURN_WARP_LADDER_ROTATION);
	/* a profile starting at the bottom stays there; an out-of-range start is the full re-aim */
	assert(!turn_warp_ladder_new_map(&ladder, TURN_WARP_LADDER_ROTATION));
	assert(turn_warp_ladder_new_map(&ladder, 7) && ladder.rung == TURN_WARP_LADDER_FULL);

	/* at half rate the link itself runs at half the display's rate, so the period the ladder is given (the link's
	   measured one) is already the longer one: the A10X's 4.47 ms at half rate on a 120 Hz display fits a 16.67 ms
	   period (8.33 ms budget). Doubling it again would let a warp of up to a whole display period through */
	assert(turn_warp_ladder_link_rate(TURN_WARP_LADDER_HALF_RATE, 120.0f) == 60.0f);
	assert(turn_warp_ladder_link_rate(TURN_WARP_LADDER_HALF_RATE, 60.0f) == 30.0f);
	assert(turn_warp_ladder_link_rate(TURN_WARP_LADDER_HALF_RATE, 48.0f) == 30.0f);
	assert(turn_warp_ladder_link_rate(TURN_WARP_LADDER_ROTATION, 120.0f) == 120.0f);
	assert(turn_warp_ladder_link_rate(TURN_WARP_LADDER_FULL, 120.0f) == 120.0f);
	ladder = turn_warp_ladder_start(TURN_WARP_LADDER_HALF_RATE);
	{
		double half_period = 1.0 / turn_warp_ladder_link_rate(ladder.rung, 120.0f);

		assert(!window(&ladder, 4.47, PRESENTS, half_period));
		assert(ladder.over == 0);
		/* 9 ms a present at half rate is over half of 16.67 ms and counts */
		assert(!window(&ladder, 9.0, PRESENTS, half_period));
		assert(ladder.over == 1);
		ladder.over = 0;
	}
	assert(ladder.over == 0);

	assert(!strcmp(turn_warp_ladder_name(TURN_WARP_LADDER_FULL), "full"));
	assert(strcmp(turn_warp_ladder_name(TURN_WARP_LADDER_ROTATION), turn_warp_ladder_name(TURN_WARP_LADDER_HALF_RATE)));

	printf("turn_warp_ladder_probe: ok\n");
	return 0;
}
