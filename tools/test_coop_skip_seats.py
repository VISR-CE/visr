"""A network co-op cutscene skip is offered only while every player seated is in the checkpoint the skip loads.

The class: game state restored against live session state it does not hold. The skip loads the save the mission
script made when the cutscene became skippable; a player who joined while the cutscene played is not in it, and the
load left him with a seat and no player: no unit and no respawn until he left and joined again. The probe compiles the
host's `host_count_skip_votes` with the checkpoint hook that notes the seats.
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

PROBE = "port/ios/tests/coop_skip_seats_probe.c"
SOURCE = "port/linux/game/network_coop.c"
FUNCTIONS = ["skip_vote_clear", "coop_seat_newer_than_checkpoint", "host_count_skip_votes",
             "network_coop_checkpoint_saved"]
CASES = ["everyone-saved", "joined-after-save", "joiner-left", "left-after-save", "slot-changed-hands",
         "second-controller-joined", "saved-again", "client-notes-nothing"]
SEAT_COPY = ("csmemcpy(checkpoint_seats[machine_index], machine_get_player_list(machine_index), "
             "sizeof(checkpoint_seats[machine_index]));")
CONTROLS = [("if (!coop_host())\n\t\treturn;\n", "", "client-notes-nothing"),
            ("if (skip_vote.offered && coop_seat_newer_than_checkpoint())", "if (FALSE)", "joined-after-save"),
            (SEAT_COPY, ";", "everyone-saved"),
            (SEAT_COPY, ";", "saved-again"),
            ("players[local_player_index] != checkpoint_seats[machine_index][local_player_index]",
             "checkpoint_seats[machine_index][local_player_index] == NONE", "slot-changed-hands"),
            ("local_player_index < MAXIMUM_LOCAL_PLAYERS", "local_player_index < 1", "second-controller-joined"),
            ("players[local_player_index] != NONE &&", "", "left-after-save")]


def build(directory, fault=None):
    text = harness.read(SOURCE)
    body = "\n".join(probe_source.function_in(text, name, SOURCE) for name in FUNCTIONS)
    if fault:
        body = harness.mutated(body, *fault)
    source = Path(directory) / "probe.c"
    source.write_text((ROOT / PROBE).read_text().replace("/* PRODUCTION_FUNCTIONS */", body))
    executable = Path(directory) / "probe"
    probe_source.build([source], executable, relaxed=["unused-function", "unused-variable"], compiler="clang")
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
    assert result.returncode == 1, f"negative control escaped: {case} without {before!r}: {result.stdout}"
