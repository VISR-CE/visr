/* Leaving an internet game closes the tunnel to its host (port/linux/src/p2p.c p2p_leave_host, p2p_leave_games),
so SYSTEM LINK (p2p_broadcast_targets, which lists the games tunnel peers host) stops listing it, while a host
whose join is still under way, and this machine's own joiners, stay. The real functions are taken from p2p.c by
tools/test_p2p_leave.py and compiled here against a fake world: a peer table, a fake clock and a drop_peer that
records the bye. */

#include "harness.h"

#include "config.inc"

struct peer
{
	int used;
	unsigned char identifier[P2P_IDENTIFIER_SIZE];
	unsigned long virtual_address;
	int is_host;
	int is_player;
	int connected;
	/* (fake) whether the peer hosts a game on the game port, so a proxy to it exists */
	int hosts_game;
};

struct proxy
{
	unsigned short local_port;
};

static struct
{
	int running;
	unsigned long local_address;
	struct peer peers[P2P_MAXIMUM_PEERS];
	int join_requested;
	int joining;
	unsigned char join_host[P2P_IDENTIFIER_SIZE];
	unsigned char join_token[P2P_TOKEN_SIZE];
	int rejoin_kept;
	unsigned long rejoin_kept_time;
	int code_looking;
	int code_join_status;
	unsigned long code_found_time;
} p2p;

enum
{
	P2P_CODE_LOOKING = 1,
	P2P_CODE_FOUND,
	P2P_CODE_NOT_FOUND,
	P2P_CODE_REACHED
};

typedef int fake_mutex;
static fake_mutex p2p_lock;
static int lock_depth;

static void pthread_mutex_lock(fake_mutex *mutex)
{
	(void)mutex;
	lock_depth++;
}

static void pthread_mutex_unlock(fake_mutex *mutex)
{
	(void)mutex;
	lock_depth--;
}

static unsigned long fake_clock = 1000;

static unsigned long p2p_now(void)
{
	return fake_clock;
}

static int byes;

static void drop_peer(struct peer *peer, const char *reason)
{
	(void)reason;
	CHECK(lock_depth == 1, "drop_peer called without p2p_lock held");
	if (peer->connected)
		byes++;
	memset(peer, 0, sizeof(*peer));
}

static struct proxy proxies[P2P_MAXIMUM_PEERS];

static struct proxy *find_proxy(int peer_index, unsigned short remote_port, int create)
{
	(void)create;
	if (remote_port != GAME_PORT || !p2p.peers[peer_index].hosts_game)
		return NULL;
	proxies[peer_index].local_port = (unsigned short)(40000 + peer_index);
	return &proxies[peer_index];
}

#include "under_test.inc"

enum
{
	GAME_PORT_FAKE = GAME_PORT,
	LOCAL_ADDRESS = 0x0100007F
};

/* 100.64.0.n, in network byte order (as the tunnel keeps virtual addresses) */
static unsigned long tunnel_address(int n)
{
	return __builtin_bswap32(0x64400000u | (unsigned)n);
}

static struct peer *seed(int index, int name, int n, int is_host, int is_player, int hosts_game)
{
	struct peer *peer = &p2p.peers[index];

	memset(peer, 0, sizeof(*peer));
	peer->used = TRUE;
	memset(peer->identifier, name, sizeof(peer->identifier));
	peer->virtual_address = tunnel_address(n);
	peer->is_host = is_host;
	peer->is_player = is_player;
	peer->connected = TRUE;
	peer->hosts_game = hosts_game;
	return peer;
}

enum
{
	HOST = 0,
	PLAYER = 1,
	JOINER = 2,
	SECOND_HOST = 3,
	HOST_NAME = 'h',
	SECOND_NAME = 's'
};

/* a joined game's host (with its game), a player of that game reached for map sharing, one of this machine's own
joiners, and a second game's host listed on SYSTEM LINK */
static void world(void)
{
	memset(&p2p, 0, sizeof(p2p));
	p2p.running = TRUE;
	p2p.local_address = LOCAL_ADDRESS;
	byes = 0;
	fake_clock = 1000;
	seed(HOST, HOST_NAME, 1, TRUE, FALSE, TRUE);
	seed(PLAYER, 'p', 2, TRUE, TRUE, FALSE);
	seed(JOINER, 'j', 3, FALSE, FALSE, FALSE);
	seed(SECOND_HOST, SECOND_NAME, 4, TRUE, FALSE, TRUE);
	/* the game joined last (its join finished: nothing under way) */
	memset(p2p.join_host, HOST_NAME, sizeof(p2p.join_host));
	memset(p2p.join_token, 0xAB, sizeof(p2p.join_token));
}

/* whether a peer at the address remains */
static int peer_at(int n)
{
	int index;

	for (index = 0; index < P2P_MAXIMUM_PEERS; index++)
	{
		if (p2p.peers[index].used && p2p.peers[index].virtual_address == tunnel_address(n))
			return TRUE;
	}
	return FALSE;
}

/* whether SYSTEM LINK is offered the game of the peer at that index */
static int listed(int index)
{
	unsigned long addresses[P2P_MAXIMUM_PEERS];
	unsigned short ports[P2P_MAXIMUM_PEERS];
	int count = p2p_broadcast_targets(GAME_PORT, addresses, ports, P2P_MAXIMUM_PEERS);
	int at;

	for (at = 0; at < count; at++)
	{
		CHECK(addresses[at] == LOCAL_ADDRESS, "a broadcast target is not the local address");
		if (ports[at] == 40000 + index)
			return TRUE;
	}
	return FALSE;
}

