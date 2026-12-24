"""Leaving an internet game closes the tunnel to its host.

The class: after the player leaves an internet game (the client's game is disposed, or the main menu comes back),
no tunnel peer remains for that game's host, so SYSTEM LINK lists no tunnel-address game unless an internet join is
still under way. `p2p_leave_host`, `p2p_leave_games` and the helpers they use are taken from `port/linux/src/p2p.c`
and compiled against a fake peer table (tools/harness/tests/p2p_leave.c); text probes pin the two callers.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, function, mutated, read  # noqa: E402
import save_test_source as probe_source  # noqa: E402

PROBE_RUN_SECONDS = 60

FIXTURE = ROOT / "tools/harness/tests/p2p_leave.c"
P2P = "port/linux/src/p2p.c"
FUNCTIONS = ("elapsed", "network_long", "is_virtual_address", "find_peer_by_address", "update_rejoin_kept",
             "join_under_way", "join_in_progress",
             "leave_peer", "p2p_leave_host", "p2p_leave_games", "p2p_broadcast_targets")
CASES = ("leave-host", "leave-games", "join-kept", "code-reached")

# a fault in p2p.c each case must see: (old, new), function, case
NEGATIVE_CONTROLS = {
    "no-leave": (("\t\tleave_peer(peer);\n\t\tleft = 1;", "\t\tleft = 1;"), "p2p_leave_host", "leave-host"),
    "games-not-left": (("\t\tleave_peer(peer);\n\t\tleft++;", "\t\tleft++;"), "p2p_leave_games", "leave-games"),
    "joiners-left": (("if (!peer->used || !peer->is_host || join_in_progress(peer))",
                      "if (!peer->used || join_in_progress(peer))"), "p2p_leave_games", "leave-games"),
    "join-not-kept": (("return p2p.code_looking || p2p.join_requested || p2p.joining || p2p.rejoin_kept || found;",
                       "return 0;"), "join_under_way", "join-kept"),
    "rejoin-never-lapses": (("\t\tp2p.rejoin_kept = 0;", "\t\t;"), "update_rejoin_kept", "join-kept"),
    "reached-window-not-kept": (("p2p.code_join_status == P2P_CODE_FOUND && !elapsed(p2p.code_found_time, CODE_REACHED_KEEP_MILLISECONDS)",
                                 "0"), "join_under_way", "code-reached"),
    "reached-window-never-ends": (("!elapsed(p2p.code_found_time, CODE_REACHED_KEEP_MILLISECONDS)", "1"),
                                  "join_under_way", "code-reached"),
}


def generated(fault=None, faulty_function=None):
    internal = read("port/linux/src/p2p_internal.h")
    source = read(P2P)
    config = "".join(f"#define {name} {constant(internal, name)}\n"
                     for name in ("P2P_IDENTIFIER_SIZE", "P2P_TOKEN_SIZE", "P2P_MAXIMUM_PEERS"))
    # the rejoin's hold comes from the one constant network_away.c's wait also comes from
    config += f'#include "{ROOT / "port/linux/src/p2p_away.h"}"\n'
    config += "#define REJOIN_KEEP_MILLISECONDS P2P_REJOIN_KEEP_MILLISECONDS\n"
    config += f"#define CODE_REACHED_KEEP_MILLISECONDS {constant(source, 'CODE_REACHED_KEEP_MILLISECONDS')}\n"
    # (any port: the fake proxies answer only this one)
    config += "#define GAME_PORT 2302\n"
    text = ""
    for name in FUNCTIONS:
        code = function(source, name)
        if fault and name == faulty_function:
            code = mutated(code, *fault)
        text += code + "\n"
    return config, text


def build(work, fault=None, faulty_function=None):
    if not probe_source.available():
        pytest.skip("clang is needed")
    config, text = generated(fault, faulty_function)
    (work / "config.inc").write_text(config)
    (work / "under_test.inc").write_text(text)
    executable = work / "p2p_leave"
    try:
        probe_source.build([FIXTURE], executable, includes=[ROOT / "tools/harness/include", work],
                           relaxed=["unused-function", "unused-variable"], compiler="clang")
    except RuntimeError as error:
        pytest.fail(f"p2p_leave.c does not compile:\n{error}")
    return executable


def run(executable, case):
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("p2p-leave"))


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case):
    status, output = run(executable, case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, faulty_function, case = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault, faulty_function), case)
    assert status == CHECK_FAILED, f"p2p.c with a fault ({control}) passed '{case}': the test cannot see it"


# ---------- the callers


def body(path, name):
    return probe_source.function_in(read(path), name, path)


def in_order(text, *calls):
    """whether the calls appear in the text one after the other"""
    at = 0
    for call in calls:
        at = text.find(call, at)
        if at < 0:
            return False
        at += len(call)
    return True


def test_client_dispose_leaves_the_host():
    """the client's game going (leaving the game, a lobby LEAVE, a lost connection) leaves its tunnel host, before
    the connection, whose address it reads, is deleted"""
    leave = body("source/networking/network_client_manager.c", "network_game_client_leave_tunnel_host")
    assert in_order(leave, "network_connection_get_address(", "p2p_leave_host("), \
        "network_game_client_leave_tunnel_host does not leave the host the connection names"
    code = body("source/networking/network_client_manager.c", "network_game_client_dispose")
    assert in_order(code, "network_game_client_leave_tunnel_host(", "network_connection_delete("), \
        "network_game_client_dispose does not leave the tunnel host before deleting the connection"


def test_main_menu_leaves_every_game():
    """back at the main menu every joined game's host goes, except a join the menus still show"""
    menu = body("source/interface/ui_widget_event_handler_functions.c", "main_menu_initialize")
    assert in_order(menu, "p2p_leave_games(", "menu_internet_join_waiting("), \
        "main_menu_initialize does not leave the joined games, keeping a join the menus still show"
    waiting = body("port/linux/game/menu_functions.c", "menu_internet_join_waiting")
    for under_way in ("multiplayer.invite_pending", "multiplayer.invite_jump", "lobby_browser.joining",
                      "p2p_join_under_way"):
        assert in_order(waiting, under_way), f"menu_internet_join_waiting does not count {under_way}"


def test_one_predicate_and_one_constant():
    """the class: one 'join under way' answer and one rejoin constant, not copies that drift. The tunnel's leave
    path and the menus ask join_under_way; the rejoin's hold and network_away.c's wait both come from p2p_away.h"""
    p2p = read(P2P)
    menus = body("port/linux/game/menu_functions.c", "menu_internet_join_waiting")
    assert in_order(function(p2p, "join_in_progress"), "join_under_way(")
    assert in_order(menus, "p2p_join_under_way(")
    assert not in_order(menus, "p2p_join_code_status(")
    assert in_order(p2p, "REJOIN_KEEP_MILLISECONDS = P2P_REJOIN_KEEP_MILLISECONDS")
    assert in_order(read("port/linux/game/network_away.c"), "P2P_REJOIN_SECONDS")
