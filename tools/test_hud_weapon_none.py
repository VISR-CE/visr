"""A map whose globals name no default weapon HUD leaves the HUD of a player without a weapon alone: the index is NONE,
and `tag_get` halts on it ("i don't think ffffffff is a tag index", crash reports from released builds).

The start of the production `hud_update_weapon_local_player`, up to its first tag lookup, runs against stubs whose
lookup fails on NONE as `tag_get` does.
"""
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import harness  # noqa: E402
import save_test_source as probe_source  # noqa: E402

HUD = "source/interface/hud_weapon.c"
GUARD = "\tif (hud_index == NONE)\n\t\tgoto finished;\n"
LOOKUP = "root_definition = weapon_hud_interface_definition_get(hud_index);\n"
PROGRAM = r"""
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
#define STACK_BUFFER_LENGTH 4
#define csmemset memset
#define get_return_eip() 0
struct player_datum { long unit_index; short local_player_index; } player;
struct unit_datum { int x; } unit;
struct crosshair_hud_state { int x; } crosshair_state;
struct weapon_hud_interface_definition { int x; } definition;
struct weapon_interface_state { int x; };
static int lookups;
static long local_player_get_player_index(short index) { return index; }
static struct player_datum *player_get(long index) { (void)index; return &player; }
static struct unit_datum *unit_try_and_get(long index) { (void)index; return &unit; }
static struct crosshair_hud_state *get_crosshair_state(short index) { (void)index; return &crosshair_state; }
static struct weapon_hud_interface_definition *weapon_hud_interface_definition_get(long index)
{
	if (index == NONE)
		exit(2);
	lookups++;
	return &definition;
}
PRODUCTION
int main(void)
{
	struct weapon_interface_state state = { 0 };

	hud_update_weapon_local_player(0, NONE, 7, &state);
	if (lookups != 1)
		return 1;
	hud_update_weapon_local_player(0, NONE, NONE, &state);
	return lookups == 1 ? 0 : 1;
}
"""


def run(folder, guarded=True):
    text = harness.read(HUD)
    start = text.index("static void hud_update_weapon_local_player(", text.index("static void hud_update_weapon_local_player(") + 1)
    production = text[start:text.index(LOOKUP, start) + len(LOOKUP)] + "finished:\n\treturn;\n}\n"
    if not guarded:
        production = harness.mutated(production, GUARD, "")
    source = folder / "probe.c"
    source.write_text(PROGRAM.replace("PRODUCTION", production))
    probe_source.build([source], folder / "probe", compiler="clang",
                       relaxed=["unused-variable", "unused-but-set-variable", "unused-parameter"])
    return subprocess.run([str(folder / "probe")]).returncode


def test_no_weapon_hud_is_not_looked_up(tmp_path):
    assert run(tmp_path) == 0


def test_negative_control(tmp_path):
    assert run(tmp_path, guarded=False) == 2


def test_the_caller_skips_a_player_with_no_weapon_and_no_default_hud():
    body = probe_source.function_in(harness.read(HUD), "hud_update_weapon", HUD)
    assert re.search(r"if \(hud_index != NONE\)\s*\{\s*hud_update_weapon_local_player\(\s*local_player_index,\s*NONE,", body)
