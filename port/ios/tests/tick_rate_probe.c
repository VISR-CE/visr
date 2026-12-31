/* A session's tick rate (port/linux/game/tick_rate.c, included). A session
this device decides runs at the lowest of the setting, the device's cap,
the paced frame rate and the build's limit, snapped down to 30, 60 or 120
and never below 30, and the original rules force 30. A session somebody
else fixed (a host's game, a recording) runs at exactly its rate or is
refused, and a refused rate begins no session. Outside a session the rate
is 30. This build's limit is 30, so every session it begins has one fast
step a tick, 1/30 s long, the same float the game's own
1.0f / TICKS_PER_SECOND is. */
#include <stdio.h>
#include <string.h>

#include "../../linux/game/tick_rate.c"

static int failures;

static void check(int condition, const char *what)
{
	printf("%s: %s\n", condition ? "ok" : "FAILED", what);
	if (!condition)
		failures++;
}

static int local_within(int limit, int requested, int device_limit, int frame_rate, int original)
{
	struct halo_tick_rate_local local;

	memset(&local, 0, sizeof(local));
	local.requested = requested;
	local.device_limit = device_limit;
	local.frame_rate = frame_rate;
	local.original = original;
	return tick_rate_resolve_local_within(&local, limit);
}

int main(void)
{
	static const int rates[] = { 0, 30, 60, 120 };
	static const int frame_rates[] = { 0, 24, 30, 45, 60, 90, 120, 240 };
	static const int session_rates[] = { -30, 0, 15, 29, 30, 31, 60, 90, 120, 240 };
	struct halo_tick_rate_local local;
	float thirtieth = 1.0f / 30;
	float step;
	int a, b, c, original;
	int bad = 0;

	check(halo_tick_rate_valid(30) && halo_tick_rate_valid(60) && halo_tick_rate_valid(120), "30, 60 and 120 are rates");
	check(!halo_tick_rate_valid(0) && !halo_tick_rate_valid(15) && !halo_tick_rate_valid(90) &&
		!halo_tick_rate_valid(240) && !halo_tick_rate_valid(-30), "nothing else is");

	/* a session this device decides, with a build limit of 120 */
	check(local_within(120, 0, 0, 0, 0) == 120, "automatic with nothing in the way is 120");
	check(local_within(120, 60, 0, 0, 0) == 60, "the setting caps it");
	check(local_within(120, 0, 60, 120, 0) == 60, "the device's cap caps it");
	check(local_within(120, 120, 0, 60, 0) == 60, "the frame rate caps it");
	check(local_within(120, 120, 0, 90, 0) == 60, "90 frames a second runs 60");
	check(local_within(120, 120, 0, 45, 0) == 30, "45 frames a second runs 30");
	check(local_within(120, 120, 0, 24, 0) == 30, "below 30 frames a second still runs 30");
	check(local_within(120, 120, 120, 120, 1) == 30, "the original rules force 30");
	check(local_within(60, 120, 120, 120, 0) == 60, "the build's limit caps it");
	check(local_within(120, 77, 0, 0, 0) == 60 && local_within(120, -5, 0, 0, 0) == 120,
		"an odd setting snaps down, and a negative one says nothing");

	/* a session somebody else fixed: that rate exactly, or refused */
	check(tick_rate_accept_session_within(120, 120) == 120 && tick_rate_accept_session_within(60, 120) == 60 &&
		tick_rate_accept_session_within(30, 120) == 30, "a rate the build can run is accepted as it is");
	check(tick_rate_accept_session_within(120, 60) == 0, "a rate above the limit is refused, not lowered");
	check(tick_rate_accept_session_within(90, 120) == 0 && tick_rate_accept_session_within(0, 120) == 0,
		"a session at no rate, or one that names none, is refused");

	/* this build: a local session is 30 whatever is asked, and only 30 is accepted from anyone else */
	for (a = 0; a < 4; a++)
		for (b = 0; b < 4; b++)
			for (c = 0; c < 8; c++)
				for (original = 0; original < 2; original++)
				{
					memset(&local, 0, sizeof(local));
					local.requested = rates[a];
					local.device_limit = rates[b];
					local.frame_rate = frame_rates[c];
					local.original = original;
					if (halo_tick_rate_resolve_local(&local) != 30)
						bad++;
				}
	check(bad == 0, "this build resolves every local session to 30");
	for (a = 0; a < 10; a++)
		if (halo_tick_rate_accept_session(session_rates[a]) != (session_rates[a] == 30 ? 30 : 0))
			bad++;
	check(bad == 0, "and accepts a fixed rate of 30 and refuses every other");
	check(HALO_TICK_RATE_BUILD_LIMIT == 30, "which is what a build limit of 30 means");

	/* the session's rate */
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "outside a session the rate is 30, one fast step a tick");
	step = game_time_get_fast_step();
	check(memcmp(&step, &thirtieth, sizeof(step)) == 0, "one fast step is exactly the float 1.0f / 30");
	check(halo_tick_rate_session_begin(30) == 1 && halo_tick_rate_session() == 30 && game_fast_steps() == 1,
		"this build begins a 30 session");
	check(halo_tick_rate_session_begin(120) == 0 && halo_tick_rate_session() == 30 && game_fast_steps() == 1,
		"this build refuses to begin a 120 session, and says so");
	check(halo_tick_rate_session_begin(0) == 0 && halo_tick_rate_session_begin(halo_tick_rate_accept_session(60)) == 0,
		"no rate, and a refused rate handed on, are refused too");
	check(tick_rate_session_begin_within(120, 120) == 1 && halo_tick_rate_session() == 120 && game_fast_steps() == 4 &&
		game_time_get_fast_step() == 1.0f / 120, "with the limit lifted a 120 session has four fast steps of 1/120 s");
	check(tick_rate_session_begin_within(60, 120) == 1 && halo_tick_rate_session() == 60 && game_fast_steps() == 2 &&
		game_time_get_fast_step() == 1.0f / 60, "and a 60 session two of 1/60 s");
	check(tick_rate_session_begin_within(90, 120) == 0 && halo_tick_rate_session() == 30 && game_fast_steps() == 1,
		"a refused rate leaves no session behind: the rate reads 30, not the last session's 60");
	check(tick_rate_session_begin_within(120, 120) == 1, "a session begins again after a refusal");
	halo_tick_rate_session_end();
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "the rate does not outlive its session");

	return failures != 0;
}
