"""A script or event acting on a unit that is gone or in an unusual state must not stop the game.

Bug class: a function a level script calls (or an event such as a death) reads its unit with `unit_get`, a seat
with the unit's seat index, or a parent as a unit, without testing that the unit exists, has a seat, or has a
unit for a parent. Shipped builds halt on the failed assertion. A script's name gives none once its object is
deleted, a script global or object list keeps a deleted object's index, and `objects_attach` or a latching
infection form makes a unit a child of an object without a seat.

The probe compiles the game's own functions over a small world and calls every script-facing unit and vehicle
function with every kind of unit: none, a deleted one, one attached to a vehicle without a seat, one attached to
scenery, a rider, a vehicle, scenery and a free unit. Any failed assertion ends the program.

`test_script_call_halts.py` covers the other half of `vehicle_load_magic`: a vehicle with no collision model.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import pytest

from probekit import cc
from probekit import source as probe_source

UNITS = "source/units/units.c"
COMMANDS = "source/units/unit_scripting_commands.c"
VEHICLES = "source/units/vehicles.c"
BIPEDS = "source/units/bipeds.c"

# (file, function, call): H and H2 stand for each handle of the world in turn, L for the list of all of them.
SCRIPT_CALLS = [
    (UNITS, "unit_kill", "unit_kill(H)"),
    (UNITS, "unit_kill_silent", "unit_kill_silent(H)"),
    (UNITS, "unit_open", "unit_open(H)"),
    (UNITS, "unit_close", "unit_close(H)"),
    (UNITS, "unit_set_enterable_by_player", "unit_set_enterable_by_player(H, TRUE)"),
    (UNITS, "unit_aim_without_turning", "unit_aim_without_turning(H, TRUE)"),
    (UNITS, "unit_scripting_can_blink", "unit_scripting_can_blink(H, TRUE)"),
    (UNITS, "unit_set_desired_flashlight_state", "unit_set_desired_flashlight_state(H, TRUE)"),
    (UNITS, "units_set_desired_flashlight_state", "units_set_desired_flashlight_state(L, TRUE)"),
    (UNITS, "unit_get_current_flashlight_state", "unit_get_current_flashlight_state(H)"),
    (UNITS, "unit_scripting_unit_riders", "unit_scripting_unit_riders(H)"),
    (UNITS, "unit_scripting_unit_driver", "unit_scripting_unit_driver(H)"),
    (UNITS, "unit_scripting_unit_gunner", "unit_scripting_unit_gunner(H)"),
    (UNITS, "unit_scripting_vehicle_test_seat_list", 'unit_scripting_vehicle_test_seat_list(H, "passenger", L)'),
    (UNITS, "unit_scripting_vehicle_test_seat", 'unit_scripting_vehicle_test_seat(H, "passenger", H2)'),
    (UNITS, "unit_scripting_doesnt_drop_items", "unit_scripting_doesnt_drop_items(L)"),
    (UNITS, "unit_scripting_set_emotion_animation", 'unit_scripting_set_emotion_animation(H, "smile")'),
    (UNITS, "unit_scripting_suspended", "unit_scripting_suspended(H, TRUE)"),
    (UNITS, "unit_scripting_set_seat", 'unit_scripting_set_seat(H, "alert")'),
    (UNITS, "unit_set_emotion", "unit_set_emotion(H, 1)"),
    (UNITS, "unit_is_playing_custom_animation", "unit_is_playing_custom_animation(H)"),
    (UNITS, "unit_get_custom_animation_time", "unit_get_custom_animation_time(H)"),
    (UNITS, "unit_start_user_animation", 'unit_start_user_animation(H, 0, "wave", TRUE)'),
    (UNITS, "unit_custom_animation_at_frame", 'unit_custom_animation_at_frame(H, 0, "wave", TRUE, 1)'),
    (UNITS, "unit_stop_custom_animation", "unit_stop_custom_animation(H)"),
    (UNITS, "unit_scripting_enter_vehicle", 'unit_scripting_enter_vehicle(H, H2, "passenger")'),
    (UNITS, "unit_scripting_exit_vehicle", "unit_scripting_exit_vehicle(H)"),
    (UNITS, "vehicle_scripting_unload", 'vehicle_scripting_unload(H, "")'),
    (UNITS, "vehicle_scripting_load_magic", 'vehicle_scripting_load_magic(H, "passenger", L)'),
    (VEHICLES, "vehicle_hover", "vehicle_hover(H, TRUE)"),
    (COMMANDS, "unit_scripting_set_maximum_vitality", "unit_scripting_set_maximum_vitality(H, 1.f, 1.f)"),
    (COMMANDS, "units_scripting_set_maximum_vitality", "units_scripting_set_maximum_vitality(L, 1.f, 1.f)"),
    (COMMANDS, "unit_scripting_set_current_vitality_of", "unit_scripting_set_current_vitality_of(H, 1.f, 1.f)"),
    (COMMANDS, "unit_scripting_set_current_vitality", "unit_scripting_set_current_vitality(H, 1.f, 1.f)"),
    (COMMANDS, "units_scripting_set_current_vitality", "units_scripting_set_current_vitality(L, 1.f, 1.f)"),
    (COMMANDS, "unit_scripting_get_health", "unit_scripting_get_health(H)"),
    (COMMANDS, "unit_scripting_get_shield", "unit_scripting_get_shield(H)"),
    (COMMANDS, "unit_scripting_get_grenade_count", "unit_scripting_get_grenade_count(H)"),
    (COMMANDS, "unit_scripting_impervious", "unit_scripting_impervious(L, TRUE)"),
    (COMMANDS, "unit_scripting_start_user_animation_list", 'unit_scripting_start_user_animation_list(L, 0, "wave", TRUE)'),
    (COMMANDS, "unit_scripting_has_weapon", "unit_scripting_has_weapon(H, 7)"),
    (COMMANDS, "unit_scripting_has_weapon_readied", "unit_scripting_has_weapon_readied(H, 7)"),
]
# The game's own helpers the calls above go through, compiled with them.
HELPERS = [(UNITS, "unit_seat_filled"), (UNITS, "unit_has_weapon_definition_index"), (UNITS, "unit_detach_from_parent"),
           (UNITS, "unit_add_weapon_to_inventory")]
# Not called here, with the reason.
NOT_CALLED = {
    "unit_solo_player_integrated_night_vision_is_active": "takes no unit",
}

ENVIRONMENT = r"""
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define UNSIGNED_LONG_MAX 0xffffffffu
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1u<<(b))
#define TEST_FLAG(f, b) (((f)&FLAG(b))!=0)
#define SET_FLAG(f, b, v) ((v) ? ((f) |= FLAG(b)) : ((f) &= ~FLAG(b)))
#define csstrlen strlen
#define csstrcpy strcpy
#define csmemset memset
#define _stricmp strcasecmp
static char const *halt_call = "";
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s in %s\n", line, what, halt_call); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line);
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
static real_vector3d const zero_vector;
#define global_zero_vector3d (&zero_vector)
static char temporary[256];
OBJECT_TYPES
OBJECT_FLAGS
OBJECT_DAMAGE_FLAGS
UNIT_FLAGS
UNIT_STATES
UNIT_ANIMATION_FLAGS
UNIT_ADD_WEAPON
UNIT_CONTROL_FLAGS
BIPED_FLAGS
ANIMATION_TYPES
#define MAXIMUM_WEAPONS_PER_UNIT 4

