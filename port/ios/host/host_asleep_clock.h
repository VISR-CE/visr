/* The time a machine has been asleep since the first reading here, for a host whose app is not suspended by going to
the background but still stops with the machine: the Mac. Its game's clock reads CLOCK_MONOTONIC, which goes on
through sleep, so a lid closed for an hour reached the game as one hour-long frame. The iPhone's stays are subtracted
from that clock (host_lifecycle_background_milliseconds); this is the Mac's answer to the same question.

Two clocks give it without a notification: one that counts through sleep and one that does not. Their difference
grows only while the machine sleeps. */
#ifndef HOST_ASLEEP_CLOCK_H
#define HOST_ASLEEP_CLOCK_H

#include <stdatomic.h>

struct host_asleep_clock {
    /* the clocks' difference at the first reading, +1 (0: no reading yet) */
    _Atomic unsigned long long first;
    /* the most the difference has grown since (ns): never falls, so the clock it is subtracted from never gains */
    _Atomic unsigned long long asleep;
};

/* `continuous` counts through sleep and `awake` does not (ns, the same rate, continuous >= awake). The milliseconds
asleep since the first call; any thread. */
static inline unsigned long long host_asleep_clock_milliseconds(struct host_asleep_clock *clock,
    unsigned long long continuous, unsigned long long awake) {
    unsigned long long difference = continuous > awake ? continuous - awake : 0, first = 0, grown, known;

    if (!atomic_compare_exchange_strong(&clock->first, &first, difference + 1)) difference = difference + 1 > first ?
        difference + 1 - first : 0;
    else difference = 0;
    grown = difference;
    known = atomic_load(&clock->asleep);
    while (known < grown && !atomic_compare_exchange_weak(&clock->asleep, &known, grown)) {}
    return (known > grown ? known : grown) / 1000000ULL;
}

#endif
