/*
REACH_PROBE.C

Addresses that internet play takes from others (p2p_reach.h): a player's
offer and a STUN server's answer must name one machine; an address that
has not answered gets a bounded number of packets however many players, or
however many other addresses, are named; an address that answered is not
held back; the strict-NAT mark follows the answers held now.
*/

#include <assert.h>
#include <stdio.h>

#include "p2p_reach.h"

#define IP(a, b, c, d) (((unsigned long)(a) << 24) | ((b) << 16) | ((c) << 8) | (d))

static void addresses(void)
{
	/* LAN, same-router, hotspot, carrier and loopback play stay */
	assert(p2p_reach_candidate(IP(192, 168, 1, 20), 2305));
	assert(p2p_reach_candidate(IP(10, 0, 0, 2), 2305));
	assert(p2p_reach_candidate(IP(172, 20, 10, 2), 2305));
	assert(p2p_reach_candidate(IP(169, 254, 3, 4), 2305));
	assert(p2p_reach_candidate(IP(100, 64, 0, 9), 40000));
	assert(p2p_reach_candidate(IP(127, 0, 0, 1), 2305));
	assert(p2p_reach_candidate(IP(203, 0, 113, 7), 1));
	assert(p2p_reach_candidate(IP(223, 255, 255, 254), 65535));
	/* not one machine's */
	assert(!p2p_reach_candidate(IP(0, 0, 0, 0), 2305));
	assert(!p2p_reach_candidate(IP(0, 1, 2, 3), 2305));
	assert(!p2p_reach_candidate(IP(224, 0, 0, 1), 2305));
	assert(!p2p_reach_candidate(IP(239, 255, 255, 250), 1900));
	assert(!p2p_reach_candidate(IP(240, 0, 0, 1), 2305));
	assert(!p2p_reach_candidate(IP(255, 255, 255, 255), 2305));
	assert(!p2p_reach_candidate(IP(203, 0, 113, 7), 0));
	/* a wider long's upper bits are not the address */
	assert(!p2p_reach_unicast((unsigned long)IP(224, 0, 0, 1) | ((unsigned long)1 << (sizeof(long) * 8 - 1))));

	/* this machine as others see it */
	assert(p2p_reach_mapped(IP(203, 0, 113, 7), 2305));
	assert(p2p_reach_mapped(IP(192, 168, 1, 20), 2305));
	assert(p2p_reach_mapped(IP(100, 64, 0, 9), 1024));
	assert(!p2p_reach_mapped(IP(127, 0, 0, 1), 2305));
	assert(!p2p_reach_mapped(IP(0, 0, 0, 0), 2305));
	assert(!p2p_reach_mapped(IP(224, 0, 0, 251), 5353));
	assert(!p2p_reach_mapped(IP(255, 255, 255, 255), 2305));
	assert(!p2p_reach_mapped(IP(203, 0, 113, 7), 0));
}

/* packets allowed to one address over a time, asked every `step` ms */
static int sent(struct p2p_probe_budget *budget, unsigned long address, unsigned long from, unsigned long time,
	unsigned long step, int askers)
{
	unsigned long now;
	int count = 0, asker;

	for (now = from; now - from < time; now += step)
	{
		for (asker = 0; asker < askers; asker++)
			count += p2p_probe_allowed(budget, address, now);
	}
	return count;
}

static void budget_of_one_address(void)
{
	static struct p2p_probe_budget budget;
	unsigned long victim = IP(203, 0, 113, 7);
	int count;

	/* one player's attempt, as the tunnel makes it: every 200 ms for 30
	seconds. The burst, then two a second */
	count = sent(&budget, victim, 5000, 30000, 200, 1);
	assert(count >= P2P_PROBE_BURST && count <= P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS);
	/* it is slowed, not stopped: a slow NAT still opens */
	assert(count >= 60);

	/* thirty players each naming the address four times get it no more */
	memset(&budget, 0, sizeof(budget));
	count = sent(&budget, victim, 5000, 30000, 200, 120);
	assert(count <= P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS);

	/* left alone, the burst comes back, and no more than the burst */
	assert(sent(&budget, victim, 5000 + 30000 + 3600000, 1, 1, 100) == P2P_PROBE_BURST);

	/* the clock wraps mid-attempt */
	memset(&budget, 0, sizeof(budget));
	count = sent(&budget, victim, 0xFFFFFFFFul - 10000, 30000, 200, 8);
	assert(count >= 60 && count <= P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS);
}

