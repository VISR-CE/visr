"""Unknown difficulty frames must preserve the existing upscale."""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_difficulty_source_guards():
    with tempfile.TemporaryDirectory() as directory:
        executable = Path(directory) / 'difficulty-probe'
        cc.build([ROOT / 'port/ios/tests/menu_difficulty_probe.c', ROOT / 'port/ios/host/menu_difficulty.c'],
                 output=executable, std='c11', extra_warnings=True, includes=[ROOT / 'port/ios/host'],
                 port_stubs=True)
        subprocess.run([str(executable)], check=True)
