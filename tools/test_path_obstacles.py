#!/usr/bin/env python3
"""Runs the real obstacle avoidance of source/ai/path_obstacles.c and
source/ai/path_obstacle_avoidance.c: how an actor walks around the discs of
nearby objects.

Bug classes covered:
- reachable assert: a crowd that fills the disc table, the step table, or the
  heap must be refused, not halt the game.
- fixed table, unchecked index: the 129th disc, the 129th step, and the fifth
  output step must not be written.
- pictures of the wrong path: every segment handed back has to clear the discs.

The floor is flat and open (with one optional straight wall), so the
structure ray test and the surface projection are fakes.
"""

import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

OBSTACLES = "source/ai/path_obstacles.c"
AVOIDANCE = "source/ai/path_obstacle_avoidance.c"
PATH_HEADER = "source/ai/path.h"
CSERIES = "source/cseries/cseries.h"
REAL_MATH = "source/math/real_math.h"

MACROS = ("MIN", "MAX", "FLAG", "TEST_FLAG", "SET_FLAG", "BIT_VECTOR_SIZE_IN_LONGS",
          "BIT_VECTOR_SIZE_IN_BYTES", "BIT_VECTOR_TEST_FLAG", "BIT_VECTOR_SET_FLAG")
CHECKS = ("match_assert_valid_real", "match_assert_valid_real_point2d")
MATH = ("square_root", "set_real_point2d", "point_from_line2d", "vector_from_points2d", "rotate_vector2d",
        "magnitude_squared2d", "magnitude2d", "scale_vector2d", "normalize2d", "dot_product2d",
        "cross_product2d", "distance_squared2d", "valid_real", "valid_real_point2d", "project_point3d", "vector_from_points3d", "magnitude_squared3d",
        "magnitude3d", "scale_vector3d", "normalize3d", "point_in_circle")
STRUCTURES = ("path_destination", "path_step", "path_input", "obstacle_disc", "obstacles",
              "obstacle_path_step", "obstacle_path", "obstacles_test_pill_result")
OBSTACLE_FUNCTIONS = ("circle_intersect_ray", "circle_tangents", "obstacles_new", "obstacles_add_disc",
                      "obstacles_test_circle", "obstacles_test_pill", "obstacles_disc_tangents",
                      "obstacles_disc_neighborhood", "obstacles_recompute")
AVOIDANCE_FUNCTIONS = ("obstacle_from_disc", "path_get_step_index", "path_get_step", "heap_parent_index", "heap_left_index",
                       "heap_right_index", "heap_cost", "error_heap", "heap_verify", "heap_up", "heap_down",
                       "heap_insert", "heap_remove", "path_add_step", "path_new", "path_test_pill2d",
                       "path_add_steps", "path_iterate", "path_find", "path_avoid_obstacles")

# fake: the engine around the two files, with an open flat floor.
PRELUDE = r"""
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int
typedef unsigned char boolean, byte;
typedef float real;
enum { FALSE, TRUE, NONE= -1 };
enum { _error_log= 3 };
enum { _x, _y, _z };
#define REAL_MAX 3.4028235e38f
#define _real_epsilon 0.0001f
#define match_assert(file, line, condition) \
	((condition) ? (void)0 : (printf("HALT %s\n", #condition), exit(3)))
#define match_vassert(file, line, condition, message) match_assert(file, line, condition)
#define csmemset memset
#define csmemcpy memcpy
"""

