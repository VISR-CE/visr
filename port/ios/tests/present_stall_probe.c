/* The present stall check (port/ios/host/present_stall.h), driven with made-up times: no clock, no threads.
Bug class: a game or main thread stuck after a pause, fold or posture change leaves no evidence, because nothing
presents and nothing logs. The check must report once per stall, never before the first frame, and never for
time spent in the background. tools/test_present_stall.py builds and runs it. */
#include "present_stall.h"

#include <stdio.h>

static int failures;

#define CHECK(condition) \
	do \
	{ \
		if (!(condition)) \
		{ \
			printf("present_stall_probe: line %d: %s\n", __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

#define MS 1000000ull
#define LIMIT (2000 * MS)

/* the host's watchdog (host_present_stall.c) over present_stall.h, with times in milliseconds */
struct sim {
	uint32_t count;
	uint64_t previous;
	int steady;
	struct present_stall state;
};

static void sim_present(struct sim *sim, unsigned long long t)
{
	sim->count = present_stall_count(sim->previous, t * MS, sim->count, LIMIT);
	sim->previous = t * MS;
}

static void sim_steady(struct sim *sim, int steady)
{
	sim->steady = steady;
	if (!steady)
		sim->count = 0;
}

static uint64_t sim_check(struct sim *sim, unsigned long long t)
{
	return present_stall_check(&sim->state, t * MS, sim->previous, !present_stall_armed(sim->steady, sim->count), LIMIT);
}

int main(void)
{
	/* nothing has presented yet: launch and loading never count as a stall */
	struct present_stall s = {0};
	CHECK(present_stall_check(&s, 10000 * MS, 0, 0, LIMIT) == 0);

	/* presenting steadily never reports */
	s = (struct present_stall){0};
	for (unsigned long long t = 1000; t < 20000; t += 16)
		CHECK(present_stall_check(&s, t * MS, t * MS, 0, LIMIT) == 0);

	/* just under the limit is quiet; at the limit it reports how long */
	s = (struct present_stall){0};
	CHECK(present_stall_check(&s, 2999 * MS, 1000 * MS, 0, LIMIT) == 0);
	CHECK(present_stall_check(&s, 3000 * MS, 1000 * MS, 0, LIMIT) == 2000 * MS);

	/* one report per stall, however long it lasts */
	CHECK(present_stall_check(&s, 3500 * MS, 1000 * MS, 0, LIMIT) == 0);
	CHECK(present_stall_check(&s, 60000 * MS, 1000 * MS, 0, LIMIT) == 0);

	/* a new present re-arms it for the next stall */
	CHECK(present_stall_check(&s, 61000 * MS, 60500 * MS, 0, LIMIT) == 0);
	CHECK(present_stall_check(&s, 62500 * MS, 60500 * MS, 0, LIMIT) == 2000 * MS);

	/* background (quiet) time restarts the count: coming back to the foreground gets the full limit */
	s = (struct present_stall){0};
	CHECK(present_stall_check(&s, 1500 * MS, 1000 * MS, 1, LIMIT) == 0);
	CHECK(present_stall_check(&s, 30000 * MS, 1000 * MS, 1, LIMIT) == 0);
	CHECK(present_stall_check(&s, 31999 * MS, 1000 * MS, 0, LIMIT) == 0);
	CHECK(present_stall_check(&s, 32000 * MS, 1000 * MS, 0, LIMIT) == 2000 * MS);

	/* a limit of 0 turns it off */
	s = (struct present_stall){0};
	CHECK(present_stall_check(&s, 100000 * MS, 1000 * MS, 0, 0) == 0);

	/* a present stamped after the check's clock reading (another thread) is not a stall */
	s = (struct present_stall){0};
	CHECK(present_stall_check(&s, 1000 * MS, 1001 * MS, 0, LIMIT) == 0);

	/* the run of regular presents: the first present starts it, regular ones extend it, a gap of the
	limit or longer (a map load, a long dialog) or a clock going backward starts it over */
	CHECK(present_stall_count(0, 1000 * MS, 0, LIMIT) == 1);
	CHECK(present_stall_count(1000 * MS, 1016 * MS, 1, LIMIT) == 2);
	CHECK(present_stall_count(1000 * MS, 2999 * MS, 7, LIMIT) == 8);
	CHECK(present_stall_count(1000 * MS, 3000 * MS, 7, LIMIT) == 1);
	CHECK(present_stall_count(1000 * MS, 999 * MS, 7, LIMIT) == 1);

	/* armed only while presents are steady (not a map load or movie) after enough regular presents */
	CHECK(!present_stall_armed(1, PRESENT_STALL_ARM_PRESENTS - 1));
	CHECK(present_stall_armed(1, PRESENT_STALL_ARM_PRESENTS));
	CHECK(!present_stall_armed(0, 100000));

	/* a 10 s load after gameplay: the first present after it restarts the run, so the watchdog stays
	disarmed until frames have presented regularly again */
	{
		uint32_t count = 0;
		uint64_t previous = 0;
		for (unsigned long long t = 1000; t <= 2000; t += 16)
		{
			count = present_stall_count(previous, t * MS, count, LIMIT);
			previous = t * MS;
		}
		CHECK(present_stall_armed(1, count));
		count = present_stall_count(previous, 12000 * MS, count, LIMIT);
		CHECK(!present_stall_armed(1, count));
	}

	/* the Duo freeze: gameplay, then the pause menu (still steady: menus and pause present every frame,
	and pausing does not restart the run), then presents stop. The stall is reported, in the pause menu
	and after unpausing alike, as host_present_stall.c's check would see it every 500 ms */
	for (int unpause = 0; unpause <= 1; unpause++)
	{
		struct sim sim = {0};
		uint64_t reported = 0;
		unsigned long long t = 1000;

		sim_steady(&sim, 1);
		for (; t <= 2000; t += 16)
			sim_present(&sim, t);
		/* pause: the menus come up; the steady hint does not change */
		for (; t <= 3000; t += 16)
			sim_present(&sim, t);
		if (unpause)
			for (; t <= 3100; t += 16)
				sim_present(&sim, t);
		for (unsigned long long c = 500; c <= 8000; c += 500)
		{
			uint64_t stalled = sim_check(&sim, c);
			if (stalled && !reported)
				reported = c;
		}
		CHECK(reported != 0);
		CHECK(reported <= t + 2000 + 500);
	}

	/* a map load (steady 0, presents continuing under the loading bar) never reports, and the run starts
	over afterward, so the first steady frames do not arm the watchdog */
	{
		struct sim sim = {0};
		unsigned long long t = 1000;

		sim_steady(&sim, 1);
		for (; t <= 2000; t += 16)
			sim_present(&sim, t);
		sim_steady(&sim, 0);
		for (unsigned long long c = 2500; c <= 9000; c += 500)
			CHECK(sim_check(&sim, c) == 0);
		sim_steady(&sim, 1);
		sim_present(&sim, 9000);
		CHECK(!present_stall_armed(sim.steady, sim.count));
		CHECK(sim_check(&sim, 12000) == 0);
	}

	/* a background hold is quiet, but not once the app is on screen again: then it is a freeze, reported once */
	{
		struct present_stall state = {0};
		int reports = 0;

		CHECK(present_stall_quiet(1, 1, 0, 0) && !present_stall_quiet(1, 1, 1, 0) && !present_stall_quiet(1, 0, 0, 0));
		CHECK(present_stall_quiet(0, 1, 1, 0) && present_stall_quiet(1, 1, 1, 1) && present_stall_quiet(1, 0, 0, 1));
		for (uint64_t c = 1000; c <= 20000; c += 500)
			reports += present_stall_check(&state, c, 500, present_stall_quiet(1, 1, c >= 10000, 0), 2000) != 0;
		CHECK(reports == 1 && state.reported_for == 500);
	}

	if (failures)
		return 1;
	printf("present_stall_probe: ok\n");
	return 0;
}
