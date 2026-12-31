"""The cinematic screen effect's one-window parts are off while several windows are drawn.

Bug class: an effect the Xbox drew only with one window open (it asserted
`main_get_window_count()<=1`) is still switched on when the players' windows
come back, so drawing it halts. A co-op cutscene that is skipped, or a host's
effect state put in place on a client, leaves the effect on in split screen.
`rasterizer_screen_effect_get_cinematic_parameters` hands the drawing code its
parameters, so it is where the blur and the video effect are both dropped.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source/rasterizer/rasterizer_cinematics.c"
HEADER = ROOT / "source/rasterizer/rasterizer_cinematics.h"

PROBE = r"""
#include <stdio.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define PIN(value, low, high) ((value)<(low) ? (low) : (value)>(high) ? (high) : (value))
#define _real_epsilon 0.0001f
typedef unsigned char boolean;
typedef unsigned char byte;
typedef float real;
typedef struct { real red, green, blue; } real_rgb_color;
struct bitmap_data { int unused; };
PARAMETERS;
STATE;
static struct rasterizer_cinematic_screen_effect_state state;
static struct rasterizer_cinematic_screen_effect_state *cinematic_screen_effect_globals = &state;
static real_rgb_color black, green = { 0, 1, 0 };
static real_rgb_color *global_real_rgb_black = &black, *global_real_rgb_green = &green;
static short windows = 1;
static short main_get_window_count(void) { return windows; }
static real rasterizer_screen_effects_time(void) { return 1.0f; }
static long csmemcmp(const void *a, const void *b, unsigned long size) { return memcmp(a, b, size); }
static void scalars_interpolate(real a, real b, real t, real *result) { *result = a + (b - a) * t; }
static void scalars_interpolate_and_clamp_0_to_1(real a, real b, real t, real *result) { *result = PIN(a + (b - a) * t, 0.0f, 1.0f); }
PRODUCTION
/* what the Xbox drawing code asserts of the parameters it is given */
static int drawable(struct rasterizer_cinematic_screen_effect_parameters *parameters)
{
	return main_get_window_count() <= 1 || (!parameters->video_on && parameters->convolution_radius == 0.0f);
}
int main(void)
{
	static struct bitmap_data map;
	struct rasterizer_cinematic_screen_effect_parameters *parameters;

	state.has_control = TRUE;
	state.parameters.video_on = TRUE;
	state.parameters.video_scanline_map = &map;
	state.parameters.video_noise_map = &map;
	state.convolution_radius[0] = state.convolution_radius[1] = 2.0f;
	state.parameters.convolution_type = 1;

	parameters = rasterizer_screen_effect_get_cinematic_parameters(NULL);
	if (!parameters || !parameters->video_on || parameters->convolution_radius != 2.0f) { puts("one window lost the effect"); return 1; }

	windows = 2;
	state.parameters.convolution_type = 1;
	parameters = rasterizer_screen_effect_get_cinematic_parameters(NULL);
	if (!drawable(parameters)) { puts("halt: main_get_window_count()<=1"); return 3; }

	/* the video effect is the game's state (a script's, or the host's): it is back with one window */
	windows = 1;
	parameters = rasterizer_screen_effect_get_cinematic_parameters(NULL);
	if (!parameters->video_on) { puts("video effect not back with one window"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_split_screen_gets_no_one_window_effect():
    code = PROBE.replace("PARAMETERS", probe_source.structure(HEADER, "rasterizer_cinematic_screen_effect_parameters")) \
        .replace("STATE", probe_source.structure(SOURCE, "rasterizer_cinematic_screen_effect_state")) \
        .replace("PRODUCTION", probe_source.function(SOURCE, "rasterizer_screen_effect_get_cinematic_parameters"))
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(code)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout
