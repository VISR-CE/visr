/* The death camera's choice of a player to watch (dead_camera.c), over a
player array that halts on a handle whose datum is gone, as the game's
datum_get does. No maps, renderer or network. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int boolean;
typedef unsigned short word;
#define NONE (-1)
#define TRUE 1
#define FALSE 0

enum { PLAYER_SLOTS = 4 };

struct player_datum { short identifier; long unit_index, team_index; };
struct data_array { struct player_datum players[PLAYER_SLOTS]; short next_identifier; };
struct data_iterator { struct data_array *data; short next; long datum_index; };

static struct data_array player_data_storage = { { { 0 } }, (short)0x8001 };
static struct data_array *player_data = &player_data_storage;

static long handle(short slot)
{
	return (long)((unsigned long)(word)player_data->players[slot].identifier << 16 | (word)slot);
}

static struct player_datum *player_try_and_get(long index)
{
	short slot = (short)index, identifier = (short)(index >> 16);

	return slot >= 0 && slot < PLAYER_SLOTS && identifier && player_data->players[slot].identifier == identifier ?
		&player_data->players[slot] : NULL;
}

static struct player_datum *player_get(long index)
{
	struct player_datum *player = player_try_and_get(index);

	if (!player)
	{
		fprintf(stderr, "halt: players index #%d (0x%lx) is unused or changed\n", (short)index, (unsigned long)index);
		exit(2);
	}
	return player;
}

static void data_iterator_new(struct data_iterator *iterator, struct data_array *data)
{
	iterator->data = data;
	iterator->next = 0;
	iterator->datum_index = NONE;
}

static void *data_iterator_next(struct data_iterator *iterator)
{
	while (iterator->next < PLAYER_SLOTS)
	{
		short slot = iterator->next++;

		if (iterator->data->players[slot].identifier)
		{
			iterator->datum_index = handle(slot);
			return &iterator->data->players[slot];
		}
	}
	return NULL;
}

/* PRODUCTION_FUNCTIONS */

/* ---------- the game around it */

#define CHECK(condition, text) \
	do { if (!(condition)) { fprintf(stderr, "check failed (line %d): %s: %s\n", __LINE__, #condition, text); exit(1); } } while (0)

static long player_join(short slot, long unit_index)
{
	player_data->players[slot].identifier = player_data->next_identifier++;
	player_data->players[slot].unit_index = unit_index;
	player_data->players[slot].team_index = 0;
	return handle(slot);
}

/* the camera's switch (dead_camera_update): the next player, and his unit */
static long camera_switch(long self, long *current)
{
	long next = player_get_next_player_with_a_unit(self, *current, FALSE);

	*current = next;
	return next != NONE ? player_get(next)->unit_index : NONE;
}

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";
	long self = player_join(0, NONE), watched = player_join(1, 7), current = watched;

	CHECK(camera_switch(self, &current) == 7 && current == watched, "the dead player watches his teammate");
	if (!strcmp(name, "retaken"))
	{
		/* the watched player leaves and another is given his slot, with no
		unit yet; nobody else has one */
		player_data->players[1].identifier = 0;
		player_join(1, NONE);
		CHECK(camera_switch(self, &current) == NONE && current == NONE, "nobody to watch, and no halt");
		player_data->players[1].unit_index = 9;
		CHECK(camera_switch(self, &current) == 9 && current == handle(1), "the new player, once he has a unit");
	}
	else if (!strcmp(name, "gone"))
	{
		player_data->players[1].identifier = 0;
		CHECK(camera_switch(self, &current) == NONE && current == NONE, "nobody to watch, and no halt");
	}
	else if (!strcmp(name, "dead"))
	{
		/* the watched player dies and is still in the game: the camera keeps him */
		player_data->players[1].unit_index = NONE;
		CHECK(camera_switch(self, &current) == NONE && current == watched, "the camera stays on a player who is still there");
	}
	else if (!strcmp(name, "next"))
	{
		long third = player_join(2, 8);

		CHECK(camera_switch(self, &current) == 8 && current == third, "the next player with a unit");
		CHECK(camera_switch(self, &current) == 7 && current == watched, "and around again");
	}
	else
	{
		fprintf(stderr, "unknown case '%s'\n", name);
		return 3;
	}
	puts("ok");
	return 0;
}
