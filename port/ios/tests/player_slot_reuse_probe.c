/* The players' own tables when a player's slot is taken by another, in a small
world: the game's player_new, player_delete, the local player and machine
tables and network_game_spawn_player, over data arrays that halt on a handle
whose datum is gone, as the game's datum_get does. No maps, renderer or
network. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

typedef int boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef float real;
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define match_assert(file, line, condition) \
	do { if (!(condition)) { fprintf(stderr, "halt: %s\n", #condition); exit(2); } } while (0)
#define display_assert(reason, file, line, halt) fprintf(stderr, "halt: %s\n", reason)
#define system_exit(code) exit(2)
#define csmemcpy memcpy
#define ustrncpy wcsncpy

enum
{
	MAXIMUM_LOCAL_PLAYERS = /* MAXIMUM_LOCAL_PLAYERS */,
	MAXIMUM_NUMBER_OF_LOCAL_PLAYERS = MAXIMUM_LOCAL_PLAYERS,
	MAXIMUM_NETWORK_MACHINE_COUNT = 4,
	NETWORK_GAME_PLAYER_SLOTS = 4,
	_player_action_result_reload = 7,
	LOCAL_MACHINE = 0,
	REMOTE_MACHINE = 1,
};

/* the data arrays (memory/data.c): a handle is an identifier and a slot, and a
lookup with a handle whose datum is gone, or is another's now, halts */
struct datum_header { short identifier; };
struct data_array
{
	short maximum_count, size, count, next_identifier;
	boolean valid;
	void *data;
};

struct network_player
{
	wchar_t name[12];
	char machine_index, controller_index, team_index, player_list_index;
};

struct player_datum
{
	short identifier, local_player_index;
	wchar_t name[12];
	long unit_index, dead_unit_index, squad_index, cluster_index, aim_assist_unit_index, action_object_index;
	long team_index, quit_out_of_game_time;
	short action_result;
	real speed_multiplier;
	boolean quit_out_of_game;
	struct network_player network_player_data;
};

struct players_globals
{
	long local_players[MAXIMUM_LOCAL_PLAYERS];
	short local_player_count;
};

static struct players_globals players_globals_storage;
static struct players_globals *players_globals = &players_globals_storage;
static struct player_datum player_storage[NETWORK_GAME_PLAYER_SLOTS];
static struct data_array player_data_storage =
	{ NETWORK_GAME_PLAYER_SLOTS, sizeof(struct player_datum), 0, (short)0x8001, TRUE, player_storage };
static struct data_array *player_data = &player_data_storage;
static long machine_to_player_table[MAXIMUM_NETWORK_MACHINE_COUNT][MAXIMUM_LOCAL_PLAYERS];
static long forgotten_player_index = NONE;

static struct datum_header *datum_header_at(struct data_array *data, short absolute_index)
{
	return (struct datum_header *)((byte *)data->data + data->size * absolute_index);
}

static long datum_new_at_index(struct data_array *data, long index)
{
	short absolute_index = (short)index, identifier = (short)(index >> 16);
	struct datum_header *header;

	if (absolute_index < 0 || absolute_index >= data->maximum_count || !identifier)
		return NONE;
	header = datum_header_at(data, absolute_index);
	if (header->identifier)
		return NONE;
	memset(header, 0, (size_t)data->size);
	header->identifier = identifier;
	if (!++data->next_identifier)
		data->next_identifier = (short)0x8000;
	if (absolute_index >= data->count)
		data->count = (short)(absolute_index + 1);
	return (long)((unsigned long)(word)identifier << 16 | (word)absolute_index);
}

static long datum_new(struct data_array *data)
{
	short absolute_index;

	for (absolute_index = 0; absolute_index < data->maximum_count; absolute_index++)
	{
		if (!datum_header_at(data, absolute_index)->identifier)
			return datum_new_at_index(data, (long)((unsigned long)(word)data->next_identifier << 16 | (word)absolute_index));
	}
	return NONE;
}

static void *datum_get(struct data_array *data, long index)
{
	short absolute_index = (short)index, identifier = (short)(index >> 16);

	if (absolute_index >= 0 && absolute_index < data->count && identifier &&
		datum_header_at(data, absolute_index)->identifier == identifier)
	{
		return datum_header_at(data, absolute_index);
	}
	fprintf(stderr, "halt: players index #%d (0x%lx) is unused or changed\n", absolute_index, (unsigned long)index);
	exit(2);
}

