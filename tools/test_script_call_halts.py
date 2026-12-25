"""Calls a map's script can make must not stop the game.

Bug class: a caller that ignores `collision_model_instance_new` returning FALSE. The instance is then not filled
in, and a test against it reads a collision model through whatever the stack held. `vehicle_load_magic` and
`unit_exit_vehicle` on a vehicle with no collision model (a cinematic's vehicle, a custom map's) reached it through
`biped_exit_seat_end` and `biped_fix_position`.

The probe compiles the game's own `biped_fix_position` with a seat object that has no collision model and ends the
program if the unset instance is tested. The class check reads every caller.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parent.parent
BIPEDS = "source/units/bipeds.c"

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
#define match_assert(file, line, condition) do { if (!(condition)) { printf("HALT %d\n", line); exit(3); } } while (0)
typedef struct { real x, y, z; } real_point3d;
typedef union { struct { real i, j, k; }; real n[3]; } real_vector3d;
struct real_matrix4x3 { real scale; real_vector3d forward, left, up; real_point3d position; };
struct location { long leaf_index; short cluster_index; };
struct collision_result { long object_index; };
struct collision_model_test_pill_result { long node_index; };
struct collision_model;
struct collision_model_instance { long object_index; const struct collision_model *model;
	const byte *region_permutation_indices; const struct real_matrix4x3 *matrices; short node_count; };
struct biped_definition { struct { unsigned long flags; real collision_radius; } biped; };
struct biped_datum { long definition_index; struct { real_point3d position; real_vector3d forward, up; } object;
	struct { long player_index; } unit; };
struct tag_block { long count; void *address; };
struct structure_leaf { short cluster_index; };
struct structure_bsp { struct tag_block leaves; };
enum { _biped_passes_through_bipeds_bit = 1, _biped_pill_centered_at_origin_bit = 2,
	_collision_test_skip_player_bipeds_bit = 20, _collision_user_bipeds = 3, MAXIMUM_COLLISION_USER_STACK_DEPTH = 8,
	_collision_test_for_bipeds_passthrough_living_flags = 1, _collision_test_for_bipeds_living_flags = 2 };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])

static short global_current_collision_user_depth = 1;
static short global_current_collision_users[MAXIMUM_COLLISION_USER_STACK_DEPTH];
static boolean biped_fix_ignores_players;
static real_vector3d const up = { { 0.f, 0.f, 1.f } };
static real_vector3d const *global_up3d = &up;
static struct biped_definition definition;
static struct biped_datum biped = { 0, { { 0, 0, 0 }, { { 1, 0, 0 } }, { { 0, 0, 1 } } }, { NONE } };
static struct structure_leaf leaf = { 0 };
static struct structure_bsp bsp = { { 1, &leaf } };
static int seat_has_model, model_tests, translated;

static struct biped_datum *biped_get(long index) { (void)index; return &biped; }
static struct biped_definition *biped_definition_get(long index) { (void)index; return &definition; }
static boolean network_coop_player_collisions(void) { return TRUE; }
static void object_get_bounding_sphere(long index, real_point3d *center, real *radius)
{ (void)index; center->x = center->y = center->z = 0.f; *radius = 1.f; }
static void biped_get_physics_pill(long index, real_point3d *base, real *height, real *width)
{ (void)index; base->x = base->y = base->z = 0.f; *height = 0.7f; *width = 0.2f; }
static void cross_product3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *out)
{ out->i = a->j*b->k - a->k*b->j; out->j = a->k*b->i - a->i*b->k; out->k = a->i*b->j - a->j*b->i; }
static real normalize3d(real_vector3d *v)
{ real m = sqrtf(v->i*v->i + v->j*v->j + v->k*v->k); if (m > 0.f) { v->i /= m; v->j /= m; v->k /= m; } return m; }
static void scale_vector3d(real_vector3d const *a, real scale, real_vector3d *out)
{ out->i = a->i*scale; out->j = a->j*scale; out->k = a->k*scale; }
static long scenario_leaf_index_from_point(real_point3d const *point) { (void)point; return 0; }
static struct structure_bsp *global_structure_bsp_get(void) { return &bsp; }
static void scenario_location_from_point(struct location *location, real_point3d const *point)
{ (void)point; location->leaf_index = 0; location->cluster_index = 0; }
static boolean collision_fix_pill(unsigned long flags, real_point3d *position, real height, real pill_height,
	real width, long ignore, real_point3d *fixed)
{ (void)flags; (void)position; (void)height; (void)pill_height; (void)width; (void)ignore; (void)fixed; return TRUE; }
static boolean collision_test_pill(unsigned long flags, real_point3d const *point, real_vector3d const *vector,
	real radius, long ignore, struct collision_result *result)
{ (void)flags; (void)point; (void)vector; (void)radius; (void)ignore; (void)result; return FALSE; }
static boolean collision_test_line(unsigned long flags, real_point3d const *from, real_point3d const *to,
	long ignore, struct collision_result *result)
{ (void)flags; (void)from; (void)to; (void)ignore; (void)result; return FALSE; }
static void object_compute_node_matrices_recursive(long index) { (void)index; }
static void object_translate(long index, real_point3d const *position, struct location const *location)
{ (void)index; (void)position; (void)location; ++translated; }

/* as the game's: an object with no collision model leaves the instance alone and says FALSE */
static boolean collision_model_instance_new(struct collision_model_instance *instance, long object_index)
{
	if (!seat_has_model)
		return FALSE;
	memset(instance, 0, sizeof(*instance));
	instance->object_index = object_index;
	instance->node_count = 0;
	return TRUE;
}
static boolean collision_model_test_pill(struct collision_model_instance const *instance, real_point3d const *point,
	real_vector3d const *vector, real radius, struct collision_model_test_pill_result *result)
{
	(void)point; (void)vector; (void)radius; (void)result;
	if (!seat_has_model) { printf("HALT: an instance that was never filled in was tested\n"); exit(3); }
	if (instance->object_index != 7) { printf("FAIL: wrong instance\n"); exit(1); }
	++model_tests;
	return FALSE;
}

FUDGE_VECTORS
BIPED_FIX_POSITION

int main(int argc, char **argv)
{
	seat_has_model = argc > 1 && !strcmp(argv[1], "model");
	if (!biped_fix_position(3, 7, NULL, 0, 2.f, TRUE, FALSE, TRUE)) { printf("FAIL: no place found\n"); return 1; }
	if (translated != 1 || model_tests != (seat_has_model ? 1 : 0)) { printf("FAIL: %d %d\n", translated, model_tests); return 1; }
	if (global_current_collision_user_depth != 1) { printf("FAIL: depth\n"); return 1; }
	printf("ok\n");
	return 0;
}
"""


