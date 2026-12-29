"""A shader animation with a period of zero, or an object function that does not exist, must not end the game.

Bug class: an assertion on a value that a map supplies. The renderer divides the time by periods it reads from shader,
light, and lens flare tags. A map can leave one at zero, and then the assertion ended the game when the surface was
drawn. A zero period is one second, as it already was for texture animations.
"""
from pathlib import Path
import re
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/shaders/shaders.c"
HEADER = "source/math/periodic_functions.h"
ROOT = Path(__file__).resolve().parent.parent

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef float real;
#define __inline static inline
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define DEGREES_TO_RADIANS(a) ((a) * 0.017453292f)
#define SHADER_GET_ENVIRONMENT(shader) ((struct shader *)(shader))
typedef struct { real x, y; } real_point2d;
typedef struct { real n[4]; } real_vector4d;
enum { _object_function_reference_none = 0, NUMBER_OF_OBJECT_FUNCTION_REFERENCES = 5 };
struct render_animation { real const *values; };
struct shader_environment_diffuse_properties
{
	short u_animation_function; real u_animation_period, u_animation_scale;
	short v_animation_function; real v_animation_period, v_animation_scale;
};
struct shader { struct shader_environment_diffuse_properties diffuse; };
real cosine(real a) { return cosf(a); }
real sine(real a) { return sinf(a); }
/* the time itself, so that a result shows what the time was divided by */
static real periodic_function_evaluate(short function, real time) { (void)function; return time; }
ANIMATION;
PERIOD
VALUE
TEXTURE
ENVIRONMENT
static real const values[4] = { 2.0f, 3.0f, 4.0f, 5.0f };

static real u_of(real period, short source)
{
	struct shader_texture_animation animation = { 0 };
	struct render_animation render = { values };
	real_vector4d u, v;

	animation.u_source = source;
	animation.v_source = source;
	animation.u_period = animation.v_period = animation.r_period = period;
	animation.u_scale = animation.v_scale = 1.0f;
	shader_texture_animation_evaluate(&animation, &render, 1.0f, 1.0f, 0.0f, 0.0f, 0.0f, 8.0f, &u, &v);
	match_assert("", 0, u.n[3] == v.n[3]);
	return u.n[3];
}

static real environment_of(real u_period, real v_period, int which)
{
	struct shader shader = { { 0, u_period, 1.0f, 0, v_period, 1.0f } };
	real offset[2];

	shader_environment_texture_animation_evaluate((struct shader const *)&shader, 8.0f, &offset[0], &offset[1]);
	return offset[which];
}

int main(void)
{
	(void)periodic_function_period;
	/* what a map normally holds: unchanged */
	if (u_of(2.0f, 0) != 4.0f || u_of(2.0f, 1) != 8.0f || u_of(2.0f, 4) != 20.0f) { puts("texture"); return 1; }
	if (environment_of(2.0f, 4.0f, 0) != 4.0f || environment_of(2.0f, 4.0f, 1) != 2.0f) { puts("environment"); return 1; }
	/* no period, and no such source */
	if (u_of(0.0f, 0) != 8.0f) { puts("texture without a period"); return 1; }
	if (environment_of(0.0f, 0.0f, 0) != 8.0f || environment_of(0.0f, 0.0f, 1) != 8.0f)
	{ puts("environment without a period"); return 1; }
	if (u_of(2.0f, 5) != 4.0f || u_of(2.0f, -1) != 4.0f) { puts("no such source"); return 1; }
	puts("ok");
	return 0;
}
"""


def run(**parts):
    program = PROBE
    for name, text in parts.items():
        assert len(re.findall(rf"\b{name}\b", program)) == 1, name
        program = re.sub(rf"\b{name}\b", lambda _: text, program)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(program)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def test_no_period_and_no_source_do_not_halt():
    helper = "texture_animation_source_value"
    run(
        ANIMATION=probe_source.structure("source/shaders/shader_texture_animation.h", "shader_texture_animation"),
        PERIOD=probe_source.function(HEADER, "periodic_function_period"),
        VALUE=probe_source.function(SOURCE, helper) if helper in probe_source.text(SOURCE) else "",
        TEXTURE=probe_source.function(SOURCE, "shader_texture_animation_evaluate"),
        ENVIRONMENT=probe_source.function(SOURCE, "shader_environment_texture_animation_evaluate"),
    )


def test_no_assertion_on_a_period():
    """The other places that read a period from a tag."""
    found = []
    for path in sorted((ROOT / "source").rglob("*.c")):
        for call in re.findall(r"match_v?assert\([^;]*;", path.read_text(errors="replace")):
            if re.search(r"(->|\.)\w*period\s*(!=|>)\s*0", call):
                found.append(f"{path.relative_to(ROOT)}: {' '.join(call.split())}")
    assert not found, "\n".join(found)
