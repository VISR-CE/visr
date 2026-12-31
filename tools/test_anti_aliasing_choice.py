"""`display.anti_aliasing` runs as asked for or as the nearest thing the GPU has, on every GPU family.

The bug class: a stored graphics setting the GPU cannot run turned the effect off, and the reports still named the
setting. `port/ios/tests/anti_aliasing_choice_probe.c` runs the renderer's own functions with each family's answer from
the Metal gate.
"""
import pathlib
import subprocess
import tomllib

import pytest

from probekit import cc, source

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEVICE = "port/linux/src/d3d8_device.c"
FUNCTIONS = ("anti_aliasing_read", "anti_aliasing_chosen", "anti_aliasing_fallback_changed", "anti_aliasing_prepare",
             "halo_anti_aliasing_effective")


def test_every_family_antialiases_when_asked_to(tmp_path):
    if not cc.available():
        pytest.skip("A C compiler is required")
    (tmp_path / "anti_aliasing_functions.inc").write_text(
        "\n\n".join(source.function(DEVICE, name) for name in FUNCTIONS) + "\n")
    binary = tmp_path / "probe"
    cc.build([ROOT / "port/ios/tests/anti_aliasing_choice_probe.c"], output=binary, std="c11", extra_warnings=True,
             includes=[tmp_path, ROOT / "port/ios/host", ROOT / "port/linux/src"], options=["-O1"])
    stereo = [tomllib.loads(path.read_text())["display"]["anti_aliasing"]
              for path in sorted((ROOT / "profiles").glob("vision-pro*.toml"))]
    assert "smaa" in stereo
    result = subprocess.run([str(binary), *stereo], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_a_device_measured_too_slow_for_a_pass_says_so_in_its_profile():
    """A comment is not a value: only a profile that gives "off" keeps the fallback off."""
    profile = tomllib.loads((ROOT / "profiles/apple-tv-hd.toml").read_text())
    assert profile["display"]["anti_aliasing"] == "off"
