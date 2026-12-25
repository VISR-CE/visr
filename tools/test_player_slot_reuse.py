"""A player's datum that goes takes every handle to it in the players' own tables with it.

The class: a handle to a player whose datum was deleted. A player who leaves a game in progress keeps his datum until
another player is given his slot (`network_game_spawn_player`), which deletes it. The objects forget him there
(tools/harness/tests/test_stale_player_damage.py); `players_globals->local_players` did not, so on a split screen
machine whose player had left, the next lookup through his entry halted in `datum_get`. The probe compiles the game's
own functions and runs join, leave, join over a four-slot game with data arrays that halt on such a handle.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

PLAYERS = "source/game/players.c"
NETWORK = "source/networking/network_game_manager.c"
CASES = ["remote-takes-slot", "first-leaves", "rejoin", "churn", "no-reuse"]
# (the fix's line, what it is without the fix, a case that then fails)
CONTROLS = [
    ("players_globals->local_players[local_player_index] = NONE;\n\t\t\tlocal_player_removed = TRUE;",
     "local_player_removed = TRUE;", "remote-takes-slot"),
    ("players_globals->local_players[local_player_index] = NONE;\n\t\t\tlocal_player_removed = TRUE;",
     "local_player_removed = TRUE;", "rejoin"),
    ("players_globals->local_player_count = local_player_count;", "(void)local_player_count;", "remote-takes-slot"),
    ("players_globals->local_player_count = local_player_count;", "(void)local_player_count;", "first-leaves"),
]


def production(fault=None):
    pieces = [probe_source.function(NETWORK, "network_game_player_slot_reusable"),
              probe_source.function(PLAYERS, "local_player_get_player_index"),
              probe_source.function(PLAYERS, "local_player_set_player_index"),
              probe_source.function(PLAYERS, "local_player_count"),
              probe_source.function(PLAYERS, "local_player_get_next"),
              probe_source.function(PLAYERS, "machine_add_player"),
              probe_source.function(PLAYERS, "machine_remove_player"),
              probe_source.function(PLAYERS, "player_delete"),
              probe_source.function(PLAYERS, "player_new"),
              probe_source.function(NETWORK, "network_game_player_give_way"),
              probe_source.function(NETWORK, "network_game_spawn_player")]
    body = "\n".join(pieces)
    if fault:
        body = probe_source.mutated(body, *fault)
    return body


def build(directory, fault=None):
    template = (ROOT / "port/ios/tests/player_slot_reuse_probe.c").read_text()
    template = template.replace("/* MAXIMUM_LOCAL_PLAYERS */", probe_source.constant("source/game/players.h", "MAXIMUM_LOCAL_PLAYERS"))
    source = Path(directory) / "probe.c"
    source.write_text(template.replace("/* PRODUCTION_FUNCTIONS */", production(fault)))
    executable = Path(directory) / "probe"
    cc.build([source], output=executable, std="gnu11", relaxed=["unused-function"])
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


def test_only_player_delete_deletes_a_player():
    """Every deletion of a player's datum goes through `player_delete`, the one place that retires its handles."""
    offenders = []
    for path in sorted([*ROOT.glob("source/**/*.c"), *ROOT.glob("port/linux/**/*.c")]):
        text = probe_source.mask(probe_source.read(path))
        for match in re.finditer(r"\b(?:datum_delete|data_delete_all)\(\s*player_data\b", text):
            if path.name != "players.c" or match.group(0).startswith("data_delete_all"):
                offenders.append(f"{path.relative_to(ROOT)}:{text.count(chr(10), 0, match.start()) + 1}")
    assert not offenders, offenders
    players = probe_source.mask(probe_source.read(PLAYERS))
    assert len(re.findall(r"\bdatum_delete\(\s*player_data\b", players)) == 1
    assert re.search(r"\bdatum_delete\(\s*player_data\b", probe_source.function(PLAYERS, "player_delete"))
