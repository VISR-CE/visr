"""The distributed netcode's wire front end, compiled from the real sources and run under the sanitizers
(port/ios/tests/distributed_wire_probe.c): messages of every kind, well formed, cut short and changed, on a host and
on a client, with and without the checkpoint epoch, each in a block of exactly its size; and the buttons a player's
ticks bring, against a reference.

Limit: the kinds whose handlers are not compiled here (objects, actors, co-op, damage) have stand-in entry sizes and
handlers that read exactly their entries, so for them this checks the front end's arithmetic, not those handlers.

Two builds: the sources as they are, and one with every negative control's fault behind a switch the run turns on
(`--faults`), so a fault costs a run and not a build.

The fuzz run is a fixed seed and a fixed number of messages, a few seconds. A longer one:

    DISTRIBUTED_WIRE_FUZZ_MESSAGES=50000000 python3 -m pytest tools/test_distributed_wire.py -k fuzz
"""
import os
import subprocess
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "port/ios/tests/distributed_wire_probe.c"
DISTRIBUTED = "port/linux/game/network_distributed.c"
QUEUES = "source/game/player_queues_new.c"
AIM_ASSIST = "port/linux/game/network_aim_assist.c"

SEED = 20261224
DEFAULT_MESSAGES = 400000
MESSAGES = int(os.environ.get("DISTRIBUTED_WIRE_FUZZ_MESSAGES", DEFAULT_MESSAGES))
# (a longer run has longer: the default's time again for each of its count of messages)
RUN_SECONDS = PROBE_RUN_SECONDS * max(1, -(-MESSAGES // DEFAULT_MESSAGES))
CASES = ["ticks", "tick-range-host", "tick-range-client"]

# the real constants the probe is compiled with: name -> the file that sets it
CONSTANTS = {
    "DATAGRAM_MAXIMUM_SIZE": "source/networking/network_connection.h",
    "DISTRIBUTED_INPUT_HISTORY": "source/game/player_queues_new.h",
    "MAXIMUM_WEAPONS_PER_UNIT": "source/units/units.h",
    "MAXIMUM_NOTICE_LENGTH": DISTRIBUTED,
    "DISCORD_ID_SIZE": DISTRIBUTED,
    "DISCORD_NAME_SIZE": DISTRIBUTED,
    "MAXIMUM_ROUND_TRIP_TICKS": DISTRIBUTED,
}

STRUCTURES = {
    DISTRIBUTED: ("distributed_unit_state", "distributed_player_input", "distributed_relayed_action",
                  "distributed_pickup", "distributed_player_statistics", "distributed_statistics_message",
                  "distributed_player_ping", "distributed_client_identity", "distributed_structure_bsp"),
    AIM_ASSIST: ("aim_assist_policy_message",),
}
# (callees before their callers)
FUNCTIONS = {
    QUEUES: ("distributed_action_valid", "distributed_add_new_ticks", "update_client_handle_relayed_action",
             "update_server_handle_distributed_input"),
    AIM_ASSIST: ("network_aim_assist_handles_message", "network_aim_assist_handle_message"),
    DISTRIBUTED: ("network_distributed_wire_epoch_size", "distributed_vector_unpack", "distributed_scripted_poses",
                  "distributed_scripted_pose_valid", "distributed_take", "distributed_unit_state_read",
                  "distributed_relayed_action_read", "distributed_angle_unpack", "distributed_handle_predictions",
                  "distributed_handle_unit_states", "distributed_handle_inputs", "distributed_handle_actions",
                  "distributed_message_stale", "distributed_shield_policy_valid", "distributed_message_epoch_valid",
                  "distributed_strip_epoch", "distributed_batch_next", "distributed_message_input_player",
                  "network_distributed_input_player", "network_distributed_machine_takes_stamp",
                  "network_distributed_handle_message",
                  "distributed_handle_message_in_epoch", "network_distributed_handle_stream_message"),
}

# a bound of the real code and what it becomes while the run's fault is on: name -> (function, the bound, the bound
# with FAULT standing for "this fault is on", what must catch it: the fuzz run, or the tick cases)
FAULTS = {
    "batch-length-unbounded": ("distributed_batch_next", "length > size - *offset ||",
                               "(!FAULT && length > size - *offset) ||"),
    "entries-unbounded": ("distributed_handle_message_in_epoch",
                          "size < sizeof(header) + header.count * entry_size",
                          "size < sizeof(header) + (FAULT ? 1 : header.count) * entry_size"),
    "take-unbounded": ("distributed_take", "if (end - *cursor < size)", "if (!FAULT && end - *cursor < size)"),
    "epoch-short": ("distributed_strip_epoch", "size < header_size + epoch_size || ",
                    "(!FAULT && size < header_size + epoch_size) || "),
    "notice-unbounded": ("distributed_handle_message_in_epoch", "if (length > MAXIMUM_NOTICE_LENGTH - 1)",
                         "if (!FAULT && length > MAXIMUM_NOTICE_LENGTH - 1)"),
    "ping-player-unbounded": ("distributed_handle_message_in_epoch",
                              "if (ping.player_index < MAXIMUM_TRACKED_PLAYERS)",
                              "if (FAULT || ping.player_index < MAXIMUM_TRACKED_PLAYERS)"),
    "relayed-player-unbounded": ("update_client_handle_relayed_action",
                                 "player_index >= MAXIMUM_NUMBER_OF_PLAYERS || ",
                                 "(!FAULT && player_index >= MAXIMUM_NUMBER_OF_PLAYERS) || "),
    "input-player-short": ("distributed_message_input_player",
                           "size < sizeof(header) + sizeof(struct distributed_player_input)",
                           "size < sizeof(header) + (FAULT ? 0 : sizeof(struct distributed_player_input))"),
    # distributed_add_new_ticks keeps the ticks it takes within the words that came twice over: the count itself,
    # and the loop that reads them
    "tick-count": ("distributed_add_new_ticks",
                   "(unsigned long)tick - (unsigned long)*last < (unsigned long)count",
                   "(FAULT ? tick - *last < count : (unsigned long)tick - (unsigned long)*last < (unsigned long)count)"),
    "tick-words": ("distributed_add_new_ticks", "index < count && index < available",
                   "index < count && (FAULT || index < available)"),
    # a tick far behind the last refused like a late one: the ticks after a first one near the largest are all lost
    "tick-stuck": ("distributed_add_new_ticks",
                   "if ((unsigned long)*last - (unsigned long)tick < DISTRIBUTED_LATE_TICKS)",
                   "if (FAULT || (unsigned long)*last - (unsigned long)tick < DISTRIBUTED_LATE_TICKS)"),
}
FUZZ_CONTROLS = [name for name in FAULTS if not name.startswith("tick-")]


def generated(switched):
    """The includes the probe is compiled with: the real constants, then the real structures and functions; with
    `switched`, each of FAULTS' bounds behind its switch."""
    config = "".join(f"#define PROBE_FAULT_{name.upper().replace('-', '_')} {1 << bit}\n"
                     for bit, name in enumerate(FAULTS))
    config += "#define PROBE_FAULTS " + " ".join(
        f'{{ "{name}", PROBE_FAULT_{name.upper().replace("-", "_")} }},' for name in FAULTS) + "\n"
    config += "".join(f"#define {name} {probe_source.constant_in(probe_source.read(path), name)}\n"
                     for name, path in CONSTANTS.items())
    distributed = probe_source.read(DISTRIBUTED)
    header = probe_source.read("port/linux/game/network_distributed.h")
    players = probe_source.read("source/game/players.h")
    text = probe_source.enumeration_in(players, "NUMBER_OF_PLAYER_POWERUPS") + "\n"
    text += probe_source.enumeration_in(probe_source.read("source/units/units.h"), "NUMBER_OF_UNIT_GRENADE_TYPES") + "\n"
    text += probe_source.structure_in(players, "player_action") + ";\n"
    text += probe_source.region_in(header, "distributed-message-kinds-enum") + "\n"
    for name in ("distributed_message_header", "distributed_shield_policy_message", "distributed_vector"):
        text += probe_source.structure_in(header, name) + ";\n"
    for member in ("_distributed_unit_alive_bit", "_distributed_unit_camouflaged_bit",
                   "_distributed_unit_part_riding_bit", "NUMBER_OF_DISTRIBUTED_POSE_VECTORS",
                   "DISTRIBUTED_RELAYED_ACTION_MAXIMUM_SIZE"):
        text += probe_source.enumeration_in(distributed, member) + "\n"
    for path, names in STRUCTURES.items():
        for name in names:
            text += probe_source.structure_in(probe_source.read(path), name) + ";\n"
    text += '#include "distributed_wire_globals.inc"\n'
    for path, names in FUNCTIONS.items():
        source = probe_source.read(path)
        for name in names:
            code = probe_source.function_in(source, name)
            for fault, (function, before, after) in FAULTS.items():
                if switched and function == name:
                    switch = f"(probe_faults & PROBE_FAULT_{fault.upper().replace('-', '_')})"
                    code = probe_source.mutated(code, before, switch.join(after.split("FAULT")))
            if name == "network_distributed_handle_message":
                text += ("static void distributed_handle_message_in_epoch(long machine_index, word const *message, "
                         "word size, unsigned int epoch);\n")
            text += code + "\n"
    return config, text


_builds = {}


def build(tmp_path_factory, switched=False):
    """The probe, built once a session: the sources as they are, or with the faults behind their switches."""
    if switched not in _builds:
        work = tmp_path_factory.mktemp("distributed-wire")
        config, text = generated(switched)
        (work / "distributed_wire_config.inc").write_text(config)
        (work / "distributed_wire_under_test.inc").write_text(text)
        _builds[switched] = cc.build(
            [PROBE], output=work / "distributed_wire_probe", sanitize=True,
            relaxed=["unused-function", "unused-variable"],
            options=["-O1", "-g", "-fwrapv", "-iquote", work, "-iquote", ROOT / "port/ios/tests", "-iquote",
                     ROOT / "source", "-iquote", ROOT / "port/linux/include"])
    return _builds[switched]


def run(executable, *arguments, faults=()):
    """(status, the end of the output). A run with a fault on is meant to fail, and leaves the sanitizers' report
    without symbols: finding them takes a Mac minutes."""
    environment = dict(os.environ)
    command = [str(executable)]
    if faults:
        environment["ASAN_OPTIONS"] = environment["UBSAN_OPTIONS"] = "symbolize=0"
        command += ["--faults", ",".join(faults)]
    result = subprocess.run([*command, *arguments], capture_output=True, text=True, timeout=RUN_SECONDS,
                            env=environment)
    return result.returncode, (result.stdout + result.stderr).strip()[-2000:]


FUZZ = ("fuzz", str(SEED), str(MESSAGES))


def test_fuzz(tmp_path_factory):
    status, output = run(build(tmp_path_factory), *FUZZ)
    assert status == 0, output


@pytest.mark.parametrize("case", CASES)
def test_case(tmp_path_factory, case):
    status, output = run(build(tmp_path_factory), case)
    assert status == 0, output


def test_the_switched_build_is_the_same_with_no_fault_on(tmp_path_factory):
    plain, switched = (run(build(tmp_path_factory, kind), *FUZZ) for kind in (False, True))
    assert plain[0] == 0 and switched == plain, (plain, switched)
    for case in CASES:
        status, output = run(build(tmp_path_factory, True), case)
        assert status == 0, output


@pytest.mark.parametrize("control", FUZZ_CONTROLS)
def test_negative_control(tmp_path_factory, control):
    status, output = run(build(tmp_path_factory, True), *FUZZ, faults=(control,))
    assert status != 0, f"with a bound taken out ({control}) the fuzz run passed: the test cannot see it"


@pytest.mark.parametrize("case", CASES)
def test_tick_cases_fail_without_either_bound(tmp_path_factory, case):
    status, output = run(build(tmp_path_factory, True), case, faults=("tick-count", "tick-words"))
    assert status != 0, f"with the count of ticks unbounded '{case}' passed: the test cannot see it"


def test_a_wrong_first_tick_does_not_stop_the_player(tmp_path_factory):
    status, output = run(build(tmp_path_factory), "tick-recovers")
    assert status == 0, output
    status, output = run(build(tmp_path_factory, True), "tick-recovers", faults=("tick-stuck",))
    assert status != 0, "with every lower tick refused 'tick-recovers' passed: the test cannot see it"


@pytest.mark.parametrize("case", CASES)
def test_the_count_alone_holds(tmp_path_factory, case):
    status, output = run(build(tmp_path_factory, True), case, faults=("tick-words",))
    assert status == 0, output


@pytest.mark.parametrize("case", ["tick-range-host", "tick-range-client"])
def test_the_words_read_alone_stay_within_those_that_came(tmp_path_factory, case):
    status, output = run(build(tmp_path_factory, True), case, faults=("tick-count",))
    assert status == 0, output


def test_the_reference_sees_a_wrong_count(tmp_path_factory):
    status, output = run(build(tmp_path_factory, True), "ticks", faults=("tick-count",))
    assert status != 0, "with the count of ticks from a difference that wraps 'ticks' passed: the test cannot see it"
