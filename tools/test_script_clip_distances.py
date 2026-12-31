#!/usr/bin/env python3
"""Clip distances a map's scripts set out of order go back to the defaults before the camera reads them.

The class: a map's compiled scripts are data the map supplies, and they may set `rasterizer_near_clip_distance` and
`rasterizer_far_clip_distance` and call `cinematic_set_near_clip_distance` with any number. The camera halts the game on
a near distance below zero and on a far distance that is not beyond the near one, so a downloaded map could stop the game
with one `set`. A pair the camera accepts is never changed: stock maps set these, and their pictures stay the same.

The probe runs the real `rasterizer_clip_distances_repair` of `source/rasterizer/rasterizer.c` and checks the result
against the two conditions `render_camera_build_frustum` halts on. The second test finds every function that copies the
clip distances into a camera and requires the repair there.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

RASTERIZER = "source/rasterizer/rasterizer.c"
DEFAULTS_HEADER = "source/rasterizer/rasterizer_globals_internal.h"
REPAIR = "rasterizer_clip_distances_repair"
# the files whose functions hand the scripts' clip distances to a camera
CAMERA_SOURCES = ("source/main/main.c",)

PRELUDE = r'''
#include <math.h>
#include <stdio.h>
#include <string.h>
typedef float real;
'''

TESTS = r'''
const struct rasterizer_global_defaults rasterizer_global_defaults = { 0.0625f, 1024.f, 0.01171875f, 1024.f };

static int failures;

static void accepted(real z_near, real z_far)
{
	real n = z_near, f = z_far;
	rasterizer_clip_distances_repair(&n, &f);
	if (memcmp(&n, &z_near, sizeof(n)) || memcmp(&f, &z_far, sizeof(f)))
	{
		printf("a pair the camera accepts changed: %g %g became %g %g\n", z_near, z_far, n, f);
		failures++;
	}
}

static void repaired(real z_near, real z_far)
{
	real n = z_near, f = z_far;
	rasterizer_clip_distances_repair(&n, &f);
	if (!(n >= 0.0f) || !(f > n))
	{
		printf("the camera would halt: %g %g became %g %g\n", z_near, z_far, n, f);
		failures++;
	}
	/* a value that was in order on its own is kept where the pair can be put right without it */
	if (z_near >= 0.0f && z_near < 1024.f && n != z_near)
	{
		printf("a near distance in order was replaced: %g %g became %g %g\n", z_near, z_far, n, f);
		failures++;
	}
}

int main(void)
{
	accepted(0.0625f, 1024.f);
	accepted(0.0f, 0.001f);
	accepted(0.01f, 5000.f);
	accepted(2.0f, 2.5f);
	accepted(0.0625f, INFINITY);

	repaired(0.0625f, -1.0f);
	repaired(0.0625f, 0.0625f);
	repaired(0.0625f, 0.01f);
	repaired(0.0625f, NAN);
	repaired(-1.0f, 1024.f);
	repaired(NAN, 1024.f);
	repaired(NAN, NAN);
	repaired(5000.f, 1024.f);
	repaired(5000.f, 100.f);
	repaired(INFINITY, INFINITY);
	repaired(-INFINITY, -INFINITY);
	repaired(-5.0f, -10.0f);
	return failures != 0;
}
'''


def probe() -> str:
    return "\n".join((
        PRELUDE,
        probe_source.structure(DEFAULTS_HEADER, "rasterizer_global_defaults"),
        "extern const struct rasterizer_global_defaults rasterizer_global_defaults;",
        probe_source.function(RASTERIZER, REPAIR),
        TESTS,
    ))


@pytest.fixture(scope="module")
def binary():
    with tempfile.TemporaryDirectory(prefix="script-clip-distances-") as tmp:
        path = Path(tmp) / "test.c"
        output = Path(tmp) / "test"
        path.write_text(probe(), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def test_clip_distances_the_camera_halts_on_are_repaired_and_others_kept(binary):
    """The original handed any pair to the camera, which halts on a negative near or a far not beyond the near."""
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_camera_given_the_clip_distances_gets_them_repaired():
    found = 0
    for path in CAMERA_SOURCES:
        text = probe_source.read(path)
        for name, *_ in probe_source.definitions(text, path):
            body = probe_source.body_in(text, name, path)
            if "z_far = rasterizer_globals.far_clip_distance" not in body:
                continue
            found += 1
            assert REPAIR in probe_source.called_names(body), f"{path}: {name} hands unchecked clip distances on"
    assert found >= 2, "the functions that fill a camera's clip distances were not found"
