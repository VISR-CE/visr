"""The launch's shader warm-up runs before anything is drawn, and waits no longer than its budget.

The bug class: draws made before any map's list is warmed. A launch into the immersive space compiled its first
draws' shaders and pipelines in its first frame, with no map loaded and so no list to hold them. The shared lists are
warmed once before that (port/linux/src/d3d8_device.c, halo_shader_list_warm_launch): at the first frame's begin,
before the frame is open, and by the first draw for one made outside a frame. tools/test_shader_list_warmup.py runs
the warm-up itself; this holds where it is asked for, and the account of compiles it shares with the loading screen.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

DEVICE = ROOT / "port/linux/src/d3d8_device.c"
STEREO = ROOT / "port/linux/game/stereo.c"
LOADING = ROOT / "port/linux/game/loading_screen.c"


def test_a_frame_asks_for_the_launch_warm_up_before_it_opens():
    # the frame's begin asks first: on Vision Pro the Compositor's frame is opened inside stereo_frame_begin, and a
    # wait for compiles must not hold an open one
    begin = probe_source.body(STEREO, "halo_stereo_frame_begin")
    assert probe_source.calls_in_order(begin, "halo_shader_list_warm_launch", "stereo_frame_begin")


def test_a_draw_asks_for_the_launch_warm_up_before_it_can_leave():
    # a draw made outside a frame: prepare_draw asks before its first early return, so no draw gets past unwarmed
    draw = probe_source.mask(probe_source.body(DEVICE, "prepare_draw"))
    assert "halo_shader_list_warm_launch" in probe_source.called_names(draw)
    assert draw.index("halo_shader_list_warm_launch") < draw.index("return")
    # and the ask is a no-op once any list was warmed: the launch's or a map's
    probe_source.assert_reaches(DEVICE, "halo_shader_list_warm_launch", "shader_list_warm_launch", depth=1)
    probe_source.assert_reaches(DEVICE, "shader_list_warm_launch", "shader_list_warm_lists", depth=1)


def test_the_launch_and_the_loading_screen_share_one_account_of_compiles():
    for path, name in ((DEVICE, "shader_list_warm_launch"), (LOADING, "halo_loading_screen_finish")):
        probe_source.assert_reaches(path, name, "compile_drain_look", depth=1)
        probe_source.assert_reaches(path, name, "gpu_compiles_outstanding", depth=1)


def test_the_account_tells_done_headway_waiting_and_stalled(tmp_path):
    probe = r"""
#include <assert.h>
#include <stdio.h>
#include "compile_drain.h"
int main(void) {
    struct compile_drain drain;
    /* nothing outstanding from the start: done at once, and it stays done */
    compile_drain_begin(&drain, 0, 100);
    assert(compile_drain_look(&drain, 0, 100, 50) == COMPILE_DRAIN_DONE);
    assert(compile_drain_look(&drain, 0, 900, 50) == COMPILE_DRAIN_DONE);
    /* a count that falls is headway, the same count is waiting, then a stall once it has stood past the limit */
    compile_drain_begin(&drain, 5, 100);
    assert(compile_drain_look(&drain, 5, 120, 50) == COMPILE_DRAIN_WAITING);
    assert(compile_drain_look(&drain, 3, 130, 50) == COMPILE_DRAIN_HEADWAY);
    assert(compile_drain_look(&drain, 3, 180, 50) == COMPILE_DRAIN_WAITING);
    assert(compile_drain_look(&drain, 3, 181, 50) == COMPILE_DRAIN_STALLED);
    /* a count that rises is headway too (a warm-up adds jobs as others finish), and restarts the stall's clock */
    assert(compile_drain_look(&drain, 7, 182, 50) == COMPILE_DRAIN_HEADWAY);
    assert(compile_drain_look(&drain, 7, 232, 50) == COMPILE_DRAIN_WAITING);
    /* no limit: never a stall */
    assert(compile_drain_look(&drain, 7, 100000, 0) == COMPILE_DRAIN_WAITING);
    assert(compile_drain_look(&drain, 0, 100001, 50) == COMPILE_DRAIN_DONE);
    puts("compile drain: ok");
    return 0;
}
"""
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(probe)
    cc.build([source], output=binary, includes=[ROOT / "port/linux/src"], sanitize=True, options=["-O1"])
    assert "compile drain: ok" in subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout
