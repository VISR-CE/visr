"""A unit still playing its seat entry without a vehicle must not end the game.

Bug class: a state that assumes a relation another path can remove. The entering state reads the parent unit and its
seat; a unit detached before that animation ended had neither, and both lookups assert on `NONE`.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/units/units.c"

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
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
struct unit_seat { unsigned long flags; };
struct unit_definition { struct { struct { long count; struct unit_seat *address; } seats; } unit; };
struct unit_datum { long definition_index; struct { long parent_object_index; } object;
	struct { short parent_seat_index; long driver_object_index; } unit; };
enum { _unit_state_entering_seat = 5, _unit_seat_invisible_bit = 0 };
static struct unit_seat seats[2] = { { 0 }, { 1 } };
static struct unit_definition definition = { { { 2, seats } } };
static struct unit_datum units[2];
static int visible, closed;
static struct unit_datum *unit_get(long index) { match_assert("", 0, index >= 0 && index < 2); return &units[index]; }
static struct unit_definition *unit_definition_get(long index) { (void)index; return &definition; }
static void *element(void *address, long index, long count, size_t size)
{ match_assert("", 0, index >= 0 && index < count); return (char *)address + index * size; }
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block)->address, index, (block)->count, sizeof(type)))
static void object_set_visibility(long index, boolean value) { (void)index; visible = value; }
static void unit_close(long index) { match_assert("", 0, index == 1); closed++; }

static int update(long unit_index)
{
	struct unit_datum *unit = unit_get(unit_index), *parent_unit;
	struct unit_definition *parent_definition;
	struct unit_seat *seat;

	visible = -1;
	closed = 0;
	switch (_unit_state_entering_seat)
	{
	CASE
	}
	return visible;
}

int main(void)
{
	units[1].unit.driver_object_index = 0;
	units[0].object.parent_object_index = 1;
	units[0].unit.parent_seat_index = 0;
	if (update(0) != 1 || closed != 1) { puts("open seat"); return 1; }
	units[0].unit.parent_seat_index = 1;
	units[1].unit.driver_object_index = NONE;
	if (update(0) != 0 || closed != 0) { puts("closed seat"); return 1; }
	units[0].unit.parent_seat_index = NONE;
	if (update(0) != -1) { puts("no seat"); return 1; }
	units[0].object.parent_object_index = NONE;
	if (update(0) != -1) { puts("no vehicle"); return 1; }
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


def test_entering_a_seat_without_a_vehicle_does_not_halt():
    text = probe_source.text(SOURCE, errors="replace")
    marker = "case _unit_state_entering_seat:\n\t\t\t\t"
    arms = [part[:part.index("\n\t\t\tdefault:")] for part in text.split(marker)[1:]
            if "object_set_visibility" in part[:part.index("\n\t\t\tdefault:")]]
    assert len(arms) == 1
    run(CASE=marker + arms[0])
