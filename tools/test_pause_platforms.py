#!/usr/bin/env python3
"""Apple TV, Vision Pro and the Mac pause a local game when its player is taken away, once.

The class: a platform whose `host_ios_touch_pause` did nothing, so every request the gate granted (`host_auto_pause.h`,
`test_auto_pause.py`) pressed no Start there and the game played on behind Control Center, with the headset off or
with the window out of sight. The press is one shared latch (`host_auto_pause.c`) that the game reads beside player
one's pad, and every platform reports its frames to the one gate."""
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c_probe import run_probe  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOSTS = {"Apple TV and Vision Pro": "port/ios/host/host_tv.m", "Mac": "port/macos/host_macos_services.m"}


def masked(path):
    return probe_source.mask((ROOT / path).read_text())


class PausePlatformsTests(unittest.TestCase):
    def test_one_press_per_pause_and_the_game_reads_it(self):
        run_probe(self, ["port/ios/tests/auto_pause_start_probe.c", "port/ios/host/host_auto_pause.c"],
                  includes=("port/ios/host",))

    def test_every_platform_presses(self):
        """No platform's Start is a stub: without a touch pad of its own it is the shared press."""
        for platform, path in HOSTS.items():
            with self.subTest(platform=platform):
                body = probe_source.body(path, "host_ios_touch_pause")
                self.assertEqual(probe_source.called_names(body), ["host_auto_pause_press"])
        stubs = []
        for path in sorted((ROOT / "port").glob("**/host*.m")) + sorted((ROOT / "port").glob("**/host*.c")):
            if "/tests/" in path.as_posix():
                continue
            text = probe_source.mask(path.read_text())
            if re.search(r"int\s+host_ios_touch_pause\s*\(\s*void\s*\)\s*\{\s*return\s+0\s*;", text):
                stubs.append(path.name)
        self.assertEqual(stubs, [])

    def test_every_platform_reports_its_frames(self):
        """A platform without a second display still tells the gate what Start would do; a gate that never hears
        "in play" grants nothing."""
        for path in ("port/ios/host/host_external.m", "port/macos/host_macos_services.m"):
            text = masked(path)
            definitions = len(re.findall(r"^void\s+host_external_commit\s*\(\s*int\s+allow_pause\s*\)", text, re.M))
            feeds = len(re.findall(r"host_lifecycle_pause_frame\s*\(\s*allow_pause\s*\)", text))
            with self.subTest(path=path):
                self.assertGreaterEqual(definitions, 1)
                self.assertEqual(feeds, definitions, "every definition of host_external_commit feeds the gate")

    def test_a_replay_keeps_the_host_out(self):
        for platform, path in HOSTS.items():
            text = masked(path)
            definitions = len(re.findall(r"^void\s+host_touch_replay_active\s*\(\s*int\s+active\s*\)", text, re.M))
            with self.subTest(platform=platform):
                self.assertGreaterEqual(definitions, 1)
                self.assertEqual(text.count("host_auto_pause_replay(active)"), definitions)

    def test_the_game_reads_the_press_as_player_one(self):
        text = masked("port/linux/src/xinput_sdl.c")
        self.assertEqual(text.count("host_auto_pause_start()"), 1)
        use = text.index("host_auto_pause_start()")
        self.assertIn("XINPUT_GAMEPAD_START", text[use:use + 120])
        # inside the first player's Apple block: the nearest branch on the port above it is port 0's
        above = text[:use]
        self.assertNotIn("#endif", above[above.rindex("#ifdef HALO_IOS"):])
        self.assertEqual(re.findall(r"\bif \(port[^)]*\)", above)[-1], "if (port == 0)")
        # and the latch is released once per polled frame, where the pad latch is
        poll = probe_source.body("port/ios/host/host_sdl.c", "host_sdl_poll_event")
        self.assertIn("host_auto_pause_input_frame", probe_source.called_names(poll))

    def test_a_paused_layer_asks_once_through_the_gate(self):
        """Vision Pro with the headset off: the scene may stay active, so the paused layer asks too."""
        names = probe_source.called_names(probe_source.body("port/ios/host/host_theater.m", "layer_pause_tell"))
        self.assertIn("host_lifecycle_pause_request", names)

    def test_the_mac_asks_for_each_event_through_one_policy(self):
        text = masked("port/macos/host_macos_services.m")
        self.assertEqual(text.count("host_lifecycle_pause_request("), 1, "one request, behind the policy")
        pause_for = probe_source.body("port/macos/host_macos_services.m", "pause_for")
        self.assertIn("host_auto_pause_mac_wanted", probe_source.called_names(pause_for))
        install = probe_source.body("port/macos/host_macos_services.m", "pause_observers_install")
        for name in ("NSApplicationDidResignActiveNotification", "NSApplicationDidHideNotification",
                     "NSWindowDidMiniaturizeNotification", "NSWindowDidChangeOcclusionStateNotification",
                     "NSWorkspaceScreensDidSleepNotification", "NSWorkspaceWillSleepNotification"):
            self.assertEqual(len(re.findall(r"watch\(\w+, %s," % name, install)), 1, name)
        self.assertEqual(text.count("pause_observers_install();"), 1)
        # controller input must not arrive in the background unless the policy is told so
        self.assertIn("SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS", pause_for)


if __name__ == "__main__":
    unittest.main()
