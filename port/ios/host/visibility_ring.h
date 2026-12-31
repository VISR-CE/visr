/* The Metal backend's ring of visibility entries (gpu_metal.m): which entry a test's pass may count into, and when
   an entry may be handed out again, in plain C so that port/ios/tests/visibility_ring_probe.c runs the rules
   natively.

   A test counts into one entry per render pass its draws reach, taken in ring order. An entry stays busy from the
   moment it is taken until the completion handler of the command buffer that resolves its test has read it: that is
   the first buffer committed after the test ended, the one whose list of tests names the entry. Each commit hands
   its handler the entries taken since the last commit, except those of a test still open, which the next commit
   hands on; the handler releases them after it has added up its tests.

   Busy is kept per entry, not as "the entry's command buffer serial is at most the latest one completed": Metal
   does not promise that handlers run in commit order, so a later buffer's handler can run while an earlier one's has
   not yet read its entries.

   The ring never laps a busy entry. When the next entry is still busy there is no room, and the pass is not counted
   for the test (visibility_ring_take returns VISIBILITY_RING_FULL): the test undercounts, and every other test
   keeps its own answer.

   take and hand are the drawing thread's; release is a completion handler's. */
#ifndef HALO_VISIBILITY_RING_H
#define HALO_VISIBILITY_RING_H

#include <stdatomic.h>

/* Metal's largest visibility offset on iOS is 65,528 bytes */
#define VISIBILITY_ENTRIES 8191
#define VISIBILITY_RING_FULL (-1L)

struct visibility_ring
{
	_Atomic unsigned char busy[VISIBILITY_ENTRIES];
	/* the next entry to take */
	unsigned long next;
	/* the entries taken that no commit has handed to its handler yet: the ring's last `taken` before next */
	unsigned long taken;
};

/* the entry a pass counts into, or VISIBILITY_RING_FULL */
static inline long visibility_ring_take(struct visibility_ring *ring)
{
	unsigned long entry = ring->next;

	if (atomic_load(&ring->busy[entry]))
		return VISIBILITY_RING_FULL;
	atomic_store(&ring->busy[entry], 1);
	ring->next = (entry + 1) % VISIBILITY_ENTRIES;
	ring->taken++;
	return (long)entry;
}

/* a commit: the entries its handler releases, *count of them from *first in ring order. open is how many entries the
   test still open has taken (0 when none is open); they are the newest, and stay for the next commit */
static inline void visibility_ring_hand(struct visibility_ring *ring, unsigned long open, unsigned long *first,
	unsigned long *count)
{
	if (open > ring->taken)
		open = ring->taken;
	*count = ring->taken - open;
	*first = (ring->next + VISIBILITY_ENTRIES - ring->taken % VISIBILITY_ENTRIES) % VISIBILITY_ENTRIES;
	ring->taken = open;
}

/* a completion handler, once it has read its tests' entries: those its commit handed it may be taken again */
static inline void visibility_ring_release(struct visibility_ring *ring, unsigned long first, unsigned long count)
{
	unsigned long entry;

	for (entry = 0; entry < count; entry++)
		atomic_store(&ring->busy[(first + entry) % VISIBILITY_ENTRIES], 0);
}

#endif
