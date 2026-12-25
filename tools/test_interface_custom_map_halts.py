"""A custom map's HUD and first-person data must not trip the game's own assertions, and a guard the port wrote for
such data must be able to run (Apple builds keep assertions: a failed one ends the game).

- an overlay effector's fade outside [0, 1] (a map's out bounds) is pinned before the assertion on it;
- no assertion in `source/interface` stands just before a test of the same condition's failure, where it would halt
  first (a message's custom icon past the eighth);
- a weapon whose first-person graph has no state animation (no idle) is not kept as the first-person weapon;
- a text box's text is only ever a widget pool block or NULL, never a literal (the pool resizes and frees it).
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import pytest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

PRELUDE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef float real;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
"""


def run_probe(code: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(PRELUDE + code, encoding="latin-1")
        cc.build([src], output=exe, relaxed=["unused-function"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stdout + out.stderr


HUD_DRAW = "source/interface/hud_draw.c"

FADE = r"""
static void check(int ok, char const *what) { if (!ok) { printf("HALT: %s\n", what); exit(3); } }
/* the assertion hud_draw_multitexture_overlay makes on each map's fade */
static real asserted(real dest_value)
{
	dest_value = hud_overlay_fade_pin(dest_value);
	check(dest_value>=0.0f && dest_value<=1.0f, "dest_value>=0.0f && dest_value<=1.0f");
	return dest_value;
}
int main(void)
{
	static const real inside[] = { 0.0f, 1.0f, 0.25f, 0.999999f, 1e-30f };
	unsigned index;

	for (index = 0; index < sizeof(inside) / sizeof(inside[0]); index++)
		if (asserted(inside[index]) != inside[index]) { printf("FAIL: %g changed\n", inside[index]); return 1; }
	if (asserted(1.5f) != 1.0f || asserted(1e30f) != 1.0f || asserted(INFINITY) != 1.0f) { puts("FAIL: above"); return 1; }
	if (asserted(-0.5f) != 0.0f || asserted(-INFINITY) != 0.0f) { puts("FAIL: below"); return 1; }
	if (asserted(NAN) != 0.0f) { puts("FAIL: not a number"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_overlay_fade_outside_the_range_does_not_halt():
    run_probe(probe_source.function(HUD_DRAW, "hud_overlay_fade_pin") + FADE)


def test_each_overlay_map_fade_is_pinned_before_its_assertion():
    body = probe_source.body(HUD_DRAW, "hud_draw_multitexture_overlay")
    # (the primary, secondary and tertiary maps each set a fade)
    assert probe_source.calls_in_order(body, *["hud_overlay_fade_pin", "match_assert"] * 3)


ASSERT = re.compile(r"match_v?assert\(")


def assertions_before_their_own_guard(text: str) -> list[tuple[int, str]]:
    """(line, condition) of each assertion that is just `a < b` or `a != NONE`, followed within 20 lines by
    `if (a >= b)` or `if (a == NONE)`: the test after it shows the case was meant to be survived, and the assertion
    halts first"""
    masked = probe_source.mask(text)
    found = []
    for match in ASSERT.finditer(masked):
        depth, end = 1, match.end()
        while depth and end < len(masked):
            depth += {"(": 1, ")": -1}.get(masked[end], 0)
            end += 1
        arguments = " ".join(masked[match.end():end - 1].split()).split(",")
        after = "\n".join(masked[end:].split("\n")[:20])
        # (the whole condition, the third argument, is the one comparison: part of a larger one is not this case)
        condition = arguments[2].strip() if len(arguments) > 2 else ""
        for left, operator, right in re.findall(r"^(\w[\w.>\[\]-]*) ?(<|!=) ?(\w+)$", condition):
            opposite = {"<": ">=", "!=": "=="}[operator]
            if operator == "!=" and right != "NONE":
                continue
            if re.search(r"if \(" + re.escape(left) + r" ?" + re.escape(opposite) + r" ?" + re.escape(right) + r"\)", after):
                found.append((masked.count("\n", 0, match.start()) + 1, f"{left} {operator} {right}"))
    return found


def test_no_interface_assertion_stands_before_its_own_guard():
    found = {}
    for path in sorted((ROOT / "source/interface").glob("*.c")):
        hits = assertions_before_their_own_guard(probe_source.read(path))
        if hits:
            found[path.name] = hits
    assert not found, found


def test_the_guard_scan_sees_an_assertion_before_its_guard():
    text = ("void f(short custom_index)\n{\n\tmatch_vassert(\"file\", 1, custom_index < NUMBER_OF_HUD_CUSTOM_ICONS, \"text\");\n"
            "\tif (custom_index >= NUMBER_OF_HUD_CUSTOM_ICONS)\n\t\treturn;\n}\n")
    assert assertions_before_their_own_guard(text) == [(3, "custom_index < NUMBER_OF_HUD_CUSTOM_ICONS")]


FIRST_PERSON = "source/interface/first_person_weapons.c"

WEAPON = r"""
struct animation_state { short index, frame; };
struct first_person_weapon { long unit_index, weapon_index; short state; struct animation_state state_animation; };
KEEP
int main(void)
{
	struct first_person_weapon posed = { 1, 7, 0, { 3, 0 } }, bare = { 1, 7, NONE, { NONE, 0 } };

	if (!first_person_weapon_keep_animated(&posed) || posed.weapon_index != 7 || posed.state_animation.index != 3)
	{ puts("FAIL: a weapon with a state animation changed"); return 1; }
	if (first_person_weapon_keep_animated(&bare) || bare.weapon_index != NONE)
	{ puts("FAIL: a weapon with no state animation was kept"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_a_weapon_without_a_state_animation_is_not_the_first_person_weapon():
    """`first_person_weapon_set_state` takes no state when the graph has no animation for it, and the update and the
    pose both read the state's animation behind the weapon index: the weapon is given up before it is shown"""
    run_probe(WEAPON.replace("KEEP", probe_source.function(FIRST_PERSON, "first_person_weapon_keep_animated")))
    body = probe_source.body(FIRST_PERSON, "first_person_weapon_switch_weapons")
    assert probe_source.calls_in_order(body, "first_person_weapon_set_state", "first_person_weapon_keep_animated",
                                       "first_person_weapon_set_visibility")


LITERAL_TEXT = re.compile(r"text_box\.text\s*=\s*L?\"")


@pytest.mark.parametrize("folder", ["source/interface", "port/linux/game"])
def test_a_text_box_text_is_never_a_literal(folder):
    found = []
    for path in sorted((ROOT / folder).glob("*.c")):
        masked = probe_source.mask(probe_source.read(path), strings=False)
        found += [f"{path.name}:{masked.count(chr(10), 0, match.start()) + 1}" for match in LITERAL_TEXT.finditer(masked)]
    assert not found, found


def test_the_literal_scan_sees_one():
    assert LITERAL_TEXT.search('widget->parameters.text_box.text = L"<out of memory>";')
