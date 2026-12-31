#!/usr/bin/env python3
"""The objects a flashlight shadow map draws (render_objects_light_map_casters).

The class of bug: a light's shadow casters taken from the list the camera draws, so a crate just outside the picture
stopped blocking the beam and its shadow blinked out as the player turned; or a caster lost because a capped search
filled up with objects that cast nothing.
"""

import pathlib
import subprocess
import sys

import pytest

from probekit import cc, source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
RENDER = ROOT / "source/render/render_objects.c"
FUNCTIONS = ("clutter_distance_limit", "object_is_distant_clutter", "light_map_cone_holds_caster",
             "light_map_cone_find_unseen_casters", "render_objects_light_map_casters")

PROBE = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define FLAG(b) (1 << (b))
#define TEST_FLAG(flags, bit) (((flags) & (unsigned)FLAG(bit)) != 0)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MAXIMUM_RENDERED_OBJECTS 32
#define MAXIMUM_CLUSTERS_PER_STRUCTURE 8
#define match_assert(file, line, expression) do { if (!(expression)) exit(8); } while (0)
#define csmemset memset
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_garbage,
	_object_type_projectile, _object_type_scenery };
enum { _object_mask_unit = FLAG(_object_type_biped) | FLAG(_object_type_vehicle) };
enum { _object_invisible_bit = 3 };
struct render_lighting { int lights; };
struct render_camera { real_point3d position; };
struct location { long leaf_index; short cluster_index; };
struct object_datum { struct { long parent_object_index; int type; unsigned long flags;
	real_point3d bounding_sphere_center; real bounding_sphere_radius; } object; };
struct unit_datum { struct { real active_camouflage; } unit; };
struct object_render_data { long object_index; struct render_lighting *lighting; boolean shadow; };
static struct { short rendered_object_count; long rendered_object_indices[MAXIMUM_RENDERED_OBJECTS]; }
	render_object_globals;

enum { SEEN, UNSEEN, SEEN_AND_NEAR, BESIDE, BEHIND, OWNER, HELD, SHOT, HIDDEN, CLOAKED, FAR_CLUTTER, NEAR_CLUTTER,
	CROWD, LAST_CASTER = CROWD + 4 * MAXIMUM_RENDERED_OBJECTS, OBJECTS };
enum { LIGHT_MAP_CASTERS = 24 };
static struct object_datum objects[OBJECTS];
static struct unit_datum unit = { { 0.0f } }, cloaked = { { 1.0f } };
static struct render_lighting cached;
static struct render_camera camera;
static double limit = 0.0;
static short light_cluster = 0;
static int cached_lookups, crowded, marking;
static unsigned char marked[OBJECTS];

