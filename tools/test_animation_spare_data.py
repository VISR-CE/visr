#!/usr/bin/env python3
"""An animation whose default pose data or frames are larger than its nodes need plays, instead of halting the game.

The class: a check on a map's data that only the development build made, which ends the game over data the shipping
game played. After decoding a frame, `animation_get_node_orientations` stopped the game unless it had read exactly as
many bytes as the animation's frame size and default data size say. The map's own tools write exactly that many, but
padding or leftover bytes are harmless: the reads are already kept inside the data by `animation_frame_valid`.

The probe runs the real `animation_get_node_orientations` of `source/models/model_animations.c` over a two-node
animation, with every failed check ending the probe as it ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SOURCE = "source/models/model_animations.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define LONG_BITS 32
#define LONG_BITS_BITS 5
#define MAXIMUM_NODES_PER_ANIMATION 64
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define match_assert(file, line, condition) \
    do { if (!(condition)) { printf("halt: line %d\n", line); exit(3); } } while (0)
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k, w; } real_quaternion;
struct real_orientation { real_quaternion rotation; real_point3d translation; real scale; };
struct compressed_quaternion_8byte { short i, j, k, w; };
struct compressed_quaternion_6byte { short a, b, c; };
struct tag_block { long count; void *address; };
struct tag_data { long size; void *address; };
enum { _animation_base, _animation_overlay, _animation_replacement };
enum { _animation_compressed_bit };
struct model { long node_list_checksum; struct tag_block nodes; };
struct animation
{
    short type; short frame_count; short frame_size; short node_count; long node_list_checksum;
    unsigned int nodes_with_rotation_flags[2]; unsigned int nodes_with_translation_flags[2];
    unsigned int nodes_with_scale_flags[2];
    unsigned short flags; long compressed_data_offset; struct tag_data default_data; struct tag_data data;
};
struct compressed_animation_header { long default_rotations_offset, default_translations_offset, default_scales_offset; };
static boolean hs_model_animation_compression_enabled = TRUE;
static real_quaternion const identity_quaternion = { 0, 0, 0, 1 };
static real_point3d const origin3d = { 0, 0, 0 };
static real_quaternion const *global_identity_quaternion = &identity_quaternion;
static real_point3d const *global_origin3d = &origin3d;
static long animation_frame_data_offset(struct animation const *animation, short frame_index)
{ return (long)frame_index * animation->frame_size; }
static byte *animation_get_frame_data(struct animation const *animation, short frame_index)
{ return (byte *)animation->data.address + animation_frame_data_offset(animation, frame_index); }
static byte *animation_get_default_data(struct animation const *animation) { return animation->default_data.address; }
static boolean animation_is_compressed(struct animation const *animation)
{ return TEST_FLAG(animation->flags, _animation_compressed_bit) && hs_model_animation_compression_enabled; }
static boolean animation_frame_valid(struct animation const *animation, short frame_index, boolean reads_default_data)
{ (void)animation; (void)frame_index; (void)reads_default_data; return TRUE; }
static boolean animation_data_contains(struct animation const *animation, long a, long b, long c, long d, long e)
{ (void)animation; (void)a; (void)b; (void)c; (void)d; (void)e; return TRUE; }
static void animation_data_error(struct animation const *animation, char const *problem)
{ (void)animation; printf("data error: %s\n", problem); }
static void quaternion_decompress_8byte(struct compressed_quaternion_8byte const *in, real_quaternion *out)
{ out->i = in->i; out->j = in->j; out->k = in->k; out->w = in->w; }
static void quaternion_decompress_6byte(struct compressed_quaternion_6byte const *in, real_quaternion *out)
{ (void)in; *out = identity_quaternion; }
static void quaternion_normalize(real_quaternion *q) { (void)q; }
static void animation_get_keyframe_rotation(const struct animation *animation, real frame, long index, short node_index, real_quaternion *out)
{
    (void)animation; (void)frame; (void)index; (void)node_index; (void)out;
}
static void animation_get_keyframe_translation(const struct animation *animation, real frame, long index, short node_index, real_point3d *out)
{
    (void)animation; (void)frame; (void)index; (void)node_index; (void)out;
}
static void animation_get_keyframe_scale(const struct animation *animation, real frame, long index, short node_index, real *out)
{
    (void)animation; (void)frame; (void)index; (void)node_index; (void)out;
}
static void animation_set_rest_orientations(struct real_orientation *o, short count) { (void)o; (void)count; }
static void model_get_node_orientations(struct model const *model, struct real_orientation *o) { (void)model; (void)o; }
'''

MAIN = r'''
int main(int argc, char **argv)
{
    char mode = argc > 1 ? argv[1][0] : 'e';
    static union { byte bytes[2 * 28]; long align; } frames;
    static union { byte bytes[32]; long align; } defaults;
    struct compressed_quaternion_8byte rotation = { 1, 2, 3, 4 };
    real_point3d translation = { 5, 6, 7 };
    real scale = 8;
    struct animation animation;
    struct real_orientation orientations[2];
    short frame_size = mode == 'w' || mode == 'r' ? 28 : 24;
    short node;
    byte *out;

    memset(&animation, 0, sizeof(animation));
    memset(orientations, 0, sizeof(orientations));
    animation.type = _animation_base;
    animation.frame_count = 2;
    animation.frame_size = frame_size;
    animation.node_count = 2;
    animation.nodes_with_rotation_flags[0] = animation.nodes_with_translation_flags[0] =
        animation.nodes_with_scale_flags[0] = 1;
    animation.data.size = 2 * frame_size;
    animation.data.address = frames.bytes;
    animation.default_data.size = mode == 'p' ? 32 : 24;
    animation.default_data.address = defaults.bytes;
    /* frame 1: the first node's rotation, translation and scale */
    out = frames.bytes + frame_size;
    memcpy(out, &rotation, 8); memcpy(out + 8, &translation, 12); memcpy(out + 20, &scale, 4);
    /* the default pose: the second node's */
    rotation.w = 9; translation.x = 10; scale = 11;
    out = defaults.bytes;
    memcpy(out, &rotation, 8); memcpy(out + 8, &translation, 12); memcpy(out + 20, &scale, 4);

    if (mode == 'r')
    {
        /* a replacement animation with wide frames, laid over a pose: only the node it holds changes */
        animation.type = _animation_replacement;
        replacement_animation_apply(&animation, 1, orientations);
        printf("replaced: rotation %g %g %g %g translation %g %g %g scale %g, node 1 scale %g\n",
            orientations[0].rotation.i, orientations[0].rotation.j, orientations[0].rotation.k,
            orientations[0].rotation.w, orientations[0].translation.x, orientations[0].translation.y,
            orientations[0].translation.z, orientations[0].scale, orientations[1].scale);
        return 0;
    }
    animation_get_node_orientations(NULL, &animation, 1, orientations);
    for (node = 0; node < 2; node++)
    {
        printf("node %d: rotation %g %g %g %g translation %g %g %g scale %g\n", node, orientations[node].rotation.i,
            orientations[node].rotation.j, orientations[node].rotation.k, orientations[node].rotation.w,
            orientations[node].translation.x, orientations[node].translation.y, orientations[node].translation.z,
            orientations[node].scale);
    }
    return 0;
}
'''

POSE = [
    "node 0: rotation 1 2 3 4 translation 5 6 7 scale 8",
    "node 1: rotation 1 2 3 9 translation 10 6 7 scale 11",
]


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(SOURCE, "animation_get_node_orientations"),
             probe_source.function(SOURCE, "replacement_animation_apply"), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_an_animation_of_exactly_the_size_its_nodes_need_plays_as_before(binary):
    result = run(binary, "exact")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == POSE


@pytest.mark.parametrize("mode", ["padded default data", "wide frames"])
def test_an_animation_with_more_data_than_its_nodes_need_plays_the_same(binary, mode):
    result = run(binary, mode)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == POSE


def test_the_other_frame_decoders_take_wide_frames_too(binary):
    """The same check sat at the end of every decoder of a frame; a replacement animation stands for them here."""
    result = run(binary, "replacement with wide frames")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["replaced: rotation 1 2 3 4 translation 5 6 7 scale 8, node 1 scale 0"]


DECODERS = ["replacement_animation_apply", "overlay_animation_apply", "overlay_animation_apply_scaled",
            "overlay_animation_apply_continuous", "overlay_animation_apply_continuous_scaled"]


@pytest.mark.parametrize("name", DECODERS)
def test_every_frame_decoder_checks_the_frame_is_inside_the_data(name):
    probe_source.assert_reaches(SOURCE, name, "animation_frame_valid(", depth=1)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
