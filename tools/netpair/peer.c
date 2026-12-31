/*
PEER.C

One machine of a netpair run: the real distributed-netcode functions (real_*.inc, taken from the sources by build.py) over a small fake world. The library is loaded twice, once as the host and once as a client, so each has its
own copy of every static, as two processes would.

What is real (build.py, FUNCTIONS): message framing, batching, the checkpoint epoch, the stale filter and the dispatch
(network_distributed.c); the host's object diff, revert, whole-world send, object states and inventories, and the
client's create, delete, state and inventory handlers (network_objects.c); the AI unit table on both sides
(network_actors.c); the co-op revert sequence and its roster guards (network_coop.c, main.c, players.c).

What is a stand-in, here: the world (objects, units, weapons, players, tags), the game clock, the AI (a unit that
walks forward), distance culling (every object is near every client), and the handlers of message kinds a scenario
does not use (dropped). Each stand-in says so where it is defined.
*/

#include <math.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "peer_build.h"

/* (the game's ILP32 long: the wire structures keep their sizes) */
#define long int

typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;

#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define _pi 3.14159265358979323846f
#define FLAG(bit) (1u << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((flags) = (value) ? ((flags) | FLAG(bit)) : ((flags) & ~FLAG(bit)))
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define VALID_FLAGS(flags, count) (((flags) & ~(FLAG(count) - 1)) == 0)
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define NUMBEROF(array) ((long)(sizeof(array) / sizeof((array)[0])))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define DATUM_INDEX_TO_IDENTIFIER(index) ((short)((index) >> 16))
#define DATUM_INDEX_NEW(absolute_index, identifier) (((long)(identifier) << 16) | (absolute_index))
#define csmemset memset
#define csmemcpy memcpy
#define csmemmove memmove
#define csmemcmp memcmp
#define match_assert(file, line, condition) ((void)0)
#define profile_scope(section, code) code
#define MAIN_CPU_PHASE(a, b) ((void)0)
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])

typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real i, j; } real_vector2d;
typedef struct { real red, green, blue; } real_rgb_color;

/* ---------- capacities (small: the tables are scanned every tick) */

enum
{
	HALO_PORT_MAXIMUM_NETWORK_MACHINES = 4,
	MAXIMUM_NETWORK_MACHINE_COUNT = HALO_PORT_MAXIMUM_NETWORK_MACHINES,
	HALO_PORT_MAXIMUM_NETWORK_PLAYERS = 16,
	HALO_PORT_MAXIMUM_OBJECTS_PER_MAP = 256,
	MAXIMUM_OBJECTS_PER_MAP = HALO_PORT_MAXIMUM_OBJECTS_PER_MAP,
	HALO_PORT_MAXIMUM_ACTORS = 32,
	MAXIMUM_LOCAL_PLAYERS = 4,
	TICKS_PER_SECOND = 30,
	DATAGRAM_MAXIMUM_SIZE = 1200, /* network_connection.h */
	MAXIMUM_WEAPONS_PER_UNIT = 4,
	MAXIMUM_ATTACKERS_PER_UNIT = 4,
	MAXIMUM_NUMBER_OF_LOCAL_PLAYERS = MAXIMUM_LOCAL_PLAYERS,
	NETWORK_GAME_PLAYER_SLOTS = HALO_PORT_MAXIMUM_NETWORK_PLAYERS,
	NUMBER_OF_UNIT_GRENADE_TYPES = 2,
	NUMBER_OF_OBJECT_CHANGE_COLORS = 4,
	NUMBER_OF_PLAYER_POWERUPS = 2,
	NUMBER_OF_UNIT_DAMAGE_ANIMATIONS = 3,
	MAXIMUM_REGIONS_PER_OBJECT = 8,
};

/* ---------- the engine's names the real code reads (values are this file's own) */

enum { _game_connection_local, _game_connection_network_client, _game_connection_network_server };
enum { _error_silent, _error_log };
enum
{
	_object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_scenery,
	_object_mask_biped = 1 << _object_type_biped, _object_mask_vehicle = 1 << _object_type_vehicle,
	_object_mask_weapon = 1 << _object_type_weapon, _object_mask_equipment = 1 << _object_type_equipment,
	_object_mask_unit = _object_mask_biped | _object_mask_vehicle,
	_object_mask_item = _object_mask_weapon | _object_mask_equipment,
	_object_mask_all = 0xFFFF,
};
enum { _object_at_rest_bit, _object_connected_to_map_bit, _object_outside_of_map_bit, _object_garbage_bit,
	_object_hidden_bit };
enum { _object_dead_bit };
enum { _object_header_being_deleted_bit };
enum { _item_attached_to_unit_bit };
enum { _unit_actively_controlled_bit, _unit_controllable_bit, _unit_running_blindly_bit,
	_unit_active_camouflaged_bit, _unit_super_camouflaged_bit, _unit_integrated_light_on_bit };
enum { _unit_control_jump_bit, _unit_control_action_bit, _unit_control_weapon_reload_bit,
	_unit_control_throw_grenade_bit, _unit_control_swap_weapons_bit, _unit_control_weapon_primary_trigger_bit,
	NUMBER_OF_UNIT_CONTROL_FLAGS = 15 };
enum { NUMBER_OF_UNIT_ANIMATION_STATES = 20, NUMBER_OF_UNIT_AIMING_SPEEDS = 4 };
enum { STRUCTURE_BSP_INTERVAL_TICKS = 15 };
enum { _magazine_idle, _magazine_reloading };
enum { _player_action_result_none, _player_action_result_reload };
enum { game_engine_none, game_engine_ctf };
enum { OBJECT_DEFINITION_TAG = 1, BIPED_DEFINITION_TAG, VEHICLE_DEFINITION_TAG, WEAPON_DEFINITION_TAG,
	EQUIPMENT_DEFINITION_TAG, SOUND_DEFINITION_TAG };

/* ---------- the fake world's data */

struct weapon_magazine { short state; short rounds_total; short rounds_loaded; };

/* every object: the parts the real code reads of an object, a unit, an item and a weapon */
struct fake_datum
{
	long definition_index;
	struct
	{
		short type;
		unsigned long flags;
		unsigned long damage_flags;
		long parent_object_index, first_child_object_index, next_object_index;
		long owner_player_index;
		short owner_team_index;
		short variant_number;
		short name_index;
		short forced_shader_permutation_index;
		real_point3d position;
		real_vector3d forward, up, translational_velocity, angular_velocity;
		real_rgb_color base_change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
		real_rgb_color outgoing_change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
		byte region_permutations[MAXIMUM_REGIONS_PER_OBJECT];
	} object;
	struct { unsigned long flags; } item;
	struct
	{
		unsigned long flags;
		long player_index, actor_index, swarm_actor_index;
		struct { long player_index; } attackers[MAXIMUM_ATTACKERS_PER_UNIT];
		long weapon_object_indices[MAXIMUM_WEAPONS_PER_UNIT];
		short current_weapon_index, desired_weapon_index;
		char grenade_counts[NUMBER_OF_UNIT_GRENADE_TYPES];
		short parent_seat_index;
		long driver_object_index;
		real active_camouflage, run_blindly_angle;
		short persistent_control_timer;
		unsigned long control_flags, persistent_control_flags;
		real primary_trigger;
		real_vector3d throttle;
	} unit;
	struct
	{
		struct weapon_magazine magazines[2];
		real age;
		long game_time_last_fired;
	} weapon;
	/* this file's own: how the unit died here, and the body and shields the host last sent */
	struct
	{
		boolean ai, dies;
		short silent_kills, blow_kills;
		long died_at;
		real body_vitality, shield_vitality;
		long walked_ticks;
	} fake;
};
#define object_datum fake_datum
#define unit_datum fake_datum
#define biped_datum fake_datum
#define item_datum fake_datum
#define weapon_datum fake_datum

