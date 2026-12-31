/* The host's players after a revert in network co-op (network_coop.c): the
game state loaded holds the players of the time it was saved, the machines'
seats those of now. With the game's own quit (game.c) and slot hold
(network_game_manager.c). No maps, renderer or network. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int boolean;
typedef unsigned char byte;
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((short)((index) & 0xffff))
#define DATUM_INDEX(identifier, slot) (((long)(identifier) << 16) | (slot))
#define error(priority, ...) ((void)0)

enum
{
	PLAYER_SLOTS = 4,
	HALO_PORT_MAXIMUM_NETWORK_MACHINES = 4,
	MAXIMUM_LOCAL_PLAYERS = 4,
	UNIT_COUNT = 16,
};

struct datum_header { short identifier; };
struct player_datum { short identifier; long unit_index; long quit_out_of_game_time; boolean quit_out_of_game; };
struct data_array { short maximum_count, size; boolean valid; void *data; };
struct data_iterator { struct data_array *data; short absolute_index; long datum_index; };
struct network_game_server { boolean playing; };

static struct player_datum player_storage[PLAYER_SLOTS];
static struct data_array player_data_storage = { PLAYER_SLOTS, sizeof(struct player_datum), TRUE, player_storage };
static struct data_array *player_data = &player_data_storage;
static long machine_to_player_table[HALO_PORT_MAXIMUM_NETWORK_MACHINES][MAXIMUM_LOCAL_PLAYERS];
static struct network_game_server server = { TRUE };
static boolean unit_killed[UNIT_COUNT];
static long game_time = 9000;

static void data_iterator_new(struct data_iterator *iterator, struct data_array *data)
{
	iterator->data = data;
	iterator->absolute_index = 0;
	iterator->datum_index = NONE;
}

static void *data_iterator_next(struct data_iterator *iterator)
{
	while (iterator->absolute_index < iterator->data->maximum_count)
	{
		short slot = iterator->absolute_index++;
		struct player_datum *player = &player_storage[slot];

		if (player->identifier != 0)
		{
			iterator->datum_index = DATUM_INDEX(player->identifier, slot);
			return player;
		}
	}
	return NULL;
}

static long *machine_get_player_list(short machine_index) { return machine_to_player_table[machine_index]; }
static long game_time_get(void) { return game_time; }
static boolean game_in_progress(void) { return TRUE; }
static boolean game_engine_running(void) { return FALSE; }
static boolean network_coop_active(void) { return TRUE; }
static struct network_game_server *global_network_game_server_get(void) { return &server; }
static boolean network_game_server_playing(struct network_game_server *game_server) { return game_server->playing; }
static void unit_get(long unit_index) { (void)unit_index; }
/* (the game takes a dead unit from its player some ticks later; at once here) */
static void unit_kill_no_statistics(long unit_index)
{
	short slot;

	unit_killed[unit_index] = TRUE;
	for (slot = 0; slot < PLAYER_SLOTS; slot++)
		if (player_storage[slot].unit_index == unit_index)
			player_storage[slot].unit_index = NONE;
}

/* PRODUCTION_FUNCTIONS */

/* ---------- the game around them */

#define CHECK(condition, text) \
	do { if (!(condition)) { fprintf(stderr, "check failed (line %d): %s: %s\n", __LINE__, #condition, text); exit(1); } } while (0)

/* a player as the saved game state has him: living, not quitting */
static void restore(short slot)
{
	player_storage[slot].identifier = (short)(0x7001 + slot);
	player_storage[slot].unit_index = 10 + slot;
	player_storage[slot].quit_out_of_game_time = NONE;
	player_storage[slot].quit_out_of_game = FALSE;
}

static void seat(short machine_index, short local_player_index, short slot)
{
	machine_to_player_table[machine_index][local_player_index] = DATUM_INDEX(0x7001 + slot, slot);
}

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";

	memset(machine_to_player_table, NONE, sizeof(machine_to_player_table));
	/* the game state loaded: the host's player and two others' */
	restore(0);
	restore(1);
	restore(2);

	if (!strcmp(name, "nobody-left"))
	{
		seat(0, 0, 0);
		seat(1, 0, 1);
		seat(2, 0, 2);
		coop_reconcile_departures();
		CHECK(!player_storage[0].quit_out_of_game && !player_storage[1].quit_out_of_game &&
			!player_storage[2].quit_out_of_game, "nobody quits who has a seat");
		CHECK(player_storage[1].unit_index == 11 && !unit_killed[11], "their units live");
		CHECK(player_storage[1].quit_out_of_game_time == NONE, "and no quit time is set");
	}
	else if (!strcmp(name, "one-left"))
	{
		/* the second machine left after the save */
		seat(0, 0, 0);
		seat(2, 0, 2);
		CHECK(network_game_player_slot_held(1), "as loaded, the player who left holds his slot");
		coop_reconcile_departures();
		CHECK(player_storage[1].quit_out_of_game, "the player who left has quit again");
		CHECK(player_storage[1].quit_out_of_game_time == game_time, "at the restored time");
		CHECK(unit_killed[11], "his unit is killed");
		CHECK(!network_game_player_slot_held(1), "and his slot is another's to take");
		CHECK(player_storage[1].identifier != 0, "his datum stays, as after any departure");
		CHECK(!player_storage[0].quit_out_of_game && !unit_killed[10], "the host's player stays");
		CHECK(!player_storage[2].quit_out_of_game && !unit_killed[12], "and the other machine's");
	}
	else if (!strcmp(name, "second-controller-left"))
	{
		/* one machine, two controllers at the save; the second signed out */
		seat(0, 0, 0);
		seat(0, 1, 2);
		coop_reconcile_departures();
		CHECK(player_storage[1].quit_out_of_game && unit_killed[11], "the player without a seat quits");
		CHECK(!player_storage[2].quit_out_of_game && !unit_killed[12], "a second controller's seat counts");
	}
	else if (!strcmp(name, "seat-of-another-datum"))
	{
		/* a player who took the slot since the save: the seat names the slot
		with another identifier. Not a departure. */
		seat(0, 0, 0);
		machine_to_player_table[1][0] = DATUM_INDEX(0x7abc, 1);
		seat(2, 0, 2);
		coop_reconcile_departures();
		CHECK(!player_storage[1].quit_out_of_game && !unit_killed[11], "a seated slot is left alone");
	}
	else if (!strcmp(name, "already-quit"))
	{
		/* saved after he left, his body still there */
		seat(0, 0, 0);
		seat(2, 0, 2);
		player_storage[1].quit_out_of_game = TRUE;
		player_storage[1].quit_out_of_game_time = 100;
		coop_reconcile_departures();
		CHECK(player_storage[1].quit_out_of_game_time == 100 && !unit_killed[11], "one who had quit is not quit twice");
	}
	else if (!strcmp(name, "no-seats"))
	{
		coop_reconcile_departures();
		CHECK(!player_storage[0].quit_out_of_game && !player_storage[1].quit_out_of_game &&
			!player_storage[2].quit_out_of_game, "with no seat at all nobody quits");
		CHECK(!unit_killed[10] && !unit_killed[11] && !unit_killed[12], "and no unit is killed");
	}
	else
	{
		fprintf(stderr, "unknown case '%s'\n", name);
		return 3;
	}
	return 0;
}
