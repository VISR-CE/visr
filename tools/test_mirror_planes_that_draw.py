"""A map's mirror whose plane's normal is not one unit long is dropped only where the view through it would halt.

Class: a check of a map's numbers that is stricter than the code reading them. The view through a mirror is the
camera's directions reflected in its plane, and ``render_camera_build_frustum`` makes those one unit long again, so a
normal of another length still gives a view, except near a squared length of a half: there the reflection of a
direction along the normal has no length, and the frustum's matrix is no matrix. The first test runs the check on
planes the game drew, the second runs the reflection and the frustum's axes over many cameras for both kinds.
"""

import subprocess

import pytest
from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from probekit import source as probe_source

CAMERAS = "source/render/render_cameras.c"
REAL_MATH = "source/math/real_math.h"
SCHEMA = "port/linux/game/tag_schema_collision.c"

PRELUDE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
"""

CAMERA = r"""
typedef struct real_matrix4x3 real_matrix4x3;
struct render_camera
{
    real_point3d position;
    real_vector3d forward, up;
    boolean mirrored;
    real z_near;
    real_plane3d mirror_plane;
};
struct render_frustum { real_matrix4x3 view_to_world, world_to_view; };
struct render_mirror { real_plane3d plane; real index_of_refraction, depth; };
static int halted;
#define match_assert(file, line, condition) do { if (!(condition)) halted = 1; } while (0)
#define _real_epsilon 0.0001f
#define __inline static
#define long int  /* the game's long is 32 bits */
#undef isfinite  /* the system's macro names a long double */
#define isfinite __builtin_isfinite
"""

MATH = ("valid_real", "valid_realcmp", "square_root", "dot_product3d", "magnitude_squared3d", "magnitude3d",
        "valid_real_normal3d", "valid_real_plane3d", "valid_real_vector3d", "valid_real_point3d",
        "valid_real_vector3d_axes3", "valid_real_matrix4x3", "scale_vector3d", "negate_vector3d", "cross_product3d",
        "normalize3d", "plane3d_distance_to_point", "plane3d_from_point_and_normal")

MAIN = r"""
#undef long
static real part(void) { return (real)rand() / (real)RAND_MAX * 2.0f - 1.0f; }

static real_vector3d direction(void)
{
    real_vector3d result;
    do { result.i = part(); result.j = part(); result.k = part(); }
    while (magnitude3d(&result) > 1.0f || magnitude3d(&result) < 0.1f);
    normalize3d(&result);
    return result;
}

int main(int argc, char **argv)
{
    real length = sqrtf((real)atof(argv[1]));
    int halts = 0;
    int kept = 1;
    int index;

    (void)argc;
    srand(1);
    for (index = 0; index < 40000; index++)
    {
        struct render_camera storage = { { 1, 2, 3 }, { 0, 0, 0 }, { 0, 0, 0 }, 0, 0, { { 0, 0, 0 }, 0 } };
        struct render_camera mirrored;
        struct render_mirror mirror = { { { 0, 0, 0 }, 0.5f }, 0.0f, 0.0f };
        real_vector3d normal = direction(), other = direction();

        /* a quarter of the cameras look along the normal, and a quarter have it above them */
        storage.forward = index % 4 == 0 ? normal : direction();
        cross_product3d(&storage.forward, &other, &storage.up);
        normalize3d(&storage.up);
        if (index % 4 == 1)
        {
            storage.up = normal;
            cross_product3d(&normal, &other, &storage.forward);
            normalize3d(&storage.forward);
        }
        mirror.plane.n = normal;
        scale_vector3d(&mirror.plane.n, length, &mirror.plane.n);
        kept &= mirror_plane_reflects(&mirror.plane);
        halted = 0;
        render_camera_mirror(&storage, &mirror, &mirrored);
        frustum_axes(&mirrored);
        halts += halted;
    }
    printf("%s %s\n", kept ? "kept" : "dropped", halts ? "halts" : "draws");
    return 0;
}
"""


def frustum_axes() -> str:
    """The lines of ``render_camera_build_frustum`` that make the view's axes and check their matrix."""
    body = probe_source.body(CAMERAS, "render_camera_build_frustum")
    first = body.index("cross_product3d(&camera->forward, &camera->up, &x_axis);")
    last = "valid_real_matrix4x3(&frustum->view_to_world));"
    lines = body[first:body.index(last, first) + len(last)]
    return ("static void frustum_axes(struct render_camera const *camera)\n{\n    struct render_frustum storage;\n"
            "    struct render_frustum *frustum = &storage;\n    real_vector3d x_axis, y_axis, z_axis;\n"
            + lines + "\n}\n")


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("mirror-planes")
    path = folder / "probe.c"
    path.write_text("\n".join((
        PRELUDE,
        probe_source.structure(REAL_MATH, "real_matrix4x3") + ";",
        CAMERA,
        *(probe_source.inline(REAL_MATH, name) for name in MATH),
        probe_source.function("source/math/real_math.c", "reflect_vector3d"),
        probe_source.function("source/math/matrix_math.c", "matrix4x3_inverse"),
        probe_source.macro(SCHEMA, "MIRROR_NORMAL_COLLAPSE_MARGIN"),
        probe_source.macro(SCHEMA, "MAXIMUM_MIRROR_NORMAL_LENGTH_SQUARED"),
        probe_source.macro(SCHEMA, "MIRROR_CLIP_PLANE_NUDGE"),
        probe_source.macro(SCHEMA, "MIRROR_CLIP_PLANE_NUDGE_MARGIN"),
        probe_source.function(SCHEMA, "mirror_plane_reflects"),
        probe_source.function(CAMERAS, "render_camera_mirror"),
        frustum_axes(),
        MAIN)), encoding="latin-1")
    output = folder / "probe"
    cc.build([path], output=output, std="gnu11", extra_warnings=False, sanitize=False, relaxed=["unused-function"])
    return output


def outcome(binary, length_squared: float) -> list[str]:
    result = subprocess.run([str(binary), str(length_squared)], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.split()


@pytest.mark.parametrize("length_squared", [1e-12, 1e-6, 3e-5, 4e-5, 1e-4, 0.25, 0.49, 0.494, 0.506, 0.9, 0.99, 1.0, 1.002, 1.01, 2.0, 9000.0])
def test_a_normal_of_another_length_still_draws(binary, length_squared):
    assert outcome(binary, length_squared) == ["kept", "draws"]


@pytest.mark.parametrize("length_squared", [0.495, 0.4995, 0.5, 0.5005, 0.505, 1e6, 1e10])
def test_a_plane_whose_view_would_halt_is_dropped(binary, length_squared):
    assert outcome(binary, length_squared) == ["dropped", "halts"]


@pytest.mark.parametrize("length_squared", [3.4e-5, 3.45e-5])
def test_a_plane_as_short_as_the_clip_plane_nudge_is_dropped(binary, length_squared):
    """a camera looking along a normal of that length leaves the nudged clip plane without a direction"""
    assert outcome(binary, length_squared) == ["dropped", "halts"]
