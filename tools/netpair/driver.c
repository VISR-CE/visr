/*
DRIVER.C

Loads the peer library twice (a host and a client), joins them with a simulated link, and runs the scenarios. The link
is a model, not a socket: the stream is ordered and never loses (a loss is a late arrival, as a retransmission is); a
datagram can be late, lost, out of order or repeated. Everything is seeded, so a failing case replays.

    netpair HOST_LIBRARY CLIENT_LIBRARY [--verbose] [SCENARIO...]

Each library says which build it is (`peer_build`): the current one, the current one without the fixes (build.py,
RELEASED), or an earlier tree's. A case that shows a bug is expected to fail while the bug is open (`bugs`), or while the
machine its fix is in is not a current one, and to pass otherwise. The exit status is the number of cases that did not do what was expected of them.
*/

#include <dlfcn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "peer_build.h"

#define NONE (-1)
enum { HOST, CLIENT, PEERS };
enum { MAXIMUM_PACKETS = 8192, MAXIMUM_PACKET_SIZE = 4096 };

struct peer
{
	void (*init)(int host, int version, int verbose, void (*out)(void *, int, void const *, int), void *context);
	void (*deliver)(int reliable, void const *bytes, int size);
	void (*tick)(void);
	int (*op)(char const *name, int a, int b, int c);
	char const *(*table_name)(int index);
};

struct link_settings
{
	int delay;      /* ticks every message takes, at least 1 */
	int jitter;     /* a datagram takes up to this many more: reordering */
	int loss;       /* percent of datagrams lost; of stream messages late by a retransmission */
	int duplicate;  /* percent of datagrams that arrive twice */
	int retransmit; /* ticks a lost stream message costs */
};

struct packet
{
	int to;
	int reliable;
	int due;
	long sequence;
	int size;
	unsigned char bytes[MAXIMUM_PACKET_SIZE];
};

static struct peer peers[PEERS];
static struct link_settings link_settings;
static struct packet *packets;
static int packet_count;
static long packet_sequence;
static int stream_due[PEERS];
static int now;
static unsigned long long random_state;
static int verbose;
static struct { long sent[2], lost, late, repeated, reordered; } link_statistics;
/* what each machine's library was built from: this tree, this tree without the fixes, or an earlier version's (build.py) */
static int builds[PEERS];

/* the bugs the scenarios show: which machine's build the fix is in, and whether it is there yet. FIXED_FIRST: fixed before
the ones build.py's RELEASED takes out, so only an earlier version's library shows it */
enum { OPEN, FIXED, FIXED_FIRST, BY_DESIGN };
enum { OBJECT_LIFETIME, LOST_CHILD, DEPARTED_SLOT, ROSTER_WINS, LEAVER_BACK, LOOSE_ROUNDS, NO_BUG = NONE };
static struct { char const *name; int fixed_on, state; } const bugs[] =
{
	/* a client's tables keep what they hold of an object after it is deleted, and take it for the next object with
	the same ID */
	{ "object-lifetime", CLIENT, FIXED },
	/* the host takes a restored unit's children for told, though the client deleted them with the unit */
	{ "lost-child", HOST, FIXED },
	/* a player who left is back from a load whose checkpoint is older than another change of the roster, and never quits */
	{ "departed-slot", HOST, FIXED },
	/* a checkpoint older than the roster puts its own players back */
	{ "roster-wins", HOST, FIXED },
	/* a player who left after the checkpoint is back from the load, whatever else became of the roster */
	{ "leaver-back", HOST, FIXED_FIRST },
	/* not replicated by design: no message carries the rounds of a weapon nobody holds; a client shows the host's count
	from the tick somebody does (the cases around it) */
	{ "loose-rounds", HOST, BY_DESIGN },
};

static unsigned random_next(void)
{
	random_state = random_state * 6364136223846793005ULL + 1442695040888963407ULL;
	return (unsigned)(random_state >> 33);
}
static int chance(int percent) { return percent > 0 && (int)(random_next() % 100) < percent; }

static void link_add(int to, int reliable, int due, void const *bytes, int size)
{
	struct packet *packet;

	if (packet_count == MAXIMUM_PACKETS || size > MAXIMUM_PACKET_SIZE)
	{
		fprintf(stderr, "netpair: the link is full (%d packets, %d bytes)\n", packet_count, size);
		exit(2);
	}
	packet = &packets[packet_count++];
	packet->to = to;
	packet->reliable = reliable;
	packet->due = due;
	packet->sequence = packet_sequence++;
	packet->size = size;
	memcpy(packet->bytes, bytes, (size_t)size);
}

/* a machine sends: onto the link, toward the other */
static void link_send(void *context, int reliable, void const *bytes, int size)
{
	int to = context == &peers[HOST] ? CLIENT : HOST;
	int due = now + link_settings.delay;

	link_statistics.sent[reliable]++;
	if (reliable)
	{
		/* (ordered: never ahead of the one before it) */
		if (chance(link_settings.loss))
		{
			due += link_settings.retransmit;
			link_statistics.late++;
		}
		if (due < stream_due[to])
			due = stream_due[to];
		stream_due[to] = due;
		link_add(to, 1, due, bytes, size);
		return;
	}
	if (chance(link_settings.loss))
	{
		link_statistics.lost++;
		return;
	}
	if (link_settings.jitter)
	{
		int extra = (int)(random_next() % (unsigned)(link_settings.jitter + 1));

		link_statistics.reordered += extra != 0;
		due += extra;
	}
	link_add(to, 0, due, bytes, size);
	if (chance(link_settings.duplicate))
	{
		link_statistics.repeated++;
		link_add(to, 0, due + 1 + (int)(random_next() % 3), bytes, size);
	}
}

