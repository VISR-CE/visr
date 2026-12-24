/* The host's choice of a slot for a player added to a game in progress
(network_game_manager.c), in a game type, in network co-op and in the lobby.
No maps, renderer or network. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int boolean;
typedef unsigned char byte;
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define match_assert(file, line, condition) \
	do { if (!(condition)) { fprintf(stderr, "halt: %s\n", #condition); exit(2); } } while (0)
#define csmemcpy memcpy
#define network_event(text) ((void)0)

enum
{
	NETWORK_GAME_PLAYER_SLOTS = 4,
	MAXIMUM_NETWORK_MACHINE_COUNT = 4,
	MAXIMUM_LOCAL_PLAYERS = 4,
};

struct datum_header { short identifier; };
struct player_datum { short identifier; long unit_index; boolean quit_out_of_game; };
struct data_array { short maximum_count, size; boolean valid; void *data; };
struct network_player { char machine_index, controller_index, team_index, player_list_index; };
struct network_game { byte maximum_players; short player_count; struct network_player players[NETWORK_GAME_PLAYER_SLOTS]; };
struct network_game_server { boolean playing; };

static struct player_datum player_storage[NETWORK_GAME_PLAYER_SLOTS];
static struct data_array player_data_storage = { NETWORK_GAME_PLAYER_SLOTS, sizeof(struct player_datum), TRUE, player_storage };
static struct data_array *player_data = &player_data_storage;
static struct network_game_server server = { TRUE };
static boolean in_progress = TRUE, engine_running, coop_active;

static boolean game_in_progress(void) { return in_progress; }
static boolean game_engine_running(void) { return engine_running; }
static boolean network_coop_active(void) { return coop_active; }
static struct network_game_server *global_network_game_server_get(void) { return &server; }
static boolean network_game_server_playing(struct network_game_server *game_server) { return game_server->playing; }
static boolean network_player_is_valid(struct network_player *player)
{
	return VALID_INDEX(player->machine_index, MAXIMUM_NETWORK_MACHINE_COUNT) &&
		VALID_INDEX(player->controller_index, MAXIMUM_LOCAL_PLAYERS);
}

/* PRODUCTION_FUNCTIONS */

/* ---------- the game around them */

#define CHECK(condition, text) \
	do { if (!(condition)) { fprintf(stderr, "check failed (line %d): %s: %s\n", __LINE__, #condition, text); exit(1); } } while (0)

static struct network_game game;

/* the host adds a player and lets it choose the slot */
static long add(char machine_index, char controller_index)
{
	struct network_player player = { machine_index, controller_index, 0, NONE };

	return network_game_add_player(&game, &player) ? player.player_list_index : NONE;
}

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";
	boolean coop = !strcmp(name, "coop-unit-alive") || !strcmp(name, "coop-rejoin") || !strcmp(name, "coop-unit-gone");
	short slot;

	engine_running = !coop && strcmp(name, "lobby");
	coop_active = coop;
	memset(game.players, NONE, sizeof(game.players));
	game.maximum_players = NETWORK_GAME_PLAYER_SLOTS;
	/* two players in the game, slots 0 and 1, each with a unit */
	for (slot = 0; slot < 2; slot++)
	{
		CHECK(add(slot, 0) == slot, "the first players fill the first slots");
		player_storage[slot].identifier = (short)(0x8001 + slot);
		player_storage[slot].unit_index = 10 + slot;
	}
	/* the second leaves: the network game's slot is free at once, his datum
	stays, and his unit until his quit time */
	memset(&game.players[1], NONE, sizeof(game.players[1]));
	game.player_count--;

	if (!strcmp(name, "game-unit-alive") || !strcmp(name, "coop-unit-alive"))
	{
		CHECK(network_game_has_free_player_slot(&game), "the game has room");
		CHECK(add(2, 0) == 2, "another machine's player is not given the slot of a player whose unit lives");
	}
	else if (!strcmp(name, "coop-rejoin"))
	{
		CHECK(add(1, 0) == 2, "the same controller, back before its quit time, is not given its old slot either");
	}
	else if (!strcmp(name, "coop-unit-gone") || !strcmp(name, "game-unit-gone"))
	{
		player_storage[1].quit_out_of_game = TRUE;
		player_storage[1].unit_index = NONE;
		CHECK(add(2, 0) == 1, "the slot of a player who quit and has no unit is the next player's");
	}
	else if (!strcmp(name, "full"))
	{
		/* every other slot taken: no room until the quitter's unit is gone */
		CHECK(add(2, 0) == 2 && add(3, 0) == 3, "the free slots fill");
		player_storage[2].identifier = player_storage[3].identifier = (short)0x8009;
		CHECK(!network_game_has_free_player_slot(&game) && add(1, 1) == NONE, "a held slot is no room");
		player_storage[1].quit_out_of_game = TRUE;
		player_storage[1].unit_index = NONE;
		CHECK(network_game_has_free_player_slot(&game) && add(1, 1) == 1, "room once he is gone");
	}
	else if (!strcmp(name, "lobby"))
	{
		/* the lobby's scene has players of its own (no game type, no co-op game): they hold no slot */
		CHECK(add(2, 0) == 1, "the lobby's slots are the network game's alone");
	}
	else if (!strcmp(name, "between-games"))
	{
		/* a game type's map still loaded, the host back in the lobby: the last game's datums hold no slot */
		server.playing = FALSE;
		CHECK(add(2, 0) == 1, "the last game's players hold no slot");
	}
	else
	{
		fprintf(stderr, "unknown case '%s'\n", name);
		return 3;
	}
	puts("ok");
	return 0;
}