def probe_text(bipeds: str) -> str:
    table = probe_source.block_in(bipeds, "static real_vector3d const fudge_vectors[27] =", BIPEDS) + ";\n"
    function = probe_source.function_in(bipeds, "biped_fix_position", BIPEDS)
    return PROBE.replace("FUDGE_VECTORS", table).replace("BIPED_FIX_POSITION", function)


def run_probe(bipeds: str, *arguments: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(probe_text(bipeds), encoding="latin-1")
        cc.build([src], output=exe, relaxed=["unused-function", "unused-variable", "unused-parameter"])
        return subprocess.run([str(exe), *arguments], capture_output=True, text=True)


def test_leaving_a_seat_of_an_object_with_no_collision_model():
    bipeds = probe_source.read(BIPEDS)
    for arguments in ((), ("model",)):
        out = run_probe(bipeds, *arguments)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


def test_the_probe_catches_the_ignored_result():
    """Without the guard the probe ends at the unset instance, so the test above fails first."""
    bipeds = probe_source.read(BIPEDS)
    broken = probe_source.mutated(bipeds, "(!line_of_sight_model ||", "(!(line_of_sight_model || TRUE) ||")
    out = run_probe(broken)
    assert out.returncode == 3 and "never filled in" in out.stdout, out.stdout + out.stderr


def test_every_caller_uses_what_instance_new_answers():
    """The class: a call of `collision_model_instance_new` whose answer is dropped."""
    dropped = []
    for path in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port" / "linux" / "game").rglob("*.c")):
        masked = probe_source.mask(path.read_text(encoding="latin-1"))
        for match in re.finditer(r"\bcollision_model_instance_new\s*\(", masked):
            before = masked[:match.start()].rstrip()
            if before.endswith(("=", "(", "&&", "||", "!", "return")) or before.endswith("boolean"):
                continue
            dropped.append(f"{path.relative_to(ROOT)}:{masked.count(chr(10), 0, match.start()) + 1}")
    assert not dropped, dropped