/* what is due for a machine, in the order it was due (the stream's in the order sent) */
static void link_deliver(int to)
{
	for (;;)
	{
		int best = NONE;
		int index;
		struct packet packet;

		for (index = 0; index < packet_count; index++)
		{
			if (packets[index].to == to && packets[index].due <= now && (best == NONE ||
				packets[index].due < packets[best].due ||
				(packets[index].due == packets[best].due && packets[index].sequence < packets[best].sequence)))
			{
				best = index;
			}
		}
		if (best == NONE)
			return;
		packet = packets[best];
		packets[best] = packets[--packet_count];
		peers[to].deliver(packet.reliable, packet.bytes, packet.size);
	}
}

static void step(int ticks)
{
	while (ticks-- > 0)
	{
		now++;
		link_deliver(HOST);
		peers[HOST].tick();
		link_deliver(CLIENT);
		peers[CLIENT].tick();
	}
}

static int H(char const *name, int a, int b, int c) { return peers[HOST].op(name, a, b, c); }
static int C(char const *name, int a, int b, int c) { return peers[CLIENT].op(name, a, b, c); }

static void begin(int version, unsigned seed, struct link_settings settings)
{
	link_settings = settings;
	if (link_settings.delay < 1)
		link_settings.delay = 1;
	packet_count = 0;
	packet_sequence = 0;
	stream_due[HOST] = stream_due[CLIENT] = 0;
	now = 0;
	random_state = seed * 2654435761ULL + 12345;
	memset(&link_statistics, 0, sizeof(link_statistics));
	peers[HOST].init(1, version, verbose, link_send, &peers[HOST]);
	peers[CLIENT].init(0, version, verbose, link_send, &peers[CLIENT]);
}

/* the client in the game: every object the host has, and the host's word that that is all */
static int join(void)
{
	int ticks;

	for (ticks = 0; ticks < 600 && !C("synchronized", 0, 0, 0); ticks++)
		step(1);
	return C("synchronized", 0, 0, 0);
}

/* ---------- a case's result */

static char why[512];
static int failed;
static void check(int condition, char const *format, ...)
{
	va_list arguments;

	if (condition || failed)
		return;
	failed = 1;
	va_start(arguments, format);
	vsnprintf(why, sizeof(why), format, arguments);
	va_end(arguments);
}

static int cases, unexpected, reproduced;

/* whether the machine whose build the fix belongs in has it */
static int is_fixed(int bug)
{
	int build = builds[bugs[bug].fixed_on];

	return (bugs[bug].state == FIXED && build == BUILD_CURRENT) || (bugs[bug].state == FIXED_FIRST && build != BUILD_EARLIER);
}

/* bug: what the case shows, or NO_BUG; applies: whether this case is exposed to it (one that is not, such as a later
network version, is a control and must pass) */
static void report(char const *scenario, char const *detail, int bug, int applies)
{
	int expect_failure = bug != NO_BUG && applies && !is_fixed(bug);
	int as_expected = failed == expect_failure;
	char const *result = !as_expected ? "UNEXPECTED" : !failed ? "ok" : bugs[bug].state == BY_DESIGN ? "BY-DESIGN" : "REPRODUCED";

	cases++;
	unexpected += !as_expected;
	reproduced += failed && expect_failure;
	printf("%-10s %-15s %-46s %s%s%s%s\n", result, scenario, detail, failed ? "fails: " : "passes", failed ? why : "",
		expect_failure ? " | bug: " : "", expect_failure ? bugs[bug].name : "");
	fflush(stdout);
	failed = 0;
	why[0] = 0;
}

static struct link_settings const clean_link = { 2, 0, 0, 0, 6 };
static struct link_settings const rough_link = { 3, 4, 20, 10, 8 };

static int wanted(int count, char **names, char const *name)
{
	int index;

	for (index = 0; index < count; index++)
	{
		if (!strcmp(names[index], name))
			return 1;
	}
	return count == 0;
}

/* ---------- scenarios */

/* the two machines agree on a quiet world, over a clean link and a rough one */
static void scenario_baseline(int version)
{
	unsigned seed;

	for (seed = 0; seed < 6; seed++)
	{
		char detail[64];
		int npc, vehicle, weapon, extra, host_x, client_x;

		begin(version, seed, seed ? rough_link : clean_link);
		npc = H("new_biped", 1, 0, 1);
		vehicle = H("new_vehicle", 5, 0, 0);
		weapon = H("new_weapon", 2, 2, 0);
		check(join(), "the client never synchronized");
		step(90);
		extra = H("new_weapon", 3, 3, 0);
		step(90);
		check(C("exists", npc, 0, 0) && C("exists", vehicle, 0, 0) && C("exists", weapon, 0, 0) && C("exists", extra, 0, 0),
			"the client lacks an object the host has");
		check(C("type", npc, 0, 0) == H("type", npc, 0, 0), "the client's object is of another kind");
		check(C("controlled", npc, 0, 0) == 1, "the client's copy of the host's AI unit is not controlled");
		check(C("walked", npc, 0, 0) > 100, "the client's copy walked only %d ticks of 180", C("walked", npc, 0, 0));
		host_x = H("x1000", npc, 0, 0);
		client_x = C("x1000", npc, 0, 0);
		check(abs(host_x - client_x) < 400, "the unit is at %d on the host, %d on the client", host_x, client_x);
		H("delete", extra, 0, 0);
		step(60);
		check(!C("exists", extra, 0, 0), "the client keeps an object the host deleted");
		snprintf(detail, sizeof(detail), "v%d seed %u %s (lost %ld, late %ld)", version, seed, seed ? "rough" : "clean",
			link_statistics.lost, link_statistics.reordered);
		report("baseline", detail, NO_BUG, 0);
	}
}