static void case_leave_host(void)
{
	world();
	CHECK(listed(HOST), "the joined host's game is not listed before leaving");
	CHECK(p2p_leave_host(tunnel_address(1)) == 1, "p2p_leave_host did not leave the host");
	CHECK(!peer_at(1), "a tunnel peer remains for the host left");
	CHECK(!listed(HOST), "SYSTEM LINK still lists the game left");
	CHECK(!peer_at(2), "the left game's map-sharing player remains");
	CHECK(byes == 2, "%d byes sent, not 2", byes);
	CHECK(peer_at(3), "this machine's own joiner was dropped");
	CHECK(peer_at(4) && listed(SECOND_HOST), "another game's host was dropped");
	{
		int index;

		for (index = 0; index < P2P_TOKEN_SIZE; index++)
			CHECK(!p2p.join_token[index], "the left game's join token is kept");
	}
	CHECK(lock_depth == 0, "p2p_lock left held");
	/* leaving again, or leaving an address no tunnel peer has, does nothing */
	CHECK(p2p_leave_host(tunnel_address(1)) == 0, "a second leave left something");
	CHECK(p2p_leave_host(__builtin_bswap32(0xC0A80001u)) == 0, "a local network address left something");
	CHECK(p2p_leave_host(tunnel_address(3)) == 0, "leaving a joiner's address dropped it");
	CHECK(peer_at(3), "this machine's own joiner was dropped by its address");
	/* stopped tunnel: nothing */
	world();
	p2p.running = FALSE;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0 && peer_at(1), "a stopped tunnel left the host");
}

static void case_leave_games(void)
{
	world();
	CHECK(p2p_leave_games(FALSE) == 3, "p2p_leave_games did not leave the three host peers");
	CHECK(!peer_at(1) && !peer_at(2) && !peer_at(4), "a host peer remains at the main menu");
	CHECK(!listed(HOST) && !listed(SECOND_HOST), "SYSTEM LINK lists a tunnel game at the main menu");
	CHECK(peer_at(3), "this machine's own joiner was dropped");
	/* the menus still show an internet join: its host stays, the others go */
	world();
	CHECK(p2p_leave_games(TRUE) == 2, "keep_join_host did not keep exactly the join's host");
	CHECK(peer_at(1) && listed(HOST), "the host of the join the menus show was dropped");
	CHECK(!peer_at(2) && !peer_at(4), "other host peers remain");
	CHECK(lock_depth == 0, "p2p_lock left held");
}

static void case_join_kept(void)
{
	/* a join asked for, or reaching its host: the host stays */
	world();
	p2p.join_requested = TRUE;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0, "the host of a requested join was left");
	CHECK(peer_at(1) && listed(HOST), "the host of a requested join was dropped");
	CHECK(p2p_leave_games(FALSE) == 2 && peer_at(1), "the main menu dropped the host of a requested join");
	world();
	p2p.joining = TRUE;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0 && peer_at(1), "the host of a join reaching it was dropped");
	/* a second game joined while this one is under way: leaving the second keeps the join's host */
	world();
	p2p.join_requested = TRUE;
	CHECK(p2p_leave_host(tunnel_address(4)) == 1, "the second game's host was not left");
	CHECK(!peer_at(4) && peer_at(1), "leaving the second game dropped the join's host");
	/* a game lost while away and being joined again: kept, until the rejoin's time runs out */
	world();
	p2p.rejoin_kept = TRUE;
	p2p.rejoin_kept_time = fake_clock;
	fake_clock += REJOIN_KEEP_MILLISECONDS - 1;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0 && peer_at(1), "the host of a rejoin was dropped");
	fake_clock += 1;
	update_rejoin_kept(); /* the tick expires the hold */
	CHECK(p2p_leave_host(tunnel_address(1)) == 1 && !peer_at(1), "a lapsed rejoin kept its host");
	CHECK(!listed(HOST), "SYSTEM LINK lists the game after the rejoin lapsed");
}

static void case_code_reached(void)
{
	/* the window after a join code found its game, before the menus have asked for the join (join_requested is
	still clear): leaving the game (the dispose path) or the main menu keeps the host */
	world();
	p2p.code_join_status = P2P_CODE_FOUND;
	p2p.code_found_time = fake_clock;
	fake_clock += CODE_REACHED_KEEP_MILLISECONDS - 1;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0 && peer_at(1), "the host of a reached code was dropped");
	CHECK(p2p_leave_games(FALSE) == 2 && peer_at(1), "the main menu dropped the host of a reached code");
	/* the window ends: a code join no menu took over closes with the game left */
	fake_clock += 1;
	CHECK(p2p_leave_host(tunnel_address(1)) == 1 && !peer_at(1), "a lapsed code window kept its host");
	CHECK(!listed(HOST), "SYSTEM LINK lists the game after the code window lapsed");
	/* a code still being looked up keeps it too */
	world();
	p2p.code_looking = TRUE;
	CHECK(p2p_leave_host(tunnel_address(1)) == 0 && peer_at(1), "the host of a code being looked up was dropped");
}

int main(int count, char **arguments)
{
	char const *case_name = count > 1 ? arguments[1] : "";

	CASE("leave-host")
		case_leave_host();
	else CASE("leave-games")
		case_leave_games();
	else CASE("join-kept")
		case_join_kept();
	else CASE("code-reached")
		case_code_reached();
	else
	{
		fprintf(stderr, "unknown case %s\n", case_name);
		return 2;
	}
	return 0;
}