FAKES = r"""
struct structure_bsp { int unused; };
struct collision_bsp { int unused; };
struct structure_test_ray2d_result { real distance; long surface_index; long edge_index; };
/* fake: only the members path_avoid_obstacles reads; debugging is off */
struct path_debug_storage {
	boolean use_stored_obstacles;
	short avoidance_path_count;
	struct obstacles avoidance_obstacles[MAXIMUM_SMOOTHED_PATH_STEPS];
	struct obstacle_path avoidance_paths[MAXIMUM_SMOOTHED_PATH_STEPS];
};
struct path_state { struct path_input input; struct path_debug_storage *debug; };

static struct structure_bsp test_structure;
static struct collision_bsp test_collision;
static boolean walls_present;
static real low_wall, high_wall;
static int errors;
/* fake: the switch that keeps a failed path for the debug drawing */
static boolean debug_obstacle_path_on_failure, debug_obstacle_path, debug_obstacle_path_finishing,
	debug_ignore_broken_surfaces;
static real_point3d debug_obstacle_path_start_point, debug_obstacle_path_goal_point;
static long debug_obstacle_path_start_surface_index, debug_obstacle_path_goal_surface_index;
static real debug_obstacle_path_radius;
static struct obstacle_path debug_path;
static struct obstacles debug_obstacles;

/* fake: the log only counts */
#define error(...) (errors++)
/* fake: one structure, one collision model */
struct structure_bsp *global_structure_bsp_get(void) { return &test_structure; }
struct collision_bsp *global_collision_bsp_get(void) { return &test_collision; }
/* fake: an open floor of one surface, and perhaps walls along it at y = low_wall and y = high_wall */
boolean structure_test_ray2d(struct structure_bsp const *structure, boolean ignore_broken_surfaces,
	real_point2d const *point, long surface_index, real_vector2d const *direction, real distance,
	struct structure_test_ray2d_result *result)
{
	real wall= direction->j<0.f ? low_wall : high_wall;
	real reach= direction->j!=0.f ? (wall-point->y)/direction->j : REAL_MAX;

	result->distance= distance;
	result->surface_index= surface_index;
	result->edge_index= NONE;
	if (walls_present && reach>=0.f && reach<distance)
	{
		result->distance= reach;
		result->edge_index= 7;
		return TRUE;
	}
	return FALSE;
}
/* fake: surfaces are equal only when they are the same one */
boolean structure_surfaces_are_equivalent(struct structure_bsp const *structure, real_point2d const *point,
	long surface_index, long test_surface_index) { return surface_index==test_surface_index; }
/* fake: the floor is at height zero */
real_point3d *collision_surface_project_point2d(struct collision_bsp const *bsp, long surface_index,
	short projection_axis, boolean projection_sign, real_point2d const *point, real_point3d *result)
{
	result->x= point->x; result->y= point->y; result->z= 0.f;
	return result;
}

struct test_disc { real x, y, radius; };
static struct test_disc nearby[200];
static int nearby_count;
boolean obstacles_add_disc(struct obstacles *obstacles, long object_index, short flags,
	real_point3d const *center, real radius);
/* fake: the object query hands over the discs the test put in the table */
void obstacles_get_discs_in_sphere(struct obstacles *obstacles, real_point3d const *center, real radius,
	real_vector3d const *direction, long ignore_source, long ignore_target)
{
	int i;
	for (i= 0; i<nearby_count; i++)
	{
		real_point3d point= {{nearby[i].x, nearby[i].y, 0.f}};
		obstacles_add_disc(obstacles, i, 0, &point, nearby[i].radius);
	}
}
"""