/* object-lifetime: an AI unit the host kills, then reverts to a checkpoint where it lived, before the client's copy
died. revert_after: ticks from the death to the revert */
static int blow_delivered;
static int npc_revert(int version, int delay, int revert_after, int quiet)
{
	struct link_settings settings = clean_link;
	int npc, walked;

	settings.delay = delay;
	begin(version, 1, settings);
	npc = H("new_biped", 1, 0, 1);
	check(join(), "the client never synchronized");
	step(30);
	H("checkpoint", 0, 0, 0);
	step(30);
	check(C("controlled", npc, 0, 0) == 1, "setup: the client's copy is not controlled before the death");
	H("kill", npc, 0, 0);
	{
		int ticks;

		for (ticks = 1; ticks <= revert_after; ticks++)
		{
			step(1);
			/* (a stand-in for the killing blow's damage event, which this build does not run: it reaches the
			client with the link's delay, and the client's copy dies of it then) */
			if (blow_delivered && ticks == delay)
				C("kill", npc, 0, 0);
		}
	}
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	check(!H("dead", npc, 0, 0), "setup: the unit is not alive on the host after the revert");
	step(60);
	walked = C("walked", npc, 0, 0);
	step(60);
	if (quiet)
		return !failed && C("exists", npc, 0, 0) && !C("dead", npc, 0, 0) && C("controlled", npc, 0, 0) == 1 &&
			C("walked", npc, 0, 0) - walked >= 50;
	check(C("exists", npc, 0, 0), "the client has no copy of the restored unit");
	check(!C("dead", npc, 0, 0), "the client's copy of the restored unit is dead");
	check(H("walked", npc, 0, 0) > 100, "setup: the host's unit does not walk");
	check(C("controlled", npc, 0, 0) == 1, "the client's copy of the restored unit is not controlled (rows %d)",
		C("actor_rows", 0, 0, 0));
	check(C("walked", npc, 0, 0) - walked >= 50, "the client's copy of the restored unit stands still (walked %d of 60 ticks)",
		C("walked", npc, 0, 0) - walked);
	return !failed;
}

static void scenario_npc_revert(int version)
{
	static int const revert_after[] = { 0, 1, 4, 12, 40, 90 };
	int index;

	for (index = 0; index < (int)(sizeof(revert_after) / sizeof(revert_after[0])); index++)
	{
		char detail[64];
		int holds;

		/* the exposure this file measured (the sweep prints the whole window) */
		npc_revert(version, 2, revert_after[index], 0);
		holds = version < 42 && revert_after[index] <= 12;
		snprintf(detail, sizeof(detail), "v%d delay 2, revert %d ticks after death", version, revert_after[index]);
		report("npc-revert", detail, OBJECT_LIFETIME, holds);
	}
}

/* the client's copies of `count` objects are the host's: there or not, dead or alive, its AI's units driven */
static void copies_agree(char const *when, int const *objects, int count)
{
	int index;

	for (index = 0; index < count; index++)
	{
		int object = objects[index];

		check(C("exists", object, 0, 0) == H("exists", object, 0, 0), "%s: %x exists %d on the host, %d on the client", when,
			object, H("exists", object, 0, 0), C("exists", object, 0, 0));
		check(C("dead", object, 0, 0) == H("dead", object, 0, 0), "%s: %x is dead %d on the host, %d on the client", when,
			object, H("dead", object, 0, 0), C("dead", object, 0, 0));
		if (H("exists", object, 0, 0) && !H("dead", object, 0, 0))
			check(abs(H("x1000", object, 0, 0) - C("x1000", object, 0, 0)) < 400, "%s: %x is at %d on the host, %d on the client",
				when, object, H("x1000", object, 0, 0), C("x1000", object, 0, 0));
	}
}

/* a campaign game with two checkpoints: a load of each, the second one twice, with units killed and objects made and
deleted between them */
static void scenario_two_reverts(int version)
{
	unsigned seed;
	char detail[64];

	for (seed = 0; seed < 4; seed++)
	{
		enum { FIRST, SECOND, CRATE, AFTER_FIRST, AFTER_SECOND, OBJECTS };
		int objects[OBJECTS] = { NONE, NONE, NONE, NONE, NONE };
		int load;

		begin(version, seed, seed ? rough_link : clean_link);
		objects[FIRST] = H("new_biped", 1, 0, 1);
		objects[SECOND] = H("new_biped", 1, 4, 1);
		objects[CRATE] = H("new_weapon", 2, 2, 0);
		check(join(), "the client never synchronized");
		step(60);
		H("checkpoint", 0, 0, 0);
		step(60);
		H("kill", objects[FIRST], 0, 0);
		H("delete", objects[CRATE], 0, 0);
		step(90);
		check(H("revert", 0, 0, 0), "setup: the host did not go back to the first checkpoint");
		step(120);
		check(!H("dead", objects[FIRST], 0, 0) && H("exists", objects[CRATE], 0, 0), "setup: the first load restored nothing");
		copies_agree("after the first load", objects, AFTER_FIRST);

		objects[AFTER_FIRST] = H("new_biped", 1, 6, 1);
		H("kill", objects[FIRST], 0, 0);
		step(90);
		H("checkpoint", 0, 0, 0);
		step(60);
		for (load = 0; load < 2; load++)
		{
			H("kill", objects[SECOND], 0, 0);
			H("kill", objects[AFTER_FIRST], 0, 0);
			objects[AFTER_SECOND] = H("new_weapon", 3, 8, 0);
			step(90);
			copies_agree("before a load of the second checkpoint", objects, OBJECTS);
			check(H("revert", 0, 0, 0), "setup: the host did not go back to the second checkpoint");
			step(120);
			check(H("dead", objects[FIRST], 0, 0) == 1 && !H("dead", objects[SECOND], 0, 0) && !H("exists", objects[AFTER_SECOND], 0, 0),
				"setup: the host's world is not the second checkpoint's");
			copies_agree("after a load of the second checkpoint", objects, OBJECTS);
		}
		/* (which of the rough seeds shows the bug is chance: they are one case) */
		if (seed == 0)
		{
			snprintf(detail, sizeof(detail), "v%d clean link", version);
			report("two-reverts", detail, NO_BUG, 0);
		}
	}
	snprintf(detail, sizeof(detail), "v%d rough links", version);
	report("two-reverts", detail, OBJECT_LIFETIME, 1);
}

