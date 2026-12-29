"""A stereo frame is drawn once per eye, and the clock moves on between the passes: a picture made from the time of
day must not differ between the eyes. The film's video noise reads it once, in the frame's first pass, and no other
drawing code may read it at all."""
import re
import subprocess
from unittest import SkipTest

from probekit import cc
from probekit import source

SCREEN_EFFECT = "source/rasterizer/xbox/rasterizer_xbox_screen_effect.c"
NOISE = "rasterizer_screen_effect_noise_period"

PROBE = r"""
#include <assert.h>
#define MILLISECONDS_PER_SECOND 1000
#define TICKS_PER_SECOND 30
static int layer;
static unsigned long now;
enum { HALO_STEREO_LAYER_MONO = -1, HALO_STEREO_LAYER_ZOOM = 3 };
static int halo_stereo_current_layer(void) { return layer; }
static int halo_stereo_repeat_pass(void) { return layer == 1; }
static unsigned long system_milliseconds(void) { return now; }
%s
static unsigned long pass(int l, unsigned long ms) { layer = l; now = ms; return %s(); }
int main(void)
{
    /* 65 -> 66 crosses a period (33 ms each) */
    unsigned long eye0 = pass(0, 65);
    assert(eye0 == 1);
    assert(pass(1, 66) == eye0);
    assert(pass(HALO_STEREO_LAYER_ZOOM, 70) == eye0);
    /* the next frame reads the clock again; frames within a period share it */
    assert(pass(0, 72) == 2);
    assert(pass(1, 99) == 2);
    assert(pass(0, 98) == 2);
    assert(pass(0, 99) == 3);
    /* mono reads it every frame */
    assert(pass(HALO_STEREO_LAYER_MONO, 140) == 4);
    return 0;
}
"""


def test_the_eyes_share_the_noise(tmp_path):
    if not cc.available():
        raise SkipTest("no C compiler")
    probe = tmp_path / "probe.c"
    probe.write_text(PROBE % (source.function(SCREEN_EFFECT, NOISE), NOISE))
    cc.build([probe], output=tmp_path / "probe")
    subprocess.run([str(tmp_path / "probe")], check=True)


def test_no_eye_pass_reads_the_clock_itself():
    root = source.ROOT
    # what is not drawn in an eye's pass: the frame counters
    outside = {"rasterizer_frame_statistics.c"}
    readers = []
    for path in sorted((root / "source/rasterizer").rglob("*.c")) + sorted((root / "source/effects").rglob("*.c")):
        if path.name in outside:
            continue
        text = path.read_text(encoding="latin-1")
        if "system_milliseconds" not in text:
            continue
        for name, *_ in source.definitions(text):
            if re.search(r"\bsystem_milliseconds\s*\(", source.mask(source.function_in(text, name))):
                readers.append((path.relative_to(root).as_posix(), name))
    assert readers == [(SCREEN_EFFECT, NOISE)]
