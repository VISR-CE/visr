"""A firing position straight behind a vehicle must not end the game.

Bug class: an assertion on a computed value's exact limit, which rounding can pass. A direction's dot product with the
vehicle's forward vector, divided by the direction's length, can come out just past -1; the evaluation, 15 at the side
and 0 straight behind, is then a little below 0, and storing an evaluation asserts that it is not.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/ai/actor_firing_position.c"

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
#define _real_epsilon 0.0001f
#define MAX(a, b) ((a) > (b) ? (a) : (b))
typedef struct { real i, j, k; } real_vector3d;
struct firing_position_evaluation_context { boolean directional_driving_cannot_stop, allow_rejected_positions; };
struct firing_position { boolean valid, rejected; real evaluation; };
struct { struct { real_vector3d forward, translational_velocity; } object; } vehicle_storage, *vehicle = &vehicle_storage;
enum { _firing_position_evaluation_vehicle_heading };
static real dot_product3d(real_vector3d const *a, real_vector3d const *b) { return a->i * b->i + a->j * b->j + a->k * b->k; }
static real magnitude_squared3d(real_vector3d const *a) { return dot_product3d(a, a); }
static real square_root(real value) { return sqrtf(value); }

STORE

REJECT

static real evaluate(real_vector3d direction)
{
	struct firing_position_evaluation_context storage = { 0 }, *evaluation_context = &storage;
	struct firing_position position = { TRUE, FALSE, 0.0f }, *firing_position = &position;
	real distance_squared = magnitude_squared3d(&direction);

	do
	{
		BLOCK
	}
	while (FALSE);
	return position.evaluation;
}

int main(void)
{
	int index, past = 0;

	for (index = 0; index < 200000; index++)
	{
		real yaw = index * 0.0137f, pitch = sinf(index * 0.31f), length = 9.0f + index % 20;
		real_vector3d forward = { cosf(yaw) * cosf(pitch), sinf(yaw) * cosf(pitch), sinf(pitch) };
		real_vector3d behind = { -forward.i * length, -forward.j * length, -forward.k * length };
		real result;

		vehicle->object.forward = forward;
		if (dot_product3d(&behind, &forward) / square_root(magnitude_squared3d(&behind)) < -1.0f) past++;
		result = evaluate(behind);
		if (result < 0.0f || result > 0.001f) { printf("behind: %f\n", result); return 1; }
	}
	if (!past) { puts("no direction rounds past -1"); return 1; }
	/* the other headings keep their values */
	vehicle->object.forward = (real_vector3d){ 1.0f, 0.0f, 0.0f };
	if (evaluate((real_vector3d){ 0.0f, 10.0f, 0.0f }) != 15.0f) { puts("side"); return 1; }
	if (fabsf(evaluate((real_vector3d){ 10.0f, 0.0f, 0.0f }) - 30.0f) > 0.01f) { puts("ahead"); return 1; }
	if (fabsf(evaluate((real_vector3d){ -6.0f, 8.0f, 0.0f }) - 6.0f) > 0.01f) { puts("behind the side"); return 1; }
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


def test_a_position_straight_behind_the_vehicle_does_not_halt():
    run(STORE=probe_source.function(SOURCE, "firing_position_store_evaluation_debug"),
        REJECT=probe_source.function(SOURCE, "firing_position_reject"),
        BLOCK=probe_source.block(
            SOURCE, "if (!(fabs(distance_squared) < _real_epsilon) && distance_squared < 30.0f * 30.0f)"))
