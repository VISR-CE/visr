#!/usr/bin/env python3
"""A physics with no radius and no mass gets a mass at load, instead of halting the game when the object moves.

The class: a value from a map that the game checks only where it uses it, by ending the game. A physics without a
radius is run by its mass points, and that update divides the total force by the mass after checking that the mass is
above zero; a community map with a zero, negative or not-a-number mass there stopped the game on the object's first
update. A physics with a radius takes the older path, which skips a zero mass itself, and must stay as the map has it.

The probe runs the real `physics_mass_check` of `port/linux/game/tag_schema_collision.c`, then makes the update's
check on the result.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
CHECK = "physics_mass_check"

PRELUDE = r'''
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
typedef int boolean;
struct tag_validation { int corrections; };
struct physics_definition { float radius; float moment; float mass; };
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
static void update(char const *name, float radius, float mass)
{
    struct tag_validation validation = { 0 };
    struct physics_definition physics = { radius, 0.f, mass };
#ifdef HAVE_CHECK
    physics_mass_check(&validation, &physics);
#endif
    if (!(physics.radius > 0.0f) && !(physics.mass > 0.0f)) { printf("halt: %s mass>0.0f\n", name); exit(3); }
    printf("%s: radius %g mass %g, %d corrections\n", name, physics.radius, physics.mass, validation.corrections);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc > 1 && argv[1][0] == 'd')
    {
        update("zero", 0.f, 0.f);
        update("negative", -1.f, -250.f);
        update("not a number", 0.f, NAN);
    }
    else
    {
        update("mass points", 0.f, 2500.f);
        update("light", -1.f, 0.001f);
        update("radius", 0.5f, 400.f);
        update("radius without mass", 0.5f, 0.f);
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


def test_a_physics_the_game_can_run_is_left_as_the_map_has_it(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "mass points: radius 0 mass 2500, 0 corrections",
        "light: radius -1 mass 0.001, 0 corrections",
        "radius: radius 0.5 mass 400, 0 corrections",
        "radius without mass: radius 0.5 mass 0, 0 corrections",
    ]


def test_a_mass_point_physics_without_mass_gets_a_mass(binary):
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [line for line in result.stdout.splitlines() if not line.startswith("corrected: ")]
    assert lines == [
        "zero: radius 0 mass 1, 1 corrections",
        "negative: radius -1 mass 1, 1 corrections",
        "not a number: radius 0 mass 1, 1 corrections",
    ]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
