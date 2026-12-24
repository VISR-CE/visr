"""The death camera never looks up a player whose datum is gone.

The class: a handle to a player whose datum was deleted (tools/test_player_slot_reuse.py). With nobody else to watch,
`player_get_next_player_with_a_unit` kept the player the camera had; when he had left the game and another player had
his slot, the caller's `player_get` halted. The probe compiles the game's function over a player array that halts on
such a handle.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import harness  # noqa: E402
import save_test_source as probe_source  # noqa: E402

CASES = ["retaken", "gone", "dead", "next"]
CONTROLS = [("!player_try_and_get(next_player_index)", "FALSE", "retaken"),
            ("!player_try_and_get(next_player_index)", "FALSE", "gone")]


def function(path, name):
    return probe_source.function_in(harness.read(path), name, path)


def build(directory, fault=None):
    body = function("source/camera/dead_camera.c", "player_get_next_player_with_a_unit")
    if fault:
        body = harness.mutated(body, *fault)
    source = Path(directory) / "probe.c"
    source.write_text((ROOT / "port/ios/tests/dead_camera_stale_player_probe.c").read_text().replace(
        "/* PRODUCTION_FUNCTIONS */", body))
    executable = Path(directory) / "probe"
    probe_source.build([source], executable, relaxed=["unused-function"], compiler="clang")
    return executable


@pytest.fixture(scope="module")
def probe():
    with tempfile.TemporaryDirectory() as directory:
        yield build(directory)


@pytest.mark.parametrize("case", CASES)
def test_case(probe, case):
    result = subprocess.run([str(probe), case], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("before,after,case", CONTROLS)
def test_negative_control(before, after, case):
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run([str(build(directory, (before, after))), case], capture_output=True, text=True)
    assert result.returncode != 0, f"negative control escaped: {case} without {before!r}"


def test_the_caller_looks_up_only_what_the_search_returns():
    """`dead_camera_update` takes the next player's unit from the search's result, the handle the search has checked."""
    update = function("source/camera/dead_camera.c", "dead_camera_update")
    found = update.index("player_get_next_player_with_a_unit(")
    assert update.index("player_get(") > found