struct tag_block { long count; void *address; };
static void *tag_element(struct tag_block const *block, long index, long size)
{ check(index >= 0 && index < block->count, "tag block index", (int)index); return (char *)block->address + index * size; }
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)tag_element((block), (index), sizeof(type)))
struct animation_state { short index, frame_index; };
struct animation { short type, frame_count, runtime_parent_animation_index, private_key_frame_index; };
struct animation_graph { struct tag_block animations; };
struct unit_seat { char label[32]; char marker_name[32]; unsigned long flags; };
struct unit_definition { struct { struct tag_block seats; } unit; struct { struct { long index; } animation_graph; } object; };
struct weapon_definition { struct { unsigned long flags; } weapon; };
/* one layout for every object: the fields the functions under test read */
struct unit_datum
{
	long definition_index;
	struct
	{
		unsigned long flags, damage_flags;
		short type;
		long parent_object_index, first_child_object_index, next_object_index;
		short owner_team_index;
		real_vector3d translational_velocity, forward;
		real_point3d position;
		struct { long animation_graph_index; struct animation_state state; } animation;
		real maximum_shield_vitality, maximum_body_vitality, shield_vitality, body_vitality;
	} object;
	struct
	{
		unsigned long flags;
		short parent_seat_index, magic_seat_index, override_emotion_animation_index;
		short current_weapon_index, desired_weapon_index;
		long driver_object_index, gunner_object_index, player_index, actor_index;
		struct { word flags; char state, emotion_index, seat_index; } animation;
		char grenade_counts[2];
		long weapon_object_indices[MAXIMUM_WEAPONS_PER_UNIT];
		long weapon_last_used_at_game_time[MAXIMUM_WEAPONS_PER_UNIT];
		unsigned long control_flags;
	} unit;
	struct { unsigned long flags; } biped;
	struct { unsigned long flags; real_point3d hover_position; } vehicle;
};
#define object_datum unit_datum
#define biped_datum unit_datum
#define vehicle_datum unit_datum
#define weapon_datum unit_datum

