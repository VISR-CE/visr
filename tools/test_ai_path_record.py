"""debug.ai_path_record: an actor's path is copied into the AI path displays' records only when someone looks.

`ai_debug_get_path_storage` hands a path request 117 KB of records to fill. With no path display on, nothing reads
them, so it now hands out none. The first probe runs that function, as it was and as it is, on the same random
requests. The second runs the obstacle search, the one part of a path request that works inside the records when it
has them, with records and without on the same random obstacles, and compares every byte it answers with.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
AI_DEBUG = ROOT / "source/ai/ai_debug.c"
AVOIDANCE = ROOT / "source/ai/path_obstacle_avoidance.c"
OBSTACLES = ROOT / "source/ai/path_obstacles.c"
PATH_H = ROOT / "source/ai/path.h"
BSP_H = ROOT / "source/ai/path_structure_bsp.h"
# a member of each of path.h's enumerations
PATH_ENUMERATIONS = ("PATH_NODE_LIST_SIZE", "_disc_optional_bit", "PATH_HASH_TABLE_SIZE_PER_KEY",
                     "_path_traverse_result_none", "_path_build_result_none")

COMMON = r"""
#include <limits.h>
#include <float.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* the game's long is 32 bits */
#define long int
#undef LONG_MAX
#define LONG_MAX INT_MAX
#define LONG_BITS 32
#define LONG_BITS_BITS 5
typedef float real;
#define REAL_MAX FLT_MAX
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define FLAG(b) (1 << (b))
#define TEST_FLAG(f, b) (((f) & (unsigned)FLAG(b)) != 0)
#define SET_FLAG(f, b, on) ((on) ? ((f) |= FLAG(b)) : ((f) &= ~FLAG(b)))
#define csmemset memset
#define csmemcpy memcpy
/* a halt ends the probe */
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define match_assert_valid_real(file, line, value) check(__builtin_isfinite(value), #value, line)
#define match_assert_valid_real_point2d(file, line, value) \
	check(__builtin_isfinite((value)->x) && __builtin_isfinite((value)->y), #value, line)
#define EXPECT(condition) do { if (!(condition)) \
	{ printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
typedef struct { real x, y; } real_point2d;
typedef struct { real i, j; } real_vector2d;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
static unsigned seed = 1;
static unsigned roll(void) { seed = seed * 1103515245u + 12345u; return (seed >> 16) & 0x7fff; }
static real between(real low, real high) { return low + (high - low) * (real)roll() / 32767.f; }
static void scribble(void *memory, size_t size)
{ size_t index; for (index = 0; index < size; ++index) ((byte *)memory)[index] = (byte)roll(); }
"""

# fake: plane geometry, and a flat world of two-unit squares inside a square room with a pillar in it
WORLD = r"""
enum { _x, _y, _z };
enum { _error_silent, _error_log };
struct structure_bsp { int unused; };
struct collision_bsp { int unused; };
#define __inline static inline
#define _real_epsilon 0.0001f
#define square_root(x) ((real)sqrt(x))
static real_point2d *point_from_line2d(real_point2d const *p, real_vector2d const *v, real t, real_point2d *out)
{ out->x = p->x + v->i * t; out->y = p->y + v->j * t; return out; }
static real_vector2d *vector_from_points2d(real_point2d const *a, real_point2d const *b, real_vector2d *v)
{ v->i = b->x - a->x; v->j = b->y - a->y; return v; }
static real_vector3d *vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v)
{ v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z; return v; }
static real dot_product2d(real_vector2d const *a, real_vector2d const *b) { return a->i * b->i + a->j * b->j; }
static real cross_product2d(real_vector2d const *a, real_vector2d const *b) { return a->i * b->j - a->j * b->i; }
static real magnitude_squared2d(real_vector2d const *v) { return v->i * v->i + v->j * v->j; }
static real_vector2d *perpendicular2d(real_vector2d const *v, real_vector2d *out)
{ real i = v->i; out->i = -v->j; out->j = i; return out; }
static real normalize2d(real_vector2d *v)
{ real m = square_root(magnitude_squared2d(v)); if (m < _real_epsilon) return 0.f; v->i /= m; v->j /= m; return m; }
static real normalize3d(real_vector3d *v)
{ real m = square_root(v->i * v->i + v->j * v->j + v->k * v->k);
  if (m < _real_epsilon) return 0.f; v->i /= m; v->j /= m; v->k /= m; return m; }
static real_vector2d *rotate_vector2d(real_vector2d const *v, real s, real c, real_vector2d *out)
{ real i = v->i, j = v->j; out->i = i * c - j * s; out->j = i * s + j * c; return out; }
static real_point2d *project_point3d(real_point3d const *p, short projection, boolean sign, real_point2d *out)
{ out->x = p->x; out->y = p->y; return out; }
static boolean point_in_circle(real_point2d const *p, real_point2d const *center, real radius)
{ real x = p->x - center->x, y = p->y - center->y; return x * x + y * y < radius * radius; }
static void error(int kind, char const *what, ...) {}
static struct structure_bsp world_structure;
static struct collision_bsp world_collision;
struct structure_bsp *global_structure_bsp_get(void) { return &world_structure; }
struct collision_bsp *global_collision_bsp_get(void) { return &world_collision; }
static real pillar_x, pillar_y;
static int solid(real x, real y)
{ return fabsf(x) > 9.f || fabsf(y) > 9.f || (fabsf(x - pillar_x) < 0.6f && fabsf(y - pillar_y) < 0.6f); }
static long surface_at(real x, real y) { return (long)floorf((x + 40.f) / 2.f) * 64 + (long)floorf((y + 40.f) / 2.f); }
"""

FAKES = r"""
/* what a failed search leaves for the replay, which nothing here reads */
real_point3d debug_obstacle_path_start_point;
long debug_obstacle_path_start_surface_index;
real_point3d debug_obstacle_path_goal_point;
long debug_obstacle_path_goal_surface_index;
real debug_obstacle_path_radius;
boolean debug_obstacle_path_finishing;
boolean debug_ignore_broken_surfaces;

boolean structure_test_ray2d(struct structure_bsp const *structure, boolean ignore_broken_surfaces,
	real_point2d const *point, long surface_index, real_vector2d const *direction, real distance,
	struct structure_test_ray2d_result *result)
{
	real t = 0.f;
	boolean hit = FALSE;
	while (t < distance)
	{
		if (solid(point->x + direction->i * t, point->y + direction->j * t)) { hit = TRUE; break; }
		t += 0.1f;
	}
	result->distance = hit ? t : distance;
	result->edge_index = hit ? 7 : NONE;
	result->surface_index = surface_at(point->x + direction->i * result->distance,
		point->y + direction->j * result->distance);
	return hit;
}
boolean structure_surfaces_are_equivalent(struct structure_bsp const *structure, real_point2d const *point,
	long first, long second) { return first == second; }
boolean collision_surface_project_point2d(struct collision_bsp const *bsp, long surface_index, short projection,
	boolean sign, real_point2d const *point, real_point3d *result)
{ result->x = point->x; result->y = point->y; result->z = (real)surface_index * 0.001f; return TRUE; }
static real_point3d disc_centers[MAXIMUM_DISC_COUNT];
static real disc_radii[MAXIMUM_DISC_COUNT];
static short disc_flags[MAXIMUM_DISC_COUNT];
static short world_disc_count;
"""

DISCS = r"""
void obstacles_get_discs_in_sphere(struct obstacles *obstacles, real_point3d const *center, real radius,
	real_vector3d const *movement_direction, long ignore_source_object_index, long ignore_target_object_index)
{
	short index;
	for (index = 0; index < world_disc_count; ++index)
		if (index != ignore_source_object_index && index != ignore_target_object_index)
			obstacles_add_disc(obstacles, index, disc_flags[index], &disc_centers[index], disc_radii[index]);
}
"""

SEARCH_MAIN = r"""
static struct path_state state;
static struct path_debug_storage records;
struct answer { boolean found, finishes; short count; struct path_step steps[MAXIMUM_SMOOTHED_PATH_STEPS]; };
static void search(struct path_debug_storage *debug, short count, struct path_step const *steps, boolean finishes,
	struct answer *answer)
{
	memset(answer, 0, sizeof(*answer));
	answer->finishes = finishes;
	state.debug = debug;
	answer->found = path_avoid_obstacles(&state, count, steps, &answer->count, answer->steps, &answer->finishes);
}
static void somewhere(real_point3d *point, long *surface)
{
	do { point->x = between(-5.f, 5.f); point->y = between(-5.f, 5.f); } while (solid(point->x, point->y));
	point->z = 0.f;
	*surface = surface_at(point->x, point->y);
}
int main(void)
{
	int round, found = 0, failed = 0, bent = 0;
	for (round = 0; round < 4000; ++round)
	{
		struct path_step steps[MAXIMUM_SMOOTHED_PATH_STEPS];
		struct answer without, with, cleared;
		short count = (short)(1 + roll() % MAXIMUM_SMOOTHED_PATH_STEPS), index;
		boolean finishes = roll() & 1;
		pillar_x = between(-4.f, 4.f); pillar_y = between(-4.f, 4.f);
		memset(&state, 0, sizeof(state));
		state.input.pathfinding_radius = between(0.1f, 0.5f);
		state.input.ignore_source_object_index = (long)(roll() % 4) - 1;
		state.input.ignore_target_object_index = (long)(roll() % 4) - 1;
		somewhere(&state.input.start_point, &state.input.start_surface_index);
		state.input.attractor_valid = roll() % 4 == 0;
		state.input.attractor_object_index = 99;
		{ long ignored; somewhere(&state.input.attractor_point, &ignored); }
		state.input.attractor_radius = between(0.2f, 1.f);
		for (index = 0; index < count; ++index) somewhere(&steps[index].point, &steps[index].surface_index);
		world_disc_count = (short)(roll() % (round % 8 == 0 ? MAXIMUM_DISC_COUNT : 12));
		for (index = 0; index < world_disc_count; ++index)
		{
			long ignored;
			somewhere(&disc_centers[index], &ignored);
			disc_radii[index] = between(0.1f, 0.8f);
			disc_flags[index] = roll() % 5 == 0 ? FLAG(_disc_optional_bit) : 0;
		}
		search(NULL, count, steps, finishes, &without);
		memset(&records, 0, sizeof(records));
		search(&records, count, steps, finishes, &cleared);
		EXPECT(records.avoidance_path_count >= 1);
		scribble(&records, sizeof(records));
		records.use_stored_obstacles = FALSE;
		search(&records, count, steps, finishes, &with);
		EXPECT(memcmp(&without, &cleared, sizeof(without)) == 0);
		EXPECT(memcmp(&without, &with, sizeof(without)) == 0);
		if (without.found) ++found; else ++failed;
		if (without.count > count) ++bent;
	}
	/* the rounds reach a path found, a path refused and a path bent around an obstacle */
	EXPECT(found > 100); EXPECT(failed > 100); EXPECT(bent > 100);
	printf("ok %d found %d refused %d bent\n", found, failed, bent);
	return 0;
}
"""

STORAGE = COMMON + r"""
static struct { boolean render_paths, render_paths_failed; } ai_debug;
static boolean setting;
/* fake: the platform's config, and the game clock */
int config_boolean(const char *name) { EXPECT(strcmp(name, "debug.ai_path_record") == 0); return setting; }
static long now;
long game_time_get(void) { return now; }
"""

STORAGE_MAIN = r"""
int main(void)
{
	int round, handed = 0;
	for (round = 0; round < 20000; ++round)
	{
		long actor = (long)(roll() % 24);
		struct path_debug_storage *old, *new;
		boolean looked_at;
		if (roll() % 200 == 0) ai_debug.render_paths = roll() & 1;
		if (roll() % 200 == 0) ai_debug.render_paths_failed = roll() & 1;
		if (roll() % 200 == 0) setting = roll() & 1;
		now += (long)(roll() % 3);
		looked_at = ai_debug.render_paths || ai_debug.render_paths_failed || setting;
		new = ai_debug_get_path_storage(actor);
		EXPECT((new != NULL) == looked_at);
		if (!new) continue;
		++handed;
		/* while records are kept, the same one is handed out as before */
		old = old_get_path_storage(actor);
		EXPECT(new - actor_path_debug_array == old - old_array);
		EXPECT(memcmp(actor_path_debug_array, old_array, sizeof(old_array)) == 0);
		if (roll() % 6 == 0) new->failure = old->failure = TRUE;
		if (roll() % 9 == 0)
		{
			int gone = (int)(roll() % MAXIMUM_AI_DEBUG_PATH_STORAGE);
			actor_path_debug_array[gone].valid = old_array[gone].valid = FALSE;
		}
	}
	EXPECT(handed > 1000 && handed < 19000);
	printf("ok %d\n", handed);
	return 0;
}
"""

BIT_VECTORS = "\n".join(probe_source.macro(ROOT / "source/cseries/cseries.h", name) for name in (
    "BIT_VECTOR_SIZE_IN_LONGS", "BIT_VECTOR_SIZE_IN_BYTES", "BIT_VECTOR_TEST_FLAG", "BIT_VECTOR_SET_FLAG"))

EARLY_RETURN = '\t\tconfig_boolean("debug.ai_path_record") == FALSE)'


def path_types() -> str:
    """path.h's enumerations and structures, without its 32-bit layout asserts: this host's pointers are 64 bits."""
    return "\n".join([*(probe_source.enumeration(PATH_H, member) for member in PATH_ENUMERATIONS),
                      *(probe_source.structure(PATH_H, name)
                        for name in probe_source.structures_in(probe_source.text(PATH_H)))])


def run_probe(code: str) -> str:
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "probe.c"
        source.write_text(code, encoding="latin-1")
        program = Path(directory) / "probe"
        cc.build([source], output=program, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        done = subprocess.run([str(program)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ok" in done.stdout, done.stdout
    return done.stdout


@unittest.skipUnless(cc.available(), "needs a C compiler")
class PathRecordTests(unittest.TestCase):
    def test_records_are_handed_out_only_while_a_display_or_the_setting_wants_them(self):
        new = probe_source.function(AI_DEBUG, "ai_debug_get_path_storage")
        old = probe_source.mutated(new, EARLY_RETURN, "\t\tFALSE)")
        old = old.replace("ai_debug_get_path_storage", "old_get_path_storage")
        old = old.replace("actor_path_debug_array", "old_array")
        count = probe_source.enumeration(AI_DEBUG.with_suffix(".h"), "MAXIMUM_AI_DEBUG_PATH_STORAGE")
        run_probe("\n".join([
            STORAGE, WORLD, BIT_VECTORS, path_types(), count,
            "static struct path_debug_storage actor_path_debug_array[MAXIMUM_AI_DEBUG_PATH_STORAGE];",
            "static struct path_debug_storage old_array[MAXIMUM_AI_DEBUG_PATH_STORAGE];",
            new, old, STORAGE_MAIN]))

    def test_the_obstacle_search_answers_the_same_without_records(self):
        body = re.sub(r"^#include .*$", "", probe_source.text(AVOIDANCE), flags=re.M)
        for name in ("render_debug_path", "render_debug_obstacle_path"):
            body = body.replace(probe_source.function_in(body, name), "")
        circles = [probe_source.function(OBSTACLES, name) for name in ("circle_intersect_ray", "circle_tangents")]
        discs = [probe_source.function(OBSTACLES, name) for name in (
            "obstacles_new", "obstacles_add_disc", "obstacles_test_circle", "obstacles_test_pill",
            "obstacles_disc_tangents", "obstacles_disc_neighborhood", "obstacles_recompute")]
        run_probe("\n".join([
            COMMON, WORLD, BIT_VECTORS, path_types(),
            probe_source.structure(BSP_H, "structure_test_ray2d_result"),
            probe_source.function(PATH_H, "obstacles_get_disc"), FAKES, *circles, *discs, DISCS, body, SEARCH_MAIN]))


if __name__ == "__main__":
    unittest.main()
