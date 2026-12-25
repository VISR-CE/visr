/* Joining an internet game, backing out while it connects, and joining again: the menus' JOIN
(ui_widget_port_join) and back-out (netgame_unjoin_player), the network client's guard, join, reset and dispose, and
the tunnel's leave functions, all the game's own code (tools/test_join_back_out.py takes it from the sources), over a
fake connection that knows its host's address only until it is torn down, as network_connection.c's does. The browser's
screen (ui_widget_port_browse) and a frame of the main loop (main.c's own lines, and network_game_client_start_frame)
follow a back-out, to see that the client kept is one the game still runs. */

#include "harness.h"

typedef unsigned short word;
#include "config.inc"
#include "halo_network_join_guard.h"

#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define csmemset memset
#define csmemcpy memcpy
#define SET_FLAG(flags, bit, value) ((flags) = (value) ? ((flags) | FLAG(bit)) : ((flags) & ~FLAG(bit)))
/* an assertion of the game's halts it */
#define match_vassert(file, line, condition, text) \
	do { if (!(condition)) { fprintf(stderr, "halt: %s\n", (text)); exit(2); } } while (0)

enum { IPV4_ADDRESS_LENGTH = 4, GAME_PORT_NUMBER = 2302, _error_silent = 0, MAXIMUM_NUMBER_OF_LOCAL_PLAYERS = 4 };

/* ---------- the tunnel */

struct peer
{
	int used;
	unsigned char identifier[P2P_IDENTIFIER_SIZE];
	unsigned long virtual_address;
	int is_host, is_player;
};

static struct
{
	int running;
	struct peer peers[P2P_MAXIMUM_PEERS];
	int join_requested, joining;
	unsigned char join_host[P2P_IDENTIFIER_SIZE], join_token[P2P_TOKEN_SIZE];
	int rejoin_kept, code_looking, code_join_status;
	unsigned long rejoin_kept_time, code_found_time;
} p2p;

enum { P2P_CODE_FOUND = 2 };
static int p2p_lock;
static void pthread_mutex_lock(int *mutex) { ++*mutex; }
static void pthread_mutex_unlock(int *mutex) { --*mutex; }
static unsigned long p2p_now(void) { return 100000; }
static void drop_peer(struct peer *peer, const char *reason) { (void)reason; memset(peer, 0, sizeof(*peer)); }

/* ---------- the connection */

struct transport_address
{
	union { unsigned long long_words[4]; unsigned long ipv4_address; } address;
	short address_length;
	word port;
};
struct network_connection
{
	struct transport_address reliable_address, unreliable_address;
	boolean reliable_address_valid, unreliable_address_valid;
	void *reliable_endpoint, *unreliable_endpoint;
	unsigned long flags, last_keep_alive_time;
	void *unreliable_incoming_queue, *reliable_outgoing_queue, *reliable_incoming_queue;
	word well_known_port;
	int up, disconnects, deletes;
};
enum { _connection_create_clientside_client_bit, _connection_create_serverside_client_bit, _connection_closed_bit,
	_connection_going_stale_bit, _connection_reliable_stream_broken_bit };
enum { _transport_type_udp, _transport_error_none = 0 };
static struct network_connection connection;
static short get_endpoint_address(void *endpoint, struct transport_address *address)
{
	(void)endpoint; (void)address;
	return -1;   /* a socket that is not connected has no peer */
}
static boolean network_connection_connected(struct network_connection *c) { return c->up; }
static boolean network_connection_active(struct network_connection *c) { (void)c; return TRUE; }
static void network_connection_keep_alive(struct network_connection *c) { (void)c; }
static boolean network_connection_connect(struct network_connection *c, struct transport_address *address, int timeout)
{
	(void)timeout;
	CHECK(!c->reliable_address_valid, "a join connects over the one before it");
	c->reliable_address = *address;
	c->reliable_address_valid = TRUE;
	return TRUE;
}
/* (network_connection_disconnect is the game's own: what it does to the stream's socket) */
static boolean network_connection_disconnect(struct network_connection *c);
static unsigned long system_milliseconds(void) { return 1; }
static void network_connection_idle_client_reliable_endpoint(struct network_connection *c) { (void)c; }
static void network_connection_flush_reliable_last(struct network_connection *c) { (void)c; }
static boolean endpoint_blocking(void *endpoint) { (void)endpoint; return TRUE; }
static short set_endpoint_blocking(void *endpoint, boolean blocking) { (void)endpoint; (void)blocking; return _transport_error_none; }
static void disconnect_endpoint(void *endpoint)
{
	struct network_connection *c = endpoint;

	c->up = FALSE;
	c->disconnects++;
}
static void circular_queue_reset(void *queue) { (void)queue; }
static void delete_transport_endpoint(void *endpoint) { (void)endpoint; }
static void *create_transport_endpoint(int type) { (void)type; return NULL; }
static short bind_endpoint(void *endpoint, struct transport_address *address) { (void)endpoint; (void)address; return _transport_error_none; }
static void network_connection_delete(struct network_connection *c) { c->deletes++; }