struct datum_header { short identifier; };
struct object_header_datum { short identifier; byte flags; byte type; struct fake_datum *datum; };
struct data_array { byte *data; long size; long maximum_count; long actual_count; short next_identifier; boolean valid;
	short first_free_absolute_index, count; };
struct data_iterator { struct data_array *array; long cursor; long datum_index; };
struct object_iterator { long cursor; unsigned long mask; long index; };

struct game_statistics { long kills; };
#define PROFILE_SECTION(section, name)

/* (players.h) */
struct network_player
{
	wchar_t name[12];
	short primary_color_index, icon_index;
	char machine_index, controller_index, team_index, player_list_index;
};
struct players_globals
{
	long local_players[MAXIMUM_LOCAL_PLAYERS];
	short local_player_count;
	boolean all_dead;
};

struct player_datum
{
	short identifier;
	short local_player_index;
	long unit_index;
	boolean quit_out_of_game;
	long quit_out_of_game_time;
	long action_object_index;
	short action_result;
	struct network_player network_player_data;
	wchar_t name[12];
	long dead_unit_index, squad_index, cluster_index, aim_assist_unit_index, team_index;
	real speed_multiplier;
	struct game_statistics statistics;
};

struct unit_control_data
{
	char animation_state, aiming_speed;
	word control_flags;
	short weapon_index, grenade_index, zoom_level;
	real_vector3d throttle;
	real primary_trigger;
	real_vector3d facing_vector, aiming_vector, looking_vector;
};
struct damage_network_state { boolean shield_depleted, shield_charging, shield_over_charging; real body_vitality,
	shield_vitality; };
struct object_placement_data
{
	long definition_index;
	long owner_player_index;
	short owner_team_index, variant_number;
	real_point3d position;
	real_vector3d forward, up, translational_velocity, angular_velocity;
	real_rgb_color change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
};
struct tag_block { long count; void *address; };
struct weapon_magazine_definition { short rounds_total_initial, rounds_total_maximum, rounds_loaded_maximum; };
struct object_definition { struct { short type; struct { long index; } model; } object; };
struct weapon_definition { struct { unsigned long flags; struct tag_block magazines; } weapon; };
struct model_region { struct tag_block permutations; };
struct model { struct tag_block regions; };
struct game_variant { short game_engine_index; };
struct animation;

/* the world a checkpoint saves and a revert restores: the objects, the players and the clock, as the game state
does; nothing of the netcode's own tables, the machine table or the roster */
static struct world
{
	struct object_header_datum headers[HALO_PORT_MAXIMUM_OBJECTS_PER_MAP];
	struct fake_datum objects[HALO_PORT_MAXIMUM_OBJECTS_PER_MAP];
	long object_count;
	struct data_array object_header_array;
	struct player_datum players[HALO_PORT_MAXIMUM_NETWORK_PLAYERS];
	struct data_array player_array;
	struct players_globals player_globals;
	/* player_control.c: the unit each of the machine's controllers moves */
	long controlled_units[MAXIMUM_LOCAL_PLAYERS];
	long game_time;
} world, saved_world;
static boolean saved_world_valid;

#define object_header_data (&world.object_header_array)
#define player_data (&world.player_array)
#define players_globals (&world.player_globals)

static long machine_to_player_table[MAXIMUM_NETWORK_MACHINE_COUNT][MAXIMUM_LOCAL_PLAYERS];

/* the machine: its role, the game's network version, and the client machine's index on the host */
enum { CLIENT_MACHINE = 1 };
static short peer_role = _game_connection_local;
static unsigned peer_version = 38;
static boolean peer_verbose;
static boolean last_read_unreliable;
static void (*peer_out)(void *context, int reliable, void const *bytes, int size);
static void *peer_out_context;
/* counters a scenario reads */
static struct
{
	long respawn_at_checkpoint, stub_messages;
} counters;

/* ---------- the real types, then the real code's file-scope variables outside the regions build.py takes */

#include "real_types.inc"

static boolean distributed_handling_batch;
static struct { long sent, received; } distributed_statistics;
static struct { long rejected; } distributed_sync_log;
static struct { boolean valid; } distributed_input_facings[MAXIMUM_TRACKED_PLAYERS];
static short distributed_sent_structure_bsp_index = NONE;

struct distributed_player_input { long data[4]; };
struct distributed_own_inventory;

#include "real_prototypes.inc"

/* ---------- the fake engine */

static void error(int priority, char const *format, ...)
{
	va_list arguments;

	if (!peer_verbose)
		return;
	va_start(arguments, format);
	fprintf(stderr, "    [%s t=%d] ", peer_role == _game_connection_network_server ? "host" : "client", world.game_time);
	vfprintf(stderr, format, arguments);
	fputc('\n', stderr);
	va_end(arguments);
}
#define console_notice(...) ((void)0)

static long game_time_get(void) { return world.game_time; }
static short game_connection(void) { return peer_role; }
static boolean game_in_progress(void) { return TRUE; }
/* network co-op: no game type runs, and the host is in the game, not its lobby */
struct network_game_server { boolean playing; };
static struct network_game_server game_server = { TRUE };
static boolean game_engine_running(void) { return FALSE; }
static struct network_game_server *global_network_game_server_get(void)
{ return peer_role == _game_connection_network_server ? &game_server : NULL; }
static boolean network_game_server_playing(struct network_game_server *server) { return server->playing; }
static boolean network_coop_active(void) { return TRUE; }
static boolean coop_client(void) { return peer_role != _game_connection_network_server; }
static boolean coop_host(void) { return peer_role == _game_connection_network_server; }
static unsigned network_game_host_version(void) { return peer_version; }
static boolean network_game_distributed_client(void) { return peer_role == _game_connection_network_client; }
static boolean network_connection_last_read_was_unreliable(void) { return last_read_unreliable; }
static struct game_variant *game_engine_get_variant(void) { static struct game_variant variant; return &variant; }

/* the link: every send goes to the driver, which delays, drops and reorders it */
static boolean network_distributed_client_send(void *message, word size)
{ peer_out(peer_out_context, 0, message, size); return TRUE; }
static boolean network_distributed_client_send_reliably(void *message, word size)
{ peer_out(peer_out_context, 1, message, size); return TRUE; }
static boolean network_distributed_server_send_to_all_reliably(void *message, word size)
{ peer_out(peer_out_context, 1, message, size); return TRUE; }
static boolean network_distributed_server_send_to_machine(long machine_index, void *message, word size)
{ if (machine_index == CLIENT_MACHINE) peer_out(peer_out_context, 0, message, size); return TRUE; }
static boolean network_distributed_server_send_to_machine_reliably(long machine_index, void *message, word size)
{ if (machine_index == CLIENT_MACHINE) peer_out(peer_out_context, 1, message, size); return TRUE; }

/* (the one client machine, once it is in the game) */
static short distributed_client_machines(long *machine_indices, short maximum)
{
	machine_indices[0] = CLIENT_MACHINE;
	return 1;
}