/* the client's machine leaves a game that goes on, and is back as a machine that has just started */
static void scenario_rejoin(int version)
{
	unsigned seed;

	for (seed = 0; seed < 4; seed++)
	{
		enum { STAYS, DIES_AWAY, DELETED_AWAY, MADE_AWAY, OBJECTS };
		int objects[OBJECTS], player, back;
		char detail[64];

		begin(version, seed, seed ? rough_link : clean_link);
		H("player_set_unit", H("player_new", 0, NONE, 0), H("new_biped", 0, 0, 0), 0);
		player = H("player_new", 1, NONE, 0);
		H("player_set_unit", player, H("new_biped", 0, 2, 0), 0);
		objects[STAYS] = H("new_biped", 1, 4, 1);
		objects[DIES_AWAY] = H("new_biped", 1, 6, 1);
		objects[DELETED_AWAY] = H("new_weapon", 2, 8, 0);
		check(join(), "the client never synchronized");
		step(60);
		copies_agree("before he left", objects, MADE_AWAY);

		H("player_quit", player, 0, 0);
		step(3);
		packet_count = 0;
		H("kill", objects[DIES_AWAY], 0, 0);
		H("delete", objects[DELETED_AWAY], 0, 0);
		objects[MADE_AWAY] = H("new_vehicle", 5, 10, 0);
		peers[CLIENT].init(0, version, verbose, link_send, &peers[CLIENT]);
		back = H("player_replace", 1, player & 0xFFFF, 0);
		check(back != NONE && back != player, "he did not get a player of his own again");
		H("player_set_unit", back, H("new_biped", 0, 2, 0), 0);
		check(H("seat", 1, 0, 0) == back, "his seat is not his");
		check(join(), "the client never synchronized the second time");
		step(120);
		copies_agree("after he came back", objects, OBJECTS);
		snprintf(detail, sizeof(detail), "v%d seed %u %s", version, seed, seed ? "rough" : "clean");
		report("rejoin", detail, NO_BUG, 0);
	}
}

/* the window: for each link delay, which revert offsets leave the client's copy standing */
static void scenario_npc_revert_sweep(int version)
{
	static int const delays[] = { 1, 2, 4, 8, 15 };
	int index, after;

	printf("sweep      (killing blow %s)\n", blow_delivered ? "delivered with the link's delay" : "lost: the 15-tick fallback");
	for (index = 0; index < (int)(sizeof(delays) / sizeof(delays[0])); index++)
	{
		int first = NONE, last = NONE;

		for (after = 0; after <= 60; after++)
		{
			failed = 0;
			if (!npc_revert(version, delays[index], after, 1))
			{
				if (first == NONE)
					first = after;
				last = after;
			}
			failed = 0;
		}
		if (first == NONE)
			printf("sweep      npc-revert             v%d delay %2d ticks (%3d ms one way): no failing offset in 0..60\n",
				version, delays[index], delays[index] * 1000 / 30);
		else
			printf("sweep      npc-revert             v%d delay %2d ticks (%3d ms one way): client copy idle when the revert "
				"comes %d..%d ticks after the death\n", version, delays[index], delays[index] * 1000 / 30, first, last);
	}
}

/* object-lifetime: a unit that died once before a revert dies again later; the client should wait
for the killing blow (the fallback, DEAD_BIPED_FALLBACK_TICKS) each time */
static void scenario_stale_death(int version)
{
	char detail[64];
	int npc, host_died, client_died, first_wait, second_wait;

	begin(version, 1, clean_link);
	npc = H("new_biped", 1, 0, 1);
	check(join(), "the client never synchronized");
	step(20);
	H("checkpoint", 0, 0, 0);
	step(20);
	/* a first death the client sees, with nothing after it: how long the client waits for the blow */
	H("kill", npc, 0, 0);
	host_died = H("time", 0, 0, 0);
	step(8);
	check(!C("dead", npc, 0, 0), "setup: the client's copy died before the revert");
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	step(90);
	check(C("exists", npc, 0, 0) && !C("dead", npc, 0, 0), "setup: the client's copy is not alive after the revert");
	/* the second death, long after */
	H("kill", npc, 0, 0);
	host_died = H("time", 0, 0, 0);
	step(60);
	check(C("dead", npc, 0, 0) == 1, "the client's copy never died");
	client_died = C("died_at", npc, 0, 0);
	second_wait = client_died - host_died;
	/* a control in the same run: a unit that never died before waits the full time */
	{
		int other = H("new_biped", 3, 0, 1);

		step(30);
		H("kill", other, 0, 0);
		host_died = H("time", 0, 0, 0);
		step(60);
		first_wait = C("died_at", other, 0, 0) - host_died;
	}
	check(first_wait >= 15, "setup: a first death waits only %d ticks", first_wait);
	check(second_wait >= first_wait, "the second death waited %d ticks for its killing blow; a first death waits %d",
		second_wait, first_wait);
	snprintf(detail, sizeof(detail), "v%d second death after a revert", version);
	report("stale-death", detail, OBJECT_LIFETIME, version < 42);
}

/* object-lifetime, the class: every client table that holds an object's ID forgets it when the object is deleted, on the
host's word, by the engine, or as a child of what is deleted */
static void scenario_object_lifetime(int version)
{
	static char const *const how[] = { "deleted on the host's word", "deleted by the engine", "deleted with its parent" };
	int index;

	for (index = 0; index < 3; index++)
	{
		char detail[64];
		char const *name;
		int unit, child, held, table;

		begin(version, 1, clean_link);
		unit = H("new_biped", 1, 0, 0);
		child = H("new_biped", 1, 1, 0);
		check(join(), "the client never synchronized");
		step(5);
		C("attach", child, unit, 0);
		held = index == 2 ? child : unit;
		C("tables_hold", held, 0, 0);
		for (table = 0; (name = peers[CLIENT].table_name(table)) != NULL; table++)
			check(C("table_holds", held, table, 0) > 0, "setup: client_tables_hold gives %s no object", name);
		/* (the host's own delete is refused to the engine while the client has the object, so it has it no longer) */
		if (index == 1)
			C("client_forget", held, 0, 0);
		check(C("client_delete", unit, index != 1, 0), "setup: the client did not delete the object");
		for (table = 0; (name = peers[CLIENT].table_name(table)) != NULL; table++)
			check(C("table_holds", held, table, 0) == 0, "%s still holds the deleted object", name);
		snprintf(detail, sizeof(detail), "v%d %s", version, how[index]);
		report("object-lifetime", detail, OBJECT_LIFETIME, 1);
	}
}

