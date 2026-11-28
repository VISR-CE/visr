"""Portable durable ASTC store regression probe."""
import pathlib
import subprocess
import tempfile
import unittest

from probekit import cc

ROOT = pathlib.Path(__file__).resolve().parents[1]


class AstcStoreTests(unittest.TestCase):
    def test_crash_resume_and_pinned_views(self):
        if not cc.available():
            self.skipTest("A C compiler is required")
        with tempfile.TemporaryDirectory(prefix="astc-store-probe-") as temp:
            executable = pathlib.Path(temp) / "probe"
            cc.build([ROOT / "port/ios/tests/astc_store_probe.c", ROOT / "port/runtime/astc_store.c"],
                     output=executable, std="c11", defines=["_POSIX_C_SOURCE=200809L"], extra_warnings=True,
                     options=["-pthread"], port_stubs=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
