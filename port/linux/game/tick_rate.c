/*
TICK_RATE.C

A session's tick rate (halo_tick_rate.h has the interface): which of 30, 60
and 120 a session runs at, decided once when its map loads and held outside
the saved game state, so a save made at one rate loads at another.

The rate is the lowest of what bears on it: the player's setting, the
device profile's cap, the paced frame rate (a session never steps finer
than it draws), a host's offer, and the build's limit. The original game's
rules force 30. A replay runs at its recording's rate or not at all.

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

static int tick_rate_resolve_within(const struct halo_tick_rate_request *request, int limit)
{
	int rate = 120;

	if (request->session_exact)
		return halo_tick_rate_valid(request->session) && request->session <= limit ? request->session : 0;
	if (request->original)
		return HALO_WORLD_TICKS_PER_SECOND;
	if (request->requested > 0 && request->requested < rate)
		rate = request->requested;
	if (request->device_limit > 0 && request->device_limit < rate)
		rate = request->device_limit;
	if (request->frame_rate > 0 && request->frame_rate < rate)
		rate = request->frame_rate;
	if (request->session > 0 && request->session < rate)
		rate = request->session;
	if (limit < rate)
		rate = limit;
	return tick_rate_at_most(rate);
}

int halo_tick_rate_resolve(const struct halo_tick_rate_request *request)
{
	return tick_rate_resolve_within(request, HALO_TICK_RATE_BUILD_LIMIT);
}

static void tick_rate_session_begin_within(int rate, int limit)
{
	tick_rate_current = halo_tick_rate_valid(rate) && rate <= limit ? rate : HALO_WORLD_TICKS_PER_SECOND;
}

void halo_tick_rate_session_begin(int rate)
{
	tick_rate_session_begin_within(rate, HALO_TICK_RATE_BUILD_LIMIT);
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
