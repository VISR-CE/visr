/*
VERTICAL_BLANK_CLOCK.H

The vertical blank the game counts when no display gives one: a timer at 60 a second (the Xbox's), started from now.
d3d8_device.c's vertical_blank_thread ticks it whenever the backend follows no display (under debug.fixed_timestep,
where the pacer and the display link are off), and the game's own frame rate hold (main.c's
main_rasterizer_throttle) waits on the count it gives. A render replay (port/ios/host/host_render_replay.c) holds its
frames on the same clock: a capture records each hold as the blanks since the one before (GPU_CAPTURE_HOLD), and the
replay waits on this clock until that many have passed, so a replay of a run held to 30 frames a second is held as
the run was. Header-only, for the guest and the host.
*/

#ifndef VERTICAL_BLANK_CLOCK_H
#define VERTICAL_BLANK_CLOCK_H

#include <time.h>

#define VERTICAL_BLANK_NANOSECONDS (1000000000L / 60)

/* the clock's two contacts with time: a test defines both before including this header, so the counting can be
checked on a clock of its own instead of real sleeps */
#ifndef VERTICAL_BLANK_NOW
#define VERTICAL_BLANK_NOW(now) clock_gettime(CLOCK_MONOTONIC, (now))
#endif
#ifndef VERTICAL_BLANK_SLEEP_UNTIL
#define VERTICAL_BLANK_SLEEP_UNTIL(at) vertical_blank_sleep_until(at)
#endif

struct vertical_blank_clock
{
	struct timespec next; /* the last blank (CLOCK_MONOTONIC) */
	unsigned long count;  /* blanks since the clock started */
};

/* the clock starts now; the count goes on */
static inline void vertical_blank_clock_start(struct vertical_blank_clock *clock)
{
	VERTICAL_BLANK_NOW(&clock->next);
}

static inline void vertical_blank_clock_advance(struct vertical_blank_clock *clock)
{
	clock->next.tv_nsec += VERTICAL_BLANK_NANOSECONDS;
	if (clock->next.tv_nsec >= 1000000000L)
	{
		clock->next.tv_nsec -= 1000000000L;
		clock->next.tv_sec++;
	}
	clock->count++;
}

/* until AT on CLOCK_MONOTONIC (Apple's own libc, the host's, has no clock_nanosleep: a relative sleep there) */
static inline void vertical_blank_sleep_until(const struct timespec *at)
{
#if defined(__APPLE__) && !defined(HALO_ILP32)
	struct timespec now, wait;

	clock_gettime(CLOCK_MONOTONIC, &now);
	wait.tv_sec = at->tv_sec - now.tv_sec;
	wait.tv_nsec = at->tv_nsec - now.tv_nsec;
	if (wait.tv_nsec < 0)
	{
		wait.tv_nsec += 1000000000L;
		wait.tv_sec--;
	}
	if (wait.tv_sec >= 0)
		nanosleep(&wait, NULL);
#else
	clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, at, NULL);
#endif
}

/* sleeps to the next blank and counts it */
static inline void vertical_blank_clock_tick(struct vertical_blank_clock *clock)
{
	vertical_blank_clock_advance(clock);
	VERTICAL_BLANK_SLEEP_UNTIL(&clock->next);
}

/* counts the blanks that have passed without a tick (a clock nobody ticked while the frame worked, as a thread
ticking it all along would have) */
static inline void vertical_blank_clock_catch_up(struct vertical_blank_clock *clock)
{
	struct timespec now, following;

	VERTICAL_BLANK_NOW(&now);
	for (;;)
	{
		following = clock->next;
		following.tv_nsec += VERTICAL_BLANK_NANOSECONDS;
		if (following.tv_nsec >= 1000000000L)
		{
			following.tv_nsec -= 1000000000L;
			following.tv_sec++;
		}
		if (following.tv_sec > now.tv_sec || (following.tv_sec == now.tv_sec && following.tv_nsec > now.tv_nsec))
			return;
		vertical_blank_clock_advance(clock);
	}
}

/* a hold: until BLANKS blanks have passed since the count SINCE; returns the count it ends at (the next hold's
SINCE). Ends at once when they have passed already */
static inline unsigned long vertical_blank_clock_hold(struct vertical_blank_clock *clock, unsigned long since, unsigned long blanks)
{
	vertical_blank_clock_catch_up(clock);
	while (clock->count < since + blanks)
		vertical_blank_clock_tick(clock);
	return clock->count;
}

/* A replay's holds on the clock (host_render_replay.c): the clock starts at a pass's first hold record, and each one
after waits the blanks the game waited since the hold before. A capture's first hold record counts from a hold before
the window, so it only starts the clock */
struct vertical_blank_hold
{
	struct vertical_blank_clock clock;
	unsigned long since;
	int started;
};

/* a pass begins: its first hold starts the clock again */
static inline void vertical_blank_hold_reset(struct vertical_blank_hold *hold)
{
	hold->started = 0;
}

/* a hold record of BLANKS: returns the blanks waited for (0 for a pass's first record) */
static inline unsigned long vertical_blank_hold_record(struct vertical_blank_hold *hold, unsigned long blanks)
{
	if (!hold->started)
	{
		hold->started = 1;
		vertical_blank_clock_start(&hold->clock);
		hold->since = hold->clock.count;
		return 0;
	}
	hold->since = vertical_blank_clock_hold(&hold->clock, hold->since, blanks);
	return blanks;
}

#endif
