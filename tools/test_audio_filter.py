"""audio.fast_filter: the fast resampling filter matches the reference within its bound, and mono is exact."""
import pathlib
import subprocess
import tempfile
import unittest

from probekit import cc

ROOT = pathlib.Path(__file__).resolve().parents[1]


class AudioFilterTests(unittest.TestCase):
    def test_fast_filter_matches_reference_within_bound(self):
        if not cc.available():
            self.skipTest("A C compiler is required")
        with tempfile.TemporaryDirectory(prefix="audio-filter-probe-") as temp:
            executable = pathlib.Path(temp) / "probe"
            for options, sanitize in (["-O2"], False), (["-O0"], True):
                cc.build([ROOT / "port/ios/tests/audio_filter_probe.c"], output=executable, std="c11",
                         extra_warnings=True, options=options, sanitize=sanitize,
                         includes=[ROOT / "port/linux/src"], port_stubs=True)
                subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
