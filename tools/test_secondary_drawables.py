"""The secondary-drawable worker the Duo outer display shares with the external companion (`gpu_metal.m`), run with
fake layers and drawables: a consumed drawable is replaced at once, and a disconnect or a new layer fences an
in-flight `nextDrawable`."""
from __future__ import annotations

from pathlib import Path
import subprocess

import pytest
from probekit import cc
from probekit import source
from probe_timeouts import PROBE_RUN_SECONDS

ROOT = Path(__file__).resolve().parents[1]


def test_secondary_drawable_worker(tmp_path):
    if not cc.available(apple=True):
        pytest.skip("no Apple compiler")
    (tmp_path / "secondary_drawable_worker.h").write_text(
        source.region(ROOT / "port/ios/host/gpu_metal.m", "secondary-drawables"))
    program = tmp_path / "secondary_drawable_probe"
    cc.build([ROOT / "port/ios/tests/secondary_drawable_probe.m"], output=program, apple=True, sanitize=True,
             includes=[tmp_path, ROOT / "port/linux/src", ROOT / "port/ios/tests"],
             options=["-fobjc-arc", "-fblocks", "-framework", "Foundation", "-framework", "QuartzCore",
                      "-framework", "Metal"])
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "secondary drawable worker: passed" in result.stdout
