#!/usr/bin/env python3
"""A collision plane whose normal is not a unit vector is made one at load, instead of halting the game on contact.

The class: a value from a map that the game checks only where it uses it, by ending the game. The planes of a
collision bsp (a level's, or an object's collision model) are copied into the collision test as the map has them, and
that test checks each plane it collides with for a unit normal and a real distance; a community map with a scaled,
zero or not-a-number plane stopped the game when something touched that surface. A plane the game's own check accepts
must stay bit for bit as the map has it.

The probe runs the real `collision_planes_check` of `port/linux/game/tag_schema_collision.c` over a bsp's planes,
then makes the collision test's check on each.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
CHECK = "collision_planes_check"

PRELUDE = r'''
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define NONE -1
typedef int boolean;
typedef float real;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
struct tag_validation { int corrections; };
struct tag_block { long count; void *address; };
struct collision_bsp { struct { struct tag_block planes; } bsp3d; };
static boolean valid_real(real value) { return isfinite(value); }
static boolean valid_real_normal3d(real_vector3d const *n)
{
    real y = (n->i * n->i + n->j * n->j + n->k * n->k) - 1.f;
    return valid_real(y) && fabs(y) < 0.001f;
}
static boolean valid_real_plane3d(real_plane3d const *plane)
{
    return valid_real_normal3d(&plane->n) && valid_real(plane->d);
}
static void tag_validate_correct(struct tag_validation *validation, char const *format, ...)
{
    va_list arguments;
    va_start(arguments, format);
    printf("corrected: ");
    vprintf(format, arguments);
    printf("\n");
    va_end(arguments);
    validation->corrections++;
}
'''

MAIN = r'''
static void load(char const *name, real_plane3d const *source, long count)
{
    struct tag_validation validation = { 0 };
    real_plane3d planes[8];
    struct collision_bsp bsp;
    long index;

    memcpy(planes, source, (size_t)count * sizeof(planes[0]));
    bsp.bsp3d.planes.count = count;
    bsp.bsp3d.planes.address = planes;
#ifdef HAVE_CHECK
    collision_planes_check(&validation, &bsp);
#endif
    for (index = 0; index < count; index++)
    {
        if (!valid_real_plane3d(&planes[index])) { printf("halt: %s valid_real_plane3d #%ld\n", name, index); exit(3); }
        printf("%s #%ld: %g %g %g / %g%s\n", name, index, planes[index].n.i, planes[index].n.j, planes[index].n.k,
            planes[index].d, memcmp(&planes[index], &source[index], sizeof(planes[0])) ? "" : " (as the map has it)");
    }
    printf("%s: %d corrections\n", name, validation.corrections);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc > 1 && argv[1][0] == 'd')
    {
        static real_plane3d const damaged[] =
        {
            { { 0.f, 0.f, 1.f }, 2.f },
            { { 0.f, 3.f, 4.f }, 10.f },
            { { 0.f, 0.f, 0.f }, 7.f },
            { { NAN, 0.f, 1.f }, 7.f },
            { { 1.f, 0.f, 0.f }, INFINITY },
            { { 0.f, -2.f, 0.f }, NAN },
            { { 3e30f, 0.f, 4e30f }, 5e30f },
        };
        load("damaged", damaged, 7);
    }
    else
    {
        static real_plane3d const usual[] =
        {
            { { 0.f, 0.f, 1.f }, 2.f },
            { { 0.6f, -0.8f, 0.f }, -31.25f },
            { { 0.57735f, 0.57735f, 0.57735f }, 0.f },
            { { 1.0004f, 0.f, 0.f }, 12.f },
        };
        load("usual", usual, 4);
        load("empty", usual, 0);
    }
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE]
    if probe_source.defined_in(probe_source.read(SCHEMA), CHECK):
        parts += ["#define HAVE_CHECK 1\n", probe_source.function(SCHEMA, CHECK)]
    parts.append(MAIN)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_planes_the_game_accepts_are_left_as_the_map_has_them(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "usual #0: 0 0 1 / 2 (as the map has it)",
        "usual #1: 0.6 -0.8 0 / -31.25 (as the map has it)",
        "usual #2: 0.57735 0.57735 0.57735 / 0 (as the map has it)",
        "usual #3: 1.0004 0 0 / 12 (as the map has it)",
        "usual: 0 corrections",
        "empty: 0 corrections",
    ]


def test_planes_the_game_would_halt_on_are_made_unit_planes(binary):
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "corrected: 6 planes are not a unit normal and a distance (the first is #1): made so",
        "damaged #0: 0 0 1 / 2 (as the map has it)",
        "damaged #1: 0 0.6 0.8 / 2",
        "damaged #2: 0 0 1 / 7",
        "damaged #3: 0 0 1 / 7",
        "damaged #4: 1 0 0 / 0",
        "damaged #5: 0 -1 0 / 0",
        "damaged #6: 0.6 0 0.8 / 1",
        "damaged: 1 corrections",
    ]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
