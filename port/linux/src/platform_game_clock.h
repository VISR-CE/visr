/* The game's clock from its two readings: the real clock, and the time the game could not run (in the background on a
device, asleep on a Mac), which is subtracted so that the game's timers see no gap.

The two are read one after the other, and a Mac can go to sleep between them: the real clock is then from before the
sleep and the time asleep from after it, and their difference is a whole sleep in the past. Read the other way round it
would be a whole sleep in the future, which nothing here could take back. So the real clock is always read first, and
the clock never gives less than it last gave: the one bad reading repeats the last value, as a clock that stood still
through the sleep should, and the next reading goes on from there. */
#ifndef PLATFORM_GAME_CLOCK_H
#define PLATFORM_GAME_CLOCK_H

/* the clock's last value. Aligned by hand: 32-bit Linux aligns an unsigned long long to 4 bytes, and an atomic one there
is a call to libatomic, which no build links. */
typedef unsigned long long platform_game_clock_last __attribute__((aligned(8)));

/* `real` (ns) read before `stopped` (ms); `last` is the clock's own, zero at first. Any thread. */
static inline unsigned long long platform_game_clock_step(platform_game_clock_last *last, unsigned long long real,
	unsigned long long stopped)
{
	unsigned long long stopped_ns = stopped * 1000000ULL;
	unsigned long long value = real > stopped_ns ? real - stopped_ns : 0;
	unsigned long long known = __atomic_load_n(last, __ATOMIC_RELAXED);

	while (known < value &&
		!__atomic_compare_exchange_n(last, &known, value, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
		;
	return known > value ? known : value;
}

#endif
