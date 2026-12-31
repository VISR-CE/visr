/* The distributed netcode's wire front end, compiled from the real sources (distributed_wire_under_test.inc, made
   by tools/test_distributed_wire.py from port/linux/game/network_distributed.c, network_aim_assist.c and
   source/game/player_queues_new.c): the checkpoint epoch of network versions 42 and later, the batch split, the size
   check of each kind, the unit state and relayed action readers, the players' inputs, predictions and relayed
   actions, the stream-only and host-only rules.

   Every message is handed over in a heap block of exactly its size, and every stand-in handler reads exactly the
   bytes the real handler is entitled to (count entries of the kind's entry size), so the sanitizers fault on any
   byte read past a message. The entry sizes of the kinds whose handlers are not compiled here are stand-ins
   (STAND_IN_ENTRY_SIZE): this checks the front end's arithmetic for them, not those handlers.

   Usage: distributed_wire_probe [--faults NAME,...] fuzz SEED MESSAGES | ticks | tick-recovers | tick-range-host | tick-range-client
   (the faults: tools/test_distributed_wire.py's negative controls, in the build that has them behind switches) */

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* the game's types are those of a 32-bit build */
typedef unsigned char byte;
typedef unsigned short word;
typedef unsigned char boolean;
typedef float real;
#define long int

#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define _pi 3.14159265358979323846f
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CEILING(n, ceiling) ((n) > (ceiling) ? (ceiling) : (n))
#define PIN(n, floor, ceiling) ((n) < (floor) ? (floor) : CEILING((n), (ceiling)))
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define csmemcpy memcpy
#define csmemset memset
/* (finite: not a NaN, not an infinity) */
#define valid_real(value) ((value) - (value) == 0.0f)
#define DATUM_INDEX_NEW(absolute_index, salt) ((absolute_index) | ((salt) << 16))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)

typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real i, j; } real_vector2d;
typedef struct { real yaw, pitch; } real_euler_angles2d;

#include "distributed_wire_config.inc"
#include "bungie_net/common/message_header.h"
#include "halo_network_version.h"

enum
{
	TICKS_PER_SECOND = 30,
	MAXIMUM_TRACKED_PLAYERS = HALO_PORT_MAXIMUM_NETWORK_PLAYERS,
	MAXIMUM_NUMBER_OF_PLAYERS = HALO_PORT_MAXIMUM_NETWORK_PLAYERS,
	NO_PLAYER = 0xFF,
	MAXIMUM_SENDERS = HALO_PORT_MAXIMUM_NETWORK_MACHINES + 1,
	HOST_SENDER = HALO_PORT_MAXIMUM_NETWORK_MACHINES,
	MAXIMUM_STATISTICS_PER_MESSAGE = 8,
	_game_connection_local = 0,
	_game_connection_network_client,
	_game_connection_network_server,
	/* the entry size of a kind whose handler is not compiled here */
	STAND_IN_ENTRY_SIZE = 24,
	_error_log = 2,
};

#define DISTRIBUTED_UNIT_SCALE 32767.0f

