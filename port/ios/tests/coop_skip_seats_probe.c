/* The host's cutscene skip in network co-op (network_coop.c) against the
seats of the checkpoint it loads: the skip is offered only while every player
seated is in that checkpoint. With the game's own vote count and checkpoint
hook. No maps, renderer or network. */
#include <stdio.h>
#include <string.h>

typedef int boolean;
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define NUMBEROF(array) ((short)(sizeof(array) / sizeof((array)[0])))
#define DATUM_INDEX(identifier, slot) (((long)(identifier) << 16) | (slot))
#define error(priority, ...) ((void)0)
#define csmemcpy memcpy

enum
{
	HALO_PORT_MAXIMUM_NETWORK_MACHINES = 4,
	MAXIMUM_LOCAL_PLAYERS = 4,
	MAXIMUM_ATTACHMENTS = 2,
	SKIP_VOTE_HELD_TICKS = 30,
};

struct script_attachment { long object_index; };

static struct
{
	boolean offered, voted, requested, skip_save_written;
	short votes, voters;
	long cooldown_until;
	long client_heard_times[HALO_PORT_MAXIMUM_NETWORK_MACHINES];
	long client_vote_times[HALO_PORT_MAXIMUM_NETWORK_MACHINES];
} skip_vote;
static struct script_attachment host_attachments[MAXIMUM_ATTACHMENTS], checkpoint_attachments[MAXIMUM_ATTACHMENTS];
static short host_attachment_count, checkpoint_attachment_count = NONE;
static long checkpoint_seats[HALO_PORT_MAXIMUM_NETWORK_MACHINES][MAXIMUM_LOCAL_PLAYERS];
static boolean skip_withheld_logged;
static long machine_to_player_table[HALO_PORT_MAXIMUM_NETWORK_MACHINES][MAXIMUM_LOCAL_PLAYERS];
static long game_time = 9000;
static short skips;

static long *machine_get_player_list(short machine_index) { return machine_to_player_table[machine_index]; }
static long game_time_get(void) { return game_time; }
static boolean is_host = TRUE;
static boolean coop_host(void) { return is_host; }
static boolean cinematic_in_progress(void) { return TRUE; }
static boolean cinematic_can_be_skipped(void) { return TRUE; }
static boolean main_saving_map(void) { return FALSE; }
static long local_player_get_next(long local_player_index) { return local_player_index == NONE ? 0 : NONE; }
static void main_skip_cinematic(void) { skips++; }

/* the client machines: every machine but the host's with a seat taken */
static short distributed_client_machines(long *machine_indices, short maximum_count)
{
	short count = 0;
	short machine_index;

	for (machine_index = 1; machine_index < HALO_PORT_MAXIMUM_NETWORK_MACHINES && count < maximum_count; machine_index++)
	{
		if (machine_to_player_table[machine_index][0] != NONE)
			machine_indices[count++] = machine_index;
	}
	return count;
}

/* PRODUCTION_FUNCTIONS */

/* a tick of the host with everybody here pressing the skip button */
static void everybody_votes(void)
{
	short machine_index;

	game_time++;
	skip_vote.voted = TRUE;
	for (machine_index = 1; machine_index < HALO_PORT_MAXIMUM_NETWORK_MACHINES; machine_index++)
	{
		if (machine_to_player_table[machine_index][0] != NONE)
			skip_vote.client_heard_times[machine_index] = skip_vote.client_vote_times[machine_index] = game_time;
	}
	host_count_skip_votes();
}

#define CHECK(condition) do { if (!(condition)) { printf("%s: failed: %s\n", name, #condition); return 1; } } while (0)

int main(int argc, char **argv)
{
	const char *name = argc > 1 ? argv[1] : "";

	memset(machine_to_player_table, NONE, sizeof(machine_to_player_table));
	memset(checkpoint_seats, NONE, sizeof(checkpoint_seats));
	skip_vote_clear();
	machine_to_player_table[0][0] = DATUM_INDEX(1, 0);
	if (!strcmp(name, "everyone-saved"))
	{
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		network_coop_checkpoint_saved();
		everybody_votes();
		CHECK(skip_vote.offered && skips == 1);
	}
	else if (!strcmp(name, "joined-after-save"))
	{
		network_coop_checkpoint_saved();
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		everybody_votes();
		CHECK(!skip_vote.offered && !skip_vote.voted && !skip_vote.requested && skips == 0);
		/* (for as long as he stays) */
		everybody_votes();
		CHECK(!skip_vote.offered && skips == 0);
	}
	else if (!strcmp(name, "joiner-left"))
	{
		network_coop_checkpoint_saved();
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		everybody_votes();
		CHECK(skips == 0);
		machine_to_player_table[1][0] = NONE;
		everybody_votes();
		CHECK(skip_vote.offered && skips == 1);
	}
	else if (!strcmp(name, "left-after-save"))
	{
		/* (in the checkpoint and gone: the revert retires him, coop_reconcile_departures) */
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		network_coop_checkpoint_saved();
		machine_to_player_table[1][0] = NONE;
		everybody_votes();
		CHECK(skip_vote.offered && skips == 1);
	}
	else if (!strcmp(name, "slot-changed-hands"))
	{
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		network_coop_checkpoint_saved();
		machine_to_player_table[1][0] = DATUM_INDEX(3, 1);
		everybody_votes();
		CHECK(!skip_vote.offered && skips == 0);
	}
	else if (!strcmp(name, "second-controller-joined"))
	{
		network_coop_checkpoint_saved();
		machine_to_player_table[0][1] = DATUM_INDEX(2, 1);
		everybody_votes();
		CHECK(!skip_vote.offered && skips == 0);
	}
	else if (!strcmp(name, "saved-again"))
	{
		network_coop_checkpoint_saved();
		machine_to_player_table[1][0] = DATUM_INDEX(2, 1);
		everybody_votes();
		CHECK(skips == 0);
		network_coop_checkpoint_saved();
		everybody_votes();
		CHECK(skip_vote.offered && skips == 1);
	}
	else if (!strcmp(name, "client-notes-nothing"))
	{
		/* (only the host offers the skip) */
		is_host = FALSE;
		network_coop_checkpoint_saved();
		CHECK(checkpoint_seats[0][0] == NONE);
	}
	else
	{
		printf("unknown case %s\n", name);
		return 2;
	}
	return 0;
}
