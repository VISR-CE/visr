"""A color outside 0 to 1 in a map must not end the game.

Bug class: an assertion on a value that a map supplies. Lights, effects, particles, decals, shaders, and HUD elements
take their colors from tags, and object functions scale them. The shipped maps keep them within 0 to 1. A custom map
need not, and rounding in an interpolation can pass 1 by a bit; the assertion on the result then ended the game. The
functions now pin the color, and leave a valid one bit for bit as it was.
"""
from pathlib import Path
import re
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

UTILITIES = "source/bitmaps/bitmap_utilities.c"
INLINES = "source/bitmaps/bitmaps_inlines.h"
ROOT = Path(__file__).resolve().parent.parent

PROBE = r"""
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "alpha_pin.h"
#pragma clang diagnostic ignored "-Wunused-variable"

typedef float real;
typedef unsigned char boolean;
typedef unsigned int pixel32;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define UNSIGNED_CHAR_MAX 255
#define _real_epsilon 0.0001f
#define __inline static inline
#define FLAG(bit) (1ul << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define match_assert(file, line, value) \
	do { if (!(value)) { printf("halt: %s\n", #value); exit(3); } } while (0)
#define match_vassert(file, line, value, message) match_assert(file, line, value)
#define match_assert_valid_real_rgb_color(file, line, rgb) match_assert(file, line, valid_real_rgb_color(rgb))

typedef union real_rgb_color { struct { real red, green, blue; }; real n[3]; } real_rgb_color;
typedef union real_hsv_color { struct { real hue, saturation, value; }; real n[3]; } real_hsv_color;
typedef union real_argb_color { struct { real alpha; union { real_rgb_color rgb; struct { real red, green, blue; }; }; }; real n[4]; } real_argb_color;
enum { _rgb_color_interpolation_hsv_bit, _rgb_color_interpolation_hsv_reverse_bit };

boolean valid_real(real value);
boolean valid_real(real value)
{
	return isfinite(value);
}
#define display_assert(information, file, line, fatal) printf("halt: %s\n", information)
#define system_exit(code) exit(3)

VALID

boolean valid_real_argb_color(real_argb_color const *color);
boolean valid_real_argb_color(real_argb_color const *color)
{
	return color->alpha >= 0.0f && color->alpha <= 1.0f && valid_real_rgb_color(&color->rgb);
}

PIN

TO_HSV

TO_RGB

INTERPOLATE

SCALE

ARGB_PIXEL

RGB_PIXEL

DECAL_PIXEL

HUD_PIXEL

static real const bad[] = { -0.5f, 1.0000001f, 1.5f, 1000.0f, FLT_MAX, INFINITY, -INFINITY, NAN };

int main(void)
{
	real_rgb_color const orange = { { 1.0f, 0.5f, 0.25f } };
	real_argb_color const clear_orange = { { .alpha = 0.5f, .red = 1.0f, .green = 0.5f, .blue = 0.25f } };
	unsigned long flags;
	int which;
	int component;

	/* a valid color */
	match_assert("", 0, real_argb_color_to_pixel32(&clear_orange) == 0x80ff8040u);
	match_assert("", 0, (real_rgb_color_to_pixel32(&orange) & 0xffffffu) == 0xff8040u);
	match_assert("", 0, real_a_rgb_color_to_pixel32(0.5f, &orange) == 0x80ff8040u);
	match_assert("", 0, real_alpha_intensity_to_pixel32(1.0f, 0.5f) == 0xff808080u);
	{
		real_rgb_color const black = { { 0.0f, 0.0f, 0.0f } };
		real_rgb_color result;

		rgb_colors_interpolate(&result, 0, &black, &orange, 0.3f);
		match_assert("", 0, result.red == 0.3f && result.green == 0.3f*0.5f && result.blue == 0.3f*0.25f);
	}

	/* no color halts */
	for (which = 0; which < (int)(sizeof(bad)/sizeof(bad[0])); which += 1)
	{
		for (component = 0; component < 3; component += 1)
		{
			real_rgb_color color = orange;
			real_argb_color argb = clear_orange;
			real_rgb_color result;

			color.n[component] = bad[which];
			argb.n[component] = bad[which];
			real_argb_color_to_pixel32(&argb);
			real_rgb_color_to_pixel32(&color);
			real_a_rgb_color_to_pixel32(bad[which], &color);
			real_alpha_intensity_to_pixel32(bad[which], bad[which]);
			for (flags = 0; flags < 4; flags += 1)
			{
				rgb_colors_interpolate(&result, flags, &color, &orange, 0.5f);
				match_assert("", 0, valid_real_rgb_color(&result));
				rgb_colors_interpolate(&result, flags, &orange, &color, bad[which]);
				match_assert("", 0, valid_real_rgb_color(&result));
				rgb_colors_interpolate_and_scale(&result, flags, &argb, &clear_orange, &color, 0.5f);
				match_assert("", 0, valid_real_rgb_color(&result));
			}
		}
	}
	printf("ok\n");
	return 0;
}
"""


def optional(path, name):
    return probe_source.function(path, name) if f"{name}(" in probe_source.text(path) else ""


def test_colors_are_pinned():
    parts = dict(
        VALID=probe_source.function(UTILITIES, "valid_real_rgb_color"),
        PIN=optional(UTILITIES, "real_rgb_color_pin"),
        TO_HSV=probe_source.function(UTILITIES, "real_rgb_color_to_real_hsv_color"),
        TO_RGB=probe_source.function(UTILITIES, "real_hsv_color_to_real_rgb_color"),
        INTERPOLATE=probe_source.function(UTILITIES, "rgb_colors_interpolate"),
        SCALE=probe_source.function(UTILITIES, "rgb_colors_interpolate_and_scale"),
        ARGB_PIXEL=probe_source.function(INLINES, "real_argb_color_to_pixel32"),
        RGB_PIXEL=probe_source.function(INLINES, "real_rgb_color_to_pixel32"),
        DECAL_PIXEL=probe_source.function("source/effects/decals.c", "real_a_rgb_color_to_pixel32"),
        HUD_PIXEL=probe_source.function("source/interface/hud_draw.c", "real_alpha_intensity_to_pixel32"),
    )
    program = PROBE
    for name, text in parts.items():
        assert len(re.findall(rf"^{name}$", program, re.M)) == 1, name
        program = re.sub(rf"^{name}$", lambda _: text, program, flags=re.M)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(program)
        cc.build([src], output=exe, port_stubs=True, includes=[ROOT / "port/linux/game"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def test_no_assertion_on_a_color():
    """Every other function that reads a color: none asserts the range of a component."""
    component = r"(?:->|\.)(?:alpha|red|green|blue)\s*>=\s*0(?:\.0?)?f?\s*&&"
    whole = r"valid_real_a?rgb_color\("
    found = []
    for path in sorted((ROOT / "source").rglob("*.[ch]")):
        for call in re.findall(r"^[ \t]*match_v?assert\w*\([^;]*;", path.read_text(encoding="latin-1"), re.M):
            if re.search(component, call) or re.search(whole, call):
                found.append(f"{path.relative_to(ROOT)}: {' '.join(call.split())[:120]}")
    assert not found, "\n".join(found)
