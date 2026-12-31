#!/usr/bin/env python3
"""A model or animation node whose pose is not a number is drawn at rest, instead of halting the game.

The class: a value from a map that the game checks only after it has used it, by ending the game. A community map's
model or animation can hold NaN or infinity in a node's pose. The root matrix built from it failed the validity check in
`object_compute_node_matrices`; a matrix of any other node failed the same check as soon as an object attached to that
node used it as its parent. A pose made of ordinary numbers must give the same matrix as before, bit for bit.

The probe runs the real `matrix4x3_from_orientation` of `source/math/matrix_math.c`, the one function every node loop
(objects, first-person weapons, and the sky) builds its matrices with, then makes the game's check on the result.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SOURCE = "source/math/matrix_math.c"
GUARD = "orientation_make_finite"

PRELUDE = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real_vector3d v; real w; } real_quaternion;
typedef struct { real_quaternion rotation; real_point3d translation; real scale; } real_orientation;
typedef struct { real scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
static int valid_real(real n)
{
    unsigned int bits;
    memcpy(&bits, &n, sizeof(bits));
    return (bits & 0x7F800000u) != 0x7F800000u;
}
'''

MAIN = r'''
static void node_matrix(char const *name, real_orientation const *orientation)
{
    real_matrix4x3 matrix;
    real values[sizeof(matrix) / sizeof(real)];
    unsigned int index;

    matrix4x3_from_orientation(&matrix, orientation);
    memcpy(values, &matrix, sizeof(values));
    for (index = 0; index < sizeof(values) / sizeof(real); index++)
    {
        if (!valid_real(values[index])) { printf("halt: %s node matrix\n", name); exit(3); }
    }
    printf("%s:", name);
    for (index = 0; index < sizeof(values) / sizeof(real); index++) printf(" %g", values[index]);
    printf("\n");
    fflush(stdout);
}

int main(int argc, char **argv)
{
    /* a quarter turn about the vertical axis */
    real_orientation usual = { { { 0.f, 0.f, 0.5f }, 0.5f }, { 1.f, -2.f, 1e30f }, 0.f };
    real_orientation pose = usual;
    char const *part = argc > 1 ? argv[1] : "usual";

    if (!strcmp(part, "rotation")) pose.rotation.v.j = NAN;
    if (!strcmp(part, "translation")) pose.translation.z = INFINITY;
    if (!strcmp(part, "scale")) pose.scale = -INFINITY;
    if (!strcmp(part, "all")) { pose.rotation.w = NAN; pose.translation.x = NAN; pose.scale = NAN; }
    node_matrix(part, &pose);
    return 0;
}
'''

TURNED = "0 -1 0 1 0 0 0 0 1"
AT_REST = "1 0 0 0 1 0 0 0 1"


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(SOURCE, "matrix4x3_rotation_from_quaternion")]
    if probe_source.defined(SOURCE, GUARD):
        parts.append(probe_source.function(SOURCE, GUARD))
    parts += [probe_source.function(SOURCE, "matrix4x3_from_orientation"), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


@pytest.mark.parametrize("part, scale, axes, position", [
    ("usual", "0", TURNED, "1 -2 1e+30"),
    ("rotation", "0", AT_REST, "1 -2 1e+30"),
    ("translation", "0", TURNED, "0 0 0"),
    ("scale", "1", TURNED, "1 -2 1e+30"),
    ("all", "1", AT_REST, "0 0 0"),
])
def test_only_the_parts_that_are_not_numbers_become_the_rest_pose(binary, part, scale, axes, position):
    result = subprocess.run([str(binary), part], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.replace("-0 ", "0 ").strip() == f"{part}: {scale} {axes} {position}"


@pytest.mark.parametrize("path, function", [
    ("source/objects/objects.c", "object_compute_node_matrices"),
    ("source/models/model_animations.c", "animation_graph_node_matrices_from_orientations"),
    ("source/models/models.c", "model_node_matrices_from_orientations"),
])
def test_every_node_loop_builds_its_matrices_here(path, function):
    probe_source.assert_reaches(path, function, "matrix4x3_from_orientation(")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
