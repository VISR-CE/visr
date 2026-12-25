"""A script naming an object or a device group that is not there must not stop the game.

Bug class: a function a level script calls reads its object with `object_get` (or `scenery_get`), dereferences
the result of a failed `unit_try_and_get`, or reads a device group with `datum_get`, without testing that the
object or group exists. Shipped builds halt on the failed assertion. A script's name gives none once its object is
deleted or was never created, an object list a script keeps in a global holds a deleted object's index, and a
script's device group index is map data nothing checks.

The probe compiles the game's own functions over a small world and calls each with every kind of handle: none, a
deleted object, an index past the objects, scenery, a player's unit, a unit that is nobody's, a device and a
weapon. Any failed assertion ends the program. Unit and vehicle functions are in `test_unit_script_halts.py`.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from probekit import cc
from probekit import source as probe_source

SCENERY = "source/objects/scenery.c"
DAMAGE = "source/objects/damage.c"
PLAYERS = "source/game/players.c"
DEVICES = "source/devices/devices.c"

# (file, function, call): H stands for each object handle in turn, G for each device group index, L for the list
# of every handle.
SCRIPT_CALLS = [
    (SCENERY, "scenery_get_animation_time", "scenery_get_animation_time(H)"),
    (DAMAGE, "object_cannot_take_damage", "object_cannot_take_damage(L)"),
    (DAMAGE, "object_can_take_damage", "object_can_take_damage(L)"),
    (PLAYERS, "player_add_equipment", "player_add_equipment(H, 0, TRUE)"),
    (DEVICES, "device_group_get_value", "device_group_get_value(G)"),
    (DEVICES, "device_group_set_actual_value", "device_group_set_actual_value(G, 1.f)"),
    (DEVICES, "device_group_set_desired_value", "device_group_set_desired_value(G, 1.f)"),
    (DEVICES, "device_group_change_only_once_more_set", "device_group_change_only_once_more_set(G, TRUE)"),
]
# The game's own helpers the calls above go through, compiled with them.
HELPERS: list[tuple[str, str]] = [(DEVICES, "device_group_change")]

ENVIRONMENT = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1u<<(b))
#define TEST_FLAG(f, b) (((f)&FLAG(b))!=0)
#define SET_FLAG(f, b, v) ((v) ? ((f) |= FLAG(b)) : ((f) &= ~FLAG(b)))
static char const *halt_call = "";
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s in %s\n", line, what, halt_call); exit(3); } }
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
OBJECT_DAMAGE_FLAGS
DEVICE_FLAGS
#define NUMBER_OF_UNIT_GRENADE_TYPES 2

struct tag_block { long count; void *address; };
static void *tag_element(struct tag_block const *block, long index, long size)
{ check(index >= 0 && index < block->count, "tag block index", (int)index); return (char *)block->address + index * size; }
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)tag_element((block), (index), sizeof(type)))
struct animation { short frame_count; };
struct animation_graph { struct tag_block animations; };
static struct animation animations[2] = {{30}, {40}};
static struct animation_graph graph = {2, animations};
static struct animation_graph *animation_graph_definition_get(long index) { check(index == 0, "animation graph", (int)index); return &graph; }

/* one layout per kind of object, sharing storage: the fields the functions under test read */
struct object_data
{
	unsigned long flags, damage_flags;
	real shield_vitality, body_vitality;
	struct { long animation_graph_index; struct { short index, frame_index; } state; } animation;
};
struct object_datum { long definition_index; struct object_data object; };
struct scenery_datum { struct object_datum object; unsigned long flags; };
struct unit_datum
{
	long definition_index;
	struct object_data object;
	struct { long player_index; byte grenade_counts[NUMBER_OF_UNIT_GRENADE_TYPES]; } unit;
};
struct device_datum
{
	long definition_index;
	struct object_data object;
	struct { unsigned long flags; real power, power_velocity, position, position_velocity; short power_group_index, position_group_index; } device;
};
union world_object { struct object_datum object; struct scenery_datum scenery; struct unit_datum unit; struct device_datum device; };
enum { _kind_scenery, _kind_unit, _kind_device, _kind_weapon };
enum { DELETED, SCENERY, PLAYER_UNIT, LONE_UNIT, DEVICE, WEAPON, OBJECT_COUNT };
#define _object_mask_scenery FLAG(_kind_scenery)
#define _object_mask_unit FLAG(_kind_unit)
#define _object_mask_device FLAG(_kind_device)
#define _object_mask_all 0xffffffffu
static union world_object objects[OBJECT_COUNT];
static short const kinds[OBJECT_COUNT] = {_kind_unit, _kind_scenery, _kind_unit, _kind_unit, _kind_device, _kind_weapon};
static boolean present(long index) { return index > DELETED && index < OBJECT_COUNT; }
static void *object_try_and_get_and_verify_type(long index, unsigned long mask)
{ return present(index) && (mask & FLAG(kinds[index])) ? &objects[index] : NULL; }
static void *object_get_and_verify_type(long index, unsigned long mask)
{
	check(present(index), "an object that is not there", (int)index);
	check((mask & FLAG(kinds[index])) != 0, "an object of another type", (int)index);
	return &objects[index];
}
#define object_get(index) ((struct object_datum *)object_get_and_verify_type((index), _object_mask_all))
#define object_try_and_get(index) ((struct object_datum *)object_try_and_get_and_verify_type((index), _object_mask_all))
#define scenery_get(index) ((struct scenery_datum *)object_get_and_verify_type((index), _object_mask_scenery))
#define scenery_try_and_get(index) ((struct scenery_datum *)object_try_and_get_and_verify_type((index), _object_mask_scenery))
#define unit_get(index) ((struct unit_datum *)object_get_and_verify_type((index), _object_mask_unit))
#define unit_try_and_get(index) ((struct unit_datum *)object_try_and_get_and_verify_type((index), _object_mask_unit))

/* the list of every handle, as a script's global keeps it past an object's deletion */
static long const handles[] = {NONE, DELETED, OBJECT_COUNT + 5, SCENERY, PLAYER_UNIT, LONE_UNIT, DEVICE, WEAPON};
static char const *const handle_names[] = {"none", "a deleted object", "an index past the objects", "scenery",
	"a player's unit", "a unit that is nobody's", "a device", "a weapon"};
#define L 0
static long object_list_get_next(long list, long *reference)
{ (void)list; return *reference < (long)NUMBEROF(handles) ? handles[(*reference)++] : NONE; }
static long object_list_get_first(long list, long *reference)
{
	*reference = 1; /* (the first handle is none, which ends a list) */
	return object_list_get_next(list, reference);
}
struct object_iterator { unsigned long mask; long index; };
static void object_iterator_new(struct object_iterator *iterator, unsigned long mask, byte flags)
{ (void)flags; iterator->mask = mask; iterator->index = NONE; }
static void *object_iterator_next(struct object_iterator *iterator)
{
	while (++iterator->index < OBJECT_COUNT)
	{
		if (present(iterator->index) && (iterator->mask & FLAG(kinds[iterator->index])))
			return &objects[iterator->index];
	}
	return NULL;
}

/* two device groups, the second deleted */
struct data_array { long count; };
DEVICE_GROUP_DATUM
static struct device_group_datum groups[2];
static struct data_array group_array = {2};
static struct data_array *device_groups_data = &group_array;
static void *datum_try_and_get(struct data_array *data, long index)
{ return index >= 0 && index < data->count && groups[index].identifier ? &groups[index] : NULL; }
static void *datum_get(struct data_array *data, long index)
{ void *datum = datum_try_and_get(data, index); check(datum != NULL, "a datum that is not there", (int)index); return datum; }
struct device_definition { struct { struct { long index; } repowered_effect, depowered_effect; } device; };
static struct device_definition device_definition;
static struct device_definition *device_definition_get(long index) { (void)index; return &device_definition; }
static long effects;
static void device_effect_new(long device, long effect) { (void)device; (void)effect; effects++; }
static boolean network_coop_devices_remote(void) { return FALSE; }
static void network_coop_note_device_snap(short group) { (void)group; }

/* a scenario with one starting profile, and the weapons it gives */
struct scenario_starting_weapon { struct { long index; } weapon; };
struct scenario_starting_profile
{
	struct scenario_starting_weapon primary_weapon, secondary_weapon;
	real starting_shield_modifier, starting_health_modifier;
	byte grenade_counts[NUMBER_OF_UNIT_GRENADE_TYPES];
};
struct scenario { struct tag_block starting_profiles; };
static struct scenario_starting_profile profile = {{{7}}, {{NONE}}, 1.f, 1.f, {2, 1}};
static struct scenario scenario = {{1, &profile}};
static struct scenario *global_scenario_get(void) { return &scenario; }
static long weapons_created;
static long create_weapon(struct scenario_starting_weapon *weapon, long unit) { (void)weapon; (void)unit; weapons_created++; return WEAPON; }
static boolean unit_add_weapon_to_inventory(long unit, long weapon, long mode) { (void)unit; (void)weapon; (void)mode; return TRUE; }
static void unit_delete_all_weapons(long unit) { (void)unit; }
static void object_delete(long object) { (void)object; }
static void error(long priority, char const *format, ...) { (void)priority; (void)format; }

static void world_reset(void)
{
	memset(objects, 0, sizeof(objects));
	memset(groups, 0, sizeof(groups));
	objects[SCENERY].scenery.flags = FLAG(0);
	objects[SCENERY].scenery.object.object.animation.state.index = 1;
	objects[SCENERY].scenery.object.object.animation.state.frame_index = 10;
	objects[PLAYER_UNIT].unit.unit.player_index = 0;
	objects[LONE_UNIT].unit.unit.player_index = NONE;
	objects[DEVICE].device.device.power_group_index = 0;
	objects[DEVICE].device.device.position_group_index = 0;
	groups[0].identifier = 1;
	effects = weapons_created = 0;
}
PROTOTYPES
PRODUCTION

static short const group_indices[] = {NONE, 0, 1, 50, -7};
int main(int argc, char **argv)
{
	unsigned first;
	char const *only = argc > 1 ? argv[1] : "";
	setvbuf(stdout, NULL, _IONBF, 0);
	for (first = 0; first < NUMBEROF(handles); first++)
	{
		long H = handles[first];
		short G = group_indices[first % NUMBEROF(group_indices)];
		(void)H; (void)G;
CALLS
	}
EFFECTS
	puts("ok");
	return 0;
}
"""

