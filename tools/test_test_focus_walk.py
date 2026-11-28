"""debug.test_input focus:LABEL walks land on a row of the list and fail on a label it does not have."""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_focus_walk_probe():
    with tempfile.TemporaryDirectory() as directory:
        executable = Path(directory) / 'focus-walk-probe'
        cc.build([ROOT / 'port/ios/tests/test_focus_walk_probe.c'], output=executable, std='c11', extra_warnings=True,
                 port_stubs=True)
        subprocess.run([str(executable)], check=True)
