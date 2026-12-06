"""The stereo mode a warm-up is told is the mode the next frame is in.

The bug class: a form derived from the last frame's state instead of the mode in effect. A launch into the immersive
space warms its shared lists and its first map before any frame has begun, when `halo_stereo_frame()->mode` still
reads "off", so nothing of stereo's HUD layer was built. `halo_stereo_mode_expected` (port/linux/game/stereo.c) says
the mode from display.stereo and whether VR was entered, with no frame needed, and the frame's own begin takes its
mode from the same function, so the two cannot disagree.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

STEREO = ROOT / "port/linux/game/stereo.c"
HEADER = ROOT / "port/linux/src/halo_stereo.h"


def test_the_mode_is_known_before_any_frame_and_follows_entering_vr(tmp_path):
    probe = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define HALO_IOS 1
""" + probe_source.enumeration(HEADER, "HALO_STEREO_OFF") + "\n" + probe_source.inline(HEADER, "halo_stereo_mode_entered") + r"""
static const char *configured_name;
static int entered;
/* fake: returns the display.stereo string the probe sets */
static const char *config_string(const char *key) { assert(!strcmp(key, "display.stereo")); return configured_name; }
/* fake: returns whether the probe has entered VR */
static int host_stereo_entered(void) { return entered; }
static int stereo_configured = -1;
static const char *const mode_names[] = {"off", "head", "screen", "side_by_side"};
""" + "".join(probe_source.function(STEREO, name) for name in ("stereo_entered_now", "mode_from_name", "halo_stereo_mode_expected")) + r"""
int main(void) {
    /* display.stereo names head and no frame has begun (stereo_configured is still unread): head */
    configured_name = "head";
    assert(stereo_configured < 0 && halo_stereo_mode_expected() == HALO_STEREO_HEAD);
    configured_name = "side_by_side";
    assert(halo_stereo_mode_expected() == HALO_STEREO_SIDE_BY_SIDE);
    /* off, and the player has entered VR from the window: head. Off and not entered: off */
    configured_name = "off";
    assert(halo_stereo_mode_expected() == HALO_STEREO_OFF);
    entered = 1;
    assert(halo_stereo_mode_expected() == HALO_STEREO_HEAD);
    /* a mode the player chose stays as it is when VR is entered */
    configured_name = "screen";
    assert(halo_stereo_mode_expected() == HALO_STEREO_SCREEN);
    entered = 0;
    /* an unknown name is off */
    configured_name = "sideways";
    assert(halo_stereo_mode_expected() == HALO_STEREO_OFF);
    /* once a frame has read the setting, that reading is the configured mode */
    stereo_configured = HALO_STEREO_HEAD;
    configured_name = "off";
    assert(halo_stereo_mode_expected() == HALO_STEREO_HEAD);
    puts("stereo mode expected: ok");
    return 0;
}
"""
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(probe)
    cc.build([source], output=binary, sanitize=True, options=["-O1"])
    assert "stereo mode expected: ok" in subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout


def test_the_frame_takes_its_mode_from_the_same_function():
    # one place says the mode: the frame's begin asks it and does not work the mode out again
    begin = probe_source.body(STEREO, "stereo_frame_begin")
    called = probe_source.called_names(begin)
    assert "halo_stereo_mode_expected" in called
    assert "halo_stereo_mode_entered" not in called and "host_stereo_entered" not in called
    # and the warm-up asks the same function, not the last frame's mode
    device = ROOT / "port/linux/src/d3d8_device.c"
    probe_source.assert_reaches(device, "stereo_hud_layer_expected", "halo_stereo_mode_expected", depth=1)
