"""A host tells its client machines apart by more than their address.

The class: a table keyed by a machine's address alone. Players behind one router share an address, so the second to
join dropped the first, and the datagrams of both were the first's. The probe compiles the host's own admission,
datagram lookup and datagram addressing; each negative control puts one piece of the old rule back.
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

SERVER = "source/networking/network_server_manager.c"
HANDLER = "source/networking/network_server_message_handler.c"
DISTRIBUTED = "port/linux/game/network_distributed.c"
CASES = ["two-behind-a-router", "one-each", "joins-again", "one-sided-hardware-id", "one-name", "back-at-once",
         "unknown-port", "port-changes", "inputs-not-taken", "foreign-first-claim", "limit", "kept-out", "input-player"]
FUNCTIONS = [
    (DISTRIBUTED, "distributed_strip_epoch"),
    (DISTRIBUTED, "distributed_batch_next"),
    (DISTRIBUTED, "distributed_message_input_player"),
    (DISTRIBUTED, "network_distributed_input_player"),
    (DISTRIBUTED, "network_distributed_machine_takes_stamp"),
    (SERVER, "network_game_server_set_machine_identity"),
    (SERVER, "network_game_server_client_machine_is_loaded"),
    (SERVER, "network_game_server_machines_have_one_name"),
    (SERVER, "network_game_server_machine_was_replaced"),
    (SERVER, "network_game_server_machine_joins_again"),
    (SERVER, "network_game_server_client_machine_joined_from"),
    (SERVER, "network_game_server_address_is_full"),
    (SERVER, "network_game_server_accept_client_machine_into_game"),
    (SERVER, "network_game_server_client_machine_datagram_port"),
    (SERVER, "network_game_server_get_client_machine_at_address"),
    (SERVER, "network_game_server_client_machine_datagram_address"),
    (SERVER, "network_game_server_note_datagram_player"),
    (SERVER, "network_game_server_get_datagram_machine"),
    (SERVER, "network_game_server_unmatched_update_heard"),
]
# (the line, what it is without the fix, a case that then fails)
CONTROLS = [
    ("ports[other_index].namesake_joined = TRUE;", "ports[other_index].namesake_joined = FALSE;", "back-at-once"),
    ("last_heard_time - joined_time) <", "last_heard_time - joined_time) + 9999 >", "back-at-once"),
    ("			!network_game_server_client_machine_ports[index].port)", "			index < 0)", "unknown-port"),
    ("if (server->state == _network_game_server_state_ingame &&", "if (server->state == NONE &&", "one-name"),
    ("last_heard_time <\n", "last_heard_time >=\n", "one-name"),
    ("		!ustrcmp(", "		99999 != ustrcmp(", "two-behind-a-router"),
    ("return !csstrcmp(hardware_id, joining_hardware_id);", "return FALSE;", "joins-again"),
    ("return count == 1 ? only_machine : NULL;", "return count >= 1 ? only_machine : NULL;", "two-behind-a-router"),
    ("ports[machine_index].port;\n}", "ports[machine_index].port * 0;\n}", "two-behind-a-router"),
    ("count >= MAXIMUM_MACHINES_PER_ADDRESS;", "count < 0;", "limit"),
    ("ports[port_machine_index].port = 0;", "ports[port_machine_index].port += 0;", "port-changes"),
    # (a port that is still in use moves, or is taken)
    ("if ((network_game_server_client_machine_ports[player_machine_index].port &&", "if ((0 &&", "port-changes"),
    ("(port_machine_index != NONE &&", "(0 &&", "port-changes"),
    # (a machine alone at its address is sent to the port it was heard from)
    ("if (!network_game_server_client_machine_ports[machine_index].shared_address ||", "if (", "one-each"),
    # (a port is learned from an input the host would not take)
    ("!network_distributed_machine_takes_stamp(player_machine_index, game_time, FALSE)", "game_time < 0",
     "inputs-not-taken"),
    ("!distributed_message_epoch_valid(NONE, &header, epoch, size)",
     "!distributed_message_epoch_valid(NONE, &header, epoch, size) && !epoch", "inputs-not-taken"),
    ("!network_game_server_client_machine_is_loaded(server, &server->client_machines[player_machine_index]) ||", "",
     "inputs-not-taken"),
    ("!network_game_server_hardware_ids[machine_index][0] && !network_game_server_hardware_ids[other_index][0] &&",
     "", "back-at-once"),
]


def build(directory, fault=None):
    body = "\n".join(probe_source.function(path, name) for path, name in FUNCTIONS)
    if fault:
        body = probe_source.mutated(body, *fault)
    template = (ROOT / "port/ios/tests/host_admission_probe.c").read_text()
    template = template.replace("/* NETWORK_GAME_CLIENT_PORT */", probe_source.constant(
        "source/networking/network_game_protocol.h", "NETWORK_GAME_CLIENT_PORT"))
    template = template.replace("/* PRODUCTION_LIMITS */", probe_source.enumeration(SERVER, "MAXIMUM_MACHINES_PER_ADDRESS"))
    source = Path(directory) / "probe.c"
    source.write_text(template.replace("/* PRODUCTION_FUNCTIONS */", body))
    executable = Path(directory) / "probe"
    cc.build([source], output=executable, sanitize=True,
             options=["-fms-extensions", "-idirafter", str(ROOT / "port/linux/include")])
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


def test_no_datagram_goes_by_address_alone():
    """The host sends a joined machine's datagrams where the table says, and looks a datagram up by its whole address."""
    send = "network_distributed_server_send_to_machine"
    assert probe_source.reach_contains(HANDLER, send, "network_game_server_client_machine_datagram_address(")
    assert not probe_source.reach_contains(HANDLER, send, "NETWORK_GAME_CLIENT_PORT")
    assert probe_source.reach_contains(SERVER, "network_game_server_client_machine_timed_out",
                                       "network_game_server_machine_was_replaced(")
    assert probe_source.reach_contains(HANDLER, "network_game_server_handle_datagram",
                                       "network_game_server_unmatched_update_heard(")
    handler = probe_source.mask(probe_source.read(HANDLER))
    lookups = re.findall(r"get_client_machine_at_address\(([^;]*?)\);", handler)
    assert lookups and all(re.sub(r"\s", "", arguments) == "server,source_address" for arguments in lookups)