/* the world: a vehicle with a rider and a unit attached to it without a seat, scenery with a unit attached to it,
a free unit, a weapon and a deleted object. A handle past the world stands for a deleted object's old index. */
enum { VEHICLE, RIDER, ATTACHED, SCENERY, ON_SCENERY, FREE, WEAPON, DELETED, OBJECT_COUNT };
static struct unit_datum objects[OBJECT_COUNT];
static boolean exists[OBJECT_COUNT];
static struct unit_seat seats[2] = {{"driver", "driver", 0}, {"passenger", "passenger", 0}};
static struct unit_definition unit_definition = {{{2, seats}}, {{0}}};
static struct animation animations[2][8];
static struct animation_graph graphs[2] = {{{3, animations[0]}}, {{8, animations[1]}}};
static void world_reset(void)
{
	long index;
	memset(objects, 0, sizeof(objects));
	memset(animations, 0, sizeof(animations));
	for (index = 0; index < OBJECT_COUNT; index++)
	{
		struct unit_datum *object = &objects[index];
		exists[index] = index != DELETED;
		object->object.type = _object_type_biped;
		object->object.parent_object_index = object->object.first_child_object_index = object->object.next_object_index = NONE;
		object->object.animation.state.index = NONE;
		object->object.maximum_body_vitality = object->object.maximum_shield_vitality = 1.f;
		object->object.body_vitality = object->object.shield_vitality = 1.f;
		object->unit.parent_seat_index = object->unit.magic_seat_index = NONE;
		object->unit.current_weapon_index = object->unit.desired_weapon_index = NONE;
		object->unit.driver_object_index = object->unit.gunner_object_index = NONE;
		object->unit.player_index = object->unit.actor_index = NONE;
		memset(object->unit.weapon_object_indices, 0xff, sizeof(object->unit.weapon_object_indices));
	}
	objects[VEHICLE].object.type = _object_type_vehicle;
	objects[SCENERY].object.type = _object_type_scenery;
	objects[WEAPON].object.type = _object_type_weapon;
	objects[WEAPON].object.flags = FLAG(_object_connected_to_map_bit);
	objects[VEHICLE].object.first_child_object_index = RIDER;
	objects[RIDER].object.parent_object_index = VEHICLE;
	objects[RIDER].unit.parent_seat_index = 0;
	objects[RIDER].object.next_object_index = ATTACHED;
	objects[ATTACHED].object.parent_object_index = VEHICLE;
	objects[SCENERY].object.first_child_object_index = ON_SCENERY;
	objects[ON_SCENERY].object.parent_object_index = SCENERY;
}
static boolean object_exists(long index) { return index >= 0 && index < OBJECT_COUNT && exists[index]; }
static void *object_try_and_get_and_verify_type(long index, unsigned long mask)
{ return object_exists(index) && (mask & FLAG(objects[index].object.type)) ? &objects[index] : NULL; }
static void *object_get_and_verify_type(long index, unsigned long mask)
{
	check(object_exists(index), "the object exists", (int)index);
	check((mask & FLAG(objects[index].object.type)) != 0, "the object is of the expected type", (int)index);
	return &objects[index];
}
#define object_get(index) ((struct unit_datum *)object_get_and_verify_type(index, _object_mask_all))
#define object_try_and_get(index) ((struct unit_datum *)object_try_and_get_and_verify_type(index, _object_mask_all))
#define unit_get(index) ((struct unit_datum *)object_get_and_verify_type(index, _object_mask_unit))
#define unit_try_and_get(index) ((struct unit_datum *)object_try_and_get_and_verify_type(index, _object_mask_unit))
#define biped_get(index) ((struct unit_datum *)object_get_and_verify_type(index, _object_mask_biped))
#define vehicle_datum_get(index) ((struct unit_datum *)object_get_and_verify_type(index, _object_mask_vehicle))
#define weapon_get(index) ((struct unit_datum *)object_get_and_verify_type(index, _object_mask_weapon))
UNIT_SCRIPTING_MISSING
static struct unit_definition *unit_definition_get(long index) { (void)index; return &unit_definition; }
static struct weapon_definition *weapon_definition_get(long index) { static struct weapon_definition d; (void)index; return &d; }
enum { ANIMATION_GRAPH_TAG = 0x616e7472 }; /* 'antr' */
/* fake: the two graphs are the only tags */
static boolean tag_index_is_group(long index, long group) { return group == ANIMATION_GRAPH_TAG && index >= 0 && index < 2; }
static struct animation_graph *animation_graph_definition_get(long index) { check(index >= 0 && index < 2, "graph", (int)index); return &graphs[index]; }

