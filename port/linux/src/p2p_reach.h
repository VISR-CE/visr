/*
P2P_REACH.H

Which addresses internet play (p2p.c) sends to and tells its peers, where
the address came from someone else: a player's offer names the addresses to
reach it at, and a STUN server's answer names this machine's own. Neither
is taken on trust. An address must be one machine's, an address that has
not answered is sent only so many packets however many players name it,
and whether this network's NAT is strict is judged from the answers held
now. Header-only so that port/ios/tests/reach_probe.c checks it without the
tunnel.
*/

#ifndef __P2P_REACH_H
#define __P2P_REACH_H

#include <string.h>

/* whether an address (host byte order) could be one machine's: not
0.0.0.0/8, multicast, reserved or broadcast (224.0.0.0 up). Loopback, LAN,
link-local and carrier addresses stay: two copies on one machine, one
network, one router or a phone's hotspot use them */
static inline int p2p_reach_unicast(unsigned long address)
{
	unsigned long first = (address >> 24) & 0xff;

	return first != 0 && first < 224;
}

/* whether a player's offered address is worth a packet (port in host byte
order) */
static inline int p2p_reach_candidate(unsigned long address, unsigned int port)
{
	return p2p_reach_unicast(address) && port != 0;
}

/* whether a STUN server's answer could be this machine's address as others
see it: one machine's, and not this machine's own loopback, which no other
machine reaches */
static inline int p2p_reach_mapped(unsigned long address, unsigned int port)
{
	return p2p_reach_unicast(address) && ((address >> 24) & 0xff) != 127 && port != 0;
}

/* ---------- packets to addresses that have not answered */

/* A joined player names the addresses it might be reached at, and every
other player sends packets to them until one answers. Two counts bound what
a named address that never answers can receive, and neither can be used up
by one player at the cost of another:

- every candidate (an address and port one player offered) has a count of
  its own, kept with that player, so another player's offers never touch it:
  20 packets at once, which is the first four seconds of an unhindered
  attempt at five a second, then two a second, which still opens a NAT that
  takes its time;
- every address has a count shared by all the candidates naming it, whatever
  their ports: 80 packets at once, then eight a second. A candidate's first
  10 packets (two seconds) do not draw on it, so no one can spend an
  address's count to keep a player who is really there from being tried.

With these, eight players behind one router are tried unhindered for the
four seconds (8 x 20 = 80 + 8 x 10), and four keep their two a second each
afterwards. An address that every candidate of 127 players names gets 5,080
packets once (508 x 10), then 80 and eight a second, where it used to get
2,540 a second for thirty seconds. An address that has answered a player is
a machine in the game and is not counted. */
enum
{
	/* addresses counted at once: every candidate of every player */
	P2P_PROBE_ADDRESSES = 127 * 4,
	/* a candidate's packets at once, and the time one more takes */
	P2P_PROBE_BURST = 20,
	P2P_PROBE_REFILL_MILLISECONDS = 500,
	/* a candidate's first packets, which the address's count cannot stop */
	P2P_PROBE_SURE = 10,
	/* an address's packets at once beyond those, and the time one more
	takes */
	P2P_PROBE_ADDRESS_BURST = 80,
	P2P_PROBE_ADDRESS_REFILL_MILLISECONDS = 125
};

/* one candidate's count (all zeros: nothing sent yet). It belongs to the
player's place for a candidate, not to the address in it: a player that
offers one address after another earns nothing by it */
struct p2p_probe_candidate
{
	/* when `spent` was last brought down */
	unsigned int refill_time;
	/* packets of the burst that are gone */
	unsigned short spent;
	/* packets sent, up to P2P_PROBE_SURE */
	unsigned short sure;
};

struct p2p_probe_address
{
	unsigned long address;
	unsigned int refill_time;
	/* when a packet last came out of its count, or it answered */
	unsigned int used_time;
	unsigned char in_use;
	unsigned char answered;
	short packets;
};

/* (all zeros is an empty one) */
struct p2p_probe_budget
{
	struct p2p_probe_address addresses[P2P_PROBE_ADDRESSES];
};

static inline struct p2p_probe_address *p2p_probe_find(struct p2p_probe_budget *budget, unsigned long address)
{
	int index;

	for (index = 0; index < P2P_PROBE_ADDRESSES; index++)
	{
		if (budget->addresses[index].in_use && budget->addresses[index].address == address)
			return &budget->addresses[index];
	}
	return 0;
}

