"""A command list's animation index outside its block must not end the game.

Bug class: an index from a map tested only against `NONE`. The recording command beside it already tests its index
against its block's count; the animation command looked up any other index, and the block accessor asserts on it.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/ai/action_obey.c"

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef float real;
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define match_vassert(file, line, value, message) match_assert(file, line, value)
struct ai_animation_reference_definition { int value; };
struct { struct { long count; struct ai_animation_reference_definition *address; } ai_animation_references; } scenario;
#define global_scenario_get() (&scenario)
static struct ai_animation_reference_definition references[2];
static void *element(void *address, long index, long count, size_t size)
{ match_assert("", 0, index >= 0 && index < count); return (char *)address + index * size; }
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block)->address, index, (block)->count, sizeof(type)))
struct { short animation_reference_index; } storage, *command = &storage;

static int looks_up(int index)
{
	storage.animation_reference_index = index;
	if (CONDITION)
	{
		struct ai_animation_reference_definition *animation_reference = LOOKUP;

		return animation_reference == &references[index];
	}
	return -1;
}

int main(void)
{
	int index;

	scenario.ai_animation_references.count = 2;
	scenario.ai_animation_references.address = references;
	for (index = -4; index < 8; index++)
		if (looks_up(index) != (index >= 0 && index < 2 ? 1 : -1)) { printf("index %d\n", index); return 1; }
	puts("ok");
	return 0;
}
"""


def run(**parts):
    program = PROBE
    for name, text in parts.items():
        assert program.count(name) == 1
        program = program.replace(name, text)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(program)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def test_an_animation_index_outside_the_block_does_not_halt():
    text = probe_source.text(SOURCE, errors="replace")
    declaration = "struct ai_animation_reference_definition *animation_reference = "
    assert text.count(declaration) == 1
    before, after = text.split(declaration)
    condition = before[before.rindex("if (") + len("if ("):before.rindex(")")]
    run(CONDITION=condition, LOOKUP=after[:after.index(";")])