/* ---------- the network client */

enum { _network_game_client_state_searching, _network_game_client_state_joining, _network_game_client_state_pregame,
	_network_game_client_state_ingame, _network_game_client_state_postgame };
enum { _game_connection_local, _game_connection_network_client, _game_connection_network_server };
enum { _network_game_client_connection_established_bit, _network_game_client_join_request_sent_bit };
enum { _network_game_client_error_none, _network_game_client_error_unknown };
enum { MAXIMUM_NETWORK_ADVERTISED_GAMES = 4 };

/* (the menus read the row by offset: 0xDE its platform, 0xE0 whether it is open) */
struct network_advertised_game { byte head[0xDE]; short platform; byte open; byte tail[3]; };
struct network_join_parameters { char token[16]; };
struct network_game_join_descriptor { short unknown02; char token[16]; };
struct network_player { short machine_index, controller_index; };
struct network_game { struct network_player players[4]; };
struct network_game_client
{
	short state, machine_index, error;
	unsigned long flags;
	struct network_connection *connection;
	struct network_game game;
	struct network_advertised_game available_games[MAXIMUM_NETWORK_ADVERTISED_GAMES];
	struct network_join_parameters join_parameters;
	boolean join_in_progress, connection_silent;
	long connect_process, connection_attempt_time, last_broadcast_search_time, next_update_number, seconds_to_game_start;
};
static struct network_game_client the_client, *client_global;
static boolean network_game_client_dont_use_directly_in_use;
static struct { unsigned int version, flags; int delta_major; }
	network_game_client_advertised_versions[MAXIMUM_NETWORK_ADVERTISED_GAMES];
static unsigned int network_game_client_host_version, network_game_client_join_flags;
static boolean network_game_client_join_advertised, network_game_client_late_join_clock_pending;
static boolean network_game_client_start_pending, network_game_client_incompatibility_told;
static long network_game_client_late_join_time;
static boolean network_game_client_add_player_requested[4];
static int aborts, connected_mark, tones, lobbies, idles, clients_made;

static void network_event(char const *format, ...) { (void)format; }
static void error(int level, char const *format, ...) { (void)level; (void)format; }
static int network_game_get_local_platform(void) { return 0; }
static void delta_peer_game_client_stop(void) { }
static void delta_peer_game_join(unsigned long address, word port, boolean delta) { (void)address; (void)port; (void)delta; }
static void network_game_join_features_reset(void) { }
static void network_game_invalidate(struct network_game *game) { (void)game; }
static void network_game_client_set_error(struct network_game_client *c, short code) { c->error = code; }
static unsigned int halo_network_version_of_joined_game(int advertised, unsigned int version, int server, unsigned int now)
{
	(void)server;
	return advertised ? version : now;
}
static char const *transport_address_to_string(struct transport_address *address) { (void)address; return ""; }
static void display_error_when_main_menu_loaded(int code) { (void)code; }

/* ---------- the menus */

