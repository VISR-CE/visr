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
#include <string.h>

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

enum
{
	PLAYERS = 127,
	CANDIDATES = 4,
	/* how often p2p.c tries a player that has not answered, and for how
	long an attempt needs every one of its packets */
	TICK = 200,
	OPENING = 4000
};

/* one player's counts, as p2p.c keeps them */
struct player
{
	struct p2p_probe_candidate probes[CANDIDATES];
};

static struct p2p_probe_budget budget;
static struct player players[PLAYERS];

static void fresh(void)
{
	memset(&budget, 0, sizeof(budget));
	memset(players, 0, sizeof(players));
}

/* packets allowed to one candidate over a time, asked every tick */
static int sent(struct p2p_probe_candidate *own, unsigned long address, unsigned long from, unsigned long time)
{
	unsigned long now;
	int count = 0;

	for (now = from; now - from < time; now += TICK)
		count += p2p_probe_allowed(&budget, own, address, now);
	return count;
}

static void one_candidate(void)
{
	unsigned long victim = IP(203, 0, 113, 9);
	int count, index;

	/* the opening of an attempt is not held back at all, and a NAT that
	takes its time still sees two packets a second */
	fresh();
	assert(sent(&players[0].probes[0], victim, 0, OPENING) == OPENING / TICK);
	count = sent(&players[0].probes[0], victim, OPENING, 26000);
	assert(count >= 50 && count <= 60);

	/* asking more often earns nothing */
	fresh();
	count = 0;
	for (index = 0; index < 1000; index++)
		count += p2p_probe_allowed(&budget, &players[0].probes[0], victim, 0);
	assert(count == P2P_PROBE_BURST);
	/* and after a quiet minute it is the same again, the clock wrapping */
	fresh();
	count = 0;
	for (index = 0; index < 1000; index++)
		count += p2p_probe_allowed(&budget, &players[0].probes[0], victim, 0xFFFFFF00ul);
	for (index = 0; index < 1000; index++)
		count += p2p_probe_allowed(&budget, &players[0].probes[0], victim, 0xFFFFFF00ul + 60000);
	assert(count == 2 * P2P_PROBE_BURST);
}

/* a whole game finds itself again (after a network change, say): every
candidate of every player gets every packet of its opening */
static void rejoin(int count)
{
	unsigned long now;
	int player, candidate;

	fresh();
	for (now = 1000; now < 1000 + OPENING; now += TICK)
	{
		for (player = 0; player < count; player++)
		{
			for (candidate = 0; candidate < CANDIDATES; candidate++)
				assert(p2p_probe_allowed(&budget, &players[player].probes[candidate],
					IP(10, 1, player, candidate + 1), now));
		}
	}
}

/* players behind one router have one address and a port each; two
candidates of one player can share an address too. None waits for another */
static void one_router(void)
{
	unsigned long router = IP(198, 51, 100, 7), now;
	int player;

	fresh();
	for (now = 0; now < OPENING; now += TICK)
	{
		for (player = 0; player < 8; player++)
			assert(p2p_probe_allowed(&budget, &players[player].probes[player & 1], router, now));
	}
	/* four of them keep their two a second each for as long as they try */
	fresh();
	for (player = 0; player < 4; player++)
		assert(sent(&players[player].probes[0], router, 0, OPENING) == OPENING / TICK);
	for (now = OPENING; now < 30000; now += 500)
	{
		for (player = 0; player < 4; player++)
			assert(p2p_probe_allowed(&budget, &players[player].probes[0], router, now));
	}
}

/* every other player in the largest game is one person's, and names
addresses to keep a player who is really there from being reached */
static void hostile(void)
{
	unsigned long honest = IP(203, 0, 113, 50), dead = IP(100, 64, 0, 1), now;
	int player, candidate, index;

	/* addresses no one is at, a new one each time, until every place is
	taken */
	fresh();
	for (now = 0; now < 10000; now += TICK)
	{
		for (player = 1; player < PLAYERS; player++)
		{
			for (candidate = 0; candidate < CANDIDATES; candidate++)
				p2p_probe_allowed(&budget, &players[player].probes[candidate], dead++, now);
		}
	}
	for (index = 0; index < P2P_PROBE_ADDRESSES; index++)
		assert(budget.addresses[index].in_use && !budget.addresses[index].answered);
	for (candidate = 0; candidate < CANDIDATES; candidate++)
		assert(sent(&players[0].probes[candidate], honest + candidate, 10000, OPENING) == OPENING / TICK);

	/* the player's own address, named by all of them: its first packets go
	out all the same, and once it has answered, every one */
	fresh();
	for (now = 0; now < 2000; now += TICK)
	{
		for (player = 1; player < PLAYERS; player++)
		{
			for (candidate = 0; candidate < CANDIDATES; candidate++)
				(void)p2p_probe_allowed(&budget, &players[player].probes[candidate], honest, now);
		}
		assert(p2p_probe_allowed(&budget, &players[0].probes[0], honest, now));
	}
	p2p_probe_answered(&budget, honest, 2000);
	assert(sent(&players[0].probes[0], honest, 2000, 30000) == 30000 / TICK);
}

