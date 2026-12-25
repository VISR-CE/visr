/* The game's clock across a sleep that falls between its two readings (platform_game_clock.h), with a made-up clock. */
#include "platform_game_clock.h"
#include <assert.h>
#include <stdio.h>

#define SECOND 1000000000ULL
#define HOUR_MS 3600000ULL

/* a machine: its real clock, and the time it has spent asleep */
static unsigned long long real_ns = 100 * SECOND, asleep_ms;
static void run(unsigned long long seconds) { real_ns += seconds * SECOND; }
static void sleep_an_hour(void) { real_ns += HOUR_MS * 1000000ULL; asleep_ms += HOUR_MS; }

int main(void)
{
	platform_game_clock_last last = 0;
	unsigned long long real, stopped, before, torn, after;

	before = platform_game_clock_step(&last, real_ns, asleep_ms);
	assert(before == 100 * SECOND);
	/* the sleep between the two readings: the real clock from before it, the time asleep from after */
	run(1);
	real = real_ns;
	sleep_an_hour();
	stopped = asleep_ms;
	torn = platform_game_clock_step(&last, real, stopped);
	/* not an hour in the past (nor a number wrapped below zero): the clock stood still */
	assert(torn == before);
	/* and it goes on from where the machine went to sleep, without the hour */
	run(1);
	after = platform_game_clock_step(&last, real_ns, asleep_ms);
	assert(after == 102 * SECOND);
	/* a whole sleep between two calls: no gap either */
	sleep_an_hour();
	run(1);
	assert(platform_game_clock_step(&last, real_ns, asleep_ms) == 103 * SECOND);
	/* the time stopped a millisecond ahead of the real clock's reading: never backward */
	assert(platform_game_clock_step(&last, real_ns, asleep_ms + 1) == 103 * SECOND);
	/* more stopped than run (clocks that disagree): the last value, not a wrapped one */
	assert(platform_game_clock_step(&last, 5 * SECOND, 10 * HOUR_MS) == 103 * SECOND);
	puts("game clock probe: ok");
	return 0;
}
