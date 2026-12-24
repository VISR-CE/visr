"""The background hold follows the state of the game's scene: `host_lifecycle.m` and `host_main.m`'s scene lookup run
against a small stand-in for UIKit (`port/ios/tests/lifecycle_scene_uikit.h`), with a real game thread in the hold. A
foreground notification that names another scene, or none at all, must not leave the game frozen on screen, and
no other scene may wake it. The same with the game on the main thread, where the hold pumps the run loop itself, and
with the scene in the background, missing or unattached at launch. `game_thread_lifecycle_probe.c`
(tools/ios_test.py) covers the decision itself."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

import host_stubs
from c_probe import ROOT
from probekit import cc, source
from probe_timeouts import PROBE_RUN_SECONDS

MAIN = ROOT / "port/ios/host/host_main.m"
PROBE = ROOT / "port/ios/tests/lifecycle_scene_probe.m"
SCENES = ("scene_is_the_games", "host_scene_is_games", "host_game_scene_state")


@unittest.skipUnless(sys.platform == "darwin" and cc.available(apple=True), "macOS is required")
class LifecycleSceneTests(unittest.TestCase):
    def test_hold_follows_the_games_scene(self):
        with tempfile.TemporaryDirectory(prefix="lifecycle-scene-") as folder:
            folder = pathlib.Path(folder)
            (folder / "UIKit").mkdir()
            (folder / "UIKit/UIKit.h").write_text('#include "lifecycle_scene_uikit.h"\n')
            (folder / "lifecycle_scene_extract.inc").write_text(
                "\n\n".join(source.function(MAIN, name) for name in SCENES) + "\n")
            executable = folder / "probe"
            cc.build([PROBE], output=executable, apple=True, host_stubs=True, extra_warnings=True, sanitize=True,
                     includes=[folder, ROOT / "port/ios/tests", *(ROOT / include[2:] for include in host_stubs.INCLUDES)],
                     options=["-O1", "-fobjc-arc", "-fblocks", "-framework", "Foundation"])
            for thread in ([], ["main"]):
                for launch in ([], ["launch-background"], ["launch-missing"], ["launch-unattached"]):
                    with self.subTest(arguments=[*thread, *launch]):
                        subprocess.run([str(executable), *thread, *launch], check=True, timeout=PROBE_RUN_SECONDS)


if __name__ == "__main__":
    unittest.main()