/* however many candidates name an address that never answers, it is sent
each one's first packets once and then a trickle */
static void one_address_total(void)
{
	unsigned long victim = IP(203, 0, 113, 9), now;
	int player, candidate, count = 0, late = 0;

	fresh();
	for (now = 0; now < 30000; now += TICK)
	{
		for (player = 0; player < PLAYERS; player++)
		{
			for (candidate = 0; candidate < CANDIDATES; candidate++)
			{
				int allowed = p2p_probe_allowed(&budget, &players[player].probes[candidate], victim, now);

				count += allowed;
				if (now >= 2000)
					late += allowed;
			}
		}
	}
	assert(count <= PLAYERS * CANDIDATES * P2P_PROBE_SURE + P2P_PROBE_ADDRESS_BURST + 30 * 8);
	assert(late <= P2P_PROBE_ADDRESS_BURST + 30 * 8);
	/* a player offering one address after another in a candidate's place
	earns no more than by offering one */
	fresh();
	count = 0;
	for (now = 0; now < 30000; now += TICK)
		count += p2p_probe_allowed(&budget, &players[0].probes[3], victim + now, now);
	assert(count <= P2P_PROBE_BURST + 30000 / P2P_PROBE_REFILL_MILLISECONDS);
}

/* a refusal leaves everything as it was: an address being asked about and
refused is not thereby kept in the table */
static void refusal_changes_nothing(void)
{
	unsigned long victim = IP(203, 0, 113, 9);
	struct p2p_probe_address before;
	struct p2p_probe_candidate own;
	int player, index;

	fresh();
	for (player = 0; player < 8; player++)
	{
		for (index = 0; index < 100; index++)
			p2p_probe_allowed(&budget, &players[player].probes[0], victim, 0);
	}
	assert(p2p_probe_find(&budget, victim) && !p2p_probe_find(&budget, victim)->packets);
	/* refused by its own count */
	before = *p2p_probe_find(&budget, victim);
	own = players[0].probes[0];
	assert(!p2p_probe_allowed(&budget, &players[0].probes[0], victim, 100));
	assert(!memcmp(&before, p2p_probe_find(&budget, victim), sizeof(before)));
	assert(!memcmp(&own, &players[0].probes[0], sizeof(own)));
	/* refused by the address's */
	for (index = 0; index < P2P_PROBE_SURE; index++)
		assert(p2p_probe_allowed(&budget, &players[9].probes[0], victim, 100));
	own = players[9].probes[0];
	assert(!p2p_probe_allowed(&budget, &players[9].probes[0], victim, 100));
	assert(p2p_probe_find(&budget, victim)->used_time == before.used_time);
	assert(p2p_probe_find(&budget, victim)->packets == 0);
	assert(!memcmp(&own, &players[9].probes[0], sizeof(own)));
	/* so the address's place can be given away once nothing has been sent
	from its count for as long as the count takes to fill */
	for (index = 0; index < 200; index++)
		p2p_probe_allowed(&budget, &players[9].probes[0], victim, 9000 + index);
	assert(p2p_probe_find(&budget, victim)->used_time <= 9000 + 200);
}

static void answered(void)
{
	unsigned long peer = IP(203, 0, 113, 9), other = IP(203, 0, 113, 10), now;
	int player, candidate, index;

	/* an address that answered is a machine in the game: nothing is
	counted, whichever candidate names it */
	fresh();
	for (index = 0; index < 100; index++)
		p2p_probe_allowed(&budget, &players[0].probes[0], peer, 0);
	assert(!p2p_probe_allowed(&budget, &players[0].probes[0], peer, 0));
	p2p_probe_answered(&budget, peer, 0);
	for (index = 0; index < 1000; index++)
	{
		assert(p2p_probe_allowed(&budget, &players[0].probes[0], peer, index));
		assert(p2p_probe_allowed(&budget, &players[1].probes[2], peer, index));
	}
	/* another address is counted as before */
	for (index = 0; index < 100; index++)
		p2p_probe_allowed(&budget, &players[2].probes[0], other, 1000);
	assert(!p2p_probe_allowed(&budget, &players[2].probes[0], other, 1000));

	/* an answer is taken note of with every place counting an address */
	fresh();
	for (now = 0; now < 10000; now += TICK)
	{
		for (player = 1; player < PLAYERS; player++)
		{
			for (candidate = 0; candidate < CANDIDATES; candidate++)
				p2p_probe_allowed(&budget, &players[player].probes[candidate], IP(100, 64, 0, 0) + now * 8 + player * 4 + candidate, now);
		}
	}
	p2p_probe_answered(&budget, peer, 10000);
	assert(p2p_probe_find(&budget, peer) && p2p_probe_find(&budget, peer)->answered);
	for (index = 0; index < 1000; index++)
		assert(p2p_probe_allowed(&budget, &players[0].probes[0], peer, 10000));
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
	one_candidate();
	rejoin(20);
	rejoin(PLAYERS);
	one_router();
	hostile();
	one_address_total();
	refusal_changes_nothing();
	answered();
	strict();
	printf("reach_probe: PASS\n");
	return 0;
}
