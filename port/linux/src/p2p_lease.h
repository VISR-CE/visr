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

/* how long after a renewal that failed the router is asked again, in
milliseconds: `usual` (how long p2p.c waits after any request that failed),
or half of what is left of the lease if that is sooner, so that one lost
answer does not cost the forwarding; never under P2P_LEASE_RETRY_MINIMUM, so
that a router that stopped answering is not asked in a fast loop as the
lease runs down. A lease of unknown length waits `usual`. */
#define P2P_LEASE_RETRY_MINIMUM 5000u

static inline unsigned long p2p_lease_retry(unsigned long now, unsigned long made, long lease_seconds,
	unsigned long usual)
{
	unsigned int lease, spent, half;

	if (lease_seconds <= 0 || lease_seconds > P2P_LEASE_MAXIMUM_SECONDS)
		return usual;
	lease = (unsigned int)lease_seconds * 1000u;
	spent = (unsigned int)(now - made);
	half = spent < lease ? (lease - spent) / 2 : 0;
	if (half < P2P_LEASE_RETRY_MINIMUM)
		half = P2P_LEASE_RETRY_MINIMUM;
	return half < usual ? half : usual;
}

/* the external port a release asks the router to stop forwarding: the one
forwarded now, else the one of a forwarding that ran out without a renewal
(the router may count its time differently and still have it), else none */
static inline unsigned short p2p_lease_release_port(int forwarded, unsigned short port, unsigned short lapsed_port)
{
	return forwarded ? port : lapsed_port;
}

#endif
