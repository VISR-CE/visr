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

	/* armed only during gameplay after enough regular presents */
	CHECK(!present_stall_armed(1, PRESENT_STALL_ARM_PRESENTS - 1));
	CHECK(present_stall_armed(1, PRESENT_STALL_ARM_PRESENTS));
	CHECK(!present_stall_armed(0, 100000));

	/* a 10 s load after gameplay: the first present after it restarts the run, so the watchdog stays
	disarmed until gameplay has presented regularly again */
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

	if (failures)
		return 1;
	printf("present_stall_probe: ok\n");
	return 0;
}