/* the list a script passes: every handle, the deleted ones too */
static long const list_handles[] = {VEHICLE, RIDER, ATTACHED, SCENERY, ON_SCENERY, FREE, WEAPON, DELETED, OBJECT_COUNT + 5};
static long object_list_get_next(long list, long *reference)
{ (void)list; return *reference < (long)NUMBEROF(list_handles) ? list_handles[(*reference)++] : NONE; }
static long object_list_get_first(long list, long *reference) { *reference = 0; return list == NONE ? NONE : object_list_get_next(list, reference); }
static long object_list_new(void) { return 0; }
static void object_list_add(long list, long index) { (void)list; check(object_exists(index), "a listed object exists", (int)index); }
struct object_iterator { long index; unsigned long mask; };
static void object_iterator_new(struct object_iterator *iterator, unsigned long mask, byte flags) { (void)flags; iterator->index = NONE; iterator->mask = mask; }
static void *object_iterator_next(struct object_iterator *iterator)
{
	while (++iterator->index < OBJECT_COUNT)
	{
		if (exists[iterator->index] && (iterator->mask & FLAG(objects[iterator->index].object.type)))
			return &objects[iterator->index];
	}
	return NULL;
}

/* what the functions under test call: each reads its unit as the game's does */
static boolean unit_animation_set_state(long unit_index, short state) { unit_get(unit_index)->unit.animation.state = (char)state; return TRUE; }
static void unit_set_animation(long unit_index, long graph, short animation)
{ struct unit_datum *unit = unit_get(unit_index); unit->object.animation.animation_graph_index = graph; unit->object.animation.state.index = animation; unit->object.animation.state.frame_index = 0; }
static void unit_exit_seat_end(long unit_index)
{
	struct unit_datum *unit = unit_get(unit_index);
	if (unit->object.parent_object_index != NONE && unit->unit.parent_seat_index != NONE)
	{
		unit_get(unit->object.parent_object_index);
		tag_element(&unit_definition.unit.seats, unit->unit.parent_seat_index, sizeof(struct unit_seat));
		unit->object.parent_object_index = NONE;
		unit->unit.parent_seat_index = NONE;
	}
}
static boolean unit_try_and_exit_seat(long unit_index)
{ struct unit_datum *unit = unit_get(unit_index); return unit->object.parent_object_index != NONE && unit->unit.parent_seat_index != NONE; }
static boolean unit_enter_seat(long unit_index, long vehicle_index, short seat_index)
{
	struct unit_datum *unit = unit_get(unit_index);
	unit_get(vehicle_index);
	tag_element(&unit_definition.unit.seats, seat_index, sizeof(struct unit_seat));
	check(unit->object.parent_object_index == NONE, "unit->object.parent_object_index==NONE", 4245);
	if (unit_index == vehicle_index)
		return FALSE;
	unit->object.parent_object_index = vehicle_index;
	unit->unit.parent_seat_index = seat_index;
	return TRUE;
}
static boolean unit_set_or_test_seat_and_weapon_label(long unit_index, char const *seat, char const *weapon, boolean change)
{ (void)seat; (void)weapon; (void)change; unit_get(unit_index); return TRUE; }
static short vehicle_scripting_find_available_seats(long vehicle_index, char const *name, long unit_index, short *seats, short maximum)
{ (void)name; (void)unit_index; (void)maximum; unit_get(vehicle_index); seats[0] = 1; return 1; }
static void coop_enemies_rider_seated(long v, long u) { (void)v; (void)u; }
static boolean coop_enemies_rider_unseated(long v, long u) { (void)v; (void)u; return FALSE; }
static void actor_erase(long a, boolean d) { (void)a; (void)d; }
static short seat_label_to_base_seat_index(char const *label) { (void)label; return 1; }
static long unit_inventory_get_weapon(long unit_index, short index) { return index == NONE ? NONE : unit_get(unit_index)->unit.weapon_object_indices[index]; }
static short unit_first_free_weapon_index(long unit_index) { unit_get(unit_index); return 0; }
static short unit_weapon_next_index(long unit_index, short current, short delta) { (void)current; (void)delta; unit_get(unit_index); return 0; }
static void unit_delete_all_weapons(long unit_index) { unit_get(unit_index); }
static boolean unit_can_use_weapon(long unit_index, long weapon_index) { unit_get(unit_index); weapon_get(weapon_index); return TRUE; }
static boolean game_engine_picking_up(long unit_index, long weapon_index) { (void)unit_index; (void)weapon_index; return TRUE; }
static void item_in_unit_inventory(long item_index, long unit_index) { (void)item_index; (void)unit_index; }
static void player_control_set_desired_weapon(long unit_index, short index) { (void)unit_index; (void)index; }
static short animation_graph_get_animation_by_name(long graph, char const *name) { (void)graph; (void)name; return 0; }
static short animation_choose_random_permutation_internal(boolean r, long graph, short animation) { (void)r; (void)graph; return animation; }
static void object_start_interpolation(long index, short ticks) { (void)ticks; object_get(index); }
static void object_compute_node_matrices_recursive(long index) { object_get(index); }
static void object_compute_node_matrices(long index) { object_get(index); }
static void object_initialize_vitality(long index, real *body, real *shield) { (void)body; (void)shield; object_get(index); }
static void object_deplete_shield(long index) { object_get(index); }
static void object_deplete_body(long index) { object_get(index); }
static real_point3d *object_get_origin(long index, real_point3d *origin) { *origin = object_get(index)->object.position; return origin; }
static void object_detach(long index)
{
	struct unit_datum *object = object_get(index);
	check(object->object.parent_object_index != NONE, "a detached object has a parent", (int)index);
	object->object.parent_object_index = NONE;
}
static void object_set_position(long index, real_point3d const *p, real_vector3d const *f, real_vector3d const *u) { (void)f; (void)u; object_get(index)->object.position = *p; }
static void object_set_visibility(long index, boolean visible) { (void)visible; object_get(index); }
static void object_disconnect_from_map(long index) { object_get(index); }
static void scenario_ensure_point_within_world(real_point3d *point) { (void)point; }
static real_vector3d *vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v)
{ v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z; return v; }
static real normalize3d(real_vector3d *v) { real m = sqrtf(v->i * v->i + v->j * v->j + v->k * v->k); if (m > 0.f) { v->i /= m; v->j /= m; v->k /= m; } return m; }
static real_vector3d *scale_vector3d(real_vector3d const *a, real s, real_vector3d *r) { r->i = a->i * s; r->j = a->j * s; r->k = a->k * s; return r; }
static real_vector3d *add_vectors3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *r) { r->i = a->i + b->i; r->j = a->j + b->j; r->k = a->k + b->k; return r; }
static char *strlwr(char *s) { char *c; for (c = s; *c; c++) if (*c >= 'A' && *c <= 'Z') *c += 'a' - 'A'; return s; }
static void console_warning(char const *format, ...) { (void)format; }
static void error(short priority, char const *format, ...) { (void)priority; (void)format; }
#define _error_silent 0
static char const *tag_get_name(long index) { (void)index; return "tag"; }
/* the co-op hooks: none of them looks at the unit in a game without co-op */
static void coop_scripts_suspend_followers(long u, boolean s) { (void)u; (void)s; }
static void coop_scripts_board_followers(long u, long v, char const *s) { (void)u; (void)v; (void)s; }
static void coop_scripts_exit_followers(long u, long v) { (void)u; (void)v; }
static boolean network_coop_set_players_vitality(long u, boolean m, real b, real s) { (void)u; (void)m; (void)b; (void)s; return FALSE; }
static void network_coop_note_unit_open(long u, boolean o) { (void)u; (void)o; }
static void network_coop_note_unit_animation(long u, long g, short a, boolean i) { (void)u; (void)g; (void)a; (void)i; }
static void network_coop_note_unit_animation_frame(long u, short f) { (void)u; (void)f; }
static void network_actors_note_user_animation(long u, long g, short a, boolean i) { (void)u; (void)g; (void)a; (void)i; }
static void network_coop_vehicle_dropped(long u, long p) { (void)u; (void)p; }
PROTOTYPES
PRODUCTION