/* lost-child: a load deletes a unit on the client and makes it again, or takes it away. A client deletes a unit's
children with it, so each child the loaded game has must be made again there, and attached as on the host. */
static void child_as_on_the_host(int child, int parent)
{
	check(H("exists", child, 0, 0) && H("parent", child, 0, 0) == parent, "setup: the host's child is not as it was");
	check(C("exists", child, 0, 0), "the client has no copy of the child (the host still has it)");
	check(C("parent", child, 0, 0) == parent, "the child's parent is %x on the client, %x on the host",
		C("parent", child, 0, 0), parent);
}

static void scenario_child(int version)
{
	static char const *const cases[] = { "child of a restored unit", "grandchild of a restored unit",
		"child of a unit made since", "child of a restored unit, its body gone" };
	int index;

	for (index = 0; index < 4; index++)
	{
		char detail[64];
		int npc, child, middle, parent = NONE;

		begin(version, 1, clean_link);
		/* (the child in the lower slot: told of before what is deleted) */
		child = H("new_biped", 1, 1, 0);
		npc = H("new_biped", 1, 0, 1);
		middle = H("new_biped", 1, 2, 0);
		check(join(), "the client never synchronized");
		step(20);
		if (index == 1)
			H("script_attach", middle, npc, 0);
		if (index != 2)
			H("script_attach", child, parent = index == 1 ? middle : npc, 0);
		step(5);
		check(C("exists", child, 0, 0) && C("parent", child, 0, 0) == parent, "setup: the client's child is not attached");
		H("checkpoint", 0, 0, 0);
		step(20);
		if (index == 2)
		{
			int since = H("new_biped", 1, 3, 0);

			step(5);
			H("script_attach", child, since, 0);
			step(5);
			check(C("parent", child, 0, 0) == since, "setup: the client did not attach the child");
		}
		else
			H("kill", npc, 0, 0);
		step(2);
		if (index == 3)
		{
			H("script_detach", child, npc, 0);
			step(65);
			H("delete", npc, 0, 0);
			step(65);
			check(!C("exists", npc, 0, 0), "setup: the client still has the body");
		}
		check(H("revert", 0, 0, 0), "setup: the host did not revert");
		step(120);
		child_as_on_the_host(child, parent);
		if (index == 1)
			child_as_on_the_host(middle, npc);
		snprintf(detail, sizeof(detail), "v%d %s", version, cases[index]);
		report("lost-child", detail, LOST_CHILD, index == 3 || version < 42);
	}
}

/* loose-rounds: the reserve of a weapon lying loose changes on the host (a player topped up from it) */
static void scenario_loose_ammo(int version, int own)
{
	char detail[64];
	int host_player, client_player, host_unit, client_unit, carried, loose, taker, stale_ticks, ticks, slot;

	begin(version, 1, clean_link);
	host_player = H("player_new", 0, NONE, 0);
	client_player = H("player_new", 1, NONE, 0);
	C("player_new", 0, NONE, 0);
	C("player_new", 1, NONE, 0);
	host_unit = H("new_biped", 0, 0, 0);
	client_unit = H("new_biped", 0, 2, 0);
	H("player_set_unit", host_player, host_unit, 0);
	H("player_set_unit", client_player, client_unit, 0);
	carried = H("new_weapon", 0, 0, 0);
	loose = H("new_weapon", 4, 0, 0);
	H("give_weapon", host_unit, carried, 0);
	H("set_rounds", carried, 20, 12);
	H("set_rounds", loose, 150, 12);
	check(join(), "the client never synchronized");
	C("player_set_unit", host_player, host_unit, 0);
	C("player_set_unit", client_player, client_unit, 0);
	step(40);
	check(C("exists", loose, 0, 0), "setup: the client never had the loose weapon");
	H("partial_pickup", carried, loose, 0);
	step(120);
	check(H("rounds_total", loose, 0, 0) == 50, "setup: the host's loose weapon has %d in reserve", H("rounds_total", loose, 0, 0));
	check(C("rounds_total", carried, 0, 0) == H("rounds_total", carried, 0, 0),
		"the carried weapon's reserve is %d on the host, %d on the client", H("rounds_total", carried, 0, 0),
		C("rounds_total", carried, 0, 0));
	snprintf(detail, sizeof(detail), "v%d carried weapon after a top-up", version);
	report("loose-ammo", detail, NO_BUG, 0);

	/* the gap itself: no message carries a loose weapon's rounds */
	check(C("rounds_total", loose, 0, 0) == H("rounds_total", loose, 0, 0),
		"the loose weapon's reserve is %d on the host, %d on the client, 120 ticks after it changed",
		H("rounds_total", loose, 0, 0), C("rounds_total", loose, 0, 0));
	snprintf(detail, sizeof(detail), "v%d loose weapon's reserve, while loose", version);
	report("loose-ammo", detail, LOOSE_ROUNDS, 1);

	/* what a player can see of it: the weapon picked up (by the host's player, or the client's own) */
	taker = own ? client_unit : host_unit;
	slot = H("give_weapon", taker, loose, 0);
	stale_ticks = 0;
	for (ticks = 0; ticks < 90; ticks++)
	{
		step(1);
		if (C("weapon_in_slot", taker, slot, 0) == loose && C("rounds_total", loose, 0, 0) != H("rounds_total", loose, 0, 0))
			stale_ticks++;
	}
	check(C("weapon_in_slot", taker, slot, 0) == loose, "the client never put the weapon in the unit's hands");
	check(C("rounds_total", loose, 0, 0) == H("rounds_total", loose, 0, 0),
		"once carried, the reserve is %d on the host, %d on the client", H("rounds_total", loose, 0, 0),
		C("rounds_total", loose, 0, 0));
	check(stale_ticks == 0, "the client showed the stale reserve for %d ticks after the pickup", stale_ticks);
	snprintf(detail, sizeof(detail), "v%d picked up by %s", version, own ? "the client's own player" : "the host's player");
	report("loose-ammo", detail, NO_BUG, 0);
}

/* roster-wins: a load older than the roster. Every seat of the live roster must name a player record, and every
record that has not quit must have a seat */
static void roster_invariants(void)
{
	int machine, slot, index;

	for (machine = 0; machine < 4; machine++)
	{
		for (slot = 0; slot < 4; slot++)
		{
			int player = H("seat", machine, slot, 0);

			check(player == NONE || H("player_exists", player, 0, 0),
				"machine %d's seat %d names player %x, which the load removed: it has no record and is never respawned",
				machine, slot, player);
		}
	}
	for (index = 0; index < 16; index++)
	{
		int identifier = H("player_slot_identifier", index, 0, 0);
		int player = (identifier << 16) | index;
		int seated = 0;

		if (!identifier || H("player_quit_flag", player, 0, 0))
			continue;
		for (machine = 0; machine < 4; machine++)
		{
			for (slot = 0; slot < 4; slot++)
				seated |= H("seat", machine, slot, 0) == player;
		}
		check(seated, "player record %x is back from the load with no seat on any machine (unit %x stays in the world)",
			player, H("player_unit", player, 0, 0));
	}
}

/* a player who left stays gone after a load, and his slot is free, whoever else came or went since the checkpoint */
static void departed_player_stays_gone(int player, int unit)
{
	check(H("player_quit_flag", player, 0, 0) == 1, "the departed player %x is back and does not quit", player);
	check(H("dead", unit, 0, 0) == 1, "the departed player's unit %x stands in the world", unit);
	check(!H("slot_held", player & 0xFFFF, 0, 0), "slot %d is held for the departed player", player & 0xFFFF);
}

static void scenario_departed_slot(int version)
{
	char detail[64];
	int host_player, leaver, leaver_unit, other, replacement;

	/* one left and another joined, in a slot of his own */
	begin(version, 1, clean_link);
	host_player = H("player_new", 0, NONE, 0);
	leaver = H("player_new", 1, NONE, 0);
	leaver_unit = H("new_biped", 0, 2, 0);
	H("player_set_unit", host_player, H("new_biped", 0, 0, 0), 0);
	H("player_set_unit", leaver, leaver_unit, 0);
	H("checkpoint", 0, 0, 0);
	step(10);
	H("player_new", 2, NONE, 0);
	H("player_quit", leaver, 0, 0);
	step(10);
	departed_player_stays_gone(leaver, leaver_unit);
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	step(120);
	departed_player_stays_gone(leaver, leaver_unit);
	snprintf(detail, sizeof(detail), "v%d one left and another joined", version);
	report("departed-slot", detail, DEPARTED_SLOT, 1);

	/* two left and another took the first one's slot: his seat stays his */
	begin(version, 1, clean_link);
	host_player = H("player_new", 0, NONE, 0);
	other = H("player_new", 1, NONE, 0);
	leaver = H("player_new", 2, NONE, 0);
	leaver_unit = H("new_biped", 0, 2, 0);
	H("player_set_unit", host_player, H("new_biped", 0, 0, 0), 0);
	H("player_set_unit", other, H("new_biped", 0, 4, 0), 0);
	H("player_set_unit", leaver, leaver_unit, 0);
	H("checkpoint", 0, 0, 0);
	step(10);
	H("player_quit", other, 0, 0);
	H("player_quit", leaver, 0, 0);
	step(2);
	replacement = H("player_replace", 1, other & 0xFFFF, 0);
	check(replacement != NONE, "setup: the slot was not free");
	step(10);
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	step(120);
	departed_player_stays_gone(leaver, leaver_unit);
	check(H("seat", 1, 0, 0) == replacement, "the player who took a slot lost his seat");
	snprintf(detail, sizeof(detail), "v%d two left and one slot was taken", version);
	report("departed-slot", detail, DEPARTED_SLOT, 1);
}

/* every player with a seat is one player, alive, and driven by the machine that has him; `waits` may be dead, and
respawns as after any death */
static void roster_is_whole(int waits)
{
	int machine, slot, count = 0;

	roster_invariants();
	for (machine = 0; machine < 4; machine++)
	{
		for (slot = 0; slot < 4; slot++)
		{
			int player = H("seat", machine, slot, 0);
			int unit;

			if (machine == 0)
			{
				int local = H("local_player", slot, 0, 0);

				check(local == player || player == NONE, "controller %d plays %x, seated is %x", slot, local, player);
			}
			if (player == NONE || !H("player_exists", player, 0, 0))
				continue;
			count++;
			unit = H("player_unit", player, 0, 0);
			check(player == waits || (unit != NONE && H("dead", unit, 0, 0) == 0), "player %x has no living unit", player);
			check(H("player_machine", player, 0, 0) == machine, "player %x is machine %d's, seated at %d", player,
				H("player_machine", player, 0, 0), machine);
			check(H("player_color", player, 0, 0) == (player & 0xFFFF) + 10 * machine, "player %x is not who he was", player);
			if (machine == 0)
			{
				check(H("player_local_index", player, 0, 0) == slot, "player %x forgot his controller", player);
				check(H("controlled_unit", slot, 0, 0) == unit, "controller %d moves unit %x, its player's is %x", slot,
					H("controlled_unit", slot, 0, 0), unit);
			}
		}
	}
	check(H("coop_player_count", 0, 0, 0) == count, "the co-op player count is %d with %d players seated",
		H("coop_player_count", 0, 0, 0), count);
}