struct event_record { short controller_index; };
struct widget_instance { struct widget_instance *parent; long definition_tag_index; };
static void *global_network_game_client_get(void) { return client_global; }
static void *global_network_game_server_get(void) { return NULL; }
static short network_game_client_get_state(struct network_game_client *c, short *data) { *data = 37; return c->state; }
static struct network_game *network_game_client_get_game(struct network_game_client *c) { return &c->game; }
static short network_game_client_get_local_machine_index(void) { return client_global->machine_index; }
static boolean network_player_is_valid(struct network_player *player) { (void)player; return FALSE; }
static boolean network_game_client_request_remove_player(void *c, void *player) { (void)c; (void)player; return TRUE; }
static void player_ui_clear_multiplayer_autojoin_for_local_player(short controller) { (void)controller; }
static void player_ui_autojoin_players_to_next_multiplayer_game(void) { }
static void network_game_server_pause_countdown(void *server, boolean paused) { (void)server; (void)paused; }
static boolean network_game_should_accept_remote_connections(void) { return FALSE; }
static void network_game_abort(void) { aborts++; }
static void game_connection_set(int value) { connected_mark = value; }
static void ui_play_audio_feedback_sound(int sound) { (void)sound; tones++; }
static boolean network_game_client_advertised_game_compatible(void *c, void *game, boolean tell)
{
	(void)c; (void)game; (void)tell;
	return TRUE;
}
/* 100.64.0.n in host byte order, as a transport address holds it: the row says which host */
static void transport_client_start(void *xnaddr, void *key, void *key_id, word port, struct transport_address *address)
{
	(void)xnaddr; (void)key;
	address->address.long_words[0] = 0x64400000u | *(byte *)key_id;
	address->port = port;
}
static void network_game_generate_join_game_token(char *token) { (void)token; }
static struct widget_instance *widget_instance_get_topmost_parent(struct widget_instance *widget) { return widget; }
static long widget_instance_get_child_index_from_parent(struct widget_instance *widget) { (void)widget; return 0; }
static void *ui_widget_load_by_name_or_tag(char const *name, long tag, void *parent, long controller, long topmost, long above, long child)
{
	(void)name; (void)tag; (void)parent; (void)controller; (void)topmost; (void)above; (void)child;
	lobbies++;
	return &lobbies;
}
static void dispose_global_network_game_client(void);
static void dispose_global_network_game_server(void) { }
static boolean create_global_network_game_client(void);
static void player_ui_clear_multiplayer_variant(void) { }

/* ---------- a frame (network_game_globals.c, main.c) */

#define global_network_game_client client_global
static void *global_network_game_server;
static struct { boolean client_started, quickstart_local; } bss_004566dc;
static struct { short previous_client_state; } player_action_collection_definition;
#define MAIN_CPU_PHASE(phase, detail)
/* what the game does for a client each frame: its search, and every answer it reads */
static boolean network_game_client_idle(struct network_game_client *c) { (void)c; idles++; return TRUE; }
static short network_game_client_get_error(struct network_game_client *c) { return c->error; }
static struct network_game *network_game_server_get_game(void *server) { (void)server; return NULL; }
static void network_game_end_and_load_ui(struct network_game *game) { (void)game; }
static void network_game_server_dispose(void *server) { (void)server; }
static void main_goto_main_menu(void) { }
static void main_menu_ensure_player_queues_exist(void) { }
static void network_away_game_lost(void) { }
static void display_assert(char const *text, char const *file, int line, boolean halt) { (void)text; (void)file; (void)line; (void)halt; }
static void system_exit(int code) { exit(2 - code - code); }

#include "under_test.inc"

static void dispose_global_network_game_client(void)
{
	if (client_global)
		network_game_client_dispose(client_global);
	client_global = NULL;
}

/* the main loop's network step for a machine that hosts nothing: main_frame.inc is its own lines */
static void frame(void)
{
	short connection = (short)connected_mark;

#include "main_frame.inc"
}

enum { FIRST = 1, SECOND = 2 };
static struct widget_instance screen;
static struct event_record press;

/* the invite's tunnel reached its host: a peer, and its game as a row of the client's list */
static void reach(int host)
{
	struct peer *peer = &p2p.peers[host];

	memset(peer, 0, sizeof(*peer));
	peer->used = peer->is_host = TRUE;
	peer->virtual_address = __builtin_bswap32(0x64400000u | (unsigned)host);
	memset(peer->identifier, host, sizeof(peer->identifier));
	memset(p2p.join_host, host, sizeof(p2p.join_host));
	client_global->available_games[host].head[0] = (byte)host;
	client_global->available_games[host].open = TRUE;
}

static void searching(void)
{
	clients_made++;
	memset(&the_client, 0, sizeof(the_client));
	memset(&connection, 0, sizeof(connection));
	connection.reliable_endpoint = &connection;
	connection.flags = FLAG(_connection_create_clientside_client_bit);
	the_client.connection = &connection;
	the_client.machine_index = NONE;
	client_global = &the_client;
	network_game_client_dont_use_directly_in_use = TRUE;
}