# What each call still does for a handle that is there (name: C statements run after `world_reset()`).
EFFECTS = {
    "scenery_get_animation_time": """
		EXPECT(scenery_get_animation_time(SCENERY) == 40 - 10 - 2);
		EXPECT(scenery_get_animation_time(NONE) == 0 && scenery_get_animation_time(DELETED) == 0);
""",
    "object_cannot_take_damage": """
		object_cannot_take_damage(L);
		EXPECT(TEST_FLAG(objects[SCENERY].object.object.damage_flags, _object_cannot_take_damage_bit));
		EXPECT(TEST_FLAG(objects[WEAPON].object.object.damage_flags, _object_cannot_take_damage_bit));
""",
    "object_can_take_damage": """
		object_cannot_take_damage(L);
		object_can_take_damage(L);
		EXPECT(!TEST_FLAG(objects[SCENERY].object.object.damage_flags, _object_cannot_take_damage_bit));
		EXPECT(!TEST_FLAG(objects[WEAPON].object.object.damage_flags, _object_cannot_take_damage_bit));
""",
    "player_add_equipment": """
		player_add_equipment(PLAYER_UNIT, 0, TRUE);
		EXPECT(weapons_created == 1 && objects[PLAYER_UNIT].unit.unit.grenade_counts[0] == 2);
		EXPECT(objects[PLAYER_UNIT].unit.object.shield_vitality == 1.f);
		player_add_equipment(LONE_UNIT, 0, TRUE);
		player_add_equipment(SCENERY, 0, TRUE);
		player_add_equipment(DELETED, 0, TRUE);
		EXPECT(weapons_created == 1);
""",
    "device_group_get_value": """
		groups[0].actual_value = 0.5f;
		EXPECT(device_group_get_value(0) == 0.5f && device_group_get_value(1) == 0.f && device_group_get_value(50) == 0.f);
""",
    "device_group_set_actual_value": """
		device_group_set_actual_value(0, 2.f);
		EXPECT(groups[0].actual_value == 1.f && objects[DEVICE].device.device.position == 1.f);
		device_group_set_actual_value(1, 1.f);
		EXPECT(groups[1].actual_value == 0.f);
""",
    "device_group_set_desired_value": """
		EXPECT(device_group_set_desired_value(0, 1.f) && groups[0].actual_value == 1.f && effects == 1);
		EXPECT(!device_group_set_desired_value(1, 1.f) && !device_group_set_desired_value(50, 1.f) && effects == 1);
""",
    "device_group_change_only_once_more_set": """
		device_group_change_only_once_more_set(0, TRUE);
		EXPECT(TEST_FLAG(groups[0].flags, _device_group_can_change_only_once_bit));
		device_group_change_only_once_more_set(1, TRUE);
		EXPECT(groups[1].flags == 0);
""",
}


