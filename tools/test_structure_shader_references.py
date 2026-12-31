#!/usr/bin/env python3
"""A level's material or mirror that names no shader draws nothing, instead of halting the game.

The class: a reference a map may leave empty that the game then follows without asking. A level's material draws and
lights its surfaces with its shader, and a mirror reflects as its shader says; both fetch the shader tag with the
index the map holds, and fetching a tag with no index halts. The map's own tools never write such a level, so only a
damaged or hand-edited map holds one.

The probe runs the real corrections of `port/linux/game/tag_schema_collision.c` over a small level and then draws it
the way the game does: a material with surfaces, or a mirror, whose shader is none ends the probe as the tag fetch
ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
CHECKS = ("structure_material_shader_check", "structure_cluster_mirrors_check")

PRELUDE = r'''
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
struct tag_block { long count; void *address; };
struct tag_reference { long index; };
struct tag_validation { int corrections; };
struct structure_material { struct tag_reference shader; long first_surface_index; long surface_count; };
struct structure_mirror { float plane[4]; struct tag_reference shader; int name; };
struct structure_cluster_schema { struct tag_block mirrors; };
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
static void shader_fetch(long index)
{
    if (index == NONE) { puts("halt: a tag fetched with no index"); exit(3); }
}

int main(int argc, char **argv)
{
    int damaged = argc > 1 && argv[1][0] == 'd';
    struct tag_validation validation = { 0 };
    struct structure_material materials[2] = { { { 7 }, 0, 4 }, { { damaged ? NONE : 8 }, 4, 6 } };
    struct structure_material unused = { { NONE }, 0, 0 };
    struct structure_mirror mirrors[3] = {
        { { 0, 0, 1, 0 }, { 11 }, 'a' }, { { 0, 1, 0, 0 }, { damaged ? NONE : 12 }, 'b' }, { { 1, 0, 0, 0 }, { 13 }, 'c' } };
    struct structure_cluster_schema cluster = { { 3, mirrors } };
    long index;

    (void)unused;
#ifdef HAVE_CHECKS
    for (index = 0; index < 2; index++) structure_material_shader_check(&validation, &materials[index], 0, (short)index);
    structure_material_shader_check(&validation, &unused, 0, 2);
    structure_cluster_mirrors_check(&validation, &cluster, 0);
#endif
    for (index = 0; index < 2; index++)
    {
        if (materials[index].surface_count) shader_fetch(materials[index].shader.index);
        printf("material %ld: %ld surfaces from %ld\n", index, materials[index].surface_count,
            materials[index].first_surface_index);
    }
    for (index = 0; index < cluster.mirrors.count; index++)
    {
        struct structure_mirror *mirror = (struct structure_mirror *)cluster.mirrors.address + index;
        shader_fetch(mirror->shader.index);
        printf("mirror %c shader %ld\n", mirror->name, mirror->shader.index);
    }
    printf("corrections %d\n", validation.corrections);
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    schema = probe_source.read(SCHEMA)
    have = all(probe_source.defined_in(schema, name) for name in CHECKS)
    parts = [PRELUDE]
    if have:
        parts += ["#define HAVE_CHECKS 1\n"] + [probe_source.function(SCHEMA, name) for name in CHECKS]
    parts.append(MAIN)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_a_level_whose_materials_and_mirrors_have_shaders_is_left_alone(binary):
    result = run(binary, "stock")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "material 0: 4 surfaces from 0",
        "material 1: 6 surfaces from 4",
        "mirror a shader 11",
        "mirror b shader 12",
        "mirror c shader 13",
        "corrections 0",
    ]


def test_a_material_or_mirror_without_a_shader_draws_nothing(binary):
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert [line for line in lines if not line.startswith("corrected: ")] == [
        "material 0: 4 surfaces from 0",
        "material 1: 0 surfaces from 0",
        "mirror a shader 11",
        "mirror c shader 13",
        "corrections 2",
    ]