static struct object_datum *object_get(long index) { return &objects[index]; }
static struct unit_datum *unit_get(long index) { return index == CLOAKED ? &cloaked : &unit; }
static boolean object_is_clutter(long index) { return index == FAR_CLUTTER || index == NEAR_CLUTTER; }
static struct render_camera const *render_clutter_camera(void) { return &camera; }
static double halo_benchmark_clutter_distance(void) { return -1.0; }
/* fake: the probe sets the clutter distance */
static double config_real(char const *name) { return strcmp(name, "display.clutter_distance") ? -1.0 : limit; }
static void object_get_bounding_sphere(long index, real_point3d *center, real *radius)
{
	*center = objects[index].object.bounding_sphere_center;
	*radius = objects[index].object.bounding_sphere_radius;
}
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v)
{
	v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z;
}
static real dot_product3d(real_vector3d const *a, real_vector3d const *b)
{
	return a->i * b->i + a->j * b->j + a->k * b->k;
}
static void scenario_location_from_point(struct location *location, real_point3d const *point)
{
	(void)point; location->leaf_index = light_cluster; location->cluster_index = light_cluster;
}
static short structure_clusters_in_sphere(short cluster, real_point3d const *center, real radius, short maximum,
	short *clusters)
{
	(void)center;
	if (cluster != 0 || radius <= 0.0f || maximum < 2) exit(7);
	clusters[0] = 0; clusters[1] = 1;
	return 2;
}
/* units and vehicles are collideable here; both clusters hold every object, as one across a portal is in both */
static long object_after(long index, boolean collideable)
{
	while (++index < (crowded ? OBJECTS : CROWD))
		if ((objects[index].object.type <= _object_type_vehicle) == collideable) return index;
	return NONE;
}
static long cluster_get_first_collideable_object(long *reference, short cluster)
{
	(void)cluster; return *reference = object_after(NONE, TRUE);
}
static long cluster_get_next_collideable_object(long *reference)
{
	return *reference = object_after(*reference, TRUE);
}
static long cluster_get_first_noncollideable_object(long *reference, short cluster)
{
	(void)cluster; return *reference = object_after(NONE, FALSE);
}
static long cluster_get_next_noncollideable_object(long *reference)
{
	return *reference = object_after(*reference, FALSE);
}
static void object_marker_begin(void)
{
	if (marking) exit(6);
	marking = 1; memset(marked, 0, sizeof(marked));
}
static void object_marker_end(void) { if (!marking) exit(6); marking = 0; }
static boolean object_mark_function(long index)
{
	if (!marking) exit(6);
	if (marked[index]) return FALSE;
	return marked[index] = TRUE;
}
static real object_get_level_of_detail_pixels(long index) { (void)index; return 100.0f; }
static struct render_lighting *object_get_cached_render_lighting(long index, real pixels)
{
	(void)index; (void)pixels; cached_lookups++; return &cached;
}
static void render_object_list(struct object_render_data *data, void *effect, long index)
{
	(void)effect;
	if (marking || !data->shadow || !data->lighting || data->object_index != index) exit(9);
	printf("%ld ", index);
}

PRODUCTION

static void place(long index, int type, real x, real y)
{
	objects[index].object.parent_object_index = NONE;
	objects[index].object.type = type;
	objects[index].object.bounding_sphere_center.x = x;
	objects[index].object.bounding_sphere_center.y = y;
	objects[index].object.bounding_sphere_radius = 0.5f;
}