MAIN = r"""
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL line %d: %s\n", __LINE__, #condition); return 1; } } while (0)
#define NEAR(a, b) (fabsf((a)-(b))<0.001f)

static struct obstacles *new_obstacles(void)
{
	struct obstacles *obstacles= malloc(sizeof(*obstacles));
	memset(obstacles, 0xa5, sizeof(*obstacles));
	obstacles_new(obstacles);
	return obstacles;
}

static void add(struct obstacles *obstacles, real x, real y, real radius, unsigned long flags)
{
	real_point3d center= {{x, y, 0.f}};
	obstacles_add_disc(obstacles, 100+obstacles->disc_count, flags, &center, radius);
}

/* how close the segment from a to b comes to a point */
static real clearance(real ax, real ay, real bx, real by, real x, real y)
{
	real dx= bx-ax, dy= by-ay, length= dx*dx+dy*dy;
	real t= length>0.f ? ((x-ax)*dx+(y-ay)*dy)/length : 0.f;
	t= t<0.f ? 0.f : t>1.f ? 1.f : t;
	return hypotf(ax+t*dx-x, ay+t*dy-y);
}

static int test_discs(void)
{
	struct obstacles *obstacles= new_obstacles();
	int i;

	EXPECT(obstacles->disc_count==0 && obstacles->obstacle_count==0 && obstacles->disc_optional_count==0);
	add(obstacles, 0.f, 0.f, 1.f, 0);
	add(obstacles, 5.f, 0.f, 1.f, FLAG(_disc_optional_bit));
	EXPECT(obstacles->disc_count==2 && obstacles->disc_optional_count==1);
	/* a crowd: the table takes 128 and refuses the rest */
	for (i= 0; i<200; i++) add(obstacles, 100.f, 0.f, 1.f, FLAG(_disc_optional_bit));
	EXPECT(obstacles->disc_count==MAXIMUM_DISC_COUNT);
	EXPECT(obstacles->disc_optional_count==MAXIMUM_DISC_COUNT-1);
	free(obstacles);
	return 0;
}

static int test_groups(void)
{
	struct obstacles *obstacles= new_obstacles();
	int i;

	/* 0 and 2 touch only through 1; 3 stands apart by just over the gap */
	add(obstacles, 0.f, 0.f, 1.f, 0);
	add(obstacles, 4.8f, 0.f, 1.f, 0);
	add(obstacles, 2.4f, 0.f, 1.f, 0);
	add(obstacles, 7.3f, 0.f, 1.f, 0);
	obstacles_recompute(obstacles, 0.24f);
	EXPECT(obstacles->obstacle_count==2);
	EXPECT(obstacles->discs[0].obstacle_index==0 && obstacles->discs[1].obstacle_index==0);
	EXPECT(obstacles->discs[2].obstacle_index==0 && obstacles->discs[3].obstacle_index==1);
	/* all 128 in one heap */
	obstacles_new(obstacles);
	for (i= 0; i<MAXIMUM_DISC_COUNT; i++) add(obstacles, (real)i*0.01f, 0.f, 1.f, 0);
	obstacles_recompute(obstacles, 0.2f);
	EXPECT(obstacles->obstacle_count==1 && obstacles->discs[127].obstacle_index==0);
	free(obstacles);
	return 0;
}

static int test_tangents(void)
{
	struct obstacles *obstacles= new_obstacles();
	real_point2d point= {{0.f, 0.f}};
	real_vector2d right, left;
	real distance;

	add(obstacles, 5.f, 0.f, 1.f, 0);
	obstacles_disc_tangents(obstacles, 0, &point, 0.5f, &right, &left, &distance);
	/* both tangents pass the center at the two radii, one on each side */
	EXPECT(fabsf(fabsf(5.f*right.j)-1.5f)<0.01f && fabsf(fabsf(5.f*left.j)-1.5f)<0.01f);
	EXPECT(right.j*left.j<0.f && right.i>0.f && left.i>0.f);
	EXPECT(fabsf(distance-sqrtf(25.f-2.25f))<0.01f);
	/* a start inside the disc, and one at its center, still give numbers */
	point.x= 4.5f;
	obstacles_disc_tangents(obstacles, 0, &point, 0.5f, &right, &left, &distance);
	EXPECT(valid_real(right.i) && valid_real(right.j) && valid_real(left.i) && valid_real(left.j) && valid_real(distance));
	point.x= 5.f;
	obstacles_disc_tangents(obstacles, 0, &point, 0.5f, &right, &left, &distance);
	EXPECT(valid_real(right.i) && valid_real(left.i) && distance==0.f);
	free(obstacles);
	return 0;
}

static int test_heap(void)
{
	struct obstacle_path *path= malloc(sizeof(*path));
	real last= -1.f;
	int i, count= 0;
	short index;

	memset(path, 0, sizeof(*path));
	EXPECT(heap_remove(path)==NONE);
	path->step_count= MAXIMUM_OBSTACLE_AVOIDANCE_STEPS;
	for (i= 0; i<MAXIMUM_OBSTACLE_AVOIDANCE_STEPS; i++)
	{
		path->steps[i].total_distance= (real)((i*37)%128);
		EXPECT(heap_insert(path, (short)i));
	}
	EXPECT(!heap_insert(path, 0));
	while ((index= heap_remove(path))!=NONE)
	{
		EXPECT(path->steps[index].total_distance>last);
		last= path->steps[index].total_distance;
		count++;
	}
	EXPECT(count==MAXIMUM_OBSTACLE_AVOIDANCE_STEPS);
	free(path);
	return 0;
}

/* walks from the origin to (goal_x, 0) through the discs in the table */
static struct path_state state;
static struct path_step *output;
static short output_count;
static boolean finished;

static boolean walk(real goal_x)
{
	struct path_step goal;

	memset(&goal, 0, sizeof(goal));
	goal.point.x= goal_x;
	goal.surface_index= 3;
	state.input.pathfinding_radius= 0.3f;
	state.input.start_surface_index= 3;
	state.input.ignore_source_object_index= state.input.ignore_target_object_index= NONE;
	free(output);
	output= malloc(MAXIMUM_SMOOTHED_PATH_STEPS*sizeof(*output));
	memset(output, 0, MAXIMUM_SMOOTHED_PATH_STEPS*sizeof(*output));
	output_count= 0;
	finished= TRUE;
	return path_avoid_obstacles(&state, 1, &goal, &output_count, output, &finished);
}

static boolean clear_of_discs(void)
{
	real x= 0.f, y= 0.f;
	int i, j;

	for (i= 0; i<output_count; i++)
	{
		for (j= 0; j<nearby_count; j++)
		{
			if (clearance(x, y, output[i].point.x, output[i].point.y, nearby[j].x, nearby[j].y)<nearby[j].radius+0.29f)
				return FALSE;
		}
		x= output[i].point.x; y= output[i].point.y;
	}
	return TRUE;
}

static int test_walk(void)
{
	/* nothing in the way: straight there */
	EXPECT(walk(6.f) && output_count==1 && finished);
	EXPECT(NEAR(output[0].point.x, 6.f) && NEAR(output[0].point.y, 0.f) && output[0].surface_index==3);
	/* one disc in the way */
	nearby[0]= (struct test_disc){3.f, 0.1f, 0.5f};
	nearby_count= 1;
	EXPECT(walk(6.f) && output_count>=2 && finished);
	EXPECT(NEAR(output[output_count-1].point.x, 6.f) && NEAR(output[output_count-1].point.y, 0.f));
	EXPECT(clear_of_discs());
	/* the shorter way is past the side the disc leans away from */
	EXPECT(output[0].point.y<0.f);
	/* two that leave no gap between them are walked around together */
	nearby[1]= (struct test_disc){3.f, -1.2f, 0.5f};
	nearby_count= 2;
	EXPECT(walk(6.f) && finished && clear_of_discs());
	EXPECT(output[0].point.y>0.f);
	return 0;
}

static int test_goal_inside(void)
{
	/* a goal under a disc cannot be reached: the walk ends beside the disc, clear of it and near the goal */
	real x, y;

	nearby[0]= (struct test_disc){6.f, 0.f, 0.5f};
	nearby_count= 1;
	EXPECT(walk(6.f) && output_count>=1 && output_count<=MAXIMUM_SMOOTHED_PATH_STEPS && finished);
	x= output[output_count-1].point.x-6.f; y= output[output_count-1].point.y;
	EXPECT(x*x+y*y>=0.8f*0.8f && x*x+y*y<=1.f);
	EXPECT(clear_of_discs() && output[output_count-1].surface_index==3);
	/* the goal is only within the walker's own radius of a disc in the way: just the same */
	nearby[0]= (struct test_disc){5.6f, 0.3f, 0.5f};
	EXPECT(walk(6.f) && output_count>=1 && clear_of_discs());
	x= output[output_count-1].point.x-6.f; y= output[output_count-1].point.y;
	EXPECT(x*x+y*y>0.01f && x*x+y*y<=1.f);
	/* the last leg stops looking one radius short, so a disc it only grazes at the goal does not block it */
	nearby[0]= (struct test_disc){6.7f, 0.f, 0.5f};
	EXPECT(walk(6.f) && output_count==1 && NEAR(output[0].point.x, 6.f) && NEAR(output[0].point.y, 0.f));
	return 0;
}

static int test_wall(void)
{
	/* the short way around the disc is on the low side */
	nearby[0]= (struct test_disc){3.f, 0.1f, 0.5f};
	nearby_count= 1;
	EXPECT(walk(6.f) && output[0].point.y<0.f);
	/* a wall there sends the walk around the other side */
	walls_present= TRUE;
	low_wall= -0.5f; high_wall= 5.f;
	EXPECT(walk(6.f) && finished && clear_of_discs() && output[0].point.y>0.f);
	EXPECT(NEAR(output[output_count-1].point.x, 6.f));
	/* the walker's shoulder counts, not only its center: a way too narrow for it is no way, on either side */
	low_wall= -0.85f;
	EXPECT(walk(6.f) && clear_of_discs() && output[0].point.y>0.f);
	nearby[0].y= -0.1f;
	low_wall= -5.f; high_wall= 0.85f;
	EXPECT(walk(6.f) && clear_of_discs() && output[0].point.y<0.f);
	/* walls on both sides leave no way, and nothing is written */
	low_wall= -0.5f; high_wall= 0.5f;
	EXPECT(!walk(6.f) && output_count==0);
	/* nothing in the way: the walls do not matter */
	nearby_count= 0;
	EXPECT(walk(6.f) && output_count==1);
	return 0;
}

static int test_attractor(void)
{
	/* the attractor is a disc that may be ignored when it blocks the only way */
	int i;

	state.input.attractor_valid= TRUE;
	state.input.attractor_object_index= 55;
	state.input.attractor_radius= 1.f;
	state.input.attractor_point.x= 3.f;
	EXPECT(walk(6.f) && output_count>=2);
	EXPECT(clearance(0.f, 0.f, output[0].point.x, output[0].point.y, 3.f, 0.f)>=1.29f);
	/* the start is ringed by the attractor and the walls of a corridor */
	for (i= 0; i<13; i++)
	{
		nearby[2*i]= (struct test_disc){(real)i-3.f, 1.4f, 0.6f};
		nearby[2*i+1]= (struct test_disc){(real)i-3.f, -1.4f, 0.6f};
	}
	nearby[26]= (struct test_disc){-3.f, 0.f, 0.6f};
	nearby[27]= (struct test_disc){9.f, 0.f, 0.6f};
	nearby_count= 28;
	EXPECT(walk(6.f) && clear_of_discs() && NEAR(output[output_count-1].point.x, 6.f));
	/* and with a real disc in its place there is no way */
	state.input.attractor_valid= FALSE;
	nearby[28]= (struct test_disc){3.f, 0.f, 1.f};
	nearby_count= 29;
	EXPECT(!walk(6.f));
	return 0;
}

static int test_crowd(void)
{
	unsigned int seed= 12345;
	int round, i, found= 0, cut_short= 0;

	/* crowds of every size up to more than the table holds */
	for (round= 0; round<400; round++)
	{
		nearby_count= round%200;
		for (i= 0; i<nearby_count; i++)
		{
			real x, y, radius;
			do
			{
				seed= seed*1103515245u+12345u; x= 1.f+(real)((seed>>16)&1023)/1023.f*8.f;
				seed= seed*1103515245u+12345u; y= -4.f+(real)((seed>>16)&1023)/1023.f*8.f;
				seed= seed*1103515245u+12345u; radius= 0.05f+(real)((seed>>16)&1023)/1023.f*0.2f;
			}
			while (hypotf(x-10.f, y)<radius+0.4f);
			nearby[i]= (struct test_disc){x, y, radius};
		}
		if (walk(10.f))
		{
			found++;
			EXPECT(output_count>0 && output_count<=MAXIMUM_SMOOTHED_PATH_STEPS);
			if (!finished) cut_short++;
			if (nearby_count<=MAXIMUM_DISC_COUNT) EXPECT(clear_of_discs());
			if (finished) EXPECT(NEAR(output[output_count-1].point.x, 10.f));
		}
	}
	/* the crowds must include walks that fit and walks too long for the output */
	EXPECT(found>20 && cut_short>0 && cut_short<found);
	EXPECT(errors==0);
	return 0;
}

int main(int argc, char **argv)
{
	char const *mode= argv[1];
	int result=
		!strcmp(mode, "discs") ? test_discs() :
		!strcmp(mode, "groups") ? test_groups() :
		!strcmp(mode, "tangents") ? test_tangents() :
		!strcmp(mode, "heap") ? test_heap() :
		!strcmp(mode, "walk") ? test_walk() :
		!strcmp(mode, "goal_inside") ? test_goal_inside() :
		!strcmp(mode, "wall") ? test_wall() :
		!strcmp(mode, "attractor") ? test_attractor() :
		!strcmp(mode, "crowd") ? test_crowd() : 2;
	free(output);
	if (result==0) printf("ok\n");
	return result;
}
"""