def _prototype(path: str, name: str) -> str:
    text = probe_source.function(path, name)
    return text[:text.index("{")].strip() + ";"


def _program() -> str:
    names = [(path, name) for path, name, _ in SCRIPT_CALLS] + HELPERS
    calls = "\n".join(f'\t\tif (!strcmp(only, "") || !strcmp(only, "{name}"))\n'
                      f'\t\t{{ world_reset(); halt_call = "{name}"; printf("%s: {name}\\n", handle_names[first]); (void){call}; }}'
                      for _, name, call in SCRIPT_CALLS)
    effects = "\n".join(f'\tif (!strcmp(only, "") || !strcmp(only, "{name}"))\n'
                        f'\t{{ world_reset(); halt_call = "{name}, afterwards";{body}\t}}'
                        for name, body in EFFECTS.items())
    program = ENVIRONMENT
    program = program.replace("OBJECT_DAMAGE_FLAGS\n", probe_source.enumeration("source/objects/objects.h", "_object_dead_bit") + "\n")
    program = program.replace("DEVICE_FLAGS\n", probe_source.enumeration(DEVICES, "_device_group_changed_once_bit") + "\n")
    program = program.replace("DEVICE_GROUP_DATUM\n", probe_source.structure(DEVICES, "device_group_datum") + "\n")
    program = program.replace("PROTOTYPES", "\n".join(_prototype(path, name) for path, name in names))
    program = program.replace("PRODUCTION", "\n".join(probe_source.function(path, name) for path, name in names))
    return program.replace("CALLS", calls).replace("EFFECTS", effects)


@pytest.fixture(scope="module")
def probe():
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(_program(), encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True,
                 relaxed=["unused-function", "unused-variable", "unused-but-set-variable", "unused-value"])
        yield exe


@pytest.mark.parametrize("name", [name for _, name, _ in SCRIPT_CALLS])
def test_no_missing_object_stops_the_game(probe, name):
    out = subprocess.run([str(probe), name], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.rstrip().endswith("ok"), out.stdout[-600:] + out.stderr[-600:]


def test_every_call_says_what_it_still_does():
    """Each function in the table also has a check that it still works on an object that is there."""
    assert {name for _, name, _ in SCRIPT_CALLS} == set(EFFECTS)
