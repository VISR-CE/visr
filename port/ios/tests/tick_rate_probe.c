/* A session's tick rate (port/linux/game/tick_rate.c, included): the rate is
the lowest of the setting, the device's cap, the paced frame rate, a host's
offer and the build's limit, snapped down to 30, 60 or 120 and never below
30; the original rules force 30; a replay runs at its recording's rate or
is refused; outside a session the rate is 30; this build's limit is 30, so
every session it resolves has one fast step a tick, 1/30 s long, the same
float the game's own 1.0f / TICKS_PER_SECOND is. */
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

static int within(int limit, int requested, int device_limit, int frame_rate, int original, int session, int exact)
{
	struct halo_tick_rate_request request;

	memset(&request, 0, sizeof(request));
	request.requested = requested;
	request.device_limit = device_limit;
	request.frame_rate = frame_rate;
	request.original = original;
	request.session = session;
	request.session_exact = exact;
	return tick_rate_resolve_within(&request, limit);
}

int main(void)
{
	static const int rates[] = { 0, 30, 60, 120 };
	static const int frame_rates[] = { 0, 24, 30, 45, 60, 90, 120, 240 };
	struct halo_tick_rate_request request;
	float thirtieth = 1.0f / 30;
	float step;
	int a, b, c, d, original, exact;
	int bad = 0;

	check(halo_tick_rate_valid(30) && halo_tick_rate_valid(60) && halo_tick_rate_valid(120), "30, 60 and 120 are rates");
	check(!halo_tick_rate_valid(0) && !halo_tick_rate_valid(15) && !halo_tick_rate_valid(90) &&
		!halo_tick_rate_valid(240) && !halo_tick_rate_valid(-30), "nothing else is");

	/* the rule, with a build limit of 120 */
	check(within(120, 0, 0, 0, 0, 0, 0) == 120, "automatic with nothing in the way is 120");
	check(within(120, 60, 0, 0, 0, 0, 0) == 60, "the setting caps it");
	check(within(120, 0, 60, 120, 0, 0, 0) == 60, "the device's cap caps it");
	check(within(120, 120, 0, 60, 0, 0, 0) == 60, "the frame rate caps it");
	check(within(120, 120, 0, 90, 0, 0, 0) == 60, "90 frames a second runs 60");
	check(within(120, 120, 0, 45, 0, 0, 0) == 30, "45 frames a second runs 30");
	check(within(120, 120, 0, 24, 0, 0, 0) == 30, "below 30 frames a second still runs 30");
	check(within(120, 120, 120, 240, 0, 60, 0) == 60, "a host's offer caps it");
	check(within(120, 30, 120, 120, 0, 120, 0) == 30, "a 30 setting joins a 120 host at 30");
	check(within(120, 120, 120, 120, 1, 120, 0) == 30, "the original rules force 30");
	check(within(120, 30, 30, 30, 1, 120, 1) == 120, "a replay runs at its recording's rate whatever else says");
	check(within(120, 120, 120, 120, 0, 90, 1) == 0, "a recording at no rate is refused");
	check(within(120, 120, 120, 120, 0, 0, 1) == 0, "a recording that names no rate is refused as exact");
	check(within(60, 120, 120, 120, 0, 120, 1) == 0, "a recording above the limit is refused");
	check(within(60, 120, 120, 120, 0, 120, 0) == 60, "the build's limit caps it");
	check(within(120, 77, 0, 0, 0, 0, 0) == 60 && within(120, -5, 0, 0, 0, 0, 0) == 120,
		"an odd setting snaps down, and a negative one says nothing");

	/* this build: whatever is asked, a session is 30, and only a replay is refused */
	for (a = 0; a < 4; a++)
		for (b = 0; b < 4; b++)
			for (c = 0; c < 8; c++)
				for (d = 0; d < 4; d++)
					for (original = 0; original < 2; original++)
						for (exact = 0; exact < 2; exact++)
						{
							int rate;

							memset(&request, 0, sizeof(request));
							request.requested = rates[a];
							request.device_limit = rates[b];
							request.frame_rate = frame_rates[c];
							request.session = rates[d];
							request.original = original;
							request.session_exact = exact;
							rate = halo_tick_rate_resolve(&request);
							if (rate != (exact && rates[d] != 30 ? 0 : 30))
								bad++;
						}
	check(bad == 0, "this build resolves every request to 30, and refuses only a replay at another rate");
	check(HALO_TICK_RATE_BUILD_LIMIT == 30, "which is what a build limit of 30 means");

	/* the session's rate */
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "outside a session the rate is 30, one fast step a tick");
	step = game_time_get_fast_step();
	check(memcmp(&step, &thirtieth, sizeof(step)) == 0, "one fast step is exactly the float 1.0f / 30");
	halo_tick_rate_session_begin(120);
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "this build begins a 120 session at 30");
	halo_tick_rate_session_begin(0);
	check(halo_tick_rate_session() == 30, "a refused rate begins at 30");
	tick_rate_session_begin_within(120, 120);
	check(halo_tick_rate_session() == 120 && game_fast_steps() == 4 && game_time_get_fast_step() == 1.0f / 120,
		"with the limit lifted a 120 session has four fast steps of 1/120 s");
	tick_rate_session_begin_within(60, 120);
	check(halo_tick_rate_session() == 60 && game_fast_steps() == 2 && game_time_get_fast_step() == 1.0f / 60,
		"and a 60 session two of 1/60 s");
	tick_rate_session_begin_within(90, 120);
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "a session at no rate begins at 30");
	tick_rate_session_begin_within(120, 120);
	halo_tick_rate_session_end();
	check(halo_tick_rate_session() == 30 && game_fast_steps() == 1, "the rate does not outlive its session");

	return failures != 0;
}