static inline void p2p_probe_refill(struct p2p_probe_address *entry, unsigned int now)
{
	unsigned int more = (now - entry->refill_time) / P2P_PROBE_ADDRESS_REFILL_MILLISECONDS;

	if (more >= (unsigned int)(P2P_PROBE_ADDRESS_BURST - entry->packets))
	{
		entry->packets = P2P_PROBE_ADDRESS_BURST;
		entry->refill_time = now;
	}
	else
	{
		entry->packets += (short)more;
		entry->refill_time += more * P2P_PROBE_ADDRESS_REFILL_MILLISECONDS;
	}
}

/* a place for a new address: an empty one, else that of an address that
answered (the one unused longest), else that of one nothing was sent to for
as long as a count takes to fill, which loses nothing. NULL when every place
holds an address still being counted */
static inline struct p2p_probe_address *p2p_probe_place(struct p2p_probe_budget *budget, unsigned int now)
{
	struct p2p_probe_address *answered = 0, *idle = 0;
	int index;

	for (index = 0; index < P2P_PROBE_ADDRESSES; index++)
	{
		struct p2p_probe_address *entry = &budget->addresses[index];

		if (!entry->in_use)
			return entry;
		if (entry->answered)
		{
			if (!answered || now - entry->used_time > now - answered->used_time)
				answered = entry;
		}
		else if (now - entry->used_time >= P2P_PROBE_ADDRESS_BURST * P2P_PROBE_ADDRESS_REFILL_MILLISECONDS)
			idle = entry;
	}
	return answered ? answered : idle;
}

/* whether a packet may go to a candidate's address (any byte order, the
same one each time) that its player has not yet answered from, at `now`
(p2p_now's milliseconds; the clock may wrap). `own` is that candidate's
count. Counts the packet if it may go; a refusal changes nothing */
static inline int p2p_probe_allowed(struct p2p_probe_budget *budget, struct p2p_probe_candidate *own,
	unsigned long address, unsigned long now_long)
{
	unsigned int now = (unsigned int)now_long;
	struct p2p_probe_address *entry = p2p_probe_find(budget, address);

	if (entry && entry->answered)
	{
		entry->used_time = now;
		return 1;
	}
	if (own->spent)
	{
		unsigned int more = (now - own->refill_time) / P2P_PROBE_REFILL_MILLISECONDS;

		if (more >= own->spent)
			own->spent = 0;
		else
		{
			own->spent -= (unsigned short)more;
			own->refill_time += more * P2P_PROBE_REFILL_MILLISECONDS;
		}
	}
	if (own->spent >= P2P_PROBE_BURST)
		return 0;
	if (own->sure >= P2P_PROBE_SURE)
	{
		if (!entry)
		{
			entry = p2p_probe_place(budget, now);
			if (entry)
			{
				entry->address = address;
				entry->in_use = 1;
				entry->answered = 0;
				entry->packets = P2P_PROBE_ADDRESS_BURST;
				entry->refill_time = now;
			}
		}
		/* (no place: more addresses are being counted than all players'
		candidates could name at once without replacing them, and each
		candidate's own count still holds) */
		if (entry)
		{
			p2p_probe_refill(entry, now);
			if (!entry->packets)
				return 0;
			entry->packets--;
			entry->used_time = now;
		}
	}
	else
		own->sure++;
	if (!own->spent)
		own->refill_time = now;
	own->spent++;
	return 1;
}

/* a packet sealed by a player arrived from the address: it is a machine
in the game, and packets to it are no longer counted */
static inline void p2p_probe_answered(struct p2p_probe_budget *budget, unsigned long address, unsigned long now_long)
{
	unsigned int now = (unsigned int)now_long;
	struct p2p_probe_address *entry = p2p_probe_find(budget, address);

	if (!entry)
		entry = p2p_probe_place(budget, now);
	if (!entry)
	{
		int index;

		/* every place is being counted: the one unused longest goes */
		entry = &budget->addresses[0];
		for (index = 1; index < P2P_PROBE_ADDRESSES; index++)
		{
			if (now - budget->addresses[index].used_time > now - entry->used_time)
				entry = &budget->addresses[index];
		}
	}
	entry->address = address;
	entry->in_use = 1;
	entry->answered = 1;
	entry->used_time = now;
}

/* ---------- a strict NAT */

/* whether this network's NAT gives each destination its own port (two
machines behind such NATs cannot connect directly), from the ports the STUN
servers that have answered since the network last changed see (count of
them): any two differ, it is; all the same, it is not; fewer than two say
nothing, and `before` stands */
static inline int p2p_reach_strict(int before, const unsigned short *ports, int count)
{
	int index;

	if (count < 2)
		return before;
	for (index = 1; index < count; index++)
	{
		if (ports[index] != ports[0])
			return 1;
	}
	return 0;
}

#endif
