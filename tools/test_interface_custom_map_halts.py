"""A custom map's HUD and first-person data must not trip the game's own assertions, and a guard the port wrote for
such data must be able to run (Apple builds keep assertions: a failed one ends the game).

- an overlay effector's fade outside [0, 1] (a map's out bounds) is pinned before the assertion on it.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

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
