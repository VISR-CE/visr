"""HDR light sources' gate and present limit over time (design C1 and C3, review F11).

The class: a value the game or the host reads from a poll that changes on its own clock. The gate is latched once a
level (`hdr_gate_latch` in d3d8_device.c), so a late poll or a moved window never remakes the scene's targets in
float mid-level, and only a close follows at once. The present limit (`hdr_limit_step` in gpu_metal.m) rises toward
the polled headroom a little each frame instead of in one-second steps, and drops at once. Both functions are
compiled here on their own and run.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

FRONT = ROOT / "port/linux/src/d3d8_device.c"
METAL = ROOT / "port/ios/host/gpu_metal.m"


def build_and_run(probe, name):
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / (name + ".c"), Path(directory) / name
        c_file.write_text(probe)
        cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"])
        subprocess.run([str(binary)], check=True)


def test_the_gate_opens_only_at_a_level_start_and_closes_at_once():
    build_and_run(r'''
#include <assert.h>
static unsigned long hdr_gate_level = ~0ul;
static int hdr_gate_open;
''' + probe_source.function(FRONT, "hdr_gate_latch") + r'''
int main(void) {
    /* closed as the level began (the first poll had not come): it stays closed when the poll opens it */
    assert(hdr_gate_latch(1, 0) == 0);
    assert(hdr_gate_latch(1, 1) == 0);
    /* the next level reads it again */
    assert(hdr_gate_latch(2, 1) == 1);
    assert(hdr_gate_latch(2, 1) == 1);
    /* an external display mid-level closes it at once, and it stays closed for the rest of the level */
    assert(hdr_gate_latch(2, 0) == 0);
    assert(hdr_gate_latch(2, 1) == 0);
    assert(hdr_gate_latch(3, 1) == 1);
    return 0;
}
''', "gate")
    probe_source.assert_reaches(FRONT, "hdr_wanted", "hdr_gate_latch", depth=1)


def test_the_limit_rises_smoothly_in_the_same_time_at_any_frame_rate_and_drops_at_once():
    """the class: an ease counted in frames, so a 120 Hz display reaches the headroom twice as fast as a 60 Hz one"""
    build_and_run(r'''
#include <assert.h>
#include <math.h>
''' + probe_source.macro(METAL, "HDR_LIMIT_EASE_SECONDS") + "\n" + probe_source.function(METAL, "hdr_limit_step") + r'''
/* seconds from white to a ceiling of 3 at a frame rate, checking every step rises by less than the gap */
static float rise(float rate)
{
    float now = 1.0f, last = 1.0f;
    int frame;
    for (frame = 0; frame < 6000 && now < 3.0f; frame++) {
        now = hdr_limit_step(now, 3.0f, 1.0f / rate);
        assert(now > last && now <= 3.0f);
        last = now;
    }
    assert(now == 3.0f);
    return frame / rate;
}
int main(void) {
    float at30 = rise(30.0f), at60 = rise(60.0f), at120 = rise(120.0f);
    /* not in one step, inside two seconds, and the same time at every rate within a frame */
    assert(at60 > 0.2f && at60 < 2.0f);
    assert(fabsf(at30 - at60) <= 1.0f / 30.0f + 1e-4f && fabsf(at120 - at60) <= 1.0f / 60.0f + 1e-4f);
    /* the player lowers the brightness: the drop is at once, whatever the step */
    assert(hdr_limit_step(3.0f, 1.5f, 0.0f) == 1.5f && hdr_limit_step(3.0f, 1.5f, 1.0f / 120.0f) == 1.5f);
    assert(hdr_limit_step(2.0f, 2.0f, 0.016f) == 2.0f);
    /* no time, no rise */
    assert(hdr_limit_step(1.0f, 3.0f, 0.0f) == 1.0f);
    return 0;
}
''', "limit")
    probe_source.assert_reaches(METAL, "present_frame", "hdr_limit_ease", depth=1)
    probe_source.assert_reaches(METAL, "hdr_present_limit", "hdr_limit_eased", depth=1)


def test_only_the_open_gate_gives_the_float_layer():
    """review F8's class: the host takes a float picture for HDR. A float scene asked for another way (the
    debug.scene_format "rgba16f" override) would get the float, extended-range layer and a present limit above 1.0
    with no profile, no gate and no caps; the layer choice asks the gate."""
    probe_source.assert_reaches(METAL, "output_format_for", "host_hdr_output", depth=1)
