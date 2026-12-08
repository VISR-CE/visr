"""A scene target read back as BGRA8 (port/ios/host/scene_readback.h): a float scene's values above white read as
white and negative or non-finite values as 0, so the game's screenshots stay SDR with HDR light sources on."""
import pathlib
import subprocess
import tempfile
import unittest

from probekit import cc

ROOT = pathlib.Path(__file__).resolve().parents[1]


class SceneReadbackTests(unittest.TestCase):
    def test_float_values_read_back_inside_zero_to_one(self):
        if not cc.available():
            self.skipTest("A C compiler is required")
        with tempfile.TemporaryDirectory(prefix="scene-readback-probe-") as temp:
            executable = pathlib.Path(temp) / "probe"
            for options, sanitize in (["-O2"], False), (["-O0"], True):
                cc.build([ROOT / "port/ios/tests/scene_readback_probe.c"], output=executable, std="c11",
                         extra_warnings=True, options=options, sanitize=sanitize, includes=[ROOT / "port/ios/host"])
                subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
