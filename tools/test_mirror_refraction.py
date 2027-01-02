"""A refracting mirror keeps its view at a point, whatever index of refraction its map's shader has.

Class: a square root or quotient of a map's numbers that has no answer. Past the critical angle the refraction in
``render_camera_mirror`` took the square root of a negative number, and at it divided by zero, so the reflection was
drawn from a place that is not a number.
"""

import math
import subprocess

import pytest
from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from probekit import source as probe_source

CAMERAS = "source/render/render_cameras.c"

PRELUDE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
struct render_camera
{
    real_point3d position;
    real_vector3d forward, up;
    boolean mirrored;
    real z_near;
    real_plane3d mirror_plane;
};
struct render_mirror { real_plane3d plane; real index_of_refraction, depth; };
#define match_assert(file, line, condition) do { if (!(condition)) { puts("halt: " #condition); exit(3); } } while (0)
#define valid_real_plane3d(plane) isfinite((plane)->d)
#define valid_real_vector3d(vector) isfinite((vector)->i)
#define square_root sqrtf
static real dot_product3d(real_vector3d const *a, real_vector3d const *b)
{
    return a->i * b->i + a->j * b->j + a->k * b->k;
}
static real magnitude3d(real_vector3d const *a) { return sqrtf(dot_product3d(a, a)); }
static real_vector3d *cross_product3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *result)
{
    result->i = a->j * b->k - a->k * b->j;
    result->j = a->k * b->i - a->i * b->k;
    result->k = a->i * b->j - a->j * b->i;
    return result;
}
static real plane3d_distance_to_point(real_plane3d const *plane, real_point3d const *point)
{
    return plane->n.i * point->x + plane->n.j * point->y + plane->n.k * point->z - plane->d;
}
static void plane3d_from_point_and_normal(real_plane3d *plane, real_point3d const *point, real_vector3d const *normal)
{
    plane->n = *normal;
    plane->d = normal->i * point->x + normal->j * point->y + normal->k * point->z;
}
static real normalize3d(real_vector3d *a)
{
    real length = magnitude3d(a);
    a->i /= length; a->j /= length; a->k /= length;
    return length;
}
static void reflect_vector3d(real_vector3d const *a, real_vector3d const *n, real_vector3d *result)
{
    real scale = -2.0f * dot_product3d(a, n);
    result->i = a->i + n->i * scale; result->j = a->j + n->j * scale; result->k = a->k + n->k * scale;
}
static void negate_vector3d(real_vector3d const *a, real_vector3d *result)
{
    result->i = -a->i; result->j = -a->j; result->k = -a->k;
}
"""

MAIN = r"""
int main(int argc, char **argv)
{
    struct render_mirror mirror = { { { 0, 0, 1 }, 0 }, (real)atof(argv[1]), (real)atof(argv[3]) };
    struct render_camera camera = { { 1, 2, 3 }, { 0, 0, -1 }, { 0, 1, 0 }, 0, 0, { { 0, 0, 0 }, 0 } }, result;
    real angle = (real)atof(argv[2]);

    (void)argc;
    camera.forward.i = sinf(angle);
    camera.forward.k = -cosf(angle);
    render_camera_mirror(&camera, &mirror, &result);
    printf("%.6f %.6f %.6f", result.position.x, result.position.y, result.position.z);
    return 0;
}
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("mirror-refraction")
    path = folder / "probe.c"
    path.write_text("\n".join((PRELUDE, probe_source.function(CAMERAS, "render_camera_mirror"), MAIN)),
                    encoding="latin-1")
    output = folder / "probe"
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
    return output


def position(binary, index_of_refraction: float, angle: float, depth: float = 0.5) -> list[float]:
    result = subprocess.run([str(binary), str(index_of_refraction), str(angle), str(depth)], capture_output=True,
                            text=True, timeout=PROBE_RUN_SECONDS, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return [float(value) for value in result.stdout.split()]


@pytest.mark.parametrize(("index_of_refraction", "angle"), [(0.75, 0.5), (0.75, 1.5), (1.33, 0.5), (1.33, 0.8)])
def test_a_refracted_view_moves_by_the_law_of_refraction(binary, index_of_refraction, angle):
    refracted = index_of_refraction * math.sin(angle)
    offset = math.cos(angle) * index_of_refraction * 0.5 / math.sqrt(1 - refracted * refracted)
    assert position(binary, index_of_refraction, angle) == pytest.approx([1, 2, 3 + offset], abs=1e-4)


@pytest.mark.parametrize(("index_of_refraction", "angle"),
                         [(1.33, 1.2), (4.0, 0.5), (-4.0, 0.5), (1e30, 0.5), (math.inf, 0.5), (math.nan, 0.5)])
def test_a_view_past_the_critical_angle_stays_where_it_is(binary, index_of_refraction, angle):
    assert position(binary, index_of_refraction, angle) == [1, 2, 3]


@pytest.mark.parametrize("depth", [math.inf, -math.inf, math.nan])
def test_a_depth_that_is_not_a_number_moves_nothing(binary, depth):
    assert position(binary, 1.33, 0.5, depth) == [1, 2, 3]
