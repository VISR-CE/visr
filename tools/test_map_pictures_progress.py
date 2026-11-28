"""Asset-free map import progress math, collected by ci_test.py."""
from pathlib import Path
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_map_pictures_progress(tmp_path):
    executable = tmp_path / "map-pictures-progress"
    cc.build([ROOT / "port/ios/tests/map_pictures_progress_probe.c"], output=executable, std="c99",
             extra_warnings=True, includes=[ROOT / "port/ios/host"], port_stubs=True)
    subprocess.run([str(executable)], check=True)
