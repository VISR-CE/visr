#!/usr/bin/env python3
"""Apple TV, Vision Pro and the Mac pause a local game when its player is taken away, once.

The class: a platform whose `host_ios_touch_pause` did nothing, so every request the gate granted (`host_auto_pause.h`,
`test_auto_pause.py`) pressed no Start there and the game played on behind Control Center, with the headset off or
with the window out of sight. The press is one shared latch (`host_auto_pause.c`) that the game reads beside player
one's pad, and every platform reports its frames to the one gate."""
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c_probe import run_probe  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOSTS = {"Apple TV and Vision Pro": "port/ios/host/host_tv.m", "Mac": "port/macos/host_macos_services.m"}


def masked(path):
    return probe_source.mask((ROOT / path).read_text())


def every(path, name):
    """Each definition of `name` in the file (#if variants included), comments masked; at least one."""
    text = probe_source.mask(probe_source.read(ROOT / path), strings=False)
    found = [text[item[1]:item[3]] for item in probe_source.definitions(text, path) if item[0] == name]
    assert found, f"{name} is not defined in {path}"
    return found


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

    def test_every_platform_reports_its_frames(self):
        """A platform without a second display still tells the gate what Start would do; a gate that never hears
        "in play" grants nothing."""
        for path in ("port/ios/host/host_external.m", "port/macos/host_macos_services.m"):
            with self.subTest(path=path):
                for text in every(path, "host_external_commit"):
                    self.assertIn("host_lifecycle_pause_frame(allow_pause)", text,
                                  "every definition of host_external_commit feeds the gate")

    def test_a_replay_keeps_the_host_out(self):
        for platform, path in HOSTS.items():
            with self.subTest(platform=platform):
                for text in every(path, "host_touch_replay_active"):
                    self.assertIn("host_auto_pause_replay(active)", text)

    def test_the_game_reads_the_press_for_the_player_who_can_pause(self):
        """The read, run: the press lands on the port the game names and nowhere else, keeps the buttons the
        controller holds, is read after the host was told what Start would do now, and falls to the first port when
        no port can pause (so a press granted earlier is still read and dropped)."""
        path = "port/linux/src/xinput_sdl.c"
        program = """#include <assert.h>
enum { XINPUT_GAMEPAD_START = 0x10, HELD = 0x4001 };
typedef struct { unsigned short wButtons; } XINPUT_GAMEPAD;
static int pause_port, allowed, pressed, told = -1; /* fake: the game's answers and the host's latch */
int halo_external_pause_allowed(void) { return allowed; }
short halo_external_pause_port(void) { return (short)pause_port; }
void host_auto_pause_start_does(int allow_pause) { told = allow_pause; } /* fake: what the host was told */
int host_auto_pause_start(void) { int was = pressed; pressed = 0; return was; } /* fake: the latch this test sets */
__FUNCTION__
__TELL__
static unsigned short read_port(int port) {
    XINPUT_GAMEPAD pad = { HELD };
    host_pause_start_does();
    host_pause_start(port, &pad);
    return pad.wButtons;
}
int main(void) {
    pause_port = 0, allowed = 2, pressed = 1;
    assert(read_port(1) == HELD && pressed);
    assert(read_port(0) == (HELD | XINPUT_GAMEPAD_START) && told == 2 && !pressed);
    assert(read_port(0) == HELD);
    pause_port = 2, pressed = 1;
    assert(read_port(0) == HELD && pressed);
    assert(read_port(2) == (HELD | XINPUT_GAMEPAD_START));
    pause_port = -1, allowed = 0, pressed = 1, told = -1;
    assert(read_port(1) == HELD && pressed);
    read_port(0);
    assert(told == 0 && !pressed);
    return 0;
}
""".replace("__FUNCTION__", probe_source.function(path, "host_pause_start")).replace(
            "__TELL__", probe_source.function(path, "host_pause_start_does"))
        with tempfile.TemporaryDirectory(prefix="pause-read-") as temporary:
            probe = pathlib.Path(temporary) / "pause_read.c"
            probe.write_text(program)
            executable = pathlib.Path(temporary) / "pause_read"
            cc.build([probe], output=executable, extra_warnings=True)
            subprocess.run([str(executable)], check=True)
        # every port's read ends in it, scripted and replayed input included
        update = probe_source.body(path, "XInputGetState")
        self.assertIn("host_pause_start", probe_source.called_names(update))
        # the host is told what Start would do before any pad is read: a host's pad reads its own press there
        self.assertTrue(probe_source.calls_in_order(update, "host_pause_start_does", "sdl_gamepads", "host_pause_start"))
        # and the latch is released once per polled frame, where the pad latch is
        poll = probe_source.body("port/ios/host/host_sdl.c", "host_sdl_poll_event")
        self.assertIn("host_auto_pause_input_frame", probe_source.called_names(poll))

    def test_a_paused_layer_asks_once_through_the_gate(self):
        """Vision Pro with the headset off: the scene may stay active, so the paused layer asks too."""
        names = probe_source.called_names(probe_source.body("port/ios/host/host_theater.m", "layer_pause_tell"))
        self.assertIn("host_lifecycle_pause_away", names)

    def test_an_absence_is_told_and_taken_back(self):
        """A refused pause is kept while the player is away (host_auto_pause.h), so whoever says "away"
        also says "back": an absence that is never taken back pauses a player who has returned."""
        for path, away, reason in (
                ("port/ios/host/host_lifecycle.m", r"host_lifecycle_scene_inactive\(", "HOST_AUTO_PAUSE_AWAY_APP"),
                ("port/ios/host/host_theater.m", r"host_lifecycle_pause_away\(\s*HOST_AUTO_PAUSE_AWAY_LAYER\s*\)",
                 "HOST_AUTO_PAUSE_AWAY_LAYER")):
            text = masked(path)
            self.assertEqual(len(re.findall(away, text)), 1, path)
            self.assertEqual(len(re.findall(r"host_lifecycle_pause_back\(\s*%s\s*\)" % reason, text)), 1, path)
            # the one-time request forgets a refusal: only a cause with no "back" (a display going) uses it
            self.assertNotIn("host_lifecycle_pause_request(", text, path)

    def test_a_window_put_away_is_not_the_player_leaving(self):
        """Vision Pro closes the game's window scene to open VR. The scene's deactivation goes through the one
        call that knows the window was put away, and putting it away takes back an absence already told
        (both orders are played in auto_pause_start_probe.c)."""
        self.assertIn("host_theater_window_parked", probe_source.called_names(masked("port/ios/host/host_lifecycle.m")))
        park = probe_source.body("port/ios/host/host_theater.m", "window_park")
        self.assertIn("host_lifecycle_scene_inactive", probe_source.called_names(park))
        # also when the window is still away from the last time: before the return that then puts nothing away
        self.assertLess(park.index("host_lifecycle_scene_inactive(1)"), park.index("if (parked_window"))

    def test_a_scene_that_goes_takes_its_absence_back(self):
        """A scene destroyed while the player is away is never active again, and the scene that replaces it
        is another object: the absence is taken back when the scene disconnects, in the same loop that takes
        it back when the scene is active (one "back" in the file, the test above)."""
        text = masked("port/ios/host/host_lifecycle.m")
        loop = text[text.index("UISceneDidDisconnectNotification"):]
        self.assertIn("UISceneDidActivateNotification", text[:text.index("UISceneDidDisconnectNotification")][-80:])
        self.assertIn("host_lifecycle_pause_back", probe_source.called_names(loop[:loop.index("}];")]))

    def test_a_layer_that_closes_takes_its_absence_back(self):
        """A layer that pauses and is then invalidated never runs another frame, so the branch that closes the
        space says the player is back as well as the running frame does."""
        for func in ("host_theater_active", "host_theater_frame_begin"):
            self.assertIn("layer_pause_over",
                          probe_source.called_names(probe_source.body("port/ios/host/host_theater.m", func)), func)
        self.assertIn("host_lifecycle_pause_back",
                      probe_source.called_names(probe_source.body("port/ios/host/host_theater.m", "layer_pause_over")))

if __name__ == "__main__":
    unittest.main()