static long const handles[] = {NONE, DELETED, OBJECT_COUNT + 5, ATTACHED, ON_SCENERY, RIDER, VEHICLE, SCENERY, WEAPON, FREE};
static char const *const handle_names[] = {"none", "a deleted unit", "a deleted unit's old index", "a unit attached without a seat",
	"a unit attached to scenery", "a rider", "a vehicle", "scenery", "a weapon", "a free unit"};
#define L 0
int main(int argc, char **argv)
{
	unsigned first, second;
	char const *only = argc > 1 ? argv[1] : "";
	for (first = 0; first < NUMBEROF(handles); first++)
	{
		for (second = 0; second < NUMBEROF(handles); second++)
		{
			long H = handles[first], H2 = handles[second];
			/* a function documented to take a unit is not given another kind of object: the script
			compiler refuses that */
			if (H == SCENERY || H == WEAPON || H2 == SCENERY || H2 == WEAPON)
				continue;
			(void)H2;
CALLS
		}
	}
	if (!strcmp(only, "") || !strcmp(only, "died"))
	{
		/* a unit attached to scenery, or to a vehicle without a seat, dies: unit_died detaches it */
		world_reset();
		halt_call = "unit_detach_from_parent, attached to scenery";
		unit_detach_from_parent(ON_SCENERY);
		EXPECT(objects[ON_SCENERY].object.parent_object_index == NONE);
		halt_call = "unit_detach_from_parent, attached to a vehicle";
		unit_detach_from_parent(ATTACHED);
		EXPECT(objects[ATTACHED].object.parent_object_index == NONE);
	}
	if (!strcmp(only, "") || !strcmp(only, "unload"))
	{
		/* the unload still takes the rider out and leaves the attached unit */
		world_reset();
		halt_call = "vehicle_scripting_unload with an attached unit";
		EXPECT(vehicle_scripting_unload(VEHICLE, "") == 1);
		EXPECT(unit_scripting_vehicle_test_seat(VEHICLE, "driver", RIDER));
	}
	if (!strcmp(only, "") || !strcmp(only, "load"))
	{
		/* a list with deleted units in it still loads its first free unit */
		world_reset();
		halt_call = "vehicle_scripting_load_magic with deleted units listed";
		EXPECT(vehicle_scripting_load_magic(VEHICLE, "passenger", L) == 1);
		EXPECT(objects[ON_SCENERY].object.parent_object_index == SCENERY);
	}
	if (!strcmp(only, "") || !strcmp(only, "graph"))
	{
		/* a custom animation of one graph started over one of a larger graph */
		world_reset();
		halt_call = "unit_start_user_animation over another graph's animation";
		objects[FREE].unit.animation.state = _unit_state_user_animation;
		objects[FREE].object.animation.animation_graph_index = 1;
		objects[FREE].object.animation.state.index = 6;
		EXPECT(unit_start_user_animation(FREE, 0, "wave", FALSE));
		EXPECT(objects[FREE].object.animation.animation_graph_index == 0 && objects[FREE].object.animation.state.index == 0);
		/* and within one graph the key frame still holds the next animation back */
		world_reset();
		objects[FREE].unit.animation.state = _unit_state_user_animation;
		objects[FREE].object.animation.state.index = 1;
		animations[0][1].private_key_frame_index = 5;
		EXPECT(!unit_start_user_animation(FREE, 0, "wave", FALSE));
	}
	if (!strcmp(only, "") || !strcmp(only, "time"))
	{
		/* the time left of a custom animation that has none */
		world_reset();
		halt_call = "unit_get_custom_animation_time with no animation";
		objects[FREE].unit.animation.state = _unit_state_user_animation;
		EXPECT(unit_get_custom_animation_time(FREE) == 0);
		objects[FREE].object.animation.state.index = 1;
		animations[0][1].frame_count = 30;
		objects[FREE].object.animation.state.frame_index = 10;
		EXPECT(unit_get_custom_animation_time(FREE) > 0);
	}
	if (!strcmp(only, "") || !strcmp(only, "weapon"))
	{
		/* an object that is not a weapon is refused, not carried; a weapon is carried */
		world_reset();
		halt_call = "unit_add_weapon_to_inventory with scenery";
		EXPECT(!unit_add_weapon_to_inventory(FREE, SCENERY, _unit_add_weapon_normal));
		EXPECT(unit_add_weapon_to_inventory(FREE, WEAPON, _unit_add_weapon_normal));
		EXPECT(objects[FREE].unit.weapon_object_indices[0] == WEAPON);
	}
	puts("ok");
	return 0;
}
"""


def _prototype(path: str, name: str) -> str:
    text = probe_source.function(path, name)
    return text[:text.index("{")].strip() + ";"


def _program() -> str:
    names = [(path, name) for path, name, _ in SCRIPT_CALLS] + HELPERS
    calls = "\n".join(f'\t\t\tif (!strcmp(only, "") || !strcmp(only, "{name}"))\n'
                      f'\t\t\t{{ world_reset(); halt_call = "{name}"; (void){call}; }}'
                      for _, name, call in SCRIPT_CALLS if "H2" in call)
    calls += "\n\t\t\tif (second) continue;\n"
    calls += "\n".join(f'\t\t\tif (!strcmp(only, "") || !strcmp(only, "{name}"))\n'
                       f'\t\t\t{{ world_reset(); halt_call = "{name}"; (void){call}; }}'
                       for _, name, call in SCRIPT_CALLS if "H2" not in call)
    calls = calls.replace('halt_call = "', 'printf("%s / %s: ", handle_names[first], handle_names[second]); halt_call = "')
    calls = calls.replace('; }', '; puts(halt_call); }')
    enums = {
        "OBJECT_TYPES": ("source/objects/object_types.h", "_object_type_biped"),
        "OBJECT_FLAGS": ("source/objects/objects.h", "_object_connected_to_map_bit"),
        "OBJECT_DAMAGE_FLAGS": ("source/objects/objects.h", "_object_dead_bit"),
        "UNIT_FLAGS": ("source/units/units.h", "_unit_not_enterable_by_player_bit"),
        "UNIT_STATES": ("source/units/units.h", "_unit_state_user_animation"),
        "UNIT_ANIMATION_FLAGS": ("source/units/units.h", "_unit_animation_postpone_weapon_ik_until_interpolation_ends_bit"),
        "UNIT_ADD_WEAPON": ("source/units/units.h", "_unit_add_weapon_replace"),
        "UNIT_CONTROL_FLAGS": ("source/units/units.h", "_unit_control_weapon_primary_trigger_bit"),
        "BIPED_FLAGS": ("source/units/bipeds.h", "_biped_airborne_bit"),
        "ANIMATION_TYPES": ("source/models/model_animation_definitions.h", "_animation_base"),
    }
    program = ENVIRONMENT
    for marker, (path, member) in enums.items():
        program = program.replace(marker + "\n", probe_source.enumeration(path, member) + "\n")
    missing = probe_source.macro("source/units/units.h", "unit_scripting_missing") \
        if "unit_scripting_missing" in probe_source.read("source/units/units.h") else ""
    program = program.replace("UNIT_SCRIPTING_MISSING", missing)
    program = program.replace("PROTOTYPES", "\n".join(_prototype(path, name) for path, name in names))
    program = program.replace("PRODUCTION", "\n".join(probe_source.function(path, name) for path, name in names))
    return program.replace("CALLS", calls)


@pytest.fixture(scope="module")
def probe():
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(_program(), encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True,
                 relaxed=["unused-function", "unused-variable", "unused-but-set-variable", "unused-value"])
        yield exe


CASES = [name for _, name, _ in SCRIPT_CALLS] + ["unload", "load", "died", "graph", "time", "weapon"]


@pytest.mark.parametrize("name", CASES)
def test_no_unit_stops_the_game(probe, name):
    out = subprocess.run([str(probe), name], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.rstrip().endswith("ok"), out.stdout[-600:] + out.stderr[-600:]


def test_every_script_unit_function_is_called():
    """A function a script reaches with a unit or a vehicle is in the table (or named as left out): the names come
    from the script library's own table of evaluators."""
    library = probe_source.read("source/hs/hs.c")
    rows = [line for line in library.splitlines() if line.startswith("HS_EVALUATE_") and "_evaluate," in line]
    reached = {name for line in rows for name in re.findall(r"\b(?:units?|vehicle)_\w+", line.partition(",")[2])}
    assert len(reached) > 30, sorted(reached)
    called = {name for _, name, _ in SCRIPT_CALLS} | set(NOT_CALLED)
    assert not reached - called, sorted(reached - called)


def test_a_leaping_unit_does_not_read_a_deleted_target():
    """`biped.impact_target_object_index` is not cleared when its object is deleted, so every read of it tests
    that the object is still there."""
    text = probe_source.mask(probe_source.read(BIPEDS))
    reads = [m.start() for m in re.finditer(r"\bobject_get\(\s*biped->biped\.impact_target_object_index\)", text)]
    guard = re.search(r"object_try_and_get\(\s*biped->biped\.impact_target_object_index\)", text)
    assert reads and guard and guard.start() < reads[0], "the target is read without object_try_and_get first"


def test_a_place_outside_the_level_is_not_taken():
    """`biped_fix_position` tests a place's cluster before `collision_fix_pill` moves it, so the place it ends with
    can be outside every cluster: it is passed over, not asserted on."""
    text = probe_source.mask(probe_source.function(BIPEDS, "biped_fix_position"))
    assert not re.search(r"match_assert\([^;]*fixed_location\.cluster_index", text)
    assert re.search(r"if \(fixed_location\.cluster_index\s*==\s*NONE\)\s*continue;", text)
