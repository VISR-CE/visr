"""A seat exit animation of one frame must not end the game.

Bug class: an assertion on a count that a map supplies. The velocity of an animation's root is the difference of two
frames. A map can hold an exit animation of one frame, and then the assertion that there are two ended the game when
the unit finished leaving its seat.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/models/model_animations.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
typedef float real;
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real x, y, z; } real_point3d;
enum { MAXIMUM_NODES_PER_ANIMATION = 64 };
struct model { int unused; };
struct animation { short frame_count; };
struct real_orientation { real_point3d translation; };
static const real_vector3d zero;
const real_vector3d *global_zero_vector3d = &zero;
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *out)
{ out->i = b->x - a->x; out->j = b->y - a->y; out->k = b->z - a->z; }
/* the root's x is the square of the frame */
static void animation_get_node_orientations(struct model const *model, struct animation const *animation,
	short frame_index, struct real_orientation *nodes)
{
	(void)model;
	match_assert("", 0, frame_index >= 0 && frame_index < animation->frame_count);
	nodes[0].translation = (real_point3d){ (real)(frame_index * frame_index), 0.0f, 0.0f };
}
FUNCTION
static real velocity(short frame_count, short frame_index)
{
	struct animation animation = { frame_count };
	real_vector3d result = { 9.0f, 9.0f, 9.0f };

	animation_get_root_velocity(0, &animation, frame_index, &result);
	match_assert("", 0, result.j == 0.0f && result.k == 0.0f);
	return result.i;
}

int main(void)
{
	if (velocity(4, 3) != 5.0f) { puts("last frame"); return 1; }
	if (velocity(4, 0) != 1.0f) { puts("first frame"); return 1; }
	if (velocity(1, 0) != 0.0f) { puts("one frame"); return 1; }
	if (velocity(0, 0) != 0.0f) { puts("no frame"); return 1; }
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


def test_one_frame_has_no_root_velocity():
    run(FUNCTION=probe_source.function(SOURCE, "animation_get_root_velocity"))
