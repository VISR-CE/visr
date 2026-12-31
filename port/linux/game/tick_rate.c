/*
TICK_RATE.C

A session's tick rate (halo_tick_rate.h has the interface): which of 30, 60
and 120 a session runs at, set when its map loads and held outside the
saved game state, so a save made at one rate loads at another.

There are two ways to a rate, and a caller picks one. A session this device
decides runs at the lowest of what bears on it: the player's setting, the
device profile's cap, the paced frame rate (a session never steps finer
than it draws) and the build's limit; the original game's rules force 30;
its rate may change at a world tick boundary when the paced frame rate
does. A session somebody else fixed (a host's game, a recording) runs at
exactly that rate for its whole length, or is refused.

port/ios/tests/tick_rate_probe.c includes this file.
*/

#include "../include/halo_tick_rate.h"

static int tick_rate_current = HALO_WORLD_TICKS_PER_SECOND;

int halo_tick_rate_valid(int rate)
{
	return rate == 30 || rate == 60 || rate == 120;
}

/* the highest rate that is no higher than `ceiling`, and never below 30 */
static int tick_rate_at_most(int ceiling)
{
	return ceiling >= 120 ? 120 : ceiling >= 60 ? 60 : HALO_WORLD_TICKS_PER_SECOND;
}

static int tick_rate_resolve_local_within(const struct halo_tick_rate_local *local, int limit)
{
	int rate = 120;

	if (local->original)
		return HALO_WORLD_TICKS_PER_SECOND;
	if (local->requested > 0 && local->requested < rate)
		rate = local->requested;
	if (local->device_limit > 0 && local->device_limit < rate)
		rate = local->device_limit;
	if (local->frame_rate > 0 && local->frame_rate < rate)
		rate = local->frame_rate;
	if (limit < rate)
		rate = limit;
	return tick_rate_at_most(rate);
}

int halo_tick_rate_resolve_local(const struct halo_tick_rate_local *local)
{
	return tick_rate_resolve_local_within(local, HALO_TICK_RATE_BUILD_LIMIT);
}

static int tick_rate_accept_session_within(int session_rate, int limit)
{
	return halo_tick_rate_valid(session_rate) && session_rate <= limit ? session_rate : 0;
}

int halo_tick_rate_accept_session(int session_rate)
{
	return tick_rate_accept_session_within(session_rate, HALO_TICK_RATE_BUILD_LIMIT);
}

static int tick_rate_session_begin_within(int rate, int limit)
{
	int accepted = tick_rate_accept_session_within(rate, limit) != 0;

	tick_rate_current = accepted ? rate : HALO_WORLD_TICKS_PER_SECOND;
	return accepted;
}

int halo_tick_rate_session_begin(int rate)
{
	return tick_rate_session_begin_within(rate, HALO_TICK_RATE_BUILD_LIMIT);
}

void halo_tick_rate_session_end(void)
{
	tick_rate_current = HALO_WORLD_TICKS_PER_SECOND;
}

int halo_tick_rate_session(void)
{
	return tick_rate_current;
}

int game_fast_steps(void)
{
	return tick_rate_current / HALO_WORLD_TICKS_PER_SECOND;
}

float game_time_get_fast_step(void)
{
	return 1.0f / (float)tick_rate_current;
}
