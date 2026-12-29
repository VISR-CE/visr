"""An effect with a part of an unknown kind must skip the part, not end the game.

Bug class: an assertion on a kind read from a map, in a switch whose other kinds all return normally. The part makes
nothing, so the message about it is enough.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/effects/effects.c"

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
#define match_vassert(file, line, value, message) do { (void)(message); match_assert(file, line, value); } while (0)
#define match_vwarn(file, line, value, message) do { if (!(value)) printf("%s\n", message); } while (0)
static char temporary[256];
static char const *tag_get_name(long index) { (void)index; return "test"; }
#define csprintf(buffer, ...) (snprintf(buffer, sizeof(buffer), __VA_ARGS__), buffer)
struct { long definition_index; } effect_storage, *effect = &effect_storage;
struct { struct { char const *name; } reference; } part_storage = { { "part" } }, *part_definition = &part_storage;

int main(void)
{
	switch (0)
	{
	DEFAULT
	}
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


def test_an_unknown_part_does_not_halt():
    body = probe_source.function(SOURCE, "effect_generate_part")
    arm = body[body.rindex("\t\tdefault:"):]
    run(DEFAULT=arm[:arm.index("break;") + len("break;")])