static boolean create_global_network_game_client(void)
{
	searching();
	return TRUE;
}

/* the browser's screen opens, as it does again when the lobby over it closes */
static void browse(void)
{
	boolean deleted = FALSE;

	CHECK(ui_widget_port_browse(&screen, &press, &deleted), "the browser did not open");
}

static boolean join(int host)
{
	boolean deleted = FALSE;

	return ui_widget_port_join(&screen, &client_global->available_games[host], "lobby", &deleted);
}

static void back_out(void)
{
	boolean deleted = FALSE;

	netgame_unjoin_player(&screen, &press, &deleted);
}

int main(int count, char **arguments)
{
	char const *name = count > 1 ? arguments[1] : "";

	p2p.running = TRUE;
	browse();
	frame();
	CHECK(clients_made == 1 && idles == 1, "the browser's client is not run");
	reach(FIRST);
	CHECK(join(FIRST) && the_client.state == _network_game_client_state_joining && lobbies == 1, "JOIN did not begin a join");
	if (!strcmp(name, "second-join"))
	{
		tones = 0;
		CHECK(!join(FIRST), "a second JOIN while connecting began another join");
		CHECK(the_client.state == _network_game_client_state_joining && connection.reliable_address_valid,
			"a second JOIN ended the join under way");
		CHECK(!aborts && lobbies == 1 && !connection.disconnects, "a second JOIN aborted the join or opened a lobby");
		CHECK(tones == 1, "a refused JOIN does not sound");
		CHECK(p2p.peers[FIRST].used, "a second JOIN closed the tunnel to the host being joined");
	}
	else if (!strcmp(name, "back-out"))
	{
		back_out();
		CHECK(the_client.state == _network_game_client_state_searching && !the_client.join_in_progress, "the join goes on");
		CHECK(connection.disconnects == 1 && !aborts, "the back-out did not only reset the client");
		CHECK(connected_mark == _game_connection_network_client, "the client kept is no longer a network game's");
		CHECK(!p2p.peers[FIRST].used, "SYSTEM LINK still lists the game backed out of");
		/* the screens after it dispose the client, and find nothing more to leave */
		dispose_global_network_game_client();
		CHECK(connection.deletes == 1 && !network_game_client_dont_use_directly_in_use, "the client is not disposed");
	}
	else if (!strcmp(name, "join-again") || !strcmp(name, "join-another"))
	{
		int next = strcmp(name, "join-again") ? SECOND : FIRST;

		back_out();
		reach(next);
		CHECK(join(next), "JOIN after a back-out is refused");
		CHECK(the_client.state == _network_game_client_state_joining && connected_mark, "the second join did not begin");
		CHECK(p2p.peers[next].used, "the tunnel to the host being joined is closed");
		CHECK(connection.reliable_address.address.long_words[0] == (0x64400000u | (unsigned)next), "joined another host");
		/* and leaving that one closes its tunnel */
		dispose_global_network_game_client();
		CHECK(!p2p.peers[next].used, "leaving the second game kept its tunnel");
	}
	else if (!strcmp(name, "browse-again"))
	{
		/* back on the browser, the client goes on searching: found games come and go, and an internet JOIN,
		which waits for the client to find its host's game, is answered */
		back_out();
		browse();
		idles = 0;
		frame();
		frame();
		CHECK(client_global == &the_client && clients_made == 1, "the browser did not keep its client");
		CHECK(idles == 2, "the client kept by a back-out is not run: %d of 2 frames", idles);
		reach(SECOND);
		CHECK(join(SECOND), "JOIN after a back-out is refused");
		frame();
		CHECK(idles == 3, "the client joining after a back-out is not run");
	}
	else if (!strcmp(name, "invite-under-way"))
	{
		/* a new invite to the same host is already being followed: its tunnel stays */
		p2p.join_requested = TRUE;
		back_out();
		CHECK(p2p.peers[FIRST].used, "a back-out closed the tunnel of a join asked for since");
	}
	else
		CHECK(FALSE, "unknown case %s", name);
	CHECK(!p2p_lock, "p2p_lock left held");
	return 0;
}