/* --- tags: a definition index is its row here */
static struct weapon_magazine_definition fake_magazine = { 12, 120, 12 };
static struct { short type; long group; struct object_definition object; struct weapon_definition weapon; } fake_tags[] =
{
	{ _object_type_biped, BIPED_DEFINITION_TAG },
	{ _object_type_vehicle, VEHICLE_DEFINITION_TAG },
	{ _object_type_weapon, WEAPON_DEFINITION_TAG },
};
enum { TAG_BIPED, TAG_VEHICLE, TAG_WEAPON, NUMBER_OF_FAKE_TAGS };

static boolean tag_index_is_group(long tag_index, long group_tag)
{
	return tag_index >= 0 && tag_index < NUMBER_OF_FAKE_TAGS &&
		(group_tag == OBJECT_DEFINITION_TAG || fake_tags[tag_index].group == group_tag);
}
static struct object_definition *object_definition_get(long tag_index)
{
	fake_tags[tag_index].object.object.type = fake_tags[tag_index].type;
	fake_tags[tag_index].object.object.model.index = NONE;
	return &fake_tags[tag_index].object;
}
static struct weapon_definition *weapon_definition_get(long tag_index)
{
	fake_tags[tag_index].weapon.weapon.flags = 0;
	fake_tags[tag_index].weapon.weapon.magazines.count = 1;
	fake_tags[tag_index].weapon.weapon.magazines.address = &fake_magazine;
	return &fake_tags[tag_index].weapon;
}
static struct model *model_definition_get(long tag_index) { return NULL; }
static boolean distributed_tag_of_group(long tag_index, long group_tag) { return tag_index_is_group(tag_index, group_tag); }
static struct animation *distributed_graph_animation(long graph_index, short animation_index) { return NULL; }

/* --- objects */
static struct object_header_datum *object_header_try_and_get(long object_index)
{
	long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	struct object_header_datum *header;

	if (object_index == NONE || absolute_index >= HALO_PORT_MAXIMUM_OBJECTS_PER_MAP)
		return NULL;
	header = &world.headers[absolute_index];
	return header->identifier && header->identifier == (short)(object_index >> 16) ? header : NULL;
}
static struct fake_datum *object_try_and_get(long object_index)
{
	struct object_header_datum *header = object_header_try_and_get(object_index);

	return header ? header->datum : NULL;
}
static struct fake_datum *object_get(long object_index)
{
	struct fake_datum *object = object_try_and_get(object_index);

	if (!object)
	{
		fprintf(stderr, "HALT: object_get(%x) of an object that does not exist (%s, t=%d)\n", object_index,
			peer_role == _game_connection_network_server ? "host" : "client", world.game_time);
		abort();
	}
	return object;
}
static struct fake_datum *object_try_and_get_and_verify_type(long object_index, unsigned long mask)
{
	struct fake_datum *object = object_try_and_get(object_index);

	return object && (mask & (1u << object->object.type)) ? object : NULL;
}
#define unit_get object_get
#define item_get object_get
#define weapon_get object_get
#define weapon_try_and_get(index) object_try_and_get_and_verify_type(index, _object_mask_weapon)
static void object_iterator_new(struct object_iterator *iterator, unsigned long mask, byte flags)
{ iterator->cursor = 0; iterator->mask = mask; iterator->index = NONE; }
static struct fake_datum *object_iterator_next(struct object_iterator *iterator)
{
	while (iterator->cursor < HALO_PORT_MAXIMUM_OBJECTS_PER_MAP)
	{
		long absolute_index = iterator->cursor++;
		struct object_header_datum *header = &world.headers[absolute_index];

		if (header->identifier && (iterator->mask & (1u << header->type)))
		{
			iterator->index = ((long)header->identifier << 16) | absolute_index;
			return header->datum;
		}
	}
	return NULL;
}
static void object_get_origin(long object_index, real_point3d *origin) { *origin = object_get(object_index)->object.position; }
static void object_placement_data_new(struct object_placement_data *data, long definition_index, long owner)
{
	memset(data, 0, sizeof(*data));
	data->definition_index = definition_index;
	data->owner_player_index = NONE;
	data->owner_team_index = NONE;
	data->forward.i = 1.0f;
	data->up.k = 1.0f;
}
/* (objects.c: object_header_new at network_objects_new_object_index's index, else the first free) */
static long object_new(struct object_placement_data *data)
{
	long wanted = network_objects_new_object_index();
	long absolute_index;
	short identifier;
	struct fake_datum *object;

	if (wanted != NONE)
	{
		absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(wanted);
		identifier = (short)(wanted >> 16);
		if (absolute_index >= HALO_PORT_MAXIMUM_OBJECTS_PER_MAP || world.headers[absolute_index].identifier)
			return NONE;
	}
	else
	{
		for (absolute_index = 0; absolute_index < HALO_PORT_MAXIMUM_OBJECTS_PER_MAP &&
			world.headers[absolute_index].identifier; absolute_index++)
			;
		if (absolute_index == HALO_PORT_MAXIMUM_OBJECTS_PER_MAP)
			return NONE;
		if (++world.object_header_array.next_identifier <= 0)
			world.object_header_array.next_identifier = 1;
		identifier = world.object_header_array.next_identifier;
	}
	object = &world.objects[absolute_index];
	memset(object, 0, sizeof(*object));
	world.headers[absolute_index].identifier = identifier;
	world.headers[absolute_index].flags = 0;
	world.headers[absolute_index].type = (byte)fake_tags[data->definition_index].type;
	world.headers[absolute_index].datum = object;
	world.object_count++;
	world.object_header_array.actual_count = world.object_count;
	object->definition_index = data->definition_index;
	object->object.name_index = NONE;
	object->object.type = fake_tags[data->definition_index].type;
	object->object.flags = FLAG(_object_connected_to_map_bit);
	object->object.parent_object_index = object->object.first_child_object_index = object->object.next_object_index = NONE;
	object->object.owner_player_index = data->owner_player_index;
	object->object.owner_team_index = data->owner_team_index;
	object->object.variant_number = data->variant_number;
	object->object.position = data->position;
	object->object.forward = data->forward;
	object->object.up = data->up;
	object->unit.player_index = object->unit.actor_index = object->unit.swarm_actor_index = NONE;
	object->unit.driver_object_index = NONE;
	object->unit.parent_seat_index = NONE;
	object->unit.current_weapon_index = object->unit.desired_weapon_index = NONE;
	memset(object->unit.weapon_object_indices, 0xFF, sizeof(object->unit.weapon_object_indices));
	object->fake.died_at = NONE;
	object->fake.body_vitality = 1.0f;
	/* (weapons.c: a new weapon holds its tag's initial rounds) */
	if (object->object.type == _object_type_weapon)
	{
		object->weapon.magazines[0].rounds_loaded = MIN(fake_magazine.rounds_total_initial, fake_magazine.rounds_loaded_maximum);
		object->weapon.magazines[0].rounds_total = (short)(fake_magazine.rounds_total_initial - object->weapon.magazines[0].rounds_loaded);
	}
	return ((long)identifier << 16) | absolute_index;
}
static void fake_detach(long object_index)
{
	struct fake_datum *object = object_get(object_index);
	struct fake_datum *parent = object_try_and_get(object->object.parent_object_index);
	long *link;

	if (!parent)
		return;
	for (link = &parent->object.first_child_object_index; *link != NONE; link = &object_get(*link)->object.next_object_index)
	{
		if (*link == object_index)
		{
			*link = object->object.next_object_index;
			break;
		}
	}
	object->object.parent_object_index = object->object.next_object_index = NONE;
}
static void fake_attach(long object_index, long parent_index)
{
	struct fake_datum *object = object_get(object_index);
	struct fake_datum *parent = object_get(parent_index);

	fake_detach(object_index);
	object->object.parent_object_index = parent_index;
	object->object.next_object_index = parent->object.first_child_object_index;
	parent->object.first_child_object_index = object_index;
}
/* the engine's own three deleted-object procs: nothing here refers to objects as they do */
typedef void (*object_deleted_proc)(long object_index);
static void objects_fix_for_deleted_object(long object_index) { }
static void ai_handle_deleted_object(long object_index) { }
static void players_handle_deleted_object(long object_index) { }
/* (objects.c: object_delete_recursive deletes the object's children with it, calling the procs for each) */
static void fake_delete_recursive(long object_index)
{
	struct fake_datum *object = object_get(object_index);
	long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);

	while (object->object.first_child_object_index != NONE)
	{
		long child_index = object->object.first_child_object_index;

		fake_detach(child_index);
		fake_delete_recursive(child_index);
	}
	object_deleted_procs_call(object_index);
	fake_detach(object_index);
	world.headers[absolute_index].identifier = 0;
	world.headers[absolute_index].datum = NULL;
	world.object_count--;
	world.object_header_array.actual_count = world.object_count;
}
static void object_delete_immediately(long object_index)
{
	if (!network_objects_may_delete(object_index) || !object_try_and_get(object_index))
		return;
	fake_delete_recursive(object_index);
}
static void object_set_garbage(long object_index, boolean garbage)
{ SET_FLAG(object_get(object_index)->object.flags, _object_garbage_bit, garbage); }
static void object_disconnect_from_map(long object_index)
{ SET_FLAG(object_get(object_index)->object.flags, _object_connected_to_map_bit, FALSE); }
static void object_reconnect_to_map(long object_index, void *location)
{ SET_FLAG(object_get(object_index)->object.flags, _object_connected_to_map_bit, TRUE); }
static void object_set_visibility(long object_index, boolean visible)
{ SET_FLAG(object_get(object_index)->object.flags, _object_hidden_bit, !visible); }
static void object_damage_update(long object_index) { }

