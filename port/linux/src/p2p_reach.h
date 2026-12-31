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

enum
{
	/* addresses counted at once: every candidate of eight joining players */
	P2P_PROBE_ADDRESSES = 32,
	/* packets an address gets at once, and the time one more takes: the
	first four seconds of an unhindered connection attempt, then two a
	second, which still opens a NAT that takes its time */
	P2P_PROBE_BURST = 20,
	P2P_PROBE_REFILL_MILLISECONDS = 500
};

struct p2p_probe_address
{
	unsigned long address;
	unsigned int refill_time;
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
	return NULL;
}

static inline void p2p_probe_refill(struct p2p_probe_address *entry, unsigned int now)
{
	unsigned int more = (now - entry->refill_time) / P2P_PROBE_REFILL_MILLISECONDS;

	if (more >= (unsigned int)(P2P_PROBE_BURST - entry->packets))
	{
		entry->packets = P2P_PROBE_BURST;
		entry->refill_time = now;
	}
	else
	{
		entry->packets = (short)(entry->packets + more);
		entry->refill_time += more * P2P_PROBE_REFILL_MILLISECONDS;
	}
}

/* a place for a new address: an empty one, else the one unused longest of
those that lose nothing by it (an address that answered, or one unused for
as long as a whole burst takes to come back, which a new entry starts with
anyway). None: the table is full of addresses in use that have not
answered, and the new one waits, so that naming many addresses in turn
never gets any of them more packets */
static inline struct p2p_probe_address *p2p_probe_place(struct p2p_probe_budget *budget, unsigned int now)
{
	struct p2p_probe_address *place = NULL;
	int index;

	for (index = 0; index < P2P_PROBE_ADDRESSES; index++)
	{
		struct p2p_probe_address *entry = &budget->addresses[index];

		if (!entry->in_use)
			return entry;
		if (!entry->answered && now - entry->used_time < P2P_PROBE_BURST * P2P_PROBE_REFILL_MILLISECONDS)
			continue;
		if (!place || now - entry->used_time > now - place->used_time)
			place = entry;
	}
	return place;
}

/* whether a packet may go to an address (any byte order, the same one each
time) that a player offered and that player has not yet answered from, at
`now` (p2p_now's milliseconds; the clock may wrap). Counts the packet. All
players' offers of one address share its count */
static inline int p2p_probe_allowed(struct p2p_probe_budget *budget, unsigned long address, unsigned long now_long)
{
	unsigned int now = (unsigned int)now_long;
	struct p2p_probe_address *entry = p2p_probe_find(budget, address);

	if (!entry)
	{
		entry = p2p_probe_place(budget, now);
		if (!entry)
			return 0;
		memset(entry, 0, sizeof(*entry));
		entry->address = address;
		entry->in_use = 1;
		entry->packets = P2P_PROBE_BURST;
		entry->refill_time = now;
	}
	entry->used_time = now;
	if (entry->answered)
		return 1;
	p2p_probe_refill(entry, now);
	if (entry->packets <= 0)
		return 0;
	entry->packets--;
	return 1;
}

/* a packet sealed by a player arrived from the address: it is a machine
that plays, and packets to it are no longer counted (several players behind
one router share its address) */
static inline void p2p_probe_answered(struct p2p_probe_budget *budget, unsigned long address, unsigned long now_long)
{
	unsigned int now = (unsigned int)now_long;
	struct p2p_probe_address *entry = p2p_probe_find(budget, address);

	if (!entry)
	{
		entry = p2p_probe_place(budget, now);
		if (!entry)
			return;
		memset(entry, 0, sizeof(*entry));
		entry->address = address;
		entry->in_use = 1;
		entry->packets = P2P_PROBE_BURST;
		entry->refill_time = now;
	}
	entry->used_time = now;
	entry->answered = 1;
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
