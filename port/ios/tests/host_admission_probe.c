/* The host's table of client machines when several have one address (players
behind one router): the game's own admission, datagram lookup and datagram
addressing, over small structures. Joins and datagrams are the probe's; no
sockets. */
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "halo_network_version.h"

typedef int boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef word message_header;
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define match_assert(file, line, condition) CHECK(condition)
#define transport_address_to_string(address) "address"
#define csmemcpy memcpy
#define csstrcmp strcmp
#define MILLISECONDS_PER_SECOND 1000
#define IPV4_LOOPBACK_ADDRESS 0x7F000001UL
#define CHECK(condition) \
	do { if (!(condition)) { fprintf(stderr, "%s:%d: %s\n", __func__, __LINE__, #condition); exit(1); } } while (0)

enum
{
	MAXIMUM_NETWORK_MACHINE_COUNT = 8,
	MAXIMUM_PLAYERS_PER_MACHINE = 4,
	MAXIMUM_MACHINE_NAME_LENGTH = 32,
	MAXIMUM_KICKED_ADDRESSES = 4,
	MAXIMUM_MESSAGE_SIZE = 0xFFF,
	DATAGRAM_MAXIMUM_SIZE = 1200,
	P2P_HARDWARE_ID_SIZE = 33,
	P2P_IDENTIFIER_SIZE = 6,
	P2P_PLAYER_KEY_HASH_SIZE = 16,
	NETWORK_GAME_CLIENT_PORT = /* NETWORK_GAME_CLIENT_PORT */,
	_network_client_machine_validated_bit = 1,
	_network_client_machine_level_loaded_bit,
	_kick_none = 0,
	_network_game_server_state_pregame = 0,
	_network_game_server_state_ingame,
	_rejection_code_game_is_full = 4,
	_rejection_code_game_is_closed,
	_rejection_code_blacklisted_machine,
	_distributed_message_player_inputs = 3,
	_distributed_message_batch = 9,
};
/* PRODUCTION_LIMITS */

struct transport_address_data { union { unsigned long long_words[1]; unsigned long ipv4_address; }; };
struct transport_address { struct transport_address_data address; word address_length; word port; };
struct network_connection { struct transport_address address; };
struct network_machine { char machine_index; boolean valid; };
struct network_game { struct network_machine machines[MAXIMUM_NETWORK_MACHINE_COUNT]; };
struct network_game_server_client_machine { struct network_connection *connection; short machine_index; long flags; unsigned long last_heard_time; };
struct network_game_server
{
	short state;
	struct network_game game;
	struct network_game_server_client_machine client_machines[MAXIMUM_NETWORK_MACHINE_COUNT];
};
struct distributed_message_header { message_header header; byte type; byte count; int game_time; };
struct distributed_player_input { byte player_index; byte rest[63]; };

static struct network_game_server the_server;
static struct network_connection connections[MAXIMUM_NETWORK_MACHINE_COUNT];
static unsigned long network_game_server_client_machine_addresses[MAXIMUM_NETWORK_MACHINE_COUNT];
static struct { word port; boolean shared_address; boolean namesake_joined; unsigned long namesake_time; unsigned long named_time; } network_game_server_client_machine_ports[MAXIMUM_NETWORK_MACHINE_COUNT];
static unsigned long network_game_server_client_machine_join_times[MAXIMUM_NETWORK_MACHINE_COUNT];
static byte network_game_server_kick_pending[MAXIMUM_NETWORK_MACHINE_COUNT];
static char network_game_server_hardware_ids[MAXIMUM_NETWORK_MACHINE_COUNT][P2P_HARDWARE_ID_SIZE];
static wchar_t network_game_server_join_names[MAXIMUM_NETWORK_MACHINE_COUNT][MAXIMUM_MACHINE_NAME_LENGTH];
static unsigned long network_game_server_kicked_addresses[MAXIMUM_KICKED_ADDRESSES];
static short network_game_server_refusal_code;
static unsigned long now_milliseconds = 100000;
static long local_machine_index = NONE;
static unsigned long internet_peer_address;
static char const *banned_hardware_id = "";
static word wire_epoch_size;
static unsigned int current_epoch = 9;
static struct distributed_client_clock { long latest_tick, window_tick; } distributed_client_clocks[MAXIMUM_NETWORK_MACHINE_COUNT];
static char last_event[256];
static long port_events;

/* (the lines of the log that tell a machine's port) */
static void network_event(char const *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(last_event, sizeof(last_event), format, arguments);
	va_end(arguments);
	port_events += strstr(last_event, "come from port") != NULL;
}
#define GET_MESSAGE_TYPE(message) (((message) >> 2) & 3)
#define GET_MESSAGE_FLAGS(message) ((message) & 3)
static void build_message_header(word *message, word length, byte type, byte flags)
{
	*message = (word)(length << 4 | type << 2 | flags);
}
static boolean distributed_message_epoch_valid(long machine_index, struct distributed_message_header const *header,
	unsigned int epoch, word size)
{
	(void)machine_index, (void)header, (void)size;
	return epoch == current_epoch;
}

static unsigned long system_milliseconds(void) { return now_milliseconds; }
static word network_distributed_wire_epoch_size(void) { return wire_epoch_size; }
static int ustrcmp(wchar_t const *a, wchar_t const *b)
{
	while (*a && *a == *b)
		a++, b++;
	return *a - *b;
}
static wchar_t *ustrncpy(wchar_t *to, wchar_t const *from, long count)
{
	long index;

	for (index = 0; index < count; index++)
		to[index] = *from ? *from++ : 0;
	return to;
}
static void p2p_hardware_id_sanitize(char *to, int size, char const *from) { snprintf(to, size, "%s", from); }
static int p2p_peer_key_hash(unsigned long address, unsigned char *identifier, unsigned char *key_hash)
{
	(void)identifier, (void)key_hash;
	return internet_peer_address && (unsigned int)address == __builtin_bswap32((unsigned int)internet_peer_address);
}
static boolean network_distributed_banned(unsigned long address, char const *hardware_id)
{
	(void)address;
	return hardware_id[0] && !strcmp(hardware_id, banned_hardware_id);
}
static void network_connection_get_address(struct network_connection *connection, struct transport_address *address,
	void *unreliable_address)
{
	(void)unreliable_address;
	*address = connection->address;
}
static boolean network_machine_is_valid(struct network_machine const *machine) { return machine->valid; }
static boolean network_game_add_machine(struct network_game *game, struct network_machine const *machine)
{
	game->machines[(int)machine->machine_index] = *machine;
	game->machines[(int)machine->machine_index].valid = TRUE;
	return TRUE;
}
static boolean network_game_server_client_machine_is_joined_to_game(struct network_game_server *server,
	struct network_game_server_client_machine *machine)
{
	(void)server;
	return TEST_FLAG(machine->flags, _network_client_machine_validated_bit);
}
static boolean network_game_server_client_machine_is_local(struct network_game_server *server,
	struct network_game_server_client_machine *machine)
{
	return machine - server->client_machines == local_machine_index;
}
static void drop(long index)
{
	the_server.client_machines[index] = (struct network_game_server_client_machine){ NULL, NONE, 0, 0 };
	the_server.game.machines[index].valid = FALSE;
	network_game_server_client_machine_addresses[index] = 0;
	network_game_server_client_machine_ports[index].port = 0;
	distributed_client_clocks[index].window_tick = NONE;
}
static boolean network_game_server_drop_client_machine(struct network_game_server *server,
	struct network_game_server_client_machine *machine)
{
	drop(machine - server->client_machines);
	return TRUE;
}
/* a machine's player is the player of its slot */
static boolean distributed_machine_has_player(long machine_index, short player_index)
{
	return machine_index == player_index && the_server.client_machines[machine_index].connection != NULL;
}

static void network_game_server_client_machine_heard(struct network_game_server *server,
	struct network_game_server_client_machine *machine)
{
	(void)server;
	machine->last_heard_time = now_milliseconds;
}

/* PRODUCTION_FUNCTIONS */

#define ROUTER 0xCB007105UL
#define P NETWORK_GAME_CLIENT_PORT

static void reset(void)
{
	long index;

	for (index = 0; index < MAXIMUM_NETWORK_MACHINE_COUNT; index++)
		drop(index);
	the_server.state = _network_game_server_state_ingame;
	local_machine_index = NONE;
	internet_peer_address = 0;
	banned_hardware_id = "";
	memset(network_game_server_kicked_addresses, 0, sizeof(network_game_server_kicked_addresses));
}

/* a machine connects to the first free slot and asks to join: its slot, or
NONE when refused */
static long join(unsigned long address, wchar_t const *name, char const *hardware_id)
{
	long index = 0;

	while (the_server.client_machines[index].machine_index != NONE)
		CHECK(++index < MAXIMUM_NETWORK_MACHINE_COUNT);
	connections[index].address.address.long_words[0] = address;
	connections[index].address.port = (word)(50000 + index);
	the_server.client_machines[index].connection = &connections[index];
	the_server.client_machines[index].machine_index = (short)index;
	network_game_server_set_machine_identity(&the_server.client_machines[index], hardware_id, name);
	if (network_game_server_accept_client_machine_into_game(&the_server, &the_server.client_machines[index]))
	{
		SET_FLAG(the_server.client_machines[index].flags, _network_client_machine_level_loaded_bit, TRUE);
		return index;
	}
	drop(index);
	return NONE;
}

static boolean joined(long index)
{
	return network_game_server_client_machine_is_joined_to_game(&the_server, &the_server.client_machines[index]);
}

static struct transport_address from(unsigned long address, word port)
{
	struct transport_address result = { { { { address } } }, 4, port };

	return result;
}

/* whose a datagram without input is: a slot, or NONE */
static long whose(unsigned long address, word port)
{
	struct transport_address source = from(address, port);
	struct network_game_server_client_machine *machine =
		network_game_server_get_client_machine_at_address(&the_server, &source);

	return machine ? machine - the_server.client_machines : NONE;
}

/* a message with one entry, for a player, of the current epoch */
static word message_of(word *words, byte type, short player_index, long tick)
{
	struct distributed_message_header header = { 0, type, 1, (int)tick };
	word body = sizeof(header) + wire_epoch_size;

	memset(words, 0xFF, body + sizeof(struct distributed_player_input));
	memcpy(words, &header, sizeof(header));
	memcpy((byte *)words + sizeof(header), &current_epoch, wire_epoch_size);
	((byte *)words)[body] = (byte)player_index;
	return body + sizeof(struct distributed_player_input);
}

/* a batch of another kind's message, a batch and a player's input */
static word batch_of(word *words, short player_index, long tick)
{
	static byte const types[] = { 1, _distributed_message_batch, _distributed_message_player_inputs };
	struct distributed_message_header header = { 0, _distributed_message_batch, 3, 0 };
	word size = sizeof(header) + wire_epoch_size;
	size_t index;

	memcpy(words, &header, sizeof(header));
	memcpy((byte *)words + sizeof(header), &current_epoch, wire_epoch_size);
	for (index = 0; index < sizeof(types); index++)
	{
		word member[64];
		word length = message_of(member, types[index], player_index, tick) - sizeof(message_header);

		memcpy((byte *)words + size, &length, sizeof(length));
		memcpy((byte *)words + size + sizeof(length), member + 1, length);
		size += sizeof(length) + length;
	}
	return size;
}

/* a datagram with a player's input arrives, stamped: whose the host takes it
for (whose clock it then is), or NONE */
static long input_at(unsigned long address, word port, short player_index, long tick)
{
	word words[256];
	struct transport_address source = from(address, port);
	word size = message_of(words, _distributed_message_player_inputs, player_index, tick);
	struct network_game_server_client_machine *machine =
		network_game_server_get_datagram_machine(&the_server, &source, words, size);
	long index = machine ? machine - the_server.client_machines : NONE;

	if (index != NONE && network_distributed_machine_takes_stamp(index, tick, FALSE))
		distributed_client_clocks[index].latest_tick = distributed_client_clocks[index].window_tick = tick;
	return index;
}

static long input(unsigned long address, word port, short player_index)
{
	return input_at(address, port, player_index, 1000);
}

/* the port the host sends a machine's datagrams to, 0 when it sends none */
static word sends_to(long index)
{
	struct transport_address address = from(network_game_server_client_machine_addresses[index], 1);

	return network_game_server_client_machine_datagram_address(&the_server, index, &address) ? address.port : 0;
}

static void two_behind_a_router(void)
{
	long a = join(ROUTER, L"Ann", ""), b;

	CHECK(whose(ROUTER, P) == a && whose(ROUTER, 61000) == a && sends_to(a) == P);
	b = join(ROUTER, L"Bob", "");
	CHECK(a != NONE && b != NONE && a != b && joined(a) && joined(b));
	/* (not known yet: nobody's, and nothing sent to the other's port) */
	CHECK(whose(ROUTER, P) == NONE && whose(ROUTER, 40001) == NONE && !sends_to(a) && !sends_to(b));
	input(ROUTER, P, (short)a);
	input(ROUTER, 40001, (short)b);
	CHECK(whose(ROUTER, P) == a && whose(ROUTER, 40001) == b);
	CHECK(sends_to(a) == P && sends_to(b) == 40001);
	/* the first leaves: the other is still reached at its own port (the port
	every client binds may still be the first's at the router) */
	drop(a);
	CHECK(whose(ROUTER, 40001) == b && whose(ROUTER, 40002) == b && sends_to(b) == 40001);
	/* a stranger's datagram names nobody's machine */
	input(ROUTER + 1, 40002, (short)b);
	CHECK(sends_to(b) == 40001 && whose(ROUTER + 1, 40001) == NONE);
}

/* machines of different addresses, as every machine on a LAN or over internet
play: as before, whatever their names */
static void one_each(void)
{
	long a = join(0xC0A80102UL, L"Ann", ""), b = join(0xC0A80103UL, L"Ann", "");

	CHECK(joined(a) && joined(b) && sends_to(a) == P && sends_to(b) == P);
	CHECK(whose(0xC0A80102UL, P) == a && whose(0xC0A80103UL, P) == b);
	input(0xC0A80102UL, P, (short)a);
	CHECK(sends_to(a) == P && sends_to(b) == P);
	/* a machine alone at its address gets the port every client binds,
	whatever port its own datagrams come from, until another joins there */
	CHECK(input(0xC0A80102UL, 40001, (short)a) == a && sends_to(a) == P);
	now_milliseconds += 2500;
	CHECK(input(0xC0A80102UL, 40001, (short)a) == a && sends_to(a) == P);
	b = join(0xC0A80102UL, L"Bob", "");
	CHECK(sends_to(a) == 40001 && !sends_to(b));
}

static void joins_again(void)
{
	long a = join(ROUTER, L"Ann", ""), b = join(ROUTER, L"Bob", ""), again;

	input(ROUTER, P, (short)a);
	input(ROUTER, 40001, (short)b);
	again = join(ROUTER, L"Ann", "");
	CHECK(again != NONE && !joined(a) && joined(b) && joined(again));
	input(ROUTER, P, (short)again);
	CHECK(whose(ROUTER, P) == again && whose(ROUTER, 40001) == b);
	/* by hardware id, where told: whatever the name */
	reset();
	a = join(ROUTER, L"Ann", "aa");
	b = join(ROUTER, L"Ann", "bb");
	CHECK(joined(a) && joined(b));
	again = join(ROUTER, L"Renamed", "aa");
	CHECK(!joined(a) && joined(b) && joined(again));
	/* one that tells its id is not one that tells none */
	CHECK(join(ROUTER, L"Ann", "") != NONE && joined(b) && joined(again));
	/* an internet play peer has its address to itself */
	reset();
	internet_peer_address = 0x64400102UL;
	a = join(internet_peer_address, L"Ann", "");
	again = join(internet_peer_address, L"Renamed", "");
	CHECK(!joined(a) && joined(again));
}

/* one of two tells a hardware id and the other does not: two machines, and
neither takes the other's place, though they have one name */
static void one_sided_hardware_id(void)
{
	long a = join(ROUTER, L"Ann", "aa"), b = join(ROUTER, L"Ann", ""), again;

	CHECK(a != NONE && b != NONE && joined(a) && joined(b));
	again = join(ROUTER, L"Ann", "");
	CHECK(joined(a) && !joined(b) && joined(again));
	again = join(ROUTER, L"Ann", "aa");
	CHECK(!joined(a) && joined(again));
	reset();
	a = join(ROUTER, L"Ann", "");
	b = join(ROUTER, L"Ann", "aa");
	CHECK(a != NONE && b != NONE && joined(a) && joined(b));
}

/* an input the host would not take for the machine's tells nothing of its
port: of another world, out of the machine's stamp window, or before it has
loaded */
static void inputs_not_taken(void)
{
	long a = join(ROUTER, L"Ann", ""), b = join(ROUTER, L"Bob", "");

	wire_epoch_size = 4;
	SET_FLAG(the_server.client_machines[b].flags, _network_client_machine_level_loaded_bit, FALSE);
	CHECK(input(ROUTER, 40001, (short)b) == NONE && !sends_to(b));
	SET_FLAG(the_server.client_machines[b].flags, _network_client_machine_level_loaded_bit, TRUE);
	CHECK(input(ROUTER, 40001, (short)b) == b && sends_to(b) == 40001);
	CHECK(input(ROUTER, P, (short)a) == a && sends_to(a) == P);
	now_milliseconds += 2500;
	CHECK(input_at(ROUTER, 40009, (short)a, 1000 + HALO_NETWORK_STAMP_WINDOW_TICKS + 1) == NONE && sends_to(a) == P);
	CHECK(input_at(ROUTER, 40009, (short)a, 1000 - HALO_NETWORK_STAMP_WINDOW_TICKS - 1) == NONE && sends_to(a) == P);
	{
		word words[256];
		word size = message_of(words, _distributed_message_player_inputs, (short)a, 1000);
		struct transport_address source = from(ROUTER, 40009);

		current_epoch++;
		CHECK(!network_game_server_get_datagram_machine(&the_server, &source, words, size) && sends_to(a) == P);
		current_epoch--;
	}
	CHECK(input_at(ROUTER, 40009, (short)a, 1000 + HALO_NETWORK_STAMP_WINDOW_TICKS) == a && sends_to(a) == 40009);
	wire_epoch_size = 0;
}

/* two players of one name behind one router, neither telling a hardware id:
the one playing stays while it is heard from, and goes when it is silent, as
one that crashed and joins again is */
static void one_name(void)
{
	long a = join(ROUTER, L"Ann", ""), b, again;

	the_server.client_machines[a].last_heard_time = now_milliseconds - 100;
	b = join(ROUTER, L"Ann", "");
	CHECK(b != NONE && joined(a) && joined(b));
	/* both crash, and one is back at once: in, and nobody is left behind */
	now_milliseconds += 2500;
	again = join(ROUTER, L"Ann", "");
	CHECK(again != NONE && joined(again) && !joined(a) && !joined(b));
	/* the silence of a machine that loads, or of the lobby, says nothing */
	the_server.client_machines[again].last_heard_time = now_milliseconds;
	SET_FLAG(the_server.client_machines[again].flags, _network_client_machine_level_loaded_bit, FALSE);
	b = join(ROUTER, L"Ann", "");
	CHECK(b != NONE && !joined(again) && joined(b));
	the_server.state = _network_game_server_state_pregame;
	the_server.client_machines[b].last_heard_time = now_milliseconds;
	again = join(ROUTER, L"Ann", "");
	CHECK(again != NONE && !joined(b) && joined(again));
	/* one hardware id is one machine, heard from or not */
	reset();
	a = join(ROUTER, L"Ann", "aa");
	the_server.client_machines[a].last_heard_time = now_milliseconds;
	CHECK(join(ROUTER, L"Ann", "aa") != NONE && !joined(a));
}

/* back within the two seconds in which the host still counts it as heard from
(its connection was lost, not its app): in at once, and the old one goes two
seconds later, but not when it is another player's and still heard from */
static void back_at_once(void)
{
	long old = join(ROUTER, L"Ann", ""), again;

	the_server.client_machines[old].last_heard_time = now_milliseconds - 300;
	again = join(ROUTER, L"Ann", "");
	CHECK(again != NONE && joined(again) && joined(old));
	/* (its last datagram came late) */
	the_server.client_machines[old].last_heard_time = now_milliseconds + 200;
	now_milliseconds += 1900;
	CHECK(!network_game_server_machine_was_replaced(&the_server, old));
	now_milliseconds += 100;
	CHECK(network_game_server_machine_was_replaced(&the_server, old));
	CHECK(!network_game_server_machine_was_replaced(&the_server, again));
	/* another player of the name */
	reset();
	old = join(ROUTER, L"Ann", "");
	the_server.client_machines[old].last_heard_time = now_milliseconds;
	again = join(ROUTER, L"Ann", "");
	now_milliseconds += 2000;
	the_server.client_machines[old].last_heard_time = now_milliseconds - 100;
	CHECK(!network_game_server_machine_was_replaced(&the_server, old));
	/* (asked once: silent later, it has the timeout every machine has) */
	now_milliseconds += 5000;
	CHECK(!network_game_server_machine_was_replaced(&the_server, old));
	/* nor is one that tells a hardware id that of one that tells none */
	reset();
	old = join(ROUTER, L"Ann", "aa");
	the_server.client_machines[old].last_heard_time = now_milliseconds;
	CHECK(join(ROUTER, L"Ann", "") != NONE && joined(old));
	now_milliseconds += 2000;
	CHECK(!network_game_server_machine_was_replaced(&the_server, old));
	/* another name's joining asks nothing */
	CHECK(join(ROUTER, L"Bob", "") != NONE);
	now_milliseconds += 5000;
	CHECK(!network_game_server_machine_was_replaced(&the_server, old));
}

/* a machine that shares its address and whose port no input has told: its game
updates keep it heard from, and so its place when another of its name joins */
static void unknown_port(void)
{
	long a = join(ROUTER, L"Ann", ""), b = join(ROUTER, L"Bob", ""), again;
	struct transport_address source = from(ROUTER, 40001);

	input(ROUTER, P, (short)a);
	the_server.client_machines[a].last_heard_time = now_milliseconds;
	now_milliseconds += 20000;
	CHECK(whose(ROUTER, 40001) == NONE);
	network_game_server_unmatched_update_heard(&the_server, &source);
	CHECK(the_server.client_machines[b].last_heard_time == now_milliseconds);
	/* (not the one whose port is known, and is not this) */
	CHECK(the_server.client_machines[a].last_heard_time == now_milliseconds - 20000);
	again = join(ROUTER, L"Bob", "");
	CHECK(again != NONE && joined(again) && joined(b));
	/* another address says nothing of it, nor does one still loading */
	now_milliseconds += 20000;
	source = from(ROUTER + 1, 40001);
	network_game_server_unmatched_update_heard(&the_server, &source);
	CHECK(the_server.client_machines[b].last_heard_time == now_milliseconds - 20000);
	source = from(ROUTER, 40001);
	SET_FLAG(the_server.client_machines[b].flags, _network_client_machine_level_loaded_bit, FALSE);
	network_game_server_unmatched_update_heard(&the_server, &source);
	CHECK(the_server.client_machines[b].last_heard_time == now_milliseconds - 20000);
}

/* what the host does today when the first input that names a machine's player
is not from the machine: the port is that one's until it has been silent two
seconds, then the machine's own; the other machine is not touched */
static void foreign_first_claim(void)
{
	long a = join(ROUTER, L"Ann", ""), b = join(ROUTER, L"Bob", "");

	input(ROUTER, 40001, (short)b);
	CHECK(input(ROUTER, 45000, (short)a) == a && sends_to(a) == 45000);
	CHECK(input(ROUTER, P, (short)a) == NONE && sends_to(a) == 45000);
	now_milliseconds += 1900;
	CHECK(input(ROUTER, P, (short)a) == NONE && sends_to(b) == 40001);
	now_milliseconds += 200;
	CHECK(input(ROUTER, P, (short)a) == a && sends_to(a) == P && whose(ROUTER, 45000) == NONE);
	CHECK(joined(a) && joined(b) && sends_to(b) == 40001);
}

static void port_changes(void)
{
	long a = join(ROUTER, L"Ann", ""), b = join(ROUTER, L"Bob", "");

	port_events = 0;
	input(ROUTER, P, (short)a);
	CHECK(port_events == 1 && strstr(last_event, "port 5151 (learned)"));
	input(ROUTER, 40001, (short)b);
	/* while a machine's own input still comes, no datagram moves it or takes
	its port */
	now_milliseconds += 1000;
	input(ROUTER, 40009, (short)a);
	input(ROUTER, P, (short)b);
	CHECK(sends_to(a) == P && sends_to(b) == 40001 && whose(ROUTER, 40009) == NONE && port_events == 2);
	/* the router gave the first a new port, then the second its old one */
	now_milliseconds += 1500;
	input(ROUTER, 40009, (short)a);
	CHECK(sends_to(a) == 40009 && whose(ROUTER, 40009) == a);
	CHECK(port_events == 3 && strstr(last_event, "port 40009 (moved)"));
	/* (the second has been silent long enough to move, but not to a port the
	first's input still comes from) */
	input(ROUTER, 40009, (short)b);
	CHECK(sends_to(a) == 40009 && sends_to(b) == 40001);
	now_milliseconds += 2500;
	input(ROUTER, 40009, (short)b);
	CHECK(sends_to(b) == 40009 && whose(ROUTER, 40009) == b && !sends_to(a));
}

static void limit(void)
{
	static wchar_t const *const names[] = { L"A", L"B", L"C", L"D", L"E", L"F" };
	long index, first = NONE;

	for (index = 0; index < MAXIMUM_MACHINES_PER_ADDRESS; index++)
	{
		long slot = join(ROUTER, names[index], "");

		CHECK(slot != NONE);
		first = index ? first : slot;
	}
	CHECK(join(ROUTER, names[index], "") == NONE);
	CHECK(network_game_server_refusal_code == _rejection_code_game_is_full);
	/* one of them joining again is not one more, nor is another address's */
	CHECK(join(ROUTER, names[0], "") != NONE && !joined(first));
	CHECK(join(ROUTER, names[index], "") == NONE);
	CHECK(join(ROUTER + 1, names[index], "") != NONE);
	/* this machine's own programs are not held to it, and the host's own
	client is neither dropped nor taken for one of them */
	reset();
	local_machine_index = join(IPV4_LOOPBACK_ADDRESS, L"A", "");
	for (index = 0; index < MAXIMUM_MACHINES_PER_ADDRESS + 2; index++)
		CHECK(join(IPV4_LOOPBACK_ADDRESS, names[index], "") != NONE);
	CHECK(joined(local_machine_index) && whose(IPV4_LOOPBACK_ADDRESS, P) == local_machine_index);
	CHECK(sends_to(local_machine_index) == P && !sends_to(1));
	input(IPV4_LOOPBACK_ADDRESS, 40001, 1);
	CHECK(sends_to(1) == 40001 && whose(IPV4_LOOPBACK_ADDRESS, 40001) == 1);
}

/* a ban or a kept-out address still refuses every machine of it; a banned id
only its own */
static void kept_out(void)
{
	long a = join(ROUTER, L"Ann", "aa");

	banned_hardware_id = "bb";
	CHECK(join(ROUTER, L"Bob", "bb") == NONE && network_game_server_refusal_code == _rejection_code_blacklisted_machine);
	CHECK(joined(a) && join(ROUTER, L"Cat", "cc") != NONE);
	network_game_server_kicked_addresses[1] = ROUTER;
	CHECK(join(ROUTER, L"Dan", "dd") == NONE && network_game_server_refusal_code == _rejection_code_blacklisted_machine);
	CHECK(joined(a));
}

/* the player an input names, alone or in a batch, with and without an epoch */
static void input_player(void)
{
	word words[256];
	word size, cut;
	long tick;

	for (wire_epoch_size = 0; wire_epoch_size <= 4; wire_epoch_size += 4)
	{
		tick = 0;
		size = message_of(words, _distributed_message_player_inputs, 5, 7);
		CHECK(network_distributed_input_player(words, size, &tick) == 5 && tick == 7);
		CHECK(network_distributed_input_player(words, size - 1, &tick) == NONE);
		size = message_of(words, 1, 5, 7);
		CHECK(network_distributed_input_player(words, size, &tick) == NONE);
		/* a batch: another kind, a batch, then the input */
		size = batch_of(words, 6, 8);
		CHECK(network_distributed_input_player(words, size, &tick) == 6 && tick == 8);
		/* (cut anywhere: read no further than its end, by the sanitizer) */
		for (cut = 0; cut < size; cut++)
		{
			word *exact = malloc(cut ? cut : 1);

			memcpy(exact, words, cut);
			CHECK(network_distributed_input_player(exact, cut, &tick) == NONE);
			free(exact);
		}
	}
	wire_epoch_size = 0;
}

int main(int argc, char **argv)
{
	static struct { char const *name; void (*run)(void); } const cases[] = {
		{ "two-behind-a-router", two_behind_a_router }, { "one-each", one_each }, { "joins-again", joins_again },
		{ "one-sided-hardware-id", one_sided_hardware_id }, { "one-name", one_name }, { "unknown-port", unknown_port },
		{ "back-at-once", back_at_once }, { "port-changes", port_changes },
		{ "inputs-not-taken", inputs_not_taken }, { "foreign-first-claim", foreign_first_claim },
		{ "limit", limit }, { "kept-out", kept_out }, { "input-player", input_player },
	};
	size_t index;

	for (index = 0; argc == 2 && index < sizeof(cases) / sizeof(cases[0]); index++)
	{
		if (!strcmp(argv[1], cases[index].name))
		{
			reset();
			cases[index].run();
			return 0;
		}
	}
	fprintf(stderr, "no such case\n");
	return 2;
}