/* --- units (units.c: only what decides the scenarios' checks) */
static void unit_set_actively_controlled(long unit_index, boolean actively_controlled)
{
	struct fake_datum *unit = unit_get(unit_index);

	if (unit->unit.actor_index != NONE || unit->unit.swarm_actor_index != NONE || unit->unit.player_index != NONE)
		actively_controlled = TRUE;
	actively_controlled = !TEST_FLAG(unit->object.damage_flags, _object_dead_bit) && actively_controlled;
	SET_FLAG(unit->unit.flags, _unit_actively_controlled_bit, actively_controlled);
	SET_FLAG(unit->unit.flags, _unit_controllable_bit, actively_controlled);
}
static void unit_control(long unit_index, struct unit_control_data const *control_data)
{
	struct fake_datum *unit = unit_get(unit_index);

	if (unit->unit.player_index == NONE)
		network_actors_note_control(unit_index, control_data);
	unit->unit.throttle = control_data->throttle;
	unit->unit.control_flags = control_data->control_flags;
	unit->unit.primary_trigger = control_data->primary_trigger;
}
/* (unit_update: a unit nothing actively controls stands still, units.c ~5524; one that is walks where its throttle
points) */
static void fake_kill(long unit_index, boolean silent);
static void fake_unit_update(long unit_index)
{
	struct fake_datum *unit = unit_get(unit_index);

	if (unit->fake.dies)
	{
		unit->fake.dies = FALSE;
		fake_kill(unit_index, TRUE);
		if (unit->unit.player_index != NONE)
		{
			player_died(unit->unit.player_index);
			unit->unit.player_index = NONE;
		}
	}
	if (TEST_FLAG(unit->object.damage_flags, _object_dead_bit))
		return;
	if (!TEST_FLAG(unit->unit.flags, _unit_actively_controlled_bit))
	{
		memset(&unit->unit.throttle, 0, sizeof(unit->unit.throttle));
		unit->unit.control_flags = 0;
	}
	if (unit->unit.throttle.i != 0.0f && unit->object.parent_object_index == NONE)
	{
		unit->object.position.x += 0.02f * unit->unit.throttle.i;
		unit->fake.walked_ticks++;
		SET_FLAG(unit->object.flags, _object_at_rest_bit, FALSE);
	}
	else
	{
		SET_FLAG(unit->object.flags, _object_at_rest_bit, TRUE);
	}
}
static void fake_kill(long unit_index, boolean silent)
{
	struct fake_datum *unit = unit_get(unit_index);

	if (TEST_FLAG(unit->object.damage_flags, _object_dead_bit))
		return;
	SET_FLAG(unit->object.damage_flags, _object_dead_bit, TRUE);
	unit->unit.flags &= ~(FLAG(_unit_actively_controlled_bit) | FLAG(_unit_controllable_bit));
	unit->fake.died_at = world.game_time;
	if (silent)
		unit->fake.silent_kills++;
	else
		unit->fake.blow_kills++;
}
static void unit_kill_silent(long unit_index) { fake_kill(unit_index, TRUE); }
static void network_player_detach_unit(long player_index);
/* (units.c: the unit dies in its next update, and its player with it) */
static void unit_kill_no_statistics(long unit_index) { unit_get(unit_index)->fake.dies = TRUE; }
static void unit_port_resurrect(long unit_index) { }
static void unit_melee_attack_begin(long unit_index, boolean a, real_vector2d *alignment) { }
static void unit_leap_begin(long unit_index, real_vector2d *alignment) { }
static void unit_start_animation_impulse(long unit_index, short impulse, real_vector2d *alignment) { }
static void speech_play(long unit_index, long sound_index) { }
static void unit_port_play_user_animation(long unit_index, long graph, short animation, boolean interpolate, long x) { }
static void unit_exit_seat_end(long unit_index)
{
	fake_detach(unit_index);
	unit_get(unit_index)->unit.parent_seat_index = NONE;
}
static void network_objects_set_seat(long unit_index, long vehicle_index, short seat_index) { }
static void unit_network_forget_weapon(long unit_index, short weapon_slot)
{ unit_get(unit_index)->unit.weapon_object_indices[weapon_slot] = NONE; }
static void unit_network_drop_weapon(long unit_index, short weapon_slot)
{
	struct fake_datum *unit = unit_get(unit_index);
	long weapon_index = unit->unit.weapon_object_indices[weapon_slot];

	unit->unit.weapon_object_indices[weapon_slot] = NONE;
	if (object_try_and_get(weapon_index))
	{
		struct fake_datum *weapon = object_get(weapon_index);

		fake_detach(weapon_index);
		SET_FLAG(weapon->item.flags, _item_attached_to_unit_bit, FALSE);
		SET_FLAG(weapon->object.flags, _object_connected_to_map_bit, TRUE);
		weapon->object.position = unit->object.position;
	}
}
static void unit_network_add_weapon(long unit_index, long weapon_index, short weapon_slot)
{
	struct fake_datum *unit = unit_get(unit_index);
	struct fake_datum *weapon = object_get(weapon_index);

	unit->unit.weapon_object_indices[weapon_slot] = weapon_index;
	fake_attach(weapon_index, unit_index);
	SET_FLAG(weapon->item.flags, _item_attached_to_unit_bit, TRUE);
	SET_FLAG(weapon->object.flags, _object_connected_to_map_bit, FALSE);
}
static void damage_get_network_state(long unit_index, struct damage_network_state *state)
{
	struct fake_datum *unit = unit_get(unit_index);

	memset(state, 0, sizeof(*state));
	state->body_vitality = unit->fake.body_vitality;
	state->shield_vitality = unit->fake.shield_vitality;
}
static void damage_set_network_state(long unit_index, struct damage_network_state const *state)
{
	struct fake_datum *unit = unit_get(unit_index);

	unit->fake.body_vitality = state->body_vitality;
	unit->fake.shield_vitality = state->shield_vitality;
}

