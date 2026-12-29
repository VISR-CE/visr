"""Something exactly at the motion sensor's range must not end the game.

Bug class: a caller's inclusive range test before a function that asserts a strict one. A unit or a game type's blip
exactly the sensor's range away along a map axis passed `<=` and then failed `tiny_point2d_set`'s `<`.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/interface/motion_sensor.c"

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef float real;
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define match_vassert(file, line, value, message) match_assert(file, line, value)
typedef struct { real x, y; } real_point2d;
typedef struct { real x, y, z; } real_point3d;
struct tiny_point2d { signed char x, y; };
struct { struct { real motion_sensor_range; } defaults; } globals_storage, *hud_globals = &globals_storage;
static real distance_squared3d(real_point3d const *a, real_point3d const *b)
{ return (a->x - b->x) * (a->x - b->x) + (a->y - b->y) * (a->y - b->y) + (a->z - b->z) * (a->z - b->z); }

SET

static int unit_test(real_point3d player_center, real_point3d object_position)
{
	boolean draw = TRUE;
	return UNIT_CONDITION;
}

static int custom_test(real_point3d camera_position, real_point3d custom_temp)
{
	return CUSTOM_CONDITION;
}

int main(void)
{
	static real const ranges[] = { 10.0f, 15.0f, 20.0f, 25.0f, 7.3f };
	int range, step, axis, kind;

	for (range = 0; range < 5; range++)
	for (step = -40; step <= 40; step++)
	for (axis = 0; axis < 4; axis++)
	for (kind = 0; kind < 2; kind++)
	{
		real limit = globals_storage.defaults.motion_sensor_range = ranges[range];
		real away = limit, side = axis & 1 ? -1.0f : 1.0f;
		real_point3d center = { 0.0f, 0.0f, 1.0f }, other = center;
		real_point2d offset;
		int index, inside;
		struct tiny_point2d tiny;

		for (index = 0; index < abs(step); index++)
			away = nextafterf(away, step < 0 ? 0.0f : 1000.0f);
		if (axis & 2) other.x = side * away; else other.y = side * away;
		offset.x = other.x - center.x;
		offset.y = other.y - center.y;
		inside = kind ? custom_test(center, other) : unit_test(center, other);
		if (inside) tiny_point2d_set(&tiny, &offset);
		if (step == -40 && !inside) { puts("a unit inside the range is not shown"); return 1; }
		if (step >= 0 && inside) { puts("a unit at the range is shown"); return 1; }
	}
	puts("ok");
	return 0;
}
"""


def run(**parts):
    program = PROBE
    for name, text in parts.items():
        assert program.count(name) == 1
        program = program.replace(name, text)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(program)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def condition(before_call):
    """The `if` condition nearest before a call of `tiny_point2d_set`."""
    text = probe_source.text(SOURCE, errors="replace")
    assert text.count(before_call) == 1
    text = text[:text.index(before_call)]
    start = text.rindex("if (") + len("if (")
    depth = 1
    for end in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        if not depth:
            return text[start:end]
    raise AssertionError("no condition")


def test_a_unit_exactly_at_the_range_does_not_halt():
    run(SET=probe_source.function(SOURCE, "tiny_point2d_set"),
        UNIT_CONDITION=condition("&displacement);"),
        CUSTOM_CONDITION=condition("&custom_positions[blip_index]);"))
