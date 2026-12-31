#!/usr/bin/env python3
"""A model or animation whose root pose is not a number is drawn at rest, instead of halting the game.

The class: a value from a map that the game checks only after it has used it, by ending the game. A community map's
model or animation can hold NaN or infinity in the root node's pose; the root matrix built from it failed the validity
check in `object_compute_node_matrices` and the game stopped. A pose made of ordinary numbers must pass through
untouched, bit for bit.

The probe runs the real `object_root_orientation_make_finite` of `source/objects/objects.c`, then makes the game's
check on the result: anything that is not a finite number ends the probe as it ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SOURCE = "source/objects/objects.c"
HELPER = "object_root_orientation_make_finite"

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
static int valid_real(real n)
{
    unsigned int bits;
    memcpy(&bits, &n, sizeof(bits));
    return (bits & 0x7F800000u) != 0x7F800000u;
}
'''

MAIN = r'''
static void root_matrix(char const *name, real_orientation orientation)
{
    real const *values = (real const *)&orientation;
    int index;
#ifdef HAVE_HELPER
    object_root_orientation_make_finite(&orientation);
#endif
    for (index = 0; index < 8; index++)
    {
        if (!valid_real(values[index])) { printf("halt: %s root node matrix\n", name); exit(3); }
    }
    printf("%s: rotation %g %g %g %g translation %g %g %g scale %g\n", name,
        orientation.rotation.v.i, orientation.rotation.v.j, orientation.rotation.v.k, orientation.rotation.w,
        orientation.translation.x, orientation.translation.y, orientation.translation.z, orientation.scale);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    real_orientation usual = { { { 0.5f, -0.5f, 0.25f }, 3.f }, { 1.f, -2.f, 1e30f }, 0.f };
    real_orientation pose;

    if (argc > 1 && argv[1][0] == 'b')
    {
        pose = usual; pose.rotation.v.j = NAN; root_matrix("rotation", pose);
        pose = usual; pose.translation.z = INFINITY; root_matrix("translation", pose);
        pose = usual; pose.scale = -INFINITY; root_matrix("scale", pose);
        pose = usual; pose.rotation.w = NAN; pose.translation.x = NAN; pose.scale = NAN; root_matrix("all", pose);
    }
    else
    {
        root_matrix("usual", usual);
    }
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE]
    if probe_source.defined_in(probe_source.read(SOURCE), HELPER):
        parts += ["#define HAVE_HELPER 1\n", probe_source.function(SOURCE, HELPER)]
    parts.append(MAIN)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_a_pose_of_ordinary_numbers_is_left_as_it_is(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["usual: rotation 0.5 -0.5 0.25 3 translation 1 -2 1e+30 scale 0"]


def test_the_parts_that_are_not_numbers_become_the_rest_pose(binary):
    result = run(binary, "bad")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "rotation: rotation 0 0 0 1 translation 1 -2 1e+30 scale 0",
        "translation: rotation 0.5 -0.5 0.25 3 translation 0 0 0 scale 0",
        "scale: rotation 0.5 -0.5 0.25 3 translation 1 -2 1e+30 scale 1",
        "all: rotation 0 0 0 1 translation 0 0 0 scale 1",
    ]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
