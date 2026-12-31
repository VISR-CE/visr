"""Every visibility test the game numbers gets a slot of its own.

The game numbers a frame's lens flare occlusion tests from 0 (rasterizer_lights.c) and reads each answer back by the
same number a frame later. The back ends' slots start at 1, so the front end maps a number to a slot
(`visibility_slot`, d3d8_device.c). Two numbers that share a slot share an answer: the first flare of a frame would
fade by the second flare's occlusion. This compiles the real function and checks the mapping for every number the
game uses: a frame's lens flares (0 to 1,023) and the debug transparent pixel counter's 0xfff. In mono every number up
to 0xfff must have its own slot; with each stereo eye counting for itself the slots are halved, so the game's own
numbers must.
"""
import subprocess
from pathlib import Path

import pytest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

PRELUDE = r'''
#include <stdio.h>
#include <string.h>
#include "gpu.h"
#include "halo_stereo.h"
typedef unsigned long DWORD;
/* fakes: the frame's eyes, the eye being drawn and the setting, as the probe sets them */
static struct halo_stereo_frame frame;
static int layer, counting;
const struct halo_stereo_frame *halo_stereo_frame(void) { return &frame; }
int halo_stereo_current_layer(void) { return layer; }
static int stereo_flare_counting(void) { return counting; }
'''

MAIN = r'''
/* the game's lens flares of a frame (MAXIMUM_LENS_FLARES_PER_FRAME, rasterizer.h), and the transparent pixel
counter's test (RASTERIZER_TRANSPARENT_GEOMETRY_VISIBILITY_TEST_INDEX, rasterizer_xbox_transparent_geometry.c), the
largest number the Xbox takes */
#define FLARES 1024
#define COUNTER 0xfff

static int failures;

/* the game's numbers: the flares', then the counter's */
static DWORD game_number(DWORD at)
{
    return at < FLARES ? at : COUNTER;
}

/* each of count numbers (the game's own, or with all, every one from 0) has a back-end slot nothing else in `owner`
has; marks them with mark */
static void claim(unsigned char *owner, unsigned char mark, const char *what, DWORD count, int all)
{
    DWORD at;

    for (at = 0; at < count; at++)
    {
        DWORD index = all ? at : game_number(at);
        DWORD slot = visibility_slot(index);

        if (slot < 1 || slot >= GPU_VISIBILITY_SLOTS)
        {
            printf("%s: test %lu has slot %lu, outside 1 to %d\n", what, index, slot, GPU_VISIBILITY_SLOTS - 1);
            failures++;
            continue;
        }
        if (owner[slot])
        {
            printf("%s: test %lu shares slot %lu\n", what, index, slot);
            failures++;
        }
        owner[slot] = mark;
    }
}

int main(void)
{
    static unsigned char owner[GPU_VISIBILITY_SLOTS];

    /* mono: every number the Xbox takes */
    frame.eye_count = 1;
    claim(owner, 1, "mono", COUNTER + 1, 1);
    /* stereo, the eyes sharing the answers (the default): one set of slots, the same in both eyes */
    memset(owner, 0, sizeof(owner));
    frame.eye_count = 2;
    counting = 0;
    layer = 0;
    claim(owner, 1, "stereo", COUNTER + 1, 1);
    {
        DWORD index;

        layer = 1;
        for (index = 0; index <= COUNTER; index++)
            if (owner[visibility_slot(index)] != 1)
                failures++, printf("stereo: eye 1's test %lu is not in eye 0's slots\n", index);
    }
    /* stereo, each eye counting for itself: the eyes' slots apart as well */
    memset(owner, 0, sizeof(owner));
    counting = 1;
    layer = 0;
    claim(owner, 1, "stereo counting, eye 0", FLARES + 1, 0);
    layer = 1;
    claim(owner, 2, "stereo counting, eye 1", FLARES + 1, 0);
    return failures != 0;
}
'''


def test_every_visibility_test_number_has_its_own_slot(tmp_path):
    if not cc.available():
        pytest.skip("clang is needed for the native probe")
    source = tmp_path / "probe.c"
    source.write_text(PRELUDE + "\n" + probe_source.function(ROOT / "port/linux/src/d3d8_device.c", "visibility_slot")
                      + "\n" + MAIN)
    binary = tmp_path / "probe"
    cc.build([source], output=binary, std="c99", extra_warnings=True, includes=[ROOT / "port/linux/src"])
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[:2000]