/* --- players */
static struct player_datum *player_try_and_get(long player_index)
{
	long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(player_index);
	struct player_datum *player;

	if (player_index == NONE || absolute_index >= HALO_PORT_MAXIMUM_NETWORK_PLAYERS)
		return NULL;
	player = &world.players[absolute_index];
	return player->identifier && player->identifier == (short)(player_index >> 16) ? player : NULL;
}
static struct player_datum *player_get(long player_index)
{
	struct player_datum *player = player_try_and_get(player_index);

	if (!player)
	{
		fprintf(stderr, "HALT: player_get(%x) of a player that does not exist (t=%d)\n", player_index, world.game_time);
		abort();
	}
	return player;
}
static void data_iterator_new(struct data_iterator *iterator, struct data_array *array)
{ iterator->array = array; iterator->cursor = 0; iterator->datum_index = NONE; }
static void *data_iterator_next(struct data_iterator *iterator)
{
	while (iterator->cursor < HALO_PORT_MAXIMUM_NETWORK_PLAYERS)
	{
		long absolute_index = iterator->cursor++;

		if (world.players[absolute_index].identifier)
		{
			iterator->datum_index = ((long)world.players[absolute_index].identifier << 16) | absolute_index;
			return &world.players[absolute_index];
		}
	}
	return NULL;
}
static long *machine_get_player_list(short machine_index) { return machine_to_player_table[machine_index]; }
static struct player_datum *distributed_player(short player_index)
{
	return player_index >= 0 && player_index < HALO_PORT_MAXIMUM_NETWORK_PLAYERS &&
		world.players[player_index].identifier ? &world.players[player_index] : NULL;
}
static boolean distributed_player_is_local(long player_index)
{
	short index;

	for (index = 0; index < MAXIMUM_LOCAL_PLAYERS; index++)
	{
		if (player_index != NONE && local_player_get_player_index(index) == player_index)
			return TRUE;
	}
	return FALSE;
}
static long distributed_living_unit(struct player_datum const *player)
{
	struct fake_datum *unit = player ? object_try_and_get(player->unit_index) : NULL;

	return unit && !TEST_FLAG(unit->object.damage_flags, _object_dead_bit) ? player->unit_index : NONE;
}
static void network_player_detach_unit(long player_index)
{
	struct player_datum *player = player_get(player_index);
	struct fake_datum *unit = object_try_and_get(player->unit_index);

	if (unit)
		unit->unit.player_index = NONE;
	player->unit_index = NONE;
}
static void player_control_new_unit(short local_player_index, long unit_index)
{ world.controlled_units[local_player_index] = unit_index; }
/* (players.c: everybody with no unit is given one; where is not of interest here) */
static void players_respawn_at_checkpoint(void)
{
	struct data_iterator iterator;
	struct player_datum *player;

	counters.respawn_at_checkpoint++;
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		struct object_placement_data placement;

		if (player->unit_index != NONE || player->quit_out_of_game)
			continue;
		object_placement_data_new(&placement, TAG_BIPED, NONE);
		player->unit_index = object_new(&placement);
		object_get(player->unit_index)->unit.player_index = iterator.datum_index;
		if (player->local_player_index != NONE)
			player_control_new_unit(player->local_player_index, player->unit_index);
		players_globals->all_dead = FALSE;
	}
}
#define config_profile_game_safe_point(point) ((void)0)
#define display_assert(...) ((void)0)
#define system_exit(code) abort()
#define data_verify(data) ((void)0)
#define data_usable(data, caller) TRUE
static void *datum_get(struct data_array *data, long index) { return (byte *)data->data + data->size * DATUM_INDEX_TO_ABSOLUTE_INDEX(index); }
static void ustrncpy(wchar_t *to, wchar_t const *from, long count) { wcsncpy(to, from, (size_t)count); }
static boolean network_player_is_valid(struct network_player const *player) { return player->machine_index != NONE; }
static boolean network_game_player_is_local(struct network_player const *player)
{ return player->machine_index == (peer_role == _game_connection_network_server ? 0 : CLIENT_MACHINE); }
static void game_engine_player_added(long player_index) { player_get(player_index)->speed_multiplier = 1.0f; }

/* --- the game state (game_state.c): a checkpoint is the world, whole */
static boolean game_state_port_saved_game_valid(void) { return saved_world_valid; }
static void game_state_revert(void)
{
	world = saved_world;
	world.object_header_array.actual_count = world.object_count;
}
static void game_time_set_distributed(long now) { world.game_time = now; }
static void update_queues_reset_and_fill_with_lies(void) { }
static void update_queues_distributed_reset(void) { }
static void game_state_port_restamp_revert_time(void) { }
static void hs_runtime_port_shift_sleep_times(long ticks) { }
static void coop_enemies_reset(void) { }
static short coop_enemies_game_players(void) { return 0; }
/* (no object here has a name or a model with markers) */
static long object_index_from_name_index(short name_index) { return NONE; }
static short object_marker_index(long object_index, char const *marker_name) { return NONE; }
static char const *object_marker_name(long object_index, short marker_index) { return ""; }
/* (objects.c) */
static void objects_scripting_attach(long parent_index, char const *parent_marker, long child_index, char const *child_marker)
{
	if (object_get(child_index)->object.parent_object_index != NONE)
		return;
	network_coop_note_attach(parent_index, parent_marker, child_index, child_marker);
	fake_attach(child_index, parent_index);
}
static void objects_scripting_detach(long parent_index, long child_index)
{
	if (object_get(child_index)->object.parent_object_index != parent_index)
		return;
	network_coop_note_detach(parent_index, child_index);
	fake_detach(child_index);
}
/* (of the events, only the attachments are run) */
static void client_apply_event(struct distributed_coop_event const *event)
{
	if (event->kind == _coop_event_attach)
		client_apply_attach(event);
}
static void ui_widgets_disable_pause_game(short ticks) { }
static long global_structure_bsp_index_get(void) { return 0; }

/* --- the netcode's parts a scenario does not run: stand-ins */

