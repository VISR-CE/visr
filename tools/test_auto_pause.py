#!/usr/bin/env python3
"""A game in play pauses when its player is taken away from it, once.

The class: an event that takes the player away from a game in play (the scene stops being the active one for Control
Center, the app switcher, a call or the lock button; the display the game was on is unplugged) while the game plays
on. The host can only press Start, and two presses for one event open the pause menu and close it again, so every
such request goes through `host_auto_pause.h`: granted only when the game's last frame said a Start press would do as much as the caller needs
(open the pause menu, or open it and stop the game), and once per pause. `test_touch_pause.py` runs the path from a
granted request to the Start the game reads."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c_probe import run_probe  # noqa: E402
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
        self.assertEqual(callers, ["host_lifecycle.m", "host_touch.m"])
        touch = probe_source.mask((HOST / "host_touch.m").read_text())
        self.assertEqual(touch.count("host_ios_touch_pause()"), 1, "the player's button, and nothing else there")
        lifecycle = probe_source.mask((HOST / "host_lifecycle.m").read_text())
        self.assertEqual(lifecycle.count("host_ios_touch_pause()"), 1, "the gate's press (test_touch_pause.py runs it)")

    def test_the_game_reports_each_frame(self):
        body = probe_source.body("port/ios/host/host_external.m", "host_external_commit", which="external_commit_threaded")
        self.assertEqual(probe_source.called_names(body)[0], "host_lifecycle_pause_frame",
                         "before either way of committing, so the answer is the frame's on both")


if __name__ == "__main__":
    unittest.main()
