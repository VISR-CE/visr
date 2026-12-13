"""debug.test_input zoom: keeps its presses where they were and swings the right stick only once they are done."""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_input_zoom_probe():
    with tempfile.TemporaryDirectory() as directory:
        executable = Path(directory) / 'input-zoom-probe'
        cc.build([ROOT / 'port/ios/tests/test_input_zoom_probe.c'], output=executable, std='c11', extra_warnings=True,
                 port_stubs=True)
        subprocess.run([str(executable)], check=True)
