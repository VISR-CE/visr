"""Objects, lights, devices and vehicle physics must not halt on data the game can hold.

Shipped builds halt on a failed assertion. Each test compiles the game's own function and gives it the case that
halted:

- a light an effect made, drawn in the tick it was made in, when the light has no duration (0 divided by 0).
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

COMMON = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
"""


def run_probe(code: str, halts: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(COMMON + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    if halts:
        assert out.returncode == 3 and "HALT" in out.stdout, out.stdout + out.stderr
        return
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


LIGHTS = "source/objects/object_lights.c"

LIGHT_PROBE = r"""
PRODUCTION
/* the game's check of a color (bitmap_utilities.c): each part from 0 to 1, which a part that is not a number fails */
static boolean valid_part(real part) { return part >= 0.0f && part <= 1.0f; }
int main(void)
{
	/* the durations of the stock effect lights, in ticks; the first is the Scorpion's cannon fire */
	static real const durations[] = { 0.0f, 4.5f, 30.0f, 45.0f };
	int index;
	long elapsed;

	for (index = 0; index < (int)NUMBEROF(durations); index++)
	{
		real duration = durations[index];

		/* the light is drawn while it is no older than its duration */
		for (elapsed = 0; (real)elapsed <= duration; elapsed++)
		{
			real progress = light_transition_progress((real)elapsed, duration);
			/* the linear fade, as lights_preprocess_scene applies it to a color part of 1 */
			real intensity = 1.0f - progress;

			match_assert("object_lights.c", 0x1BB, valid_part(intensity));
			if (duration > 0.0f)
			{
				real retail = (real)elapsed / duration;

				EXPECT(!memcmp(&progress, &retail, sizeof(real)));
			}
			else
			{
				EXPECT(progress == 1.0f);
			}
		}
	}
	puts("ok");
	return 0;
}
"""


RETAIL_PROGRESS = "static real light_transition_progress(real elapsed, real duration) { return elapsed / duration; }"


def test_a_light_with_no_duration_drawn_in_its_first_tick_has_a_color():
    run_probe(LIGHT_PROBE.replace("PRODUCTION", probe_source.function(LIGHTS, "light_transition_progress")))
    # (the division as it was halts in the same probe)
    run_probe(LIGHT_PROBE.replace("PRODUCTION", RETAIL_PROGRESS), halts=True)
    scene = probe_source.mask(probe_source.function(LIGHTS, "lights_preprocess_scene"))
    assert "light_transition_progress(" in scene
    assert "/ definition->transition_duration" not in scene and "/definition->transition_duration" not in scene
