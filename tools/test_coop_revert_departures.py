"""A player who left a network co-op game stays gone when the host loads a game state saved before he left.

The class: game state restored against live session state it does not hold. A revert brings back `player_data` as
saved, while the machines' seats are of now: the player who left returned with a living unit, no machine and no quit
time, a Chief nobody controls who held his slot (`network_game_player_slot_held`) for the rest of the game. The probe
compiles the host's `coop_reconcile_departures` with the game's own quit and slot hold, and loads a state three
players were saved in.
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

PROBE = "port/ios/tests/coop_revert_departures_probe.c"
FUNCTIONS = [("source/networking/network_game_manager.c", "network_game_player_slot_reusable"),
             ("source/networking/network_game_manager.c", "network_game_player_slot_held"),
             ("source/game/game.c", "remove_quitting_players_from_game"),
             ("port/linux/game/network_coop.c", "coop_seats_of_slot"),
             ("port/linux/game/network_coop.c", "coop_reconcile_departures")]
CASES = ["nobody-left", "one-left", "second-controller-left", "seat-of-another-datum", "already-quit", "no-seats"]
CONTROLS = [("player->quit_out_of_game_time = game_time_get();", "", "one-left"),
            ("\tremove_quitting_players_from_game();\n}", "}", "one-left"),
            ("!coop_seats_of_slot(DATUM_INDEX_TO_ABSOLUTE_INDEX(iterator.datum_index))", "FALSE", "second-controller-left"),
            ("!coop_seats_of_slot(DATUM_INDEX_TO_ABSOLUTE_INDEX(iterator.datum_index))", "TRUE", "nobody-left"),
            ("local_player_index < MAXIMUM_LOCAL_PLAYERS", "local_player_index < 1", "second-controller-left"),
            ("DATUM_INDEX_TO_ABSOLUTE_INDEX(players[local_player_index]) == slot", "FALSE", "seat-of-another-datum"),
            ("if (!player->quit_out_of_game &&", "if (", "already-quit"),
            ("if (!coop_seats_of_slot(NONE))", "if (FALSE)", "no-seats")]


def build(directory, fault=None):
    body = "\n".join(probe_source.function_in(harness.read(path), name, path) for path, name in FUNCTIONS)
    if fault:
        body = harness.mutated(body, *fault)
    source = Path(directory) / "probe.c"
    source.write_text((ROOT / PROBE).read_text().replace("/* PRODUCTION_FUNCTIONS */", body))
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


def test_the_host_reconciles_on_every_revert():
    """The revert's own call: without it the probe above proves a function nothing runs."""
    body = probe_source.function_in(harness.read("port/linux/game/network_coop.c"), "network_coop_reverted",
                                    "port/linux/game/network_coop.c")
    assert body.index("coop_reconcile_departures();") < body.index("network_objects_coop_reverted();")