int main(int argc, char **argv)
{
	real_point3d light = { 0.0f, 0.0f, 0.0f };
	real_vector3d forward = { 1.0f, 0.0f, 0.0f };
	short drawn;
	long index;

	(void)argc;
	crowded = atoi(argv[4]);
	limit = atof(argv[2]);
	light_cluster = (short)atoi(argv[3]);
	place(SEEN, _object_type_scenery, 5.0f, 0.0f);
	place(UNSEEN, _object_type_scenery, 4.0f, 1.0f);
	place(SEEN_AND_NEAR, _object_type_vehicle, 6.0f, 0.0f);
	place(BESIDE, _object_type_scenery, 2.0f, 6.0f);
	place(BEHIND, _object_type_scenery, -3.0f, 0.0f);
	place(OWNER, _object_type_biped, 0.0f, 0.0f);
	place(HELD, _object_type_weapon, 1.0f, 0.0f);
	objects[HELD].object.parent_object_index = OWNER;
	place(SHOT, _object_type_projectile, 3.0f, 0.0f);
	place(HIDDEN, _object_type_scenery, 3.0f, 0.0f);
	objects[HIDDEN].object.flags = FLAG(_object_invisible_bit);
	place(CLOAKED, _object_type_biped, 3.0f, 0.0f);
	place(FAR_CLUTTER, _object_type_scenery, 8.0f, 0.0f);
	place(NEAR_CLUTTER, _object_type_scenery, 2.0f, 0.0f);
	for (index = CROWD; index < LAST_CASTER; index++)
		place(index, _object_type_scenery, -3.0f, 0.0f);
	place(LAST_CASTER, _object_type_scenery, 5.0f, 1.0f);
	render_object_globals.rendered_object_count = 2;
	render_object_globals.rendered_object_indices[0] = SEEN;
	render_object_globals.rendered_object_indices[1] = SEEN_AND_NEAR;
	/* the light belongs to the weapon its owner holds */
	drawn = render_objects_light_map_casters(HELD, &light, &forward, 0.5f, 10.0f, (short)atoi(argv[1]));
	if (marking) exit(6);
	printf("= %d, %d cached", drawn, cached_lookups);
	return 0;
}
'''

SEEN, UNSEEN, SEEN_AND_NEAR, FAR_CLUTTER, NEAR_CLUTTER = 0, 1, 2, 10, 11
LAST_CASTER = 12 + 4 * 32


def _probe(tmp_path):
    if not cc.available():
        pytest.skip("A C compiler is required")
    production = probe_source.structure(RENDER, "light_map_cone") + "\n"
    production += "\n".join(probe_source.function(RENDER, name) for name in FUNCTIONS)
    probe = tmp_path / "casters.c"
    probe.write_text(PROBE.replace("PRODUCTION", production))
    executable = tmp_path / "casters"
    cc.build([probe], output=executable, std="gnu11")

    def run(maximum=16, clutter_limit=0.0, cluster=0, crowded=0):
        result = subprocess.run([str(executable), str(maximum), str(clutter_limit), str(cluster), str(crowded)],
                                capture_output=True, text=True, check=True).stdout
        drawn, summary = result.split("=")
        count, lookups = summary.replace("cached", "").split(",")
        drawn = [int(index) for index in drawn.split()]
        assert int(count) == len(drawn)
        return drawn, int(lookups)
    return run


def test_an_object_outside_the_picture_still_blocks_the_beam(tmp_path):
    """Everything in the cone casts exactly once, the drawn objects first; the light's owner and what it holds, shots,
    hidden and cloaked objects, and anything beside or behind the beam do not."""
    drawn, cached = _probe(tmp_path)()
    assert drawn == [SEEN, SEEN_AND_NEAR, UNSEEN, FAR_CLUTTER, NEAR_CLUTTER]
    assert cached == 2, "only the objects the window draws may take a cached lighting slot"


def test_casters_the_window_draws_come_first_under_the_cap(tmp_path):
    run = _probe(tmp_path)
    assert run(maximum=1)[0] == [SEEN]
    assert run(maximum=3)[0] == [SEEN, SEEN_AND_NEAR, UNSEEN]


def test_clutter_too_far_to_draw_casts_nothing(tmp_path):
    drawn, _ = _probe(tmp_path)(clutter_limit=5.0)
    assert drawn == [SEEN, SEEN_AND_NEAR, UNSEEN, NEAR_CLUTTER]


def test_a_light_outside_the_level_keeps_the_drawn_casters(tmp_path):
    drawn, _ = _probe(tmp_path)(cluster=-1)
    assert drawn == [SEEN, SEEN_AND_NEAR]


def test_a_crowd_that_casts_nothing_does_not_hide_a_caster(tmp_path):
    """Four times as many objects behind the light as a window can draw, met before the one in the beam."""
    drawn, _ = _probe(tmp_path)(crowded=1)
    assert drawn == [SEEN, SEEN_AND_NEAR, UNSEEN, FAR_CLUTTER, NEAR_CLUTTER, LAST_CASTER]


def test_counting_the_crowd_before_the_cone_is_caught(tmp_path):
    with probe_source.mutating(RENDER, "if (object_mark_function(object_index) && light_map_cone_holds_caster(",
                               "if (object_mark_function(object_index) && (maximum_count -= index == 0, TRUE) && "
                               "light_map_cone_holds_caster("):
        drawn, _ = _probe(tmp_path)(crowded=1)
    assert LAST_CASTER not in drawn


def test_a_second_draw_of_the_same_caster_is_caught(tmp_path):
    with probe_source.mutating(RENDER, "object_mark_function(render_object_globals.rendered_object_indices[index]);",
                               ";"):
        drawn, _ = _probe(tmp_path)()
    assert drawn.count(SEEN_AND_NEAR) == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
