"""A projectile without speed that decelerates must not end the game.

Bug class: a division by a value the guard before it does not keep from 0. The guard compared the speed only with the
tag's final velocity. With a final velocity below 0, a stopped projectile passed it, and 0 / 0 made its velocity NaN,
which the assertion after the deceleration catches by ending the game.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/items/projectiles.c"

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
typedef struct { real i, j, k; } real_vector3d;
struct { struct { real final_velocity, maximum_range, timer_upper_bound, minimum_velocity; } projectile; } tag, *definition = &tag;
struct { struct { real_vector3d translational_velocity; } object;
	struct { real deceleration, deceleration_timer, odometer, maximum_damage_distance; } projectile; } datum, *projectile = &datum;
enum { _projectile_action_disappear = 1 };
static int action;
static void projectile_set_action(long index, int value) { (void)index; action = value; }
static void scale_vector3d(real_vector3d const *a, real scale, real_vector3d *out)
{ out->i = a->i * scale; out->j = a->j * scale; out->k = a->k * scale; }

static real decelerate(real speed, real final_velocity)
{
	real_vector3d new_velocity = { speed, 0.0f, 0.0f }, average_velocity = { 0 };
	real time_remaining = 1.0f, final_speed, average_speed = 0.0f;
	long projectile_index = 0;

	action = 0;
	tag.projectile.final_velocity = tag.projectile.minimum_velocity = final_velocity;
	datum.object.translational_velocity = new_velocity;
	datum.projectile.deceleration = 0.25f;
	datum.projectile.deceleration_timer = 1.0f;
	BLOCK
	(void)average_speed; (void)average_velocity;
	match_assert("", 0, isfinite(new_velocity.i) && isfinite(new_velocity.j) && isfinite(new_velocity.k));
	return new_velocity.i;
}

int main(void)
{
	if (decelerate(2.0f, 1.0f) != 1.75f) { puts("decelerating"); return 1; }
	if (fabsf(decelerate(1.125f, 1.0f) - 0.99f) > 0.0001f) { puts("reaching the final velocity"); return 1; }
	decelerate(1.0f, 1.0f);
	if (action != _projectile_action_disappear) { puts("at the final velocity"); return 1; }
	decelerate(0.0f, 0.0f);
	if (action != _projectile_action_disappear) { puts("stopped"); return 1; }
	if (decelerate(0.0f, -1.0f) != 0.0f || action != _projectile_action_disappear) { puts("below 0"); return 1; }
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


def test_a_stopped_projectile_does_not_divide_by_its_speed():
    run(BLOCK=probe_source.block(SOURCE, "if (projectile->projectile.deceleration_timer >= 1.0f)"))
