#!/usr/bin/env python3
"""A game in play pauses when its player is taken away from it, once.

The class: an event that takes the player away from a game in play (the scene stops being the active one for Control
Center, the app switcher, a call or the lock button; the display the game was on is unplugged) while the game plays
on. The host can only press Start, and two presses for one event open the pause menu and close it again, so every
such request goes through `host_auto_pause.h`: granted only when the game's last frame said a Start press would do as much as the caller needs
(open the pause menu, or open it and stop the game), and once per pause. `test_touch_pause.py` runs the path from a
granted request to the Start the game reads."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c_probe import run_probe  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOST = ROOT / "port/ios/host"


class AutoPauseTests(unittest.TestCase):
    def test_one_press_per_pause(self):
        run_probe(self, ["port/ios/tests/auto_pause_probe.c"], includes=("port/ios/host",))

    def test_every_host_pause_goes_through_the_gate(self):
        """Only the gate presses Start for the host (the player's own pause button is not the host's press); a direct
        press beside it could be the second one."""
        callers = []
        for path in sorted(HOST.glob("*.m")) + sorted(HOST.glob("*.c")):
            if "host_ios_touch_pause()" in probe_source.mask(path.read_text()):
                callers.append(path.name)
        self.assertEqual(sorted(callers), ["host_auto_pause.c", "host_touch.m"])
        touch = probe_source.mask((HOST / "host_touch.m").read_text())
        self.assertEqual(touch.count("host_ios_touch_pause()"), 1, "the player's button, and nothing else there")
        gate = probe_source.mask((HOST / "host_auto_pause.c").read_text())
        self.assertEqual(gate.count("host_ios_touch_pause()"), 1, "the gate's press (test_touch_pause.py runs it)")

    def test_what_the_game_reports(self):
        """The game's answer, run: nothing where Start would not open the pause menu (the scores of a finished
        multiplayer game take it as PICK GAME), the menu level in a network session, the stopping level locally."""
        function = "\n".join(probe_source.inline("port/linux/game/scene_class.c", name)
                             for name in ("halo_external_pause_port", "halo_external_pause_allowed"))
        program = """#include <assert.h>
#include "host_auto_pause.h"
enum { CONFIG_SCENE_GAMEPLAY = 7, _game_connection_local = 0, MAXIMUM_NUMBER_OF_LOCAL_PLAYERS = 4, NONE = -1 };
typedef unsigned char boolean;
static int clock_exists, in_progress, time_paused, widgets, start_ignored, scene, engine_allows, connection;
static int pads, players; /* fake: one bit per controller port */
static boolean input_has_gamepad(short port) { return pads >> port & 1; }
static boolean local_player_exists(long port) { return players >> port & 1; }
static int game_time_initialized(void) { return clock_exists; }
/* both halt the game without its clock (game_time.c) */
static int game_in_progress(void) { assert(clock_exists); return in_progress; }
static int game_time_get_paused(void) { assert(clock_exists); return time_paused; }
static int ui_widgets_active(void) { return widgets; }
static int ui_widget_port_pause_disabled(void) { return start_ignored; }
static int halo_scene_class(void) { return scene; }
static int game_engine_allow_pause(void) { return engine_allows; }
static int game_connection(void) { return connection; }
static void playing(void) {
    clock_exists = 1, in_progress = 1, time_paused = 0, widgets = 0, start_ignored = 0, scene = CONFIG_SCENE_GAMEPLAY;
    engine_allows = 1, connection = 0, pads = 1, players = 1;
}
__FUNCTION__
int main(void) {
    /* the controllers are read once while the game starts, before its clock exists */
    assert(halo_external_pause_allowed() == 0 && halo_external_pause_port() == NONE);
    playing(); assert(halo_external_pause_allowed() == HOST_AUTO_PAUSE_STOPS);
    playing(); connection = 2; assert(halo_external_pause_allowed() == HOST_AUTO_PAUSE_MENU);
    /* the scores of a finished game, local or on a network */
    playing(); engine_allows = 0; assert(halo_external_pause_allowed() == 0);
    playing(); engine_allows = 0; connection = 2; assert(halo_external_pause_allowed() == 0);
    playing(); in_progress = 0; assert(halo_external_pause_allowed() == 0);
    playing(); time_paused = 1; assert(halo_external_pause_allowed() == 0);
    playing(); widgets = 1; assert(halo_external_pause_allowed() == 0);
    /* the game drops a Start pressed now, so the host waits and asks on a later frame */
    playing(); start_ignored = 1; assert(halo_external_pause_allowed() == 0);
    /* whose Start: the first port with a controller and a local player, the game's own test */
    playing(); assert(halo_external_pause_port() == 0);
    playing(); pads = 6, players = 5; assert(halo_external_pause_port() == 2);
    assert(halo_external_pause_allowed() == HOST_AUTO_PAUSE_STOPS);
    playing(); pads = 2, players = 1; assert(halo_external_pause_port() == NONE);
    assert(halo_external_pause_allowed() == 0);
    playing(); in_progress = 0; assert(halo_external_pause_port() == NONE);
    playing(); scene = CONFIG_SCENE_GAMEPLAY + 1; assert(halo_external_pause_allowed() == 0);
    return 0;
}
""".replace("__FUNCTION__", function)
        with tempfile.TemporaryDirectory(prefix="auto-pause-") as temporary:
            probe = pathlib.Path(temporary) / "pause_allowed.c"
            probe.write_text(program)
            executable = pathlib.Path(temporary) / "pause_allowed"
            cc.build([probe], output=executable, includes=[HOST], extra_warnings=True)
            subprocess.run([str(executable)], check=True)

    def test_the_game_reports_each_frame(self):
        body = probe_source.body("port/ios/host/host_external.m", "host_external_commit", which="external_commit_threaded")
        self.assertEqual(probe_source.called_names(body)[0], "host_lifecycle_pause_frame",
                         "before either way of committing, so the answer is the frame's on both")


if __name__ == "__main__":
    unittest.main()
