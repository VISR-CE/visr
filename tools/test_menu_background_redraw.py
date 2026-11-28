"""The background redraw must leave unsupported sources unchanged."""
import pathlib
import subprocess
import tempfile

from probekit import cc

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_background_redraw_guard():
    assert cc.available()
    with tempfile.TemporaryDirectory() as directory:
        executable = pathlib.Path(directory) / "background-probe"
        cc.build([ROOT / "port/ios/tests/menu_background_redraw_probe.c",
                  ROOT / "port/ios/host/menu_background_redraw.c"], output=executable, std="c11",
                 includes=[ROOT / "port/ios/host"], extra_warnings=True, port_stubs=True)
        subprocess.run([str(executable)], check=True)
