/*
P2P_LEASE.H

The router's forwarding of internet play (p2p.c) lasts only as long as the
router said, unless it is renewed: when the forwarding made last is over,
and with it the address p2p.c tells its peers. Header-only so that
port/ios/tests/lease_probe.c checks it without the tunnel.
*/

#ifndef __P2P_LEASE_H
#define __P2P_LEASE_H

/* the longest lease that is counted: p2p.c's clock is milliseconds in 32
bits, which wrap after 49 days, so a longer lease is taken as one that does
not end */
#define P2P_LEASE_MAXIMUM_SECONDS (14 * 24 * 60 * 60)

/* whether a forwarding made at `made` (p2p_now's milliseconds) for
lease_seconds is over at `now`; 0 seconds, or fewer, is a lease of unknown
length, which never ends here */
static inline int p2p_lease_over(unsigned long now, unsigned long made, long lease_seconds)
{
	if (lease_seconds <= 0 || lease_seconds > P2P_LEASE_MAXIMUM_SECONDS)
		return 0;
	return (unsigned int)(now - made) >= (unsigned int)lease_seconds * 1000u;
}

#endif
