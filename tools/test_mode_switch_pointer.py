"""The scripted pointer that only tells the menus which input is in use (tools/mac_run.py) must not act on a screen.

The class: a mode-switch input that lands on a target. A tap or a click is the A button on a screen with nothing under
it, and starts whatever is under it otherwise, so a capture showed the screen after the one it was asked for. The
gestures are played through the game's own pointer header at the window sizes the menus run in.
"""
import subprocess
from pathlib import Path

import mac_run
import pytest
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "host_menu_pointer.h"
/* usage: probe WIDTH HEIGHT HELD_MS KIND x0 y0 [x1 y1], the steps menu_script_play (host_sdl.c) makes of each kind */
int main(int argc, char **argv) {
    static struct host_menu_pointer m;
    float w = atof(argv[1]), h = atof(argv[2]);
    float x0 = atof(argv[5]) * w, y0 = atof(argv[6]) * h;
    host_menu_pointer_set_window(&m, w, h, w * 2, h * 2, 0);
    host_menu_pointer_set_menus(&m, 1);
    if (!strcmp(argv[4], "move")) host_menu_pointer_device_move(&m, x0, y0);
    else if (!strcmp(argv[4], "click")) host_menu_pointer_device_click(&m, 0, x0, y0);
    else {
        host_menu_pointer_touch_begin(&m, 1, x0, y0);
        m.down_ms -= strtoull(argv[3], 0, 10);
        if (!strcmp(argv[4], "drag")) {
            float x1 = atof(argv[7]) * w, y1 = atof(argv[8]) * h;
            for (int i = 1; i <= 8; i++)
                host_menu_pointer_touch_move(&m, 1, x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8);
        }
        host_menu_pointer_touch_end(&m, 1);
    }
    printf("%d %d %d %d %d %d\n", m.moved, m.touch, m.left_clicks, m.right_clicks, m.wheel_steps, m.back_swipes);
    return 0;
}
'''

# the smallest phone in landscape and in portrait, a phone, a small and a large tablet
WINDOWS = [(568, 320), (375, 667), (852, 393), (1133, 744), (1366, 1024)]


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pointer")
    source = folder / "probe.c"
    source.write_text(PROBE)
    cc.build([source], output=folder / "probe", std="c11", defines=["_DEFAULT_SOURCE"],
             includes=[ROOT / "port/ios/host", ROOT / "port/runtime/include"], port_stubs=True)

    def run(window, gesture, held=0):
        kind, *spot = gesture.split()
        command = [str(folder / "probe"), *map(str, window), str(held), kind, *spot]
        names = ("moved", "touch", "left", "right", "wheel", "back")
        return dict(zip(names, map(int, subprocess.run(command, check=True, capture_output=True, text=True).stdout.split())))
    return run


@pytest.mark.parametrize("window", WINDOWS)
@pytest.mark.parametrize("held", [0, 1000])  # a slow host draws the drag's frames over more than the hold time
def test_the_finger_is_seen_and_does_nothing(play, window, held):
    assert play(window, mac_run.FINGER_WITHOUT_ACTION, held) == {
        "moved": 1, "touch": 1, "left": 0, "right": 0, "wheel": 0, "back": 0}


@pytest.mark.parametrize("window", WINDOWS)
def test_the_mouse_is_seen_and_does_nothing(play, window):
    assert play(window, mac_run.MOUSE_WITHOUT_ACTION) == {
        "moved": 1, "touch": 0, "left": 0, "right": 0, "wheel": 0, "back": 0}


@pytest.mark.parametrize("gesture", ["tap 0.060 0.700", "click 0.060 0.700"])
def test_a_tap_or_click_at_an_empty_spot_acts(play, gesture):
    """the probe can tell: the gestures used before count as a press"""
    assert play(WINDOWS[2], gesture)["left"] == 1