/* (every object is near every client: sent every tick) */
static short distributed_host_object_period(short machine_number, real_point3d const *position) { return 1; }
static short network_objects_send_period(long machine_index, real_point3d const *position) { return 1; }
/* (the one client machine sees everything; its players' units are its own) */
static void distributed_host_find_viewers(void);
static boolean distributed_client_own_object(long object_index)
{
	struct fake_datum *object = object_try_and_get_and_verify_type(object_index, _object_mask_unit);

	return object && distributed_player_is_local(object->unit.player_index);
}
static boolean distributed_unit_driven_here(long unit_index) { return distributed_client_own_object(unit_index); }
static boolean distributed_vehicle_unsteered(long object_index) { return FALSE; }
static void distributed_body_set_at_rest(long object_index, boolean at_rest) { }
static real distributed_own_round_trip_ticks(void) { return 0.0f; }
/* (where the host has it, at once: no blending) */
static void distributed_object_move(long object_index, real_point3d const *position, real_vector3d const *forward,
	real_vector3d const *up, real_vector3d const *velocity, real_vector3d const *angular_velocity)
{
	struct fake_datum *object = object_get(object_index);

	object->object.position = *position;
	object->object.forward = *forward;
	object->object.up = *up;
}
static boolean network_objects_reconcile(long object_index, real_point3d const *position, real_vector3d const *forward,
	real_vector3d const *up, real_vector3d const *velocity, real_vector3d const *angular_velocity, real blend_distance)
{
	distributed_object_move(object_index, position, forward, up, velocity, angular_velocity);
	return TRUE;
}
#define distributed_count_correction() ((void)0)
#define distributed_count_resync() ((void)0)
#define network_damage_new_game() ((void)0)
#define host_send_damage() ((void)0)
#define distributed_host_send_damage_animations() ((void)0)
#define distributed_client_remove_own_objects() ((void)0)
#define distributed_client_ready_picked_up_weapons() ((void)0)
#define distributed_client_send_vehicles() ((void)0)
#define distributed_client_carry_unsteered_vehicles() ((void)0)
#define distributed_client_send_identity() ((void)0)
#define distributed_client_correct_own_vehicle(...) FALSE
#define distributed_client_note_unsteered_path(...) ((void)0)
/* network_distributed_tick's other steps */
#define distributed_send_shield_policy(...) ((void)0)
#define distributed_apply_predictions() ((void)0)
#define network_objects_apply_vehicle_predictions() ((void)0)
#define distributed_host_plan_players() ((void)0)
#define network_damage_host_tick() ((void)0)
#define distributed_send_statistics(...) ((void)0)
#define distributed_send_pings() ((void)0)
#define distributed_send_structure_bsp() ((void)0)
#define distributed_host_send_players() ((void)0)
#define network_coop_host_tick() (host_resend_update(), host_send_attachments(), host_send_events())
#define distributed_send_pickups() ((void)0)
#define distributed_send_game_state(...) ((void)0)
#define distributed_note_own_positions() ((void)0)
#define distributed_client_send_inputs() ((void)0)
#define distributed_client_send_predictions() ((void)0)
#define network_damage_client_tick() ((void)0)
#define network_coop_client_tick() ((void)0)
#define network_coop_client_checkpoint() ((void)0)
#define distributed_sync_log_tick() ((void)0)
/* the dispatch's other kinds: counted and dropped */
#define STUB_HANDLER(...) (counters.stub_messages++)
#define map_share_handles_message(...) FALSE
#define map_share_handle_message(...) ((void)0)
#define network_aim_assist_handles_message(...) FALSE
#define network_aim_assist_handle_message(...) ((void)0)
#define network_aim_assist_send_policy(...) ((void)0)
#define distributed_shield_policy_valid(...) FALSE
#define distributed_note_client_clock(...) ((void)0)
#define distributed_machine_clock_fast(...) FALSE
#define distributed_machine_loaded(...) TRUE
#define distributed_send_all_statistics(...) ((void)0)
#define distributed_handle_predictions STUB_HANDLER
#define distributed_handle_unit_states STUB_HANDLER
#define distributed_handle_structure_bsp STUB_HANDLER
#define network_coop_handle_presentation STUB_HANDLER
#define network_coop_handle_skip_vote STUB_HANDLER
#define network_coop_handle_device_groups STUB_HANDLER
#define network_coop_handle_object_names STUB_HANDLER
#define network_coop_handle_object_transforms STUB_HANDLER
#define network_actors_handle_damage STUB_HANDLER
#define network_coop_handle_object_looks STUB_HANDLER
#define network_objects_handle_damage_animations STUB_HANDLER
#define network_coop_handle_screen_effect STUB_HANDLER
#define network_coop_handle_device_states STUB_HANDLER
#define game_engine_read_network_state STUB_HANDLER
#define network_damage_handle_events STUB_HANDLER
#define network_damage_handle_reports STUB_HANDLER
#define network_objects_handle_vehicle_prediction STUB_HANDLER
#define distributed_handle_inputs STUB_HANDLER
#define distributed_handle_actions STUB_HANDLER
#define network_player_show_pickup STUB_HANDLER
#define p2p_discord_sanitize(...) ((void)0)
#define network_coop_presentation_entry_size() 4
#define network_coop_skip_vote_entry_size() 4
#define network_coop_device_group_entry_size() 4
#define network_coop_object_names_entry_size() 4
#define network_coop_object_transform_entry_size() 4
#define network_actors_damage_entry_size() 12
#define network_coop_object_look_entry_size() 4
#define network_objects_damage_animation_entry_size() 4
#define network_coop_screen_effect_entry_size() 4
#define network_coop_device_state_entry_size() 4
#define network_damage_entry_size(type) 4

/* ---------- the real code */

#include "real_globals.inc"
#include "real_functions.inc"

static void distributed_host_find_viewers(void)
{
	short index;

	memset(&objects_host_viewers, 0, sizeof(objects_host_viewers));
	objects_host_viewers.count = 1;
	objects_host_viewers.indices[0] = CLIENT_MACHINE;
	for (index = 0; index < MAXIMUM_LOCAL_PLAYERS; index++)
	{
		struct player_datum *player = player_try_and_get(machine_to_player_table[CLIENT_MACHINE][index]);
		long unit_index = distributed_living_unit(player);

		if (unit_index != NONE)
			objects_host_viewers.machines[0].unit_indices[objects_host_viewers.machines[0].unit_count++] = unit_index;
	}
}

/* ---------- the machine's interface to the driver */

/* (an older end, build.py --host-tree and --client-tree: it notes nobody at a save, and reverts whoever is there) */
#ifdef ABSENT_network_coop_checkpoint_saved
static void network_coop_checkpoint_saved(void) {}
#endif
#ifdef ABSENT_checkpoint_players_match
static boolean checkpoint_players_match(void) { return TRUE; }
#endif

#define EXPORT __attribute__((visibility("default")))

/* what this library was built from (driver.c, BUILD_CURRENT and the others; build.py writes PEER_BUILD) */
EXPORT int const peer_build = PEER_BUILD;

EXPORT void peer_init(int host, int version, int verbose,
	void (*out)(void *context, int reliable, void const *bytes, int size), void *context)
{
	short machine_index;

	memset(&world, 0, sizeof(world));
	memset(&counters, 0, sizeof(counters));
	saved_world_valid = FALSE;
	peer_role = host ? _game_connection_network_server : _game_connection_network_client;
	peer_version = (unsigned)version;
	peer_verbose = (boolean)verbose;
	peer_out = out;
	peer_out_context = context;
	world.object_header_array = (struct data_array){ (byte *)world.headers, sizeof(struct object_header_datum),
		HALO_PORT_MAXIMUM_OBJECTS_PER_MAP, 0, 0x6000, TRUE };
	world.player_array = (struct data_array){ (byte *)world.players, sizeof(struct player_datum),
		HALO_PORT_MAXIMUM_NETWORK_PLAYERS, 0, 0x7000, TRUE };
	memset(world.player_globals.local_players, 0xFF, sizeof(world.player_globals.local_players));
	memset(world.controlled_units, 0xFF, sizeof(world.controlled_units));
	world.game_time = 100;
	memset(machine_to_player_table, 0xFF, sizeof(machine_to_player_table));
	distributed_reset_checkpoint_state(TRUE);
	for (machine_index = 0; machine_index < HALO_PORT_MAXIMUM_NETWORK_MACHINES; machine_index++)
	{
		distributed_client_clocks[machine_index].latest_tick = NONE;
		distributed_client_clocks[machine_index].window_tick = NONE;
	}
	distributed_host_time = NONE;
	distributed_stamp_latest = NONE;
	distributed_checkpoint_epoch = 0;
	distributed_host_epoch = 0;
	/* (version 42 and later: the host's first epoch, as a new game begins; a client has none until told, and is
	not synchronized until the host says so) */
	distributed_checkpoint_synchronized = FALSE;
	if (host && network_distributed_wire_epoch_size())
		distributed_advance_checkpoint();
	network_objects_new_game();
	network_actors_new_game();
	/* (game.c: the map's objects placed) */
	objects_client_local_allocation = network_game_distributed_client();
}

