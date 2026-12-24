"""The harness's warning flags, with whichever clang runs the probes ($CC): a global a probe only sets is allowed, and a
real mistake still stops the build."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import WARNING_FLAGS


@pytest.mark.parametrize("source, compiles", [
    ("static int calls; int main(void) { calls++; return 0; }", True),
    ("int main(void) { int set = 0; set = 1; return 0; }", False),
])
def test_the_harness_warnings(tmp_path, source, compiles):
    probe = tmp_path / "probe.c"
    probe.write_text(source)
    result = subprocess.run([os.environ.get("CC", "clang"), *WARNING_FLAGS, "-std=gnu99", "-fsyntax-only",
                             str(probe)], capture_output=True, text=True)
    assert (result.returncode == 0) == compiles, result.stderr
