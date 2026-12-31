"""A script that makes an object by name makes none when the map does not have the name or its placement.

Class: an index out of a map used before the test that guards it. ``object_new_by_name`` read the name's element first
and tested the index after, and reading an element past its block halts the game.
"""

import subprocess

import pytest
from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from probekit import source as probe_source

OBJECTS = "source/objects/objects.c"

PRELUDE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int
typedef unsigned char byte;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define NUMBER_OF_OBJECT_TYPES 3
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)tag_block_get_element_with_size((block), (index), sizeof(type)))
struct tag_block { long count; void *address; };
struct scenario_object_name { short runtime_object_type, runtime_scenario_datum_index; };
struct scenario_object_datum { long value; };
struct scenario { struct tag_block object_names, placements, palette; };
struct object_type_definition { short placement_tag_block_offset, palette_tag_block_offset; };
static struct scenario_object_name names[] = { { 0, 1 }, { 0, 2 }, { 1, 0 }, { 9, 0 }, { NONE, 0 }, { 0, NONE } };
static struct scenario_object_datum placements[] = { { 10 }, { 11 } };
static struct scenario scenario = { { 6, names }, { 2, placements }, { 0, NULL } };
static struct scenario *global_scenario_get(void) { return &scenario; }
static void *tag_block_get_element_with_size(struct tag_block const *block, long index, long size)
{
    if (!VALID_INDEX(index, block->count)) { puts("halt: an element past its block"); exit(3); }
    return (byte *)block->address + index * size;
}
static struct object_type_definition *object_type_definition_get(short type)
{
    static struct object_type_definition definitions[] = { { 4, 8 }, { NONE, NONE }, { 4, 8 } };
    if (!VALID_INDEX(type, NUMBER_OF_OBJECT_TYPES)) { puts("halt: no such type"); exit(3); }
    return &definitions[type];
}
static struct tag_block *scenario_get_object_type_scenario_datums(struct scenario *from, short type, long *size)
{
    (void)type;
    *size = sizeof(struct scenario_object_datum);
    return &from->placements;
}
static struct tag_block *scenario_get_object_type_scenario_palette(struct scenario *from, short type)
{
    (void)type;
    return &from->palette;
}
static long object_new_from_scenario(struct scenario_object_datum *object, struct tag_block *palette)
{
    (void)palette;
    return object->value;
}
"""

MAIN = r"""
int main(int argc, char **argv)
{
    (void)argc;
    printf("%d", object_new_by_name((short)atoi(argv[1])));
    return 0;
}
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("object-new-by-name")
    path = folder / "probe.c"
    path.write_text("\n".join((PRELUDE, probe_source.function(OBJECTS, "object_new_by_name"), MAIN)), encoding="latin-1")
    output = folder / "probe"
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
    return output


def made(binary, index: int) -> int:
    result = subprocess.run([str(binary), str(index)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS,
                            check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return int(result.stdout)


def test_a_name_with_a_placement_makes_its_object(binary):
    assert made(binary, 0) == 11


@pytest.mark.parametrize("index", [6, 0x7FFF, -1, -0x8000])
def test_a_name_the_map_does_not_have_makes_nothing(binary, index):
    """The name was read before its index was tested, so each of these halted."""
    assert made(binary, index) == -1


@pytest.mark.parametrize("index", [1, 2, 3, 4, 5],
                         ids=["past-placements", "type-without-placements", "no-such-type", "no-type", "no-placement"])
def test_a_name_without_a_placement_makes_nothing(binary, index):
    assert made(binary, index) == -1
