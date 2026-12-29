"""debug.savings_counters counts what it says: decal draws today and sorted, unchanged shadow casters, constant
snapshot copies and the registers a vertex program can read (port/linux/src/savings_counters.h)."""
import pathlib
import subprocess
import tempfile
import unittest

from probekit import cc

ROOT = pathlib.Path(__file__).resolve().parents[1]


class SavingsCountersTests(unittest.TestCase):
    def test_the_counts_match_plain_references(self):
        if not cc.available():
            self.skipTest("A C compiler is required")
        with tempfile.TemporaryDirectory(prefix="savings-counters-probe-") as temp:
            executable = pathlib.Path(temp) / "probe"
            cc.build([ROOT / "port/ios/tests/savings_counters_probe.c"], output=executable, std="c11",
                     extra_warnings=True, options=["-O1"])
            result = subprocess.run([str(executable)], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
