"""Run the production menu pointer and layout probes without Apple frameworks."""

from pathlib import Path
import subprocess
from probekit import cc
from unittest import SkipTest

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("probe", ["menu_pointer_probe", "menu_gaze_probe", "portrait_rule_probe"])
def test_menu_pointer_mapping(probe, tmp_path):
    if not cc.available():
        raise SkipTest("A C compiler is required for the menu pointer probes")
    binary = tmp_path / probe
    cc.build([f"port/ios/tests/{probe}.c"], output=binary, extra_warnings=True, options=["-O2"], port_stubs=True,
             includes=["port/ios/host", "port/linux/src", "port/runtime/include"], cwd=ROOT)
    subprocess.run([str(binary)], check=True)