static void datum_delete(struct data_array *data, long index)
{
	((struct datum_header *)datum_get(data, index))->identifier = 0;
}

#define player_get(index) ((struct player_datum *)datum_get(player_data, (index)))

static boolean network_player_is_valid(struct network_player const *player)
{
	return VALID_INDEX(player->machine_index, MAXIMUM_NETWORK_MACHINE_COUNT) &&
		VALID_INDEX(player->controller_index, MAXIMUM_LOCAL_PLAYERS);
}

static boolean network_game_player_is_local(struct network_player const *player)
{
	return player->machine_index == LOCAL_MACHINE;
}

/* (the objects' part of a slot's reuse has its own test, tools/harness/tests/test_stale_player_damage.py) */
static void network_game_player_forget(long player_index)
{
	forgotten_player_index = player_index;
}

void machine_remove_player(long player_index);
void player_delete(long player_index);
long player_new(long machine_index, long player_index, short local_player_index, struct network_player const *network_player);

/* PRODUCTION_FUNCTIONS */

/* ---------- the game around them */

static struct network_player network_players[NETWORK_GAME_PLAYER_SLOTS];

#define CHECK(condition, ...) \
	do \
	{ \
		if (!(condition)) \
		{ \
			fprintf(stderr, "check failed (line %d): %s: ", __LINE__, #condition); \
			fprintf(stderr, __VA_ARGS__); \
			fputc('\n', stderr); \
			exit(1); \
		} \
	} while (0)

static void world_new(void)
{
	memset(players_globals->local_players, NONE, sizeof(players_globals->local_players));
	players_globals->local_player_count = 0;
	memset(machine_to_player_table, NONE, sizeof(machine_to_player_table));
	memset(network_players, NONE, sizeof(network_players));
}

/* the host's slot for a player added to the game: the first with no player in
it, or with one who quit and has no unit left (network_game_add_player) */
static long free_slot(void)
{
	long slot;

	for (slot = 0; slot < NETWORK_GAME_PLAYER_SLOTS; slot++)
	{
		struct player_datum *player = &player_storage[slot];

		if (network_players[slot].player_list_index == NONE &&
			(!player->identifier || network_game_player_slot_reusable(player)))
		{
			return slot;
		}
	}
	return NONE;
}

/* a player joins: the network game's slot, the datum there, and a local
player's entry (network_game_client_add_player_to_game) */
static long join(char machine_index, char controller_index)
{
	long slot = free_slot();
	struct network_player *player;
	long player_index;

	CHECK(slot != NONE, "no slot for machine %d controller %d", machine_index, controller_index);
	player = &network_players[slot];
	memset(player, 0, sizeof(*player));
	player->machine_index = machine_index;
	player->controller_index = controller_index;
	player->player_list_index = (char)slot;
	CHECK(network_game_spawn_player(player), "no player made in slot %ld", slot);
	player_index = (long)((unsigned long)(word)player_storage[slot].identifier << 16 | (word)slot);
	if (machine_index == LOCAL_MACHINE)
		local_player_set_player_index(controller_index, player_index);
	return player_index;
}

/* a player leaves the game in progress and his unit dies: the network game's
slot is free, his datum stays (network_game_client_remove_player,
remove_quitting_players_from_game) */
static void leave(long player_index)
{
	struct player_datum *player = player_get(player_index);

	network_players[DATUM_INDEX_TO_ABSOLUTE_INDEX(player_index)].player_list_index = NONE;
	machine_remove_player(player_index);
	player->quit_out_of_game_time = 1;
	player->quit_out_of_game = TRUE;
	player->unit_index = NONE;
}

/* what a frame asks of the tables: each window's local player, as
main_game_render and the HUD walk them, and each machine's players */
static void frame(void)
{
	short local_player_index, walked = 0, entries = 0;
	long machine_index, machine_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
	{
		if (players_globals->local_players[local_player_index] != NONE)
			entries++;
	}
	/* (a player added since the last tick is counted at the next: fewer
	windows than local players for a tick, never more) */
	CHECK(local_player_count() <= entries, "local_player_count() is %d with %d local players", local_player_count(), entries);
	for (local_player_index = local_player_get_next(NONE); walked < local_player_count();
		local_player_index = local_player_get_next(local_player_index), walked++)
	{
		CHECK(local_player_index != NONE, "window %d has no local player", walked);
		CHECK(player_get(local_player_get_player_index(local_player_index))->local_player_index == local_player_index,
			"local player %d's player is another's", local_player_index);
	}
	for (machine_index = 0; machine_index < MAXIMUM_NETWORK_MACHINE_COUNT; machine_index++)
	{
		for (machine_player_index = 0; machine_player_index < MAXIMUM_LOCAL_PLAYERS; machine_player_index++)
		{
			long player_index = machine_to_player_table[machine_index][machine_player_index];

			if (player_index != NONE)
			{
				CHECK(player_get(player_index)->network_player_data.machine_index == machine_index,
					"machine %ld lists another machine's player", machine_index);
			}
		}
	}
}

/* the tick's end (players_update_before_game) */
static void tick(void)
{
	short local_player_index, count = 0;

	for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
	{
		if (players_globals->local_players[local_player_index] != NONE)
			count++;
	}
	players_globals->local_player_count = count;
	frame();
}

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";
	long first, second, joiner;

	world_new();
	first = join(LOCAL_MACHINE, 0);
	second = join(LOCAL_MACHINE, 1);
	tick();
	CHECK(local_player_count() == 2, "two local players start the game");

	if (!strcmp(name, "remote-takes-slot"))
	{
		/* split screen, the second player leaves; later another machine's
		player joins the game in progress and is given his slot */
		leave(second);
		tick();
		joiner = join(REMOTE_MACHINE, 0);
		CHECK(forgotten_player_index == second, "the objects forget the player whose slot is taken");
		CHECK(DATUM_INDEX_TO_ABSOLUTE_INDEX(joiner) == DATUM_INDEX_TO_ABSOLUTE_INDEX(second) && joiner != second,
			"the joiner has the slot, with a handle of its own");
		frame();
		CHECK(local_player_get_player_index(1) == NONE, "the player who left is no local player's");
		CHECK(local_player_get_player_index(0) == first, "the player who stayed keeps his entry");
		CHECK(local_player_count() == 1, "one local player is left, before the next tick too");
		tick();
	}
	else if (!strcmp(name, "first-leaves"))
	{
		/* the first controller's player leaves: the entries are sparse */
		leave(first);
		tick();
		joiner = join(REMOTE_MACHINE, 2);
		frame();
		CHECK(local_player_get_player_index(0) == NONE && local_player_get_player_index(1) == second,
			"only the second controller has a player");
		CHECK(local_player_get_next(NONE) == 1 && local_player_count() == 1, "the one window is the second controller's");
		tick();
	}
	else if (!strcmp(name, "rejoin"))
	{
		/* the same controller joins again and is given its old slot */
		leave(second);
		tick();
		joiner = join(LOCAL_MACHINE, 1);
		CHECK(joiner != second, "the player who joins again is a new player");
		CHECK(local_player_get_player_index(1) == joiner, "the controller's player is the new one");
		tick();
		CHECK(local_player_count() == 2, "two local players again");
	}
	else if (!strcmp(name, "churn"))
	{
		/* join, leave, join in every slot of a full game, many times over:
		no machine's list fills with players who left, no entry outlives its player */
		long players[NETWORK_GAME_PLAYER_SLOTS];
		int round, slot;

		players[0] = first;
		players[1] = second;
		players[2] = join(REMOTE_MACHINE, 0);
		players[3] = join(REMOTE_MACHINE, 1);
		tick();
		for (round = 0; round < 40; round++)
		{
			slot = round % NETWORK_GAME_PLAYER_SLOTS;
			leave(players[slot]);
			tick();
			players[slot] = join(slot < 2 ? LOCAL_MACHINE : REMOTE_MACHINE, (char)(slot % 2));
			frame();
			tick();
			CHECK(local_player_count() == 2, "round %d: two local players", round);
		}
	}
	else if (!strcmp(name, "no-reuse"))
	{
		/* a player who left and whose slot nobody takes keeps his datum, and
		his entry with it (his window shows his death until the game ends) */
		leave(second);
		tick();
		CHECK(local_player_get_player_index(1) == second && local_player_count() == 2,
			"nothing changes for a player whose datum stays");
	}
	else
	{
		fprintf(stderr, "unknown case '%s'\n", name);
		return 3;
	}
	puts("ok");
	return 0;
}
