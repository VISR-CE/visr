"""Catch the class "a feature that is off still runs": two-screen play ships off, and with it off the host still asked
the camera's permission twice a second, the presenter took the feature's locks on every frame, and the game called the
host four times a frame and compared the setting's text on each. The first test runs the real halo_view_display.c and
counts the calls. The others hold the host's poll and the presenter to one check in front of everything the feature
does, and leave the setting one reader on each side. Each refused form is shown to be caught by putting it back."""
from pathlib import Path
import re
import subprocess

import pytest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
DISPLAYS = "port/linux/src/halo_view_display.c"
GAME = "port/linux/src/d3d8_device.c"
POLL = "port/ios/host/host_duo_dual.m"
PRESENTER = "port/ios/host/gpu_metal.m"
SETTING = 'config_string("display.two_screens"'

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "HEADER"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static const char *setting = "off";
static unsigned long changes = 1;
static int host_calls, setting_reads;
/* fake: the setting each case picks; counts its reads */
const char *config_string(const char *key)
{ CHECK(!strcmp(key, "display.two_screens")); setting_reads++; return setting; }
/* fake: the settings' change count, which a case steps */
unsigned long config_changes(void) { return changes; }
/* fake: two displays, counted */
_Bool host_duo_dual_view_displays(struct halo_view_display *out)
{ host_calls++; memset(out, 0, 2 * sizeof(*out)); out[0].insets[0] = out[1].insets[0] = 0.25f; return 1; }
/* fake: closed, counted */
_Bool host_duo_dual_closed(void) { host_calls++; return 1; }
/* fake: one hole, counted */
int host_duo_dual_holes(float *out) { host_calls++; out[0] = out[1] = out[2] = out[3] = 0.5f; return 1; }
/* fake: two views */
short main_get_window_count(void) { return 2; }
/* DISPLAYS */
static float frame_inset(void) { float insets[4] = {0, 0, 0, 0}; halo_view_frame_insets(insets); return insets[0]; }
int main(void)
{
    int frame;

    for (frame = 0; frame < 100; frame++) halo_view_displays_latch();
    CHECK(!host_calls && setting_reads == 1);
    CHECK(!halo_views_separate() && frame_inset() == 0.0f);
    setting = "auto"; changes++;
    halo_view_displays_latch();
    CHECK(host_calls && setting_reads == 2);
    CHECK(halo_views_separate() && frame_inset() == 0.25f);
    /* switched off in play: nothing it had latched stays */
    setting = "off"; changes++; host_calls = 0;
    for (frame = 0; frame < 100; frame++) halo_view_displays_latch();
    CHECK(!host_calls && setting_reads == 3);
    CHECK(!halo_views_separate() && frame_inset() == 0.0f);
    return 0;
}
'''


def run(tmp_path, displays):
    # (the header by its path: port/linux/include holds the guest's own stdio.h)
    text = PROBE.replace("HEADER", str(ROOT / "port/linux/include/halo_view_display.h"), 1).replace(
        "/* DISPLAYS */", re.sub(r'#include "(\.\./include/halo_view_display|port_config)\.h"', "", displays))
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(text)
    cc.build([source], output=binary, defines=["HALO_ILP32=1"])
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_the_game_does_not_call_the_host_with_the_setting_off(tmp_path):
    result = run(tmp_path, probe_source.read(DISPLAYS))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("before, after", [
    ("if (!halo_two_screens_on())", "if (0)"),
    ("if (read_at != config_changes())", "if (read_at)"),
    ("closed = presented = separate = 0;", ""),
])
def test_the_probe_catches(tmp_path, before, after):
    assert run(tmp_path, probe_source.mutated(probe_source.read(DISPLAYS), before, after)).returncode != 0


def poll_problems(text):
    """What host_duo_dual_poll does for the camera or the outer display with the setting off."""
    poll = probe_source.function_in(text, "host_duo_dual_poll", which="setting_on")
    gate = re.search(r"if \(!setting_on && !up\) return;", poll)
    if not gate:
        return ["no return while the setting is off"]
    early = re.findall(r"camera_permission|AVCapture\w+|\bcapture\b|registration|dispatch_\w+|@synchronized|_lock\w*\(",
                       poll[:gate.start()])
    bare = re.findall(r"(?<!setting_on \? )camera_permission\(\)", poll)
    return [f"before the return: {name}" for name in early] + ["the permission asked while switching off"] * len(bare)


def presenter_problems(text):
    """Calls the presenter makes for the feature outside its one check. Everything behind duo_prepare needs its answer."""
    masked = probe_source.mask(text)
    calls = [found.start() for found in re.finditer(r"\bduo_prepare\(&", masked)]
    gate = "if (duo_up || atomic_load_explicit(&host_duo_dual_on, memory_order_relaxed))"
    opened = masked.find(gate)
    if opened < 0 or len(calls) != 1:
        return ["duo_prepare has no single check"]
    end = probe_source.block_end(masked, opened)
    return [] if opened < calls[0] < end else ["duo_prepare outside its check"]


def readers(texts):
    return sorted(name for name, text in texts.items() for _ in range(text.count(SETTING)))


def sources():
    names = [name for name in probe_source.tracked("port/*.c", "port/*.m", "source/*.c")
             if "/tests/" not in name and SETTING in (ROOT / name).read_text(errors="replace")]
    return {name: (ROOT / name).read_text(errors="replace") for name in names}


def test_the_host_does_nothing_with_the_setting_off():
    assert not poll_problems(probe_source.read(POLL))
    assert not presenter_problems(probe_source.read(PRESENTER))


def test_the_setting_has_one_reader_on_each_side():
    assert readers(sources()) == [POLL, DISPLAYS]
    # a frame's own reading, as the scene and the presented frame each had it
    text = probe_source.read(GAME).replace("halo_two_screens_on()", f"!halo_two_screens_off({SETTING}))")
    assert readers({GAME: text}) == [GAME, GAME]


@pytest.mark.parametrize("problems, path, before, after", [
    (poll_problems, POLL, "if (!setting_on && !up) return;", ""),
    (poll_problems, POLL, "setting_on ? camera_permission() : HOST_DUO_PERMISSION_RESTRICTED", "camera_permission()"),
    (presenter_problems, PRESENTER, "if (duo_up || atomic_load_explicit(&host_duo_dual_on, memory_order_relaxed))", ""),
])
def test_the_checks_catch(problems, path, before, after):
    assert problems(probe_source.mutated(probe_source.read(path), before, after))
