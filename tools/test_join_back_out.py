"""Joining an internet game, backing out while it connects and joining again, across the three layers that share it.

The class: one layer forgets what the next one needs. A back-out resets the network client, which tears its
connection down, and leaving the tunnel to the game's host reads the host's address from that connection; and a client
left "joining" refuses, or halts on, the next JOIN. The game's own functions run together here
(tools/harness/tests/join_back_out.c); tools/test_join_guard.py and tools/test_p2p_leave.py test each layer alone.
"""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, mutated, read  # noqa: E402
import save_test_source as probe_source  # noqa: E402

FIXTURE = ROOT / "tools/harness/tests/join_back_out.c"
P2P = "port/linux/src/p2p.c"
MANAGER = "source/networking/network_client_manager.c"
GLOBALS = "source/networking/network_game_globals.c"
MAIN = "source/main/main.c"
MENUS = "source/interface/ui_widget_event_handler_functions.c"
CONNECTION = "source/networking/network_connection.c"
HALT = 2
UNDER_TEST = (
    (P2P, ("elapsed", "network_long", "is_virtual_address", "find_peer_by_address", "join_under_way",
           "join_in_progress", "leave_peer", "p2p_leave_host")),
    (CONNECTION, ("network_connection_get_address",)),
    (MANAGER, ("network_game_client_leave_tunnel_host", "network_game_client_dispose", "network_game_client_join_refusal",
               "network_game_client_can_initiate_join", "network_game_client_initiate_join_game",
               "network_game_client_reset")),
    (MENUS, ("netgame_unjoin_player", "network_game_server_list_initialize", "ui_widget_port_browse",
            "ui_widget_port_join")),
    (GLOBALS, ("network_game_client_start_frame",)),
)
CASES = ("second-join", "back-out", "join-again", "join-another", "browse-again", "invite-under-way")
# the main loop's network step for a client, which alone runs the client (network_game_client_start_frame)
MAIN_FRAME = "if (connection==_game_connection_network_client)"
# a fault: (function, old, new), the case that must see it, its exit status
NEGATIVE_CONTROLS = {
    "host-not-left": (("netgame_unjoin_player", "network_game_client_leave_tunnel_host(client);", ""),
                      "back-out", CHECK_FAILED),
    "host-left-after-the-reset": (("network_game_client_leave_tunnel_host", "network_connection_get_address(client->connection, &address, NULL);",
                                   "network_connection_disconnect(client->connection); network_connection_get_address(client->connection, &address, NULL);"),
                                  "back-out", CHECK_FAILED),
    "no-reset": (("netgame_unjoin_player", "network_game_client_reset(client, TRUE);", ""), "join-again", CHECK_FAILED),
    "no-guard": (("ui_widget_port_join", "if (!network_game_client_can_initiate_join(global_network_game_client_get(), server))",
                  "if (0)"), "second-join", HALT),
    # (J1: a client kept with the mark of a local game is one the main loop no longer runs)
    "mark-cleared": (("netgame_unjoin_player", "network_game_client_reset(client, TRUE);",
                      "network_game_client_reset(client, TRUE); game_connection_set(0);"), "browse-again", CHECK_FAILED),
    "client-not-run": (("network_game_client_start_frame", "result = network_game_client_idle(global_network_game_client);",
                        "result = TRUE;"), "browse-again", CHECK_FAILED),
    "connection-kept": (("network_game_client_reset", "|| join_under_way ||", "||"), "join-again", CHECK_FAILED),
}


def main_frame():
    """MAIN_FRAME and the statement in braces after it"""
    text = read(MAIN)
    if text.count(MAIN_FRAME) != 1:
        raise LookupError(f"{MAIN}: {MAIN_FRAME!r} found {text.count(MAIN_FRAME)} times")
    start = text.index(MAIN_FRAME)
    return text[start:probe_source._closing(text, text.index("{", start))]


def build(work, fault=None):
    internal = read("port/linux/src/p2p_internal.h")
    source = read(P2P)
    (work / "config.inc").write_text("".join(
        f"#define {name} {constant(internal, name)}\n"
        for name in ("P2P_IDENTIFIER_SIZE", "P2P_TOKEN_SIZE", "P2P_MAXIMUM_PEERS"))
        + f"#define CODE_REACHED_KEEP_MILLISECONDS {constant(source, 'CODE_REACHED_KEEP_MILLISECONDS')}\n")
    # (not its folder on the include path: that holds the game's own C library headers)
    (work / "halo_network_join_guard.h").write_text(read("port/linux/include/halo_network_join_guard.h"))
    text = ""
    for path, names in UNDER_TEST:
        for name in names:
            code = probe_source.function_in(read(path), name, path)
            if fault and fault[0] == name:
                code = mutated(code, *fault[1:])
            text += code + "\n"
    (work / "under_test.inc").write_text(text, encoding="latin-1")
    (work / "main_frame.inc").write_text(main_frame(), encoding="latin-1")
    executable = work / "join_back_out"
    probe_source.build([FIXTURE], executable, compiler="clang",
                       includes=[ROOT / "tools/harness/include", work],
                       relaxed=["unused-function", "unused-variable", "unused-but-set-variable",
                                "incompatible-pointer-types"])   # (the menus see the client and the row untyped)
    return executable


def run(executable, case):
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=60)
    return result.returncode, (result.stdout + result.stderr).strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("join-back-out"))


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case):
    status, output = run(executable, case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, case, expected = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault), case)
    assert status == expected, f"the fault {control} gave {status} in '{case}': {output}"


def test_a_torn_down_connection_forgets_its_host():
    """what the fixture's fake disconnect stands for"""
    code = probe_source.function_in(read(CONNECTION), "network_connection_disconnect", CONNECTION)
    assert "connection->reliable_address_valid = FALSE;" in code
