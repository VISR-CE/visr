"""A player who left a game in progress holds his slot until his unit is gone, in network co-op as in a game type.

The class: a player's slot given to another while his datum is still in use. `network_game_player_slot_held` asked
for a game type, so in network co-op (no game engine) the host gave a quitter's slot away at once: another machine's
player replaced the datum before the quit time and the quitter's unit was never killed; the same controller's found
the datum in the way and was not made. The probe compiles the game's slot functions and adds players as the host does.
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

NETWORK = "source/networking/network_game_manager.c"
CASES = ["game-unit-alive", "game-unit-gone", "coop-unit-alive", "coop-rejoin", "coop-unit-gone", "full", "lobby", "between-games"]
CONTROLS = [("(!game_engine_running() && !network_coop_active())", "!game_engine_running()", "coop-unit-alive"),
            ("(!game_engine_running() && !network_coop_active())", "!game_engine_running()", "coop-rejoin"),
            ("(!game_engine_running() && !network_coop_active())", "FALSE", "lobby"),
            ("!network_game_server_playing(server)", "FALSE", "between-games"),
            ("return !network_game_player_slot_reusable(player);", "return TRUE;", "coop-unit-gone")]


def function(path, name):
    return probe_source.function_in(harness.read(path), name, path)


def build(directory, fault=None):
    body = "\n".join(function(NETWORK, name) for name in (
        "network_game_player_slot_reusable", "network_game_player_slot_held", "network_game_add_player",
        "network_game_has_free_player_slot"))
    if fault:
        body = harness.mutated(body, *fault)
    source = Path(directory) / "probe.c"
    source.write_text((ROOT / "port/ios/tests/coop_slot_hold_probe.c").read_text().replace("/* PRODUCTION_FUNCTIONS */", body))
    executable = Path(directory) / "probe"
    probe_source.build([source], executable, relaxed=["unused-function", "char-subscripts"], compiler="clang")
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
