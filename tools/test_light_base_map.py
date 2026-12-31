#!/usr/bin/env python3
"""A level shader whose base map has no bitmaps loses it at load, so a light sample never divides by zero.

The light samplers of `source/objects/object_lights.c` take a lightmap permutation modulo the number of bitmaps in the
base map. They skip a shader without a base map, so the load check is what keeps a map's empty bitmap group from
reaching the division.

The probe runs the real `shader_environment_check` of `port/linux/game/tag_schema_render.c`.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_render.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
typedef int boolean;
enum { _shader_type_environment = 3 };
struct tag_validation { int corrections; };
struct tag_block { int count; };
struct tag_reference { int index; };
struct bitmap_group { struct tag_block bitmaps; };
struct shader { struct { short type; } base; };
struct shader_environment_definition { struct shader shader; struct tag_reference base_map; };
static struct bitmap_group probe_groups[] = { { { 0 } }, { { -4 } }, { { 1 } }, { { 6 } } };
static void *tag_validate_tag_get(struct tag_validation *validation, int index, unsigned int group)
{
    (void)validation;
    (void)group;
    return index == NONE ? NULL : &probe_groups[index];
}
#define tag_validate_correct(validation, ...) ((validation)->corrections++)
'''

MAIN = r'''
int main(int argc, char **argv)
{
    struct tag_validation validation = { 0 };
    struct shader_environment_definition environment = { { { _shader_type_environment } }, { atoi(argv[argc - 1]) } };
    int const kept = shader_environment_check(&validation, &environment);
    printf("%d %d %d\n", kept, environment.base_map.index, validation.corrections);
    return 0;
}
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("light-base-map")
    source = folder / "probe.c"
    real = [probe_source.function(SCHEMA, name) for name in ("shader_type_check", "shader_environment_check")]
    source.write_text(PRELUDE + "\n".join(real) + MAIN)
    binary = folder / "probe"
    cc.build([source], output=binary, std="c11", extra_warnings=True, sanitize=True,
             relaxed=["unused-function", "multichar"])
    return binary


@pytest.mark.parametrize("base_map, expected", [
    ("0", "1 -1 1\n"), ("1", "1 -1 1\n"), ("2", "1 2 0\n"), ("3", "1 3 0\n"), ("-1", "1 -1 0\n"),
], ids=["no bitmaps", "a negative count", "one bitmap", "six bitmaps", "no base map"])
def test_only_a_base_map_with_bitmaps_is_kept(probe, base_map, expected):
    done = subprocess.run([str(probe), base_map], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, check=False)
    assert (done.returncode, done.stdout) == (0, expected), done.stdout + done.stderr
