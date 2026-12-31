"""Objects, lights, devices and vehicle physics must not halt on data the game can hold.

Shipped builds halt on a failed assertion. Each test compiles the game's own function and gives it the case that
halted:

- a light an effect made, drawn in the tick it was made in, when the light has no duration (0 divided by 0);
- a device that got no memory for its nodes, given up before its type's new procs ran (its groups are still 0);
- a unit whose tag gives a motion sensor blip size that is none of the three, run over by a vehicle;
- a vehicle with a rider, attached as deep as the list of damaged objects is long, hit by a shot;
- a map with more devices that need a group of their own than the device groups hold.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

COMMON = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
"""


def run_probe(code: str, halts: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(COMMON + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    if halts:
        assert out.returncode == 3 and "HALT" in out.stdout, out.stdout + out.stderr
        return
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


LIGHTS = "source/objects/object_lights.c"

LIGHT_PROBE = r"""
PRODUCTION
/* the game's check of a color (bitmap_utilities.c): each part from 0 to 1, which a part that is not a number fails */
static boolean valid_part(real part) { return part >= 0.0f && part <= 1.0f; }
int main(void)
{
	/* the durations of the stock effect lights, in ticks; the first is the Scorpion's cannon fire */
	static real const durations[] = { 0.0f, 4.5f, 30.0f, 45.0f };
	int index;
	long elapsed;

	for (index = 0; index < (int)NUMBEROF(durations); index++)
	{
		real duration = durations[index];

		/* the light is drawn while it is no older than its duration */
		for (elapsed = 0; (real)elapsed <= duration; elapsed++)
		{
			real progress = light_transition_progress((real)elapsed, duration);
			/* the linear fade, as lights_preprocess_scene applies it to a color part of 1 */
			real intensity = 1.0f - progress;

			match_assert("object_lights.c", 0x1BB, valid_part(intensity));
			if (duration > 0.0f)
			{
				real retail = (real)elapsed / duration;

				EXPECT(!memcmp(&progress, &retail, sizeof(real)));
			}
			else
			{
				EXPECT(progress == 1.0f);
			}
		}
	}
	puts("ok");
	return 0;
}
"""


RETAIL_PROGRESS = "static real light_transition_progress(real elapsed, real duration) { return elapsed / duration; }"


def test_a_light_with_no_duration_drawn_in_its_first_tick_has_a_color():
    run_probe(LIGHT_PROBE.replace("PRODUCTION", probe_source.function(LIGHTS, "light_transition_progress")))
    # (the division as it was halts in the same probe)
    run_probe(LIGHT_PROBE.replace("PRODUCTION", RETAIL_PROGRESS), halts=True)
    probe_source.assert_reaches(LIGHTS, "lights_preprocess_scene", "light_transition_progress")


OBJECTS = "source/objects/objects.c"
DEVICES = "source/devices/devices.c"

ABANDON_PROBE = r"""
typedef unsigned short word;
DEVICE_FLAGS
DEVICE_GROUP
struct data_array { int unused; };
struct device_datum { struct { short power_group_index, position_group_index; } device; };
/* two runtime groups, the first device's, in slots 0 and 1 */
static struct device_group_datum groups[4];
static struct data_array groups_data, headers_data;
static struct data_array *device_groups_data = &groups_data, *object_header_data = &headers_data;
static struct device_datum new_device;
static int headers_deleted;
static void *datum_get(struct data_array *data, long index)
{
	(void)data;
	/* (as data.c: a slot that is not in use halts) */
	match_assert("data.c", 1, index >= 0 && index < (long)NUMBEROF(groups) && groups[index].identifier);
	return &groups[index];
}
static void datum_delete(struct data_array *data, long index) { (void)data; groups[index].identifier = 0; }
static struct device_datum *device_get(long index) { (void)index; return &new_device; }
static void object_header_delete(struct data_array *data, long index) { (void)data; (void)index; headers_deleted++; }
static void device_group_delete(short group_index);
DEVICE_DELETE
/* (a machine's delete procs: the device's is the only one that does anything) */
static void object_type_delete(long object_index) { device_delete(object_index); }
ABANDON
int main(void)
{
	groups[0].identifier = groups[1].identifier = 1;
	groups[0].flags = groups[1].flags = FLAG(_device_group_runtime_bit);

	/* no memory for the new machine's nodes: its datum is zeros and device_new never ran */
	memset(&new_device, 0, sizeof(new_device));
	object_new_abandon(7, FALSE);
	EXPECT(headers_deleted == 1);
	EXPECT(groups[0].identifier && groups[1].identifier);

	/* one whose new procs ran and failed later gives its groups back as before (none yet: device_new's NONE) */
	new_device.device.power_group_index = NONE;
	new_device.device.position_group_index = NONE;
	object_new_abandon(7, TRUE);
	EXPECT(headers_deleted == 2);
	EXPECT(groups[0].identifier && groups[1].identifier);
	puts("ok");
	return 0;
}
"""

RETAIL_ABANDON = """static void object_new_abandon(long object_index, boolean type_new_called)
{ (void)type_new_called; object_type_delete(object_index); object_header_delete(object_header_data, object_index); }"""


def test_a_device_given_up_before_its_new_procs_ran_takes_no_device_group_with_it():
    probe = (ABANDON_PROBE
             .replace("DEVICE_FLAGS", probe_source.enumeration(DEVICES, "_device_group_runtime_bit"))
             .replace("DEVICE_GROUP", probe_source.structure(DEVICES, "device_group_datum"))
             .replace("DEVICE_DELETE", probe_source.function(DEVICES, "device_delete") + "\n"
                      + probe_source.function(DEVICES, "device_group_delete")))
    run_probe(probe.replace("ABANDON", probe_source.function(OBJECTS, "object_new_abandon")))
    # (deleting the type's part whether or not it was made, as it was, halts in the same probe)
    run_probe(probe.replace("ABANDON", RETAIL_ABANDON), halts=True)
    probe_source.assert_reaches(OBJECTS, "object_new", "object_new_abandon")


PHYSICS = "source/physics/physics.c"

BLIP_PROBE = r"""
#define VALID_INDEX(index, count) (index>=0 && index<count)
PRODUCTION
int main(void)
{
	/* medium, small, large: as they were */
	EXPECT(physics_vehicle_killed_unit_damage_scale(0) == 0.5f);
	EXPECT(physics_vehicle_killed_unit_damage_scale(1) == 0.25f);
	EXPECT(physics_vehicle_killed_unit_damage_scale(2) == 1.0f);
	/* a size from a map's tag that is none of them is medium */
	EXPECT(physics_vehicle_killed_unit_damage_scale(3) == 0.5f);
	EXPECT(physics_vehicle_killed_unit_damage_scale(-1) == 0.5f);
	EXPECT(physics_vehicle_killed_unit_damage_scale(32767) == 0.5f);
	puts("ok");
	return 0;
}
"""

RETAIL_BLIP = """static real physics_vehicle_killed_unit_damage_scale(short blip_type)
{
	static real scales[] = { 0.5f, 0.25f, 1.0f };
	match_assert("physics.c", 830, blip_type>=0 && blip_type<NUMBEROF(scales));
	return scales[blip_type];
}"""


def test_a_vehicle_may_run_over_a_unit_with_an_unknown_blip_size():
    run_probe(BLIP_PROBE.replace("PRODUCTION", probe_source.function(PHYSICS, "physics_vehicle_killed_unit_damage_scale")))
    run_probe(BLIP_PROBE.replace("PRODUCTION", RETAIL_BLIP), halts=True)
    probe_source.assert_reaches(PHYSICS, "physics_compute_biped_collision", "physics_vehicle_killed_unit_damage_scale")


DAMAGE = "source/objects/damage.c"

RIDERS_PROBE = r"""
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
enum { _object_type_biped, _object_type_vehicle };
enum { _damage_bypasses_shields_bit };
struct object_datum { struct { short type; long next_object_index; } object; };
struct unit_datum { struct { long player_index, driver_object_index; } unit; };
struct damage_data { unsigned long flags; };
/* the vehicle's two children: its driver (a biped, object 1) and a weapon (object 2) */
static struct object_datum children[3] = { { { 0, NONE } }, { { _object_type_biped, 2 } }, { { 5, NONE } } };
static struct unit_datum driver = { { NONE, NONE } }, the_vehicle = { { NONE, 1 } };
static int damaged;
static struct object_datum *object_get(long index) { return &children[index]; }
static struct unit_datum *unit_get(long index) { (void)index; return &driver; }
static void object_cause_damage(struct damage_data *damage, long object_index, long a, long b, long c, void *d)
{ (void)a; (void)b; (void)c; (void)d; EXPECT(object_index == 1 && TEST_FLAG(damage->flags, _damage_bypasses_shields_bit)); damaged++; }
int main(void)
{
	struct damage_data shot = { 0 }, *damage = &shot;
	struct unit_datum *vehicle = &the_vehicle;
	/* the list is full: the vehicle and the 15 objects it hangs off, which object_cause_damage listed above */
	long damaged_object_indices[16];
	short damaged_object_count = (short)NUMBEROF(damaged_object_indices);
	long child_object_index = 1;

	(void)damaged_object_indices;
	while (child_object_index != NONE)
	RIDERS
	EXPECT(damaged == 1 && damaged_object_count == 16 && !shot.flags);
	puts("ok");
	return 0;
}
"""

RIDERS = "vehicle_definition->unit.child_damage_fraction;"
RETAIL_ROOM = ('\t\t\t\tmatch_assert("damage.c", 0x3AB, damaged_object_count<sizeof(damaged_object_indices)/sizeof(long));\n'
               "\t\t\t\tif (child_object->object.type == _object_type_biped)")


def test_a_shot_may_hit_a_vehicle_with_a_rider_when_the_damaged_object_list_is_full():
    """`object_cause_damage` lists the object and its parents, up to the list's length, so a full list is a state
    the game can be in. Its loop over a vehicle's riders adds nothing to the list and must not ask for room."""
    def loop_body() -> str:
        # (from the loop's opening brace: the block is found by the statement before the loop)
        found = probe_source.block(DAMAGE, RIDERS)
        return found[found.index("{"):]

    run_probe(RIDERS_PROBE.replace("RIDERS", loop_body()))
    with probe_source.mutating(DAMAGE, "\t\t\t\tif (child_object->object.type == _object_type_biped)", RETAIL_ROOM):
        retail = loop_body()
    run_probe(RIDERS_PROBE.replace("RIDERS", retail), halts=True)


GROUPS_PROBE = r"""
typedef unsigned short word;
#define error(...) (reports++)
enum { _error_silent };
SCENARIO_FLAGS
DEVICE_FLAGS
DEVICE_GROUP
struct data_array { int unused; };
struct _device_datum { unsigned long flags; short power_group_index; real power, power_velocity;
	short position_group_index; real position, position_velocity; };
struct device_datum { long definition_index; struct _device_datum device; };
struct scenario_device_datum { short power_group_index, position_group_index; unsigned long flags; };
/* (the game's table holds 1,024) */
static struct device_group_datum groups[3];
static struct data_array groups_data;
static struct data_array *device_groups_data = &groups_data;
static struct device_datum devices[4];
static int reports;
static long datum_new(struct data_array *data)
{
	long index;

	(void)data;
	for (index = 0; index < (long)NUMBEROF(groups); index++)
	{
		if (!groups[index].identifier) { groups[index].identifier = 1; return index; }
	}
	return NONE;
}
static void *datum_get(struct data_array *data, long index)
{
	(void)data;
	match_assert("data.c", 1, index >= 0 && index < (long)NUMBEROF(groups) && groups[index].identifier);
	return &groups[index];
}
static struct device_datum *device_get(long index) { return &devices[index]; }
static void *device_definition_get(long index) { (void)index; return NULL; }
PRODUCTION
int main(void)
{
	struct scenario_device_datum closed_door = { NONE, NONE, 0 };
	struct scenario_device_datum open_and_off = { NONE, NONE,
		FLAG(_scenario_device_initially_open_bit) | FLAG(_scenario_device_initially_off_bit) };
	struct scenario_device_datum grouped = { NONE, 0, 0 };

	/* the first device takes two of the three groups, as ever */
	device_add_scenario_information(0, &closed_door);
	EXPECT(devices[0].device.power_group_index == 0 && devices[0].device.position_group_index == 1);
	EXPECT(devices[0].device.power == 1.0f && devices[0].device.position == 0.0f && !reports);
	EXPECT(device_can_change_position(0));

	/* the second gets the last one for its power and none for its position */
	device_add_scenario_information(1, &open_and_off);
	EXPECT(devices[1].device.power_group_index == 2 && devices[1].device.position_group_index == NONE);
	EXPECT(devices[1].device.power == 0.0f && devices[1].device.position == 1.0f && reports == 1);
	EXPECT(!device_can_change_position(1));

	/* the third gets none, and starts as its own groups would have started it */
	device_add_scenario_information(2, &closed_door);
	EXPECT(devices[2].device.power_group_index == NONE && devices[2].device.position_group_index == NONE);
	EXPECT(devices[2].device.power == 1.0f && devices[2].device.position == 0.0f);
	EXPECT(!device_can_change_position(2));

	/* one in a scenario position group that got no power group of its own still answers, by its own power */
	device_add_scenario_information(3, &grouped);
	EXPECT(devices[3].device.power_group_index == NONE && devices[3].device.position_group_index == 0);
	EXPECT(device_can_change_position(3));
	puts("ok");
	return 0;
}
"""


def test_a_map_may_have_more_ungrouped_devices_than_device_groups():
    production = "\n".join(probe_source.function(DEVICES, name) for name in (
        "device_group_new", "device_add_scenario_information", "device_can_change_position"))
    probe = (GROUPS_PROBE
             .replace("SCENARIO_FLAGS", probe_source.enumeration("source/devices/devices.h", "_scenario_device_initially_open_bit"))
             .replace("DEVICE_FLAGS", probe_source.enumeration(DEVICES, "_device_group_runtime_bit"))
             .replace("DEVICE_GROUP", probe_source.structure(DEVICES, "device_group_datum")))
    run_probe(probe.replace("PRODUCTION", production))
    with probe_source.mutating(DEVICES, "\t\tstatic boolean reported = FALSE;",
                               '\t\tstatic boolean reported = FALSE;\n\t\tmatch_vassert("devices.c", 0x311, FALSE, "no more free device groups");'):
        halting = "\n".join(probe_source.function(DEVICES, name) for name in (
            "device_group_new", "device_add_scenario_information", "device_can_change_position"))
    run_probe(probe.replace("PRODUCTION", halting), halts=True)