/* a message off the link: a datagram, or one of the stream's */
EXPORT void peer_deliver(int reliable, void const *bytes, int size)
{
	word aligned[(MAXIMUM_MESSAGE_SIZE + DATAGRAM_MAXIMUM_SIZE) / sizeof(word)];
	long machine_index = peer_role == _game_connection_network_server ? CLIENT_MACHINE : NONE;

	if (size <= 0 || size > (int)sizeof(aligned))
		return;
	memcpy(aligned, bytes, (size_t)size);
	last_read_unreliable = !reliable;
	if (reliable)
		network_distributed_handle_stream_message(machine_index, aligned, (word)size);
	else
		network_distributed_handle_message(machine_index, aligned, (word)size);
}

/* one game tick, in the order game.c and game_time.c run it: the AI's place (the host's actors drive their units; a
client drives its copies from the host's word), the units' update, then the netcode's tick */
EXPORT void peer_tick(void)
{
	struct object_iterator iterator;

	world.game_time++;
	if (peer_role == _game_connection_network_server)
	{
		object_iterator_new(&iterator, _object_mask_biped, 0);
		while (object_iterator_next(&iterator))
		{
			struct fake_datum *unit = unit_get(iterator.index);
			struct unit_control_data control;

			if (!unit->fake.ai || TEST_FLAG(unit->object.damage_flags, _object_dead_bit))
				continue;
			memset(&control, 0, sizeof(control));
			control.throttle.i = 1.0f;
			control.facing_vector.i = control.aiming_vector.i = control.looking_vector.i = 1.0f;
			unit_set_actively_controlled(iterator.index, TRUE);
			unit_control(iterator.index, &control);
		}
	}
	else
	{
		network_actors_drive();
	}
	object_iterator_new(&iterator, _object_mask_unit, 0);
	while (object_iterator_next(&iterator))
		fake_unit_update(iterator.index);
	network_distributed_tick();
}

/* a player joins the machine, in the slot or the first free one, as network_client_manager.c adds one to a game in
progress */
static long player_joins(short machine_index, short slot)
{
	struct network_player player;
	short controller_index;
	long player_index;

	memset(&player, 0, sizeof(player));
	for (controller_index = 0; machine_to_player_table[machine_index][controller_index] != NONE; controller_index++)
		;
	if (slot == NONE)
	{
		for (slot = 0; world.players[slot].identifier; slot++)
			;
	}
	player.name[0] = L'a' + slot;
	player.primary_color_index = slot + machine_index * 10;
	player.machine_index = (char)machine_index;
	player.controller_index = (char)controller_index;
	player.player_list_index = (char)slot;
	if (!network_game_spawn_player(&player))
		return NONE;
	player_index = ((long)world.players[slot].identifier << 16) | slot;
	game_engine_player_added(player_index);
	if (network_game_player_is_local(&player))
	{
		local_player_set_player_index(controller_index, player_index);
		players_globals->local_player_count++;
	}
	return player_index;
}

/* a client's tables that hold an object's ID (build.py, CLIENT_OBJECT_TABLES), and how many of a table's words are
that ID */
static struct { char const *name; void const *data; size_t size; } const client_object_tables[] =
{
#define TABLE(table) { #table, table, sizeof(table) },
	CLIENT_OBJECT_TABLES(TABLE)
#undef TABLE
};

EXPORT char const *peer_table_name(int index)
{
	return index >= 0 && index < NUMBEROF(client_object_tables) ? client_object_tables[index].name : NULL;
}

static long table_holds(long table_index, long object_index)
{
	long const *words = client_object_tables[table_index].data;
	size_t index;
	long count = 0;

	for (index = 0; index < client_object_tables[table_index].size / sizeof(long); index++)
		count += words[index] == object_index;
	return count;
}

/* every one of those tables given the object, wherever it may hold one (a new table is given it here too, or the
object-lifetime scenario says it was never tested) */
static void client_tables_hold(long object_index)
{
	long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);

	objects_client_has[absolute_index] = object_index;
	objects_client_dead[absolute_index].object_index = object_index;
	objects_client_unsteered_path[absolute_index].object_index = object_index;
	client_damage_animations[absolute_index].unit_index = object_index;
	objects_client_new_objects[objects_client_new_object_count++] = object_index;
	objects_client_own_vehicles[1][3].vehicle_index = object_index;
	objects_client_own_inventories[1].unit_index = object_index;
	objects_client_own_inventories[2].weapon_indices[1] = object_index;
	objects_client_picked_up_weapons[1].unit_index = object_index;
	client_actor_for(object_index)->driven = TRUE;
	distributed_own_positions[1][5].unit_index = object_index;
	distributed_own_positions[2][6].elevator_index = object_index;
}

