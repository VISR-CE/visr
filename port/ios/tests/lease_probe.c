/*
LEASE_PROBE.C

When the router's forwarding of internet play is over (p2p_lease.h): a
forwarding that was not renewed stops being told to peers once the time the
router gave it has passed, and not before; a lease of unknown length never
ends; the 32-bit millisecond clock may wrap in between.
*/

#include <assert.h>
#include <stdio.h>

#include "p2p_lease.h"

int main(void)
{
	/* not before its time, and from its last millisecond on */
	assert(!p2p_lease_over(1000, 1000, 120));
	assert(!p2p_lease_over(1000 + 119999, 1000, 120));
	assert(p2p_lease_over(1000 + 120000, 1000, 120));
	assert(p2p_lease_over(1000 + 500000, 1000, 120));
	assert(!p2p_lease_over(3599999, 0, 3600));
	assert(p2p_lease_over(3600000, 0, 3600));
	/* one second is a lease too */
	assert(!p2p_lease_over(999, 0, 1));
	assert(p2p_lease_over(1000, 0, 1));
	/* unknown, negative, and longer than the clock counts: never over */
	assert(!p2p_lease_over(0xFFFFFFF0ul, 0, 0));
	assert(!p2p_lease_over(0xFFFFFFF0ul, 0, -1));
	assert(!p2p_lease_over(0xFFFFFFF0ul, 0, P2P_LEASE_MAXIMUM_SECONDS + 1));
	assert(!p2p_lease_over(0xFFFFFFF0ul, 0, 0x7fffffff));
	/* the longest lease counted fits the clock */
	assert(!p2p_lease_over((unsigned long)P2P_LEASE_MAXIMUM_SECONDS * 1000 - 1, 0, P2P_LEASE_MAXIMUM_SECONDS));
	assert(p2p_lease_over((unsigned long)P2P_LEASE_MAXIMUM_SECONDS * 1000, 0, P2P_LEASE_MAXIMUM_SECONDS));
	/* the clock wraps between the forwarding and now */
	assert(!p2p_lease_over(0x00000010ul, 0xFFFFFFF0ul, 60));
	assert(p2p_lease_over(60000 - 16, 0xFFFFFFF0ul, 60));
	/* a clock wider than 32 bits counts the same */
	assert(p2p_lease_over((unsigned long)0xFFFFFFF0u + 60016, 0xFFFFFFF0ul, 60));
	/* a renewal that failed is asked again after the usual five minutes, or
	half of what is left of the lease if that is sooner */
	assert(p2p_lease_retry(0, 0, 7200, 300000) == 300000);
	assert(p2p_lease_retry(6600000, 0, 7200, 300000) == 300000);
	assert(p2p_lease_retry(6800000, 0, 7200, 300000) == 200000);
	assert(p2p_lease_retry(60000, 0, 120, 300000) == 30000);
	assert(p2p_lease_retry(90000, 0, 120, 300000) == 15000);
	/* (counted from when the lease was made, across the clock's wrap) */
	assert(p2p_lease_retry(60000 - 16, 0xFFFFFFF0ul, 120, 300000) == 30000);
	/* never a fast loop, also at the end of the lease or past it */
	assert(p2p_lease_retry(119000, 0, 120, 300000) == P2P_LEASE_RETRY_MINIMUM);
	assert(p2p_lease_retry(120000, 0, 120, 300000) == P2P_LEASE_RETRY_MINIMUM);
	assert(p2p_lease_retry(500000, 0, 120, 300000) == P2P_LEASE_RETRY_MINIMUM);
	/* a lease of unknown length */
	assert(p2p_lease_retry(1000, 0, 0, 300000) == 300000);
	assert(p2p_lease_retry(1000, 0, -1, 300000) == 300000);
	assert(p2p_lease_retry(1000, 0, P2P_LEASE_MAXIMUM_SECONDS + 1, 300000) == 300000);
	/* every retry of a lease is before its end: the forwarding is dropped
	only if the router stays silent all that time */
	{
		unsigned long now = 3600000, made = 0;
		int retries = 0;

		while (!p2p_lease_over(now, made, 7200))
		{
			now += p2p_lease_retry(now, made, 7200, 300000);
			retries++;
		}
		assert(retries >= 12 && retries <= 24);
	}
	/* what a release asks the router to end: the forwarding in use, else
	one that ran out, else nothing */
	assert(p2p_lease_release_port(1, 1234, 0) == 1234);
	assert(p2p_lease_release_port(1, 1234, 999) == 1234);
	assert(p2p_lease_release_port(0, 1234, 999) == 999);
	assert(p2p_lease_release_port(0, 1234, 0) == 0);
	printf("lease_probe: PASS\n");
	return 0;
}
