#!/usr/bin/env python3
"""A collision plane whose normal is not a unit vector no longer halts the game on contact, and the map's planes stay as they are.

The class: a value from a map that the game checks only where it uses it, by ending the game. The planes of a
collision bsp (a level's, or an object's collision model) are copied into the collision test as the map has them, and
that test checks each plane it collides with for a unit normal and a real distance; a community map with a scaled,
zero or not-a-number plane stopped the game when something touched that surface.

Two places share the work. The load check changes only a plane nothing can be made of (not a number, or no
direction): a plane with a direction must stay bit for bit as the map has it, however imprecise, because the bsp
tests of every build read those numbers and a change would split a co-op game between builds. The collision test
scales its own copy of a scaled plane before its check.

The probe runs the real `collision_planes_check` of `port/linux/game/tag_schema_collision.c` over a bsp's planes,
then the real `collision_plane_make_unit` of `source/physics/collisions.c` on a copy of each and the collision
test's check on that copy.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
CHECK = "collision_planes_check"
COLLISIONS = "source/physics/collisions.c"
MAKE_UNIT = "collision_plane_make_unit"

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
static void contact(char const *name, long index, real_plane3d plane)
{
#ifdef HAVE_MAKE_UNIT
    collision_plane_make_unit(&plane);
#endif
    if (!valid_real_plane3d(&plane)) { printf("halt: %s valid_real_plane3d #%ld\n", name, index); fflush(stdout); exit(3); }
    printf("%s #%ld on contact: %g %g %g / %g\n", name, index, plane.n.i, plane.n.j, plane.n.k, plane.d);
}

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
        printf("%s #%ld: %g %g %g / %g%s\n", name, index, planes[index].n.i, planes[index].n.j, planes[index].n.k,
            planes[index].d, memcmp(&planes[index], &source[index], sizeof(planes[0])) ? "" : " (as the map has it)");
    printf("%s: %d corrections\n", name, validation.corrections);
    for (index = 0; index < count; index++)
        contact(name, index, planes[index]);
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
            { { 1.01f, 0.f, 0.f }, 12.f },
        };
        load("damaged", damaged, 8);
    }
    else if (argc > 1 && argv[1][0] == 'w')
    {
        /* (a plane that reaches the collision test some other way than through the load check) */
        real_plane3d const wild = { { NAN, 0.f, 1.f }, 7.f };
        real_plane3d const flat = { { 0.f, 0.f, 0.f }, 7.f };
        contact("unchecked", argv[1][1] == 'f', argv[1][1] == 'f' ? flat : wild);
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
    if probe_source.defined_in(probe_source.read(COLLISIONS), MAKE_UNIT):
        parts += ["#define HAVE_MAKE_UNIT 1\n", probe_source.function(COLLISIONS, MAKE_UNIT)]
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
        "usual #0 on contact: 0 0 1 / 2",
        "usual #1 on contact: 0.6 -0.8 0 / -31.25",
        "usual #2 on contact: 0.57735 0.57735 0.57735 / 0",
        "usual #3 on contact: 1.0004 0 0 / 12",
        "empty: 0 corrections",
    ]


def test_a_scaled_plane_stays_in_the_map_and_is_a_unit_plane_on_contact(binary):
    # Only #2 to #5 cannot be used at all; #1, #6 and #7 have a direction, so the map's numbers stay (the bsp tests of
    # every build read them) and the collision test scales its own copy.
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "corrected: 4 planes have no direction or are not numbers (the first is #2): made level planes",
        "damaged #0: 0 0 1 / 2 (as the map has it)",
        "damaged #1: 0 3 4 / 10 (as the map has it)",
        "damaged #2: 0 0 1 / 7",
        "damaged #3: 0 0 1 / 7",
        "damaged #4: 1 0 0 / 0",
        "damaged #5: 0 -2 0 / 0",
        "damaged #6: 3e+30 0 4e+30 / 5e+30 (as the map has it)",
        "damaged #7: 1.01 0 0 / 12 (as the map has it)",
        "damaged: 1 corrections",
        "damaged #0 on contact: 0 0 1 / 2",
        "damaged #1 on contact: 0 0.6 0.8 / 2",
        "damaged #2 on contact: 0 0 1 / 7",
        "damaged #3 on contact: 0 0 1 / 7",
        "damaged #4 on contact: 1 0 0 / 0",
        "damaged #5 on contact: 0 -1 0 / 0",
        "damaged #6 on contact: 0.6 0 0.8 / 1",
        "damaged #7 on contact: 1 0 0 / 11.8812",
    ]


@pytest.mark.parametrize("mode", ["w", "wf"])
def test_a_plane_nothing_can_be_made_of_still_stops_at_the_collision_check(binary, mode):
    result = run(binary, mode)
    assert result.returncode == 3, result.stdout + result.stderr
    assert result.stdout.startswith("halt: unchecked valid_real_plane3d"), result.stdout


def test_the_collision_test_scales_the_plane_before_its_check():
    probe_source.assert_reaches(COLLISIONS, "collision_move_point", MAKE_UNIT + "(", depth=1)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
