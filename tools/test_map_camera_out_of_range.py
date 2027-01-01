"""A camera a map describes must give a command every camera accepts.

Bug class: an assertion on a plain number that a map supplies. A cutscene camera point holds a position and a field of
view, a unit holds a field of view, and a script names a transition time. None is checked when the map loads, and every
camera command outside the allowed ranges ended the game.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SCRIPTING = "source/camera/camera_scripting.c"
CONTROL = "source/game/player_control.c"
OBSERVER = "source/camera/observer.h"

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#define __inline static inline
typedef float real;
typedef unsigned short word;
typedef unsigned char boolean;
#define match_assert(value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define _pi ((real)3.14159265358979323846f)
#define DEGREES_TO_RADIANS(angle) ((real)(((real)angle) * ((real)M_PI) / 180.f))
#define CEILING(n, ceiling) ((n) > (ceiling) ? (ceiling) : (n))
#define PIN(n, floor, ceiling) ((n) < (floor) ? (floor) : CEILING((n), (ceiling)))
#define TICKS_PER_SECOND 30
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
enum { FALSE, TRUE, NONE = -1, _camera_script_mode_point = 0, _motion_camera_event_script_set = 0 };
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real yaw, pitch, roll; } real_euler_angles3d;
struct scenario_cutscene_camera_point { real_point3d position; real_euler_angles3d orientation; real field_of_view; };
static struct scenario_cutscene_camera_point camera_points[1];
static struct { struct { long count; struct scenario_cutscene_camera_point *address; } cutscene_camera_points; } scenario = { { 1, camera_points } };
#define global_scenario_get() (&scenario)
static struct { int mode; boolean first_update; short camera_point_index; real_point3d point; real_vector3d forward, up;
	real field_of_view; long relative_object_index; real timer; } camera_script_globals;
static long camera_script_ticks;
static void vectors3d_from_euler_angles3d(real_vector3d *forward, real_vector3d *up, real_euler_angles3d const *angles)
{ (void)forward; (void)up; (void)angles; }
static void camera_script_shot(int event) { (void)event; }
static void observer_update(real seconds) { (void)seconds; }
static int coordinate_ok(real value) { return isfinite(value) && value >= -5000.f && value <= 5000.f; }
static int field_of_view_ok(real value) { return isfinite(value) && value >= 0.001f && value <= _pi / 2.f; }
/* the ranges `scripted_camera_update` asserts */
static void director_update(real seconds)
{
	(void)seconds;
	match_assert(coordinate_ok(camera_script_globals.point.x));
	match_assert(coordinate_ok(camera_script_globals.point.y));
	match_assert(coordinate_ok(camera_script_globals.point.z));
	match_assert(field_of_view_ok(camera_script_globals.field_of_view));
	match_assert(camera_script_globals.timer >= 0.f && camera_script_globals.timer <= 3600.f);
}
struct player_control { long unit_index; short zoom_level; };
struct unit_datum { long definition_index; struct { short current_weapon_index; } unit; };
struct unit_definition { struct { real camera_field_of_view; } unit; };
static struct player_control test_control;
static struct unit_datum test_unit;
static struct unit_definition test_definition;
static long weapon;
static real zoomed;
#define player_control_get(index) (&test_control)
#define unit_get(index) (&test_unit)
#define unit_definition_get(index) (&test_definition)
static long unit_inventory_get_weapon(long unit_index, short index) { (void)unit_index; (void)index; return weapon; }
static real weapon_get_field_of_view(long index, real field_of_view, short zoom_level)
{ (void)index; (void)field_of_view; (void)zoom_level; return zoomed; }
FUNCTIONS
static real point(real x, real field_of_view, short time)
{
	camera_points[0] =
		(struct scenario_cutscene_camera_point){ { x, 1.5f, -2.5f }, { 0 }, field_of_view };
	scripted_camera_set(0, (word)time, NONE);
	match_assert(camera_script_globals.point.y == 1.5f && camera_script_globals.point.z == -2.5f);
	return camera_script_globals.field_of_view;
}
static real unit_view(real field_of_view)
{
	test_definition.unit.camera_field_of_view = zoomed = field_of_view;
	weapon = NONE;
	real bare = player_control_get_field_of_view(0);
	match_assert(field_of_view_ok(bare));
	weapon = 0;
	match_assert(player_control_get_field_of_view(0) == bare);
	return bare;
}

int main(void)
{
	/* what a sound map gives is used as it is */
	match_assert(point(123.25f, 0.9f, 95) == 0.9f);
	match_assert(camera_script_globals.point.x == 123.25f && camera_script_globals.timer == 3.f);
	match_assert(camera_script_ticks == 90);
	match_assert(point(0.f, 0.f, 0) == 1.22173047f);
	match_assert(point(0.f, _pi / 2.f, 32767) == _pi / 2.f);
	match_assert(unit_view(0.6f) == 0.6f);
	match_assert(unit_view(0.001f) == 0.001f);
	match_assert(unit_view(_pi / 2.f) == _pi / 2.f);
	/* and the rest is brought into range */
	PROBES
	puts("ok");
	return 0;
}
"""


def run(probes):
    functions = "\n".join([
        probe_source.function(OBSERVER, "camera_map_field_of_view"),
        probe_source.function(SCRIPTING, "camera_transition_seconds"),
        probe_source.function(SCRIPTING, "camera_script_coordinate"),
        probe_source.function(SCRIPTING, "scripted_camera_set"),
        probe_source.function(CONTROL, "player_control_get_field_of_view"),
    ])
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("FUNCTIONS", functions).replace("PROBES", probes))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def test_camera_point_field_of_view():
    run("point(0.f, 2.f, 0); point(0.f, -1.f, 0); point(0.f, NAN, 0);")


def test_camera_point_position():
    run("point(6000.f, 1.f, 0); point(-6000.f, 1.f, 0); point(NAN, 1.f, 0);")


def test_transition_time_below_zero():
    run("point(0.f, 1.f, -90);")


def test_unit_field_of_view():
    run("unit_view(0.f); unit_view(2.f); unit_view(-1.f); unit_view(NAN);")