/* what becomes of a seat after the checkpoint */
enum { SEAT_EMPTY, SEAT_STAYS, SEAT_LEAVES, SEAT_JOINS, SEAT_REJOINS, SEAT_LEAVES_SLOT_TAKEN, SEAT_JOINS_AND_LEAVES, SEAT_CASES };

/* a checkpoint, each of four seats going its way, and a load: the live roster is as it was before the load */
static void roster_combination(int version, int const seats[4], int dead_at_checkpoint)
{
	/* (a second and a third player on the host's machine, two on the client's) */
	static int const machines[4] = { 0, 0, 1, 1 };
	int before[4], units[4] = { NONE, NONE, NONE, NONE }, live[4][4], players[4] = { NONE, NONE, NONE, NONE };
	int host_player, machine, slot, index, identifier, waits;

	begin(version, 1, clean_link);
	host_player = H("player_new", 0, NONE, 0);
	H("player_set_unit", host_player, H("new_biped", 0, 0, 0), 0);
	for (index = 0; index < 4; index++)
	{
		if (seats[index] == SEAT_EMPTY || seats[index] == SEAT_JOINS || seats[index] == SEAT_JOINS_AND_LEAVES)
			continue;
		players[index] = H("player_new", machines[index], NONE, 0);
		H("player_set_unit", players[index], units[index] = H("new_biped", 0, 2 + index, 0), 0);
	}
	if (dead_at_checkpoint)
		H("kill", H("player_unit", host_player, 0, 0), 0, 0);
	H("checkpoint", 0, 0, 0);
	step(3);
	for (index = 0; index < 4; index++)
	{
		if (seats[index] == SEAT_LEAVES || seats[index] == SEAT_REJOINS || seats[index] == SEAT_LEAVES_SLOT_TAKEN)
			H("player_quit", players[index], 0, 0);
	}
	step(3);
	for (index = 0; index < 4; index++)
	{
		int player;

		before[index] = players[index];
		if (seats[index] == SEAT_JOINS || seats[index] == SEAT_JOINS_AND_LEAVES)
			player = H("player_new", machines[index], NONE, 0);
		else if (seats[index] == SEAT_REJOINS || seats[index] == SEAT_LEAVES_SLOT_TAKEN)
			player = H("player_replace", seats[index] == SEAT_REJOINS ? machines[index] : 2, players[index] & 0xFFFF, 0);
		else
			continue;
		check(player != NONE, "setup: seat %d was not filled", index);
		H("player_set_unit", player, H("new_biped", 0, 6 + index, 0), 0);
		if (seats[index] == SEAT_JOINS_AND_LEAVES)
			before[index] = player;
	}
	step(3);
	for (index = 0; index < 4; index++)
	{
		if (seats[index] == SEAT_JOINS_AND_LEAVES)
			H("player_quit", before[index], 0, 0);
	}
	step(3);
	for (machine = 0; machine < 4; machine++)
		for (slot = 0; slot < 4; slot++)
			live[machine][slot] = H("seat", machine, slot, 0);
	identifier = H("next_identifier", 0, 0, 0);
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	step(3);
	for (machine = 0; machine < 4; machine++)
		for (slot = 0; slot < 4; slot++)
			check(H("seat", machine, slot, 0) == live[machine][slot], "machine %d's seat %d is %x after the load, %x before",
				machine, slot, H("seat", machine, slot, 0), live[machine][slot]);
	check(H("next_identifier", 0, 0, 0) == identifier, "the next player gets an identifier given before");
	for (index = 0; index < 4; index++)
	{
		if (seats[index] == SEAT_LEAVES || seats[index] == SEAT_REJOINS || seats[index] == SEAT_LEAVES_SLOT_TAKEN)
			check(!H("player_exists", before[index], 0, 0) || H("player_quit_flag", before[index], 0, 0) == 1,
				"player %x left and is back", before[index]);
		if (seats[index] == SEAT_REJOINS || seats[index] == SEAT_LEAVES_SLOT_TAKEN)
			check(H("dead", units[index], 0, 0) == 1, "the unit %x of one who left lives on", units[index]);
	}
	/* (dead at the save, he is brought back only with nobody else alive) */
	for (index = 0, waits = 0; index < 4; index++)
		waits |= dead_at_checkpoint && seats[index] != SEAT_EMPTY && seats[index] != SEAT_LEAVES &&
			seats[index] != SEAT_JOINS_AND_LEAVES;
	roster_is_whole(waits ? host_player : NONE);
}