MODES = ("discs", "groups", "tangents", "heap", "walk", "goal_inside", "wall", "attractor", "crowd")


def real_math_types():
    text = (ROOT / REAL_MATH).read_text(encoding="latin-1")
    return [part for name in ("real_point2d", "real_vector2d", "real_point3d", "real_vector3d")
            for part in (probe_source.structure(REAL_MATH, name, kind="union"),
                         probe_source.typedef_in(text, name))]


def program(before=None, after=None):
    """The probe's text, with one line of the real code changed for a negative control."""
    header = [probe_source.enumeration(PATH_HEADER, member)
              for member in ("MAXIMUM_DISC_COUNT", "_disc_optional_bit", "MAXIMUM_PATH_EDGES_PER_COLLISION_SURFACE")]
    code = [probe_source.function(OBSTACLES, name) for name in OBSTACLE_FUNCTIONS]
    code += [probe_source.structure(AVOIDANCE, "path_test_pill2d_result")]
    code += [probe_source.function(AVOIDANCE, name) for name in AVOIDANCE_FUNCTIONS]
    code = "\n".join(code)
    if before:
        code = probe_source.mutated(code, before, after)
    return "\n".join([
        PRELUDE, probe_source.enumeration(CSERIES, "LONG_BITS_BITS"),
        *(probe_source.macro(CSERIES, name) for name in MACROS),
        *(probe_source.macro(REAL_MATH, name) for name in CHECKS), *real_math_types(),
        probe_source.block("source/math/real_math.c", "short const global_projection3d_mappings[3][2][2]") + ";",
        *(probe_source.inline(REAL_MATH, name) for name in MATH),
        probe_source.function("source/math/real_math.c", "perpendicular2d"),
        *header, *(probe_source.structure(PATH_HEADER, name) for name in STRUCTURES),
        probe_source.inline(PATH_HEADER, "obstacles_get_disc"), FAKES, code, MAIN])


def build(folder, before=None, after=None):
    source = folder / "probe.c"
    source.write_text(program(before, after), encoding="latin-1")
    return cc.build([source], output=folder / "probe", std="gnu11", sanitize=True,
                    options=["-fno-sanitize=shift"],  # FLAG(31)
                    relaxed=["unused-function", "unused-variable", "unused-parameter"])


def run(probe, mode):
    result = subprocess.run([str(probe), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, result.stdout + result.stderr


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    return build(tmp_path_factory.mktemp("path_obstacles"))


@pytest.mark.parametrize("mode", MODES)
def test_obstacle_avoidance(probe, mode):
    assert run(probe, mode) == (0, "ok\n")


@pytest.mark.parametrize("mode, before, after", [
    ("discs", "obstacles->disc_count == MAXIMUM_DISC_COUNT)", "obstacles->disc_count == MAXIMUM_DISC_COUNT + 1)"),
    ("wall", "result->distance>left_result.distance)", "FALSE)"),
    ("crowd", "if (avoided_count>=MAXIMUM_SMOOTHED_PATH_STEPS)", "if (FALSE)"),
])
def test_the_modes_can_fail(tmp_path, mode, before, after):
    assert run(build(tmp_path, before, after), mode)[0] != 0