static void many_addresses(void)
{
	static struct p2p_probe_budget budget;
	unsigned long victim = IP(203, 0, 113, 7);
	unsigned long now;
	int count = 0, other;

	/* naming many other addresses in turn does not earn the one address
	new bursts */
	for (now = 1000; now < 31000; now += 200)
	{
		count += p2p_probe_allowed(&budget, victim, now);
		for (other = 0; other < 200; other++)
			p2p_probe_allowed(&budget, IP(198, 51, 100, 1) + other, now);
		count += p2p_probe_allowed(&budget, victim, now);
	}
	assert(count <= P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS);

	/* nor do the others together get more than the table holds */
	memset(&budget, 0, sizeof(budget));
	count = 0;
	for (now = 1000; now < 31000; now += 200)
	{
		for (other = 0; other < 200; other++)
			count += p2p_probe_allowed(&budget, IP(198, 51, 100, 1) + other, now);
	}
	assert(count <= P2P_PROBE_ADDRESSES * (P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS));

	/* once they stop, a new address has its place again */
	assert(!p2p_probe_allowed(&budget, victim, 31000));
	assert(p2p_probe_allowed(&budget, victim, 31000 + P2P_PROBE_BURST * P2P_PROBE_REFILL_MILLISECONDS));
}

static void answered(void)
{
	static struct p2p_probe_budget budget;
	unsigned long router = IP(203, 0, 113, 40);
	int other;

	/* eight players behind one router: once one of them has answered from
	its address, the others' attempts to it are not held back */
	assert(sent(&budget, router, 1000, 600, 200, 8) == P2P_PROBE_BURST);
	p2p_probe_answered(&budget, router, 3000);
	assert(sent(&budget, router, 3000, 30000, 200, 8) == 150 * 8);

	/* an address that answered before it was ever sent to */
	p2p_probe_answered(&budget, IP(192, 168, 1, 30), 3000);
	assert(sent(&budget, IP(192, 168, 1, 30), 3000, 30000, 200, 2) == 150 * 2);

	/* a table full of addresses that answered still takes a new one, and
	the new one is counted */
	memset(&budget, 0, sizeof(budget));
	for (other = 0; other < P2P_PROBE_ADDRESSES; other++)
		p2p_probe_answered(&budget, IP(10, 0, 0, 1) + other, 1000 + other);
	assert(sent(&budget, router, 2000, 1000, 10, 1) == P2P_PROBE_BURST + 1);
	/* and a full table of busy unanswered ones does not lose the mark
	of an address that answers */
	memset(&budget, 0, sizeof(budget));
	for (other = 0; other < P2P_PROBE_ADDRESSES; other++)
		assert(p2p_probe_allowed(&budget, IP(10, 0, 0, 1) + other, 1000));
	p2p_probe_answered(&budget, IP(10, 0, 0, 5), 1100);
	assert(sent(&budget, IP(10, 0, 0, 5), 1100, 30000, 200, 1) == 150);
}

static void strict(void)
{
	unsigned short same[3] = {40000, 40000, 40000};
	unsigned short differ[3] = {40000, 40000, 40001};

	/* fewer than two answers say nothing */
	assert(p2p_reach_strict(0, same, 0) == 0);
	assert(p2p_reach_strict(1, same, 0) == 1);
	assert(p2p_reach_strict(0, same, 1) == 0);
	assert(p2p_reach_strict(1, differ, 1) == 1);
	/* two or more decide, whatever was thought before: a network left
	for one whose NAT is not strict loses the mark */
	assert(p2p_reach_strict(1, same, 2) == 0);
	assert(p2p_reach_strict(1, same, 3) == 0);
	assert(p2p_reach_strict(0, differ, 3) == 1);
	assert(p2p_reach_strict(0, differ, 2) == 0);
	assert(p2p_reach_strict(0, differ + 1, 2) == 1);
}

int main(void)
{
	addresses();
	budget_of_one_address();
	many_addresses();
	answered();
	strict();
	printf("reach_probe: PASS\n");
	return 0;
}