static void scenario_roster(int version)
{
	static struct { char const *name; int seats[4]; int bug; } const cases[] =
	{
		{ "same roster as the checkpoint", { SEAT_STAYS, SEAT_EMPTY, SEAT_STAYS, SEAT_EMPTY }, NO_BUG },
		{ "a player left after the checkpoint", { SEAT_EMPTY, SEAT_EMPTY, SEAT_LEAVES, SEAT_EMPTY }, LEAVER_BACK },
		{ "a player joined after the checkpoint", { SEAT_EMPTY, SEAT_EMPTY, SEAT_JOINS, SEAT_EMPTY }, ROSTER_WINS },
		{ "a slot changed hands after the checkpoint", { SEAT_EMPTY, SEAT_EMPTY, SEAT_LEAVES_SLOT_TAKEN, SEAT_EMPTY }, ROSTER_WINS },
		{ "a player left and came back", { SEAT_EMPTY, SEAT_EMPTY, SEAT_REJOINS, SEAT_EMPTY }, ROSTER_WINS },
		{ "a second player joined on the host", { SEAT_JOINS, SEAT_EMPTY, SEAT_STAYS, SEAT_EMPTY }, ROSTER_WINS },
	};
	int index, combination, joiner, unit;
	char detail[64];

	for (index = 0; index < (int)(sizeof(cases) / sizeof(cases[0])); index++)
	{
		roster_combination(version, cases[index].seats, 0);
		snprintf(detail, sizeof(detail), "v%d %s", version, cases[index].name);
		report("roster", detail, cases[index].bug, 1);
	}

	/* the client's own copy: the player who joined is on it with the unit he was given after the load */
	begin(version, 1, clean_link);
	H("player_set_unit", H("player_new", 0, NONE, 0), H("new_biped", 0, 0, 0), 0);
	H("checkpoint", 0, 0, 0);
	step(10);
	joiner = H("player_new", 1, NONE, 0);
	H("player_set_unit", joiner, unit = H("new_biped", 0, 2, 0), 0);
	check(join(), "the client never synchronized");
	step(20);
	check(C("exists", unit, 0, 0), "setup: the client never had the joiner's unit");
	check(H("revert", 0, 0, 0), "setup: the host did not revert");
	step(120);
	check(H("player_unit", joiner, 0, 0) != unit && C("exists", H("player_unit", joiner, 0, 0), 0, 0),
		"the client has no copy of the unit %x the joiner has on the host", H("player_unit", joiner, 0, 0));
	check(!C("exists", unit, 0, 0), "the client still has the unit the load took");
	snprintf(detail, sizeof(detail), "v%d the joiner's new unit on the client", version);
	report("roster", detail, ROSTER_WINS, 1);

	/* every way four seats can go, with the host's player alive or dead at the checkpoint */
	for (index = 0; index < 2; index++)
	{
		for (combination = 0; combination < SEAT_CASES * SEAT_CASES * SEAT_CASES * SEAT_CASES; combination++)
		{
			int seats[4] = { combination % SEAT_CASES, combination / SEAT_CASES % SEAT_CASES,
				combination / SEAT_CASES / SEAT_CASES % SEAT_CASES, combination / SEAT_CASES / SEAT_CASES / SEAT_CASES };

			roster_combination(version, seats, index);
			if (failed)
				break;
		}
		snprintf(detail, sizeof(detail), "v%d every combination%s", version, index ? ", host dead at the save" : "");
		report("roster", detail, ROSTER_WINS, 1);
	}
}

int main(int count, char **arguments)
{
	/* every network version a VISR machine hosts or joins on this wire */
	static int const versions[] = { 38, 39, 40, 41, 42, 43, 44 };
	static char const *const wire_sizes[] = { "wire_change_size", "wire_state_size", "wire_inventory_size", "wire_actor_size" };
	char *names[16];
	int name_count = 0;
	int index;

	if (count < 3)
	{
		fprintf(stderr, "usage: netpair HOST_LIBRARY CLIENT_LIBRARY [--verbose] [SCENARIO...]\n");
		return 2;
	}
	for (index = 0; index < PEERS; index++)
	{
		void *library = dlopen(arguments[1 + index], RTLD_NOW | RTLD_LOCAL);

		if (!library)
		{
			fprintf(stderr, "netpair: %s\n", dlerror());
			return 2;
		}
		peers[index].init = dlsym(library, "peer_init");
		peers[index].deliver = dlsym(library, "peer_deliver");
		peers[index].tick = dlsym(library, "peer_tick");
		peers[index].op = dlsym(library, "peer_op");
		peers[index].table_name = dlsym(library, "peer_table_name");
		builds[index] = *(int const *)dlsym(library, "peer_build");
	}
	if (peers[HOST].op == peers[CLIENT].op)
	{
		fprintf(stderr, "netpair: the host and the client are the same library image: they would share their state\n");
		return 2;
	}
	for (index = 3; index < count; index++)
	{
		if (!strcmp(arguments[index], "--verbose"))
			verbose = 1;
		else if (name_count < 16)
			names[name_count++] = arguments[index];
	}
	packets = malloc(sizeof(struct packet) * MAXIMUM_PACKETS);
	for (index = 0; index < (int)(sizeof(wire_sizes) / sizeof(wire_sizes[0])); index++)
	{
		int host = H(wire_sizes[index], 0, 0, 0), client = C(wire_sizes[index], 0, 0, 0);

		printf("%s: %d bytes\n", wire_sizes[index], host);
		if (host != client)
		{
			fprintf(stderr, "netpair: %s is %d bytes on the host, %d on the client\n", wire_sizes[index], host, client);
			return 2;
		}
	}
	for (index = 0; index < (int)(sizeof(versions) / sizeof(versions[0])); index++)
	{
		int version = versions[index];

		if (wanted(name_count, names, "baseline")) scenario_baseline(version);
		if (wanted(name_count, names, "npc-revert")) scenario_npc_revert(version);
		if (wanted(name_count, names, "two-reverts")) scenario_two_reverts(version);
		if (wanted(name_count, names, "rejoin")) scenario_rejoin(version);
		if (wanted(name_count, names, "stale-death")) scenario_stale_death(version);
		if (wanted(name_count, names, "object-lifetime")) scenario_object_lifetime(version);
		if (wanted(name_count, names, "lost-child")) scenario_child(version);
		if (wanted(name_count, names, "loose-ammo")) { scenario_loose_ammo(version, 0); scenario_loose_ammo(version, 1); }
		if (wanted(name_count, names, "departed-slot")) scenario_departed_slot(version);
		if (wanted(name_count, names, "roster")) scenario_roster(version);
		if (wanted(name_count, names, "sweep") && name_count)
		{
			blow_delivered = 0;
			scenario_npc_revert_sweep(version);
			blow_delivered = 1;
			scenario_npc_revert_sweep(version);
			blow_delivered = 0;
		}
	}
	printf("%d cases: %d fail as expected, %d did not do what was expected\n", cases, reproduced, unexpected);
	return unexpected > 100 ? 100 : unexpected;
}