/* a case's check: its line, and status 1 */
#define CHECK(condition) \
	do { if (!(condition)) { printf("line %d: CHECK(%s) failed\n", __LINE__, #condition); exit(1); } } while (0)

/* (the real one is larger: its size is not what is under test) */
struct game_statistics { byte opaque[0x30]; };
struct player_datum { short identifier; short local_player_index; long unit_index; struct game_statistics statistics; };

/* ---------- the stand-ins' state, set by the driver */

/* the faults that are on (PROBE_FAULT_ bits, distributed_wire_config.inc) */
static unsigned probe_faults __attribute__((unused)); /* read by the switched build only */

static long fake_connection = _game_connection_network_client;
static unsigned fake_host_version = HALO_PORT_NETWORK_VERSION;
static boolean fake_unreliable;
static long fake_time = 1000;
static volatile unsigned long touched;
static unsigned long handled[256];
static byte fake_type;

static long game_connection(void) { return fake_connection; }
static boolean game_in_progress(void) { return TRUE; }
static boolean main_menu_is_active(void) { return FALSE; }
static unsigned network_game_host_version(void) { return fake_host_version; }
static boolean network_connection_last_read_was_unreliable(void) { return fake_unreliable; }
static long game_time_get(void) { return fake_time; }

void build_message_header(word *msg, word length, byte type, byte flags)
{
	*msg = (word)((length << 4) | ((type & 3) << 2) | (flags & MESSAGE_FLAG_BITS_MASK));
}

/* reads the bytes a handler is entitled to */
static void touch(void const *data, long size)
{
	byte const *bytes = (byte const *)data;
	long index;

	for (index = 0; index < size; index++)
		touched += bytes[index];
	handled[fake_type]++;
}

/* ---------- stand-ins for what the code under test calls */

static struct player_datum fake_players[16];

static struct player_datum *distributed_player(short player_index)
{
	return player_index >= 0 && player_index < 16 ? &fake_players[player_index] : NULL;
}
static long distributed_player_from_byte(byte player_index)
{
	return player_index != NO_PLAYER && distributed_player(player_index) ? DATUM_INDEX_NEW(player_index, 1) : NONE;
}
static boolean distributed_player_is_local(long player_index) { return player_index != NONE && (player_index & 1); }
static boolean distributed_machine_has_player(long machine_index, short player_index)
{
	return machine_index >= 0 && player_index >= 0 && player_index / 4 == machine_index;
}
static boolean network_coop_active(void) { return FALSE; }
static void network_coop_note_player_structure_bsp(short player_index, short structure_bsp_index)
{
	(void)player_index; (void)structure_bsp_index;
}
static void network_coop_note_player_friendly_fire(long player_index, boolean friendly_fire)
{
	(void)player_index; (void)friendly_fire;
}
/* (an input taken: update_server_handle_distributed_input asks only then) */
static unsigned long inputs_taken;
static boolean game_time_initialized(void) { inputs_taken++; return TRUE; }
static void distributed_count_prediction_rejected(void) {}
static void distributed_count_resync(void) {}
static void distributed_note_client_clock(long machine_index, long tick) { (void)machine_index; (void)tick; }
static boolean distributed_machine_clock_fast(long machine_index) { (void)machine_index; return FALSE; }
static boolean distributed_machine_loaded(long machine_index) { return (machine_index & 1) != 0; }
static void distributed_restore_checkpoint(void) {}
static void network_coop_client_checkpoint(void) {}
static void distributed_reset_checkpoint_state(boolean new_game) { (void)new_game; }
static void network_damage_new_game(void) {}
static void network_aim_assist_send_policy(long machine_index) { (void)machine_index; }
static void distributed_send_shield_policy(long machine_index) { (void)machine_index; }
static void network_objects_client_asked(long machine_index, boolean again) { (void)machine_index; (void)again; }
static void distributed_send_all_statistics(long machine_index) { (void)machine_index; }
static void distributed_send_game_state(long machine_index) { (void)machine_index; }
static void network_objects_handle_synchronized(void) {}
static void console_notice(char const *format, ...) { (void)format; }
static void error(long priority, char const *format, ...) { (void)priority; (void)format; }
static void network_player_show_pickup(long player_index, short kind, long definition_index, short count)
{
	(void)player_index; (void)kind; (void)definition_index; (void)count;
}
static void p2p_discord_sanitize(char *destination, int size, const char *source, int name)
{
	(void)name;
	/* (the caller ends its copy of the wire's text: read to that end) */
	snprintf(destination, (size_t)size, "%s", source);
}
static void distributed_handle_unit_state(void const *state) { touch(state, 4); }

/* map sharing's kinds go to map_share.c, which another probe covers */
static boolean map_share_handles_message(word const *message, word size)
{
	return size >= 8 && ((byte const *)message)[2] >= 83 && ((byte const *)message)[2] <= 86;
}
static void map_share_handle_message(long machine_index, word const *message, word size, boolean reliable)
{
	(void)machine_index; (void)reliable;
	touch(message, size);
}

/* a kind's entries: the size the front end is told, and a handler that reads
count of them */
#define ENTRY_SIZE(name) static word name(void) { return STAND_IN_ENTRY_SIZE; }
#define ENTRIES(name) static void name(void const *entries, short count) { touch(entries, count * STAND_IN_ENTRY_SIZE); }
#define ONE_ENTRY(name) static void name(void const *entries) { touch(entries, STAND_IN_ENTRY_SIZE); }

ENTRY_SIZE(network_actors_entry_size)
ENTRY_SIZE(network_coop_presentation_entry_size)
ENTRY_SIZE(network_coop_event_entry_size)
ENTRY_SIZE(network_coop_skip_vote_entry_size)
ENTRY_SIZE(network_coop_device_group_entry_size)
ENTRY_SIZE(network_coop_object_names_entry_size)
ENTRY_SIZE(network_coop_object_transform_entry_size)
ENTRY_SIZE(network_actors_damage_entry_size)
ENTRY_SIZE(network_coop_object_look_entry_size)
ENTRY_SIZE(network_objects_damage_animation_entry_size)
ENTRY_SIZE(network_coop_screen_effect_entry_size)
ENTRY_SIZE(network_coop_device_state_entry_size)
static word network_damage_entry_size(byte type) { (void)type; return STAND_IN_ENTRY_SIZE; }

ENTRIES(network_actors_handle_states)
ENTRIES(network_coop_handle_events)
ENTRIES(network_coop_handle_device_groups)
ENTRIES(network_coop_handle_object_transforms)
ENTRIES(network_actors_handle_damage)
ENTRIES(network_coop_handle_object_looks)
ENTRIES(network_objects_handle_damage_animations)
ENTRIES(network_coop_handle_screen_effect)
ENTRIES(network_coop_handle_device_states)
ENTRIES(network_objects_handle_inventories)
ENTRIES(network_objects_handle_changes)
ENTRIES(network_objects_handle_states)
ENTRIES(network_damage_handle_events)
ONE_ENTRY(network_coop_handle_object_names)
static void network_coop_handle_presentation(void const *entries, long host_time)
{
	(void)host_time;
	touch(entries, STAND_IN_ENTRY_SIZE);
}
static void network_coop_handle_skip_vote(long machine_index, void const *entries)
{
	(void)machine_index;
	touch(entries, STAND_IN_ENTRY_SIZE);
}
static void network_damage_handle_reports(long machine_index, void const *entries, short count)
{
	(void)machine_index;
	touch(entries, count * STAND_IN_ENTRY_SIZE);
}
static void network_objects_handle_vehicle_prediction(long machine_index, void const *entries, short count)
{
	(void)machine_index;
	touch(entries, count * STAND_IN_ENTRY_SIZE);
}
static void game_engine_read_network_state(byte const *buffer, long size) { touch(buffer, size); }

#include "distributed_wire_under_test.inc"

static word network_objects_entry_size(byte type)
{
	switch (type)
	{
	case _distributed_message_object_changes:
	case _distributed_message_object_states:
	case _distributed_message_vehicle_prediction:
	case _distributed_message_inventories: return STAND_IN_ENTRY_SIZE;
	}
	return 0;
}
static void distributed_handle_structure_bsp(struct distributed_structure_bsp const *entry) { touch(entry, sizeof(*entry)); }
/* ---------- the driver */

static uint64_t random_state;

static uint32_t random_next(void)
{
	random_state ^= random_state << 13;
	random_state ^= random_state >> 7;
	random_state ^= random_state << 17;
	return (uint32_t)(random_state >> 16);
}
static uint32_t random_below(uint32_t bound) { return bound ? random_next() % bound : 0; }

static byte const kinds[] = {
	1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75,
	76, 77, 78, 80, 82, 83, 86, 90, 91, 92, 95, 96, 97, 0, 255,
};

/* a message of a kind, well formed more often than not: its header, then
count entries of a size near the kind's; returns its size */
static word make_message(byte *out, word capacity, boolean with_epoch, unsigned int epoch, int depth)
{
	byte type = random_below(8) ? kinds[random_below(sizeof(kinds))] : (byte)random_next();
	byte count = random_below(4) ? (byte)random_below(6) : (byte)random_next();
	word offset = 8;
	long game_time = random_below(60) ? fake_time + (long)random_below(6) - 2 : (long)random_next();
	word body;

	out[2] = type;
	out[3] = count;
	memcpy(out + 4, &game_time, 4);
	if (with_epoch)
	{
		unsigned int value = random_below(6) ? epoch : random_next();

		memcpy(out + offset, &value, 4);
		offset += 4;
	}
	if (type == _distributed_message_batch && depth < 2)
	{
		int members = (int)random_below(5);

		while (members-- > 0 && offset + 2 + 64 < capacity)
		{
			byte member[512];
			word size = make_message(member, sizeof(member), with_epoch, epoch, depth + 1);
			word length = (word)(size - 2);

			if (random_below(12) == 0)
				length = (word)random_next();
			if (offset + 2 + size - 2 > capacity)
				break;
			memcpy(out + offset, &length, 2);
			memcpy(out + offset + 2, member + 2, size - 2);
			offset += (word)(2 + size - 2);
		}
		if (random_below(6) == 0 && offset + 1 < capacity)
			out[offset++] = (byte)random_next();
		build_message_header((word *)out, offset, 2, 0);
		return offset;
	}
	/* (the kinds read a field at a time: an update's number, then entries whose first byte is a player) */
	if ((type == _distributed_message_relayed_actions || type == _distributed_message_player_prediction ||
		type == _distributed_message_unit_states) && random_below(4))
	{
		word index;

		body = (word)(4 + count * (12 + random_below(60)));
		if (offset + body > capacity)
			body = (word)(capacity - offset);
		for (index = 0; index < body; index++)
			out[offset + index] = random_below(3) ? (byte)random_below(4) : (byte)random_next();
		if (type == _distributed_message_relayed_actions && body >= 4)
			memcpy(out + offset, &game_time, 4);
		offset += body;
		build_message_header((word *)out, offset, 2, 0);
		return offset;
	}
	if (type == _distributed_message_player_inputs && random_below(4))
	{
		byte entries = (byte)(random_below(6) ? count % 5 : count);
		byte entry;

		out[3] = entries;
		for (entry = 0; entry < entries && offset + sizeof(struct distributed_player_input) <= capacity; entry++)
		{
			struct distributed_player_input input;
			word index;

			for (index = 0; index < sizeof(input); index++)
				((byte *)&input)[index] = random_below(3) ? 0 : (byte)random_next();
			input.player_index = random_below(8) ? (byte)random_below(16) : (byte)random_next();
			input.tick = random_below(12) ? game_time : (long)random_next();
			if (random_below(4))
			{
				memset(&input.action, 0, sizeof(input.action));
				input.action.desired_weapon_index = (short)(random_below(6) - 1);
				input.action.desired_grenade_index = (short)(random_below(4) - 1);
			}
			memcpy(out + offset, &input, sizeof(input));
			offset += (word)sizeof(input);
		}
		build_message_header((word *)out, offset, 2, 0);
		return offset;
	}
	switch (random_below(5))
	{
	case 0: body = (word)(count * STAND_IN_ENTRY_SIZE); break;
	case 1: body = (word)(count * random_below(80)); break;
	case 2: body = (word)random_below(64); break;
	case 3: body = (word)(count * STAND_IN_ENTRY_SIZE + random_below(8) - 4); break;
	default: body = (word)random_below(capacity); break;
	}
	if (offset + body > capacity)
		body = (word)(capacity - offset);
	{
		word index;

		for (index = 0; index < body; index++)
			out[offset + index] = random_below(3) ? (byte)random_below(4) : (byte)random_next();
	}
	offset += body;
	build_message_header((word *)out, offset, random_below(20) ? 2 : (byte)random_below(4), 0);
	return offset;
}

static void deliver(byte const *bytes, word size)
{
	/* (exactly its size: a byte read past it faults) */
	byte *block = malloc(size ? size : 1);
	long machine_index = fake_connection == _game_connection_network_server ?
		(random_below(10) ? (long)random_below(4) : (long)random_next()) : NONE;

	memcpy(block, bytes, size);
	fake_type = size > 2 ? block[2] : 0;
	/* (the callers hand over a machine of the game, or NONE) */
	if (machine_index != NONE && (machine_index < 0 || machine_index >= HALO_PORT_MAXIMUM_NETWORK_MACHINES))
		machine_index = 0;
	/* (the host asks whose a datagram is before it takes it: network_server_manager.c) */
	if (fake_connection == _game_connection_network_server && fake_unreliable)
	{
		long game_time = 0;

		touched += (unsigned long)network_distributed_input_player((word const *)block, size, &game_time);
	}
	if (fake_connection == _game_connection_network_server && !fake_unreliable)
		network_distributed_handle_stream_message(machine_index, (word const *)block, size);
	else
		network_distributed_handle_message(machine_index, (word const *)block, size);
	free(block);
}

/* a player's ticks far from one another, as two messages: each takes the buttons of the ticks that came with it and
no more (the first its own tick's, the second all the message has) */
static int tick_range(boolean host)
{
	int step;
	unsigned long taken;

	fake_connection = host ? _game_connection_network_server : _game_connection_network_client;
	fake_host_version = HALO_PORT_NETWORK_VERSION;
	fake_unreliable = TRUE;
	for (step = 0; step < 2; step++)
	{
		byte message[64];
		word size = 8;
		long tick = step ? 0x7FFF : (long)0x80000000;
		long game_time = fake_time + step;
		byte *block;

		memset(message, 0, sizeof(message));
		message[2] = host ? _distributed_message_player_inputs : _distributed_message_relayed_actions;
		message[3] = 1;
		memcpy(message + 4, &game_time, 4);
		if (host)
		{
			struct distributed_player_input input;
			short history;

			memset(&input, 0, sizeof(input));
			/* (the stand-ins' machine 1 is loaded and has player 4) */
			input.player_index = 4;
			input.tick = tick;
			input.host_time = NONE;
			for (history = 0; history < DISTRIBUTED_INPUT_HISTORY; history++)
				input.control_flags[history] = (unsigned short)(1 << (step * DISTRIBUTED_INPUT_HISTORY + history));
			memcpy(message + size, &input, sizeof(input));
			size += (word)sizeof(input);
		}
		else
		{
			/* the update, then a player's action: 14 bytes, its buttons last, the earlier ticks' the same */
			memcpy(message + size, &tick, 4);
			message[size + 4 + 12] = (byte)(1 << step);
			size += 4 + 14;
		}
		build_message_header((word *)message, size, 2, 0);
		block = malloc(size);
		memcpy(block, message, size);
		network_distributed_handle_message(host ? 1 : NONE, (word const *)block, size);
		free(block);
	}
	taken = host ? update_server_pending_control_flags[4] : update_client_relayed_actions[0].pending_control_flags;
	printf("buttons taken: 0x%x\n", taken);
	CHECK(taken == (host ? 0xF1ul : 0x3ul));
	CHECK(host ? update_server_distributed_inputs[4].tick == 0x7FFF :
		update_client_relayed_actions[0].update_number == 0x7FFF);
	return 0;
}

/* what distributed_add_new_ticks is to do, in arithmetic that cannot wrap: the first tick's own buttons, then those
of the ticks since the last, no more than came; one half a minute or more behind the last starts again as the first */
static boolean reference_add_new_ticks(boolean *valid, long *last, long tick, unsigned short const *control_flags,
	short count, unsigned long *pending)
{
	int64_t since = (int64_t)tick - (int64_t)*last;
	short index;

	if (*valid && since <= 0 && since > -30 * 30)
		return FALSE;
	if (*valid && since <= 0)
		*valid = FALSE;
	if (!*valid)
		count = 1;
	else if (since < count)
		count = (short)since;
	for (index = 0; index < count; index++)
		*pending |= control_flags[index];
	*valid = TRUE;
	*last = tick;
	return TRUE;
}

/* play as it goes: a player who joins at any tick of a game however long, ticks lost, late, twice and out of order,
a machine stalled for minutes; and ticks as far apart as a long holds. The buttons taken are the reference's, and
never past the words that came (they are handed over in a block of exactly their size) */
static int ticks(void)
{
	unsigned long sequences;

	random_state = 0x9E3779B97F4A7C15ull;
	for (sequences = 0; sequences < 20000; sequences++)
	{
		boolean valid = FALSE, reference_valid = FALSE, wild = random_below(4) == 0;
		long last = 0, reference_last = 0;
		long tick = wild ? (long)random_next() : (long)random_below(random_below(3) ? 100000 : 0x7FFE0000);
		int step;

		for (step = 0; step < 60; step++)
		{
			short count = DISTRIBUTED_INPUT_HISTORY;
			unsigned short *control_flags = malloc(count * sizeof(*control_flags));
			unsigned long pending = 0, reference_pending = 0;
			boolean taken, reference_taken;
			short index;

			for (index = 0; index < count; index++)
				control_flags[index] = (unsigned short)(1 << random_below(16));
			taken = distributed_add_new_ticks(&valid, &last, tick, control_flags, count, &pending);
			reference_taken = reference_add_new_ticks(&reference_valid, &reference_last, tick, control_flags, count,
				&reference_pending);
			free(control_flags);
			CHECK(taken == reference_taken && valid == reference_valid && last == reference_last &&
				pending == reference_pending);
			if (wild && random_below(3) == 0)
				tick = (long)random_next();
			else switch (random_below(12))
			{
			case 0: tick += 2 + (long)random_below(8); break; /* lost */
			case 1: tick -= (long)random_below(6); break; /* late, or twice */
			case 2: tick += (long)random_below(3) ? 0 : 30 * 60 * (long)random_below(10); break; /* stalled */
			default: tick += 1; break;
			}
			if (!wild && tick < 0)
				tick = 0x7FFFFFFF;
		}
	}
	printf("%u sequences as the reference\n", sequences);
	return 0;
}

/* a first tick near the largest a long holds: the player's real ticks after it are taken all the same, and one that
is late or comes twice still is not */
static int tick_recovers(void)
{
	static struct { long tick; boolean taken; } const steps[] =
	{
		{ 0x7FFFFFFF, TRUE }, { 0x7FFFFFFF, FALSE }, { 100, TRUE }, { 100, FALSE }, { 101, TRUE }, { 99, FALSE },
		{ 2000, TRUE }, { 2000 - 899, FALSE }, { 2001, TRUE },
	};
	unsigned short const control_flags[DISTRIBUTED_INPUT_HISTORY] = { 1, 2, 4, 8 };
	boolean valid = FALSE;
	long last = 0;
	int step;

	for (step = 0; step < (int)NUMBEROF(steps); step++)
	{
		unsigned long pending = 0;
		boolean taken = distributed_add_new_ticks(&valid, &last, steps[step].tick, control_flags,
			DISTRIBUTED_INPUT_HISTORY, &pending);

		CHECK(taken == steps[step].taken && (pending != 0) == taken);
	}
	/* (started again: the first tick's own buttons, none from before it) */
	{
		unsigned long pending = 0;

		last = 0x7FFFFFF0;
		CHECK(distributed_add_new_ticks(&valid, &last, 5, control_flags, DISTRIBUTED_INPUT_HISTORY, &pending));
		CHECK(pending == 1 && last == 5 && valid);
	}
	return 0;
}

static int fuzz(unsigned long seed, unsigned long count)
{
	unsigned long messages = 0, relayed_taken = 0;
	int index;

	random_state = seed * 0x9E3779B97F4A7C15ull + 1;
	while (messages < count)
	{
		{
			byte message[0x1000];
			word size;
			boolean with_epoch;

			fake_connection = random_below(2) ? _game_connection_network_client : _game_connection_network_server;
			fake_host_version = random_below(2) ? HALO_PORT_NETWORK_VERSION : HALO_NETWORK_VERSION_MCC;
			fake_unreliable = (boolean)random_below(2);
			fake_time += (long)random_below(3);
			with_epoch = halo_network_version_has_checkpoint_epoch(fake_host_version) ? random_below(10) != 0 :
				random_below(10) == 0;
			/* (a new game) */
			if (random_below(3000) == 0)
			{
				int sender, kind;

				for (sender = 0; sender < MAXIMUM_SENDERS; sender++)
					for (kind = 0; kind < NUMBER_OF_DISTRIBUTED_MESSAGES; kind++)
						distributed_received_times[sender][kind] = NONE;
				for (kind = 0; kind < MAXIMUM_NUMBER_OF_PLAYERS; kind++)
					update_client_relayed_actions[kind].valid = update_server_distributed_inputs[kind].valid = FALSE;
			}
			if (random_below(50) == 0)
			{
				distributed_checkpoint_epoch = random_below(3);
				distributed_checkpoint_synchronized = (boolean)random_below(2);
				distributed_stamp_latest = NONE;
			}
			size = make_message(message, (word)(random_below(4) ? 1200 : MAXIMUM_MESSAGE_SIZE), with_epoch,
				distributed_checkpoint_epoch ? distributed_checkpoint_epoch : 1, 0);
			/* (cut short, or a few bytes changed) */
			if (random_below(5) == 0 && size > 3)
			{
				size = (word)(3 + random_below(size - 3));
				build_message_header((word *)message, size, 2, 0);
			}
			if (random_below(4) == 0)
			{
				int flips = 1 + (int)random_below(4);

				while (flips-- > 0)
					message[2 + random_below(size > 2 ? size - 2 : 1)] ^= (byte)(1 << random_below(8));
			}
			/* (the callers take no message shorter than its header and a byte) */
			if (size < 3)
				continue;
			deliver(message, size);
			messages++;
			for (index = 0; index < MAXIMUM_NUMBER_OF_PLAYERS; index++)
			{
				relayed_taken += update_client_relayed_actions[index].pending_control_flags != 0;
				update_client_relayed_actions[index].pending_control_flags = 0;
			}
		}
	}
	{
		int reached = 0;
		int predicted = 0;
		unsigned long relayed = relayed_taken;

		for (index = 0; index < 256; index++)
			reached += handled[index] != 0;

		for (index = 0; index < MAXIMUM_TRACKED_PLAYERS; index++)
			predicted += distributed_predictions[index].valid;
		printf("%u messages, %u taken by the front end, %d kinds reached a handler, %d players' predictions and "
			"%u relayed actions and %u inputs taken\n", messages, (unsigned long)distributed_statistics.received,
			reached, predicted, relayed, inputs_taken);
		/* (a run that reaches no handler has tested nothing) */
		CHECK(distributed_statistics.received >= messages / 200 && reached >= 20 && predicted >= 8 && relayed >= 100 &&
			inputs_taken >= 100);
	}
	return 0;
}

int main(int argc, char **argv)
{
	int index;

	for (index = 0; index < 16; index++)
		fake_players[index].identifier = 1;
	for (index = 0; index < HALO_PORT_MAXIMUM_NETWORK_MACHINES; index++)
		distributed_client_clocks[index].window_tick = NONE;
	update_server_globals.initialized = TRUE;
	if (argc > 2 && !strcmp(argv[1], "--faults"))
	{
		static struct { char const *name; unsigned bit; } const faults[] = { PROBE_FAULTS };
		char *name;

		for (name = strtok(argv[2], ","); name; name = strtok(NULL, ","))
		{
			unsigned found = 0;

			for (index = 0; index < (int)NUMBEROF(faults); index++)
				found |= strcmp(faults[index].name, name) ? 0 : faults[index].bit;
			CHECK(found);
			probe_faults |= found;
		}
		argv += 2;
		argc -= 2;
	}
	if (argc == 4 && !strcmp(argv[1], "fuzz"))
		return fuzz(strtoul(argv[2], NULL, 0), strtoul(argv[3], NULL, 0));
	if (argc == 2 && !strcmp(argv[1], "ticks"))
		return ticks();
	if (argc == 2 && !strcmp(argv[1], "tick-recovers"))
		return tick_recovers();
	if (argc == 2 && !strcmp(argv[1], "tick-range-host"))
		return tick_range(TRUE);
	if (argc == 2 && !strcmp(argv[1], "tick-range-client"))
		return tick_range(FALSE);
	fprintf(stderr, "usage: distributed_wire_probe [--faults NAME,...] fuzz SEED MESSAGES | ticks | tick-recovers | tick-range-host | tick-range-client\n");
	return 2;
}
