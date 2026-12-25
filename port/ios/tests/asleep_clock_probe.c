/* The Mac's time asleep (host_asleep_clock.h): what the game's clock subtracts so that sleep is not one long frame. */
#include "host_asleep_clock.h"
#include <assert.h>
#include <stdio.h>

#define SECOND 1000000000ULL

int main(void)
{
	struct host_asleep_clock clock = { 0 };
	unsigned long long game;

	/* the first reading is the start: a machine that slept before the game began owes nothing */
	assert(host_asleep_clock_milliseconds(&clock, 500 * SECOND, 100 * SECOND) == 0);
	/* awake: both clocks advance together */
	assert(host_asleep_clock_milliseconds(&clock, 560 * SECOND, 160 * SECOND) == 0);
	/* an hour asleep: only the continuous clock advanced */
	assert(host_asleep_clock_milliseconds(&clock, 4160 * SECOND, 160 * SECOND) == 3600 * 1000ULL);
	/* the game's clock (continuous less the time asleep) did not move across the sleep */
	game = 4160 * 1000ULL - host_asleep_clock_milliseconds(&clock, 4160 * SECOND, 160 * SECOND);
	assert(game == 560 * 1000ULL);
	/* a reading torn by a stopped thread (awake read late) is smaller: the total does not fall */
	assert(host_asleep_clock_milliseconds(&clock, 4161 * SECOND, 162 * SECOND) == 3600 * 1000ULL);
	/* a second sleep adds */
	assert(host_asleep_clock_milliseconds(&clock, 4300 * SECOND, 170 * SECOND) == 3730 * 1000ULL);
	/* clocks that disagree the wrong way round count nothing and break nothing */
	assert(host_asleep_clock_milliseconds(&clock, 1 * SECOND, 5000 * SECOND) == 3730 * 1000ULL);
	puts("asleep clock probe: ok");
	return 0;
}