/* what a scenario does to a machine, and asks of it: an operation by name */
EXPORT long peer_op(char const *name, long a, long b, long c)
{
	struct object_placement_data placement;
	struct fake_datum *object = strncmp(name, "new_", 4) && strncmp(name, "player", 6) ? object_try_and_get(a) : NULL;

	/* --- the world, changed as the game would */
	if (!strcmp(name, "new_biped") || !strcmp(name, "new_vehicle") || !strcmp(name, "new_weapon"))
	{
		long object_index;

		object_placement_data_new(&placement, !strcmp(name, "new_biped") ? TAG_BIPED :
			!strcmp(name, "new_vehicle") ? TAG_VEHICLE : TAG_WEAPON, NONE);
		placement.position.x = (real)a;
		placement.position.y = (real)b;
		object_index = object_new(&placement);
		if (object_index != NONE && !strcmp(name, "new_biped"))
			object_get(object_index)->fake.ai = (boolean)c;
		if (object_index != NONE)
			SET_FLAG(object_get(object_index)->object.flags, _object_at_rest_bit, TRUE);
		return object_index;
	}
	if (!strcmp(name, "kill"))
	{
		if (object)
			fake_kill(a, FALSE);
		return object != NULL;
	}
	if (!strcmp(name, "script_attach"))
	{
		objects_scripting_attach(b, "", a, "");
		return object_get(a)->object.parent_object_index == b;
	}
	if (!strcmp(name, "script_detach"))
	{
		objects_scripting_detach(b, a);
		return object_get(a)->object.parent_object_index == NONE;
	}
	if (!strcmp(name, "attach"))
	{
		fake_attach(a, b);
		SET_FLAG(object_get(a)->object.flags, _object_connected_to_map_bit, FALSE);
		return 1;
	}
	if (!strcmp(name, "set_rounds"))
	{
		object->weapon.magazines[0].rounds_total = (short)b;
		object->weapon.magazines[0].rounds_loaded = (short)c;
		return 1;
	}
	/* (unit_add_weapon_to_inventory, on the host: the weapon leaves the world for the unit's first free slot) */
	if (!strcmp(name, "give_weapon"))
	{
		short weapon_slot;

		for (weapon_slot = 0; object->unit.weapon_object_indices[weapon_slot] != NONE; weapon_slot++)
			;
		unit_network_add_weapon(a, b, weapon_slot);
		object->unit.current_weapon_index = weapon_slot;
		return weapon_slot;
	}
	/* (weapon_handle_potential_inventory_item, on the host: the carried weapon takes reserve rounds from the same
	kind lying loose; weapons.c ~1048) */
	if (!strcmp(name, "partial_pickup"))
	{
		struct fake_datum *carried = object_get(a);
		struct fake_datum *loose = object_get(b);
		short needed = (short)(fake_magazine.rounds_total_maximum - carried->weapon.magazines[0].rounds_total);
		short taken = MIN(loose->weapon.magazines[0].rounds_total, needed);

		loose->weapon.magazines[0].rounds_total -= taken;
		carried->weapon.magazines[0].rounds_total += taken;
		return taken;
	}
	/* (unit_drop_current_weapon, on the host: the weapon back in the world where the unit stands) */
	if (!strcmp(name, "drop_weapon"))
	{
		unit_network_drop_weapon(a, (short)b);
		return 1;
	}
	if (!strcmp(name, "delete"))
	{
		if (object)
			fake_delete_recursive(a);
		return object != NULL;
	}
	/* (a client deletes an object: on the host's word, or as the engine deletes one) */
	if (!strcmp(name, "client_delete"))
	{
		if (b)
			distributed_client_delete(a, TRUE);
		else
			object_delete_immediately(a);
		return object_try_and_get(a) == NULL;
	}
	if (!strcmp(name, "tables_hold"))
	{
		client_tables_hold(a);
		return 1;
	}
	if (!strcmp(name, "client_forget"))
	{
		objects_client_has[DATUM_INDEX_TO_ABSOLUTE_INDEX(a)] = NONE;
		return 1;
	}
	if (!strcmp(name, "table_holds"))
		return table_holds(b, a);
	if (!strcmp(name, "player_new") || !strcmp(name, "player_replace"))
		return player_joins((short)a, (short)b);
	if (!strcmp(name, "player_set_unit"))
	{
		player_get(a)->unit_index = b;
		object_get(b)->unit.player_index = a;
		if (player_get(a)->local_player_index != NONE)
			player_control_new_unit(player_get(a)->local_player_index, b);
		return 1;
	}
	/* (a departure, as network_game_server handles one: the timed quit and the machine's seat freed) */
	if (!strcmp(name, "player_quit"))
	{
		player_get(a)->quit_out_of_game_time = world.game_time;
		machine_remove_player(a);
		remove_quitting_players_from_game();
		return 1;
	}
	/* --- checkpoints (game_state.c's save, then network_coop.c's note of who was in it; main.c's revert) */
	if (!strcmp(name, "checkpoint"))
	{
		saved_world = world;
		saved_world_valid = TRUE;
		network_coop_checkpoint_saved();
		return 1;
	}
	if (!strcmp(name, "revert"))
		return main_coop_host_revert();
	/* --- what a machine believes */
	if (!strcmp(name, "exists")) return object != NULL;
	if (!strcmp(name, "dead")) return object ? TEST_FLAG(object->object.damage_flags, _object_dead_bit) : NONE;
	if (!strcmp(name, "controlled")) return object ? TEST_FLAG(object->unit.flags, _unit_actively_controlled_bit) : NONE;
	if (!strcmp(name, "walked")) return object ? object->fake.walked_ticks : NONE;
	if (!strcmp(name, "x1000")) return object ? (long)(object->object.position.x * 1000.0f) : NONE;
	if (!strcmp(name, "died_at")) return object ? object->fake.died_at : NONE;
	if (!strcmp(name, "silent_kills")) return object ? object->fake.silent_kills : NONE;
	if (!strcmp(name, "rounds_total")) return object ? object->weapon.magazines[0].rounds_total : NONE;
	if (!strcmp(name, "rounds_loaded")) return object ? object->weapon.magazines[0].rounds_loaded : NONE;
	if (!strcmp(name, "weapon_in_slot")) return object ? object->unit.weapon_object_indices[b] : NONE;
	if (!strcmp(name, "parent")) return object ? object->object.parent_object_index : NONE;
	if (!strcmp(name, "object_at"))
		return world.headers[a].identifier ? (((long)world.headers[a].identifier << 16) | a) : NONE;
	if (!strcmp(name, "type")) return object ? object->object.type : NONE;
	if (!strcmp(name, "blow_kills")) return object ? object->fake.blow_kills : NONE;
	if (!strcmp(name, "time")) return world.game_time;
	if (!strcmp(name, "object_count")) return world.object_count;
	if (!strcmp(name, "client_has")) return network_objects_client_has(a);
	if (!strcmp(name, "host_told")) return objects_host_told[DATUM_INDEX_TO_ABSOLUTE_INDEX(a)] == a;
	if (!strcmp(name, "synchronized")) return objects_client_synchronized;
	if (!strcmp(name, "actor_rows")) return peer_role == _game_connection_network_server ? host_actor_count : client_actor_count;
	if (!strcmp(name, "epoch")) return (long)distributed_checkpoint_epoch;
	if (!strcmp(name, "received")) return distributed_statistics.received;
	if (!strcmp(name, "player_exists")) return player_try_and_get(a) != NULL;
	if (!strcmp(name, "player_slot_identifier")) return world.players[a].identifier;
	if (!strcmp(name, "player_unit")) return player_try_and_get(a) ? player_get(a)->unit_index : NONE;
	if (!strcmp(name, "player_quit_flag")) return player_try_and_get(a) ? player_get(a)->quit_out_of_game : NONE;
	if (!strcmp(name, "slot_held")) return network_game_player_slot_held(a);
	if (!strcmp(name, "local_player")) return world.player_globals.local_players[a];
	if (!strcmp(name, "local_player_count")) return world.player_globals.local_player_count;
	if (!strcmp(name, "controlled_unit")) return world.controlled_units[a];
	if (!strcmp(name, "player_local_index")) return player_get(a)->local_player_index;
	if (!strcmp(name, "player_color")) return player_get(a)->network_player_data.primary_color_index;
	if (!strcmp(name, "player_machine")) return player_get(a)->network_player_data.machine_index;
	if (!strcmp(name, "next_identifier")) return world.player_array.next_identifier;
	if (!strcmp(name, "seat")) return machine_to_player_table[a][b];
	if (!strcmp(name, "coop_player_count")) return coop_player_count();
	if (!strcmp(name, "players_match")) return checkpoint_players_match();
	if (!strcmp(name, "counter_respawn")) return counters.respawn_at_checkpoint;
	if (!strcmp(name, "wire_change_size")) return sizeof(struct distributed_object_change);
	if (!strcmp(name, "wire_state_size")) return sizeof(struct distributed_object_state);
	if (!strcmp(name, "wire_inventory_size")) return sizeof(struct distributed_inventory);
	if (!strcmp(name, "wire_actor_size")) return sizeof(struct distributed_actor_state);
	fprintf(stderr, "peer_op: no operation named %s\n", name);
	abort();
}
