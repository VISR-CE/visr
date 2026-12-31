"""Whom a map download asks for its pieces (port/linux/game/map_share.c, connection_ask): the machines that connected
to this one hold only a part of the pieces asked for at once, so those the host named can always be asked. The real
code against the fake download of tools/harness/tests/map_share_slots.c."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, enum_with, function, mutated, read, structure  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402

FIXTURE = ROOT / "tools/harness/tests/map_share_slots.c"
CASES = ["named-kept", "named-first", "named-alone"]
FUNCTIONS = ("remote_piece_had", "piece_judges_file", "piece_choose", "download_unasked_pieces", "connection_ask")

# a fault in connection_ask and the case that must catch it
NEGATIVE_CONTROLS = {
    "all-to-whoever-connects": (("in_flight_incoming < MAXIMUM_PIECES_IN_FLIGHT_INCOMING",
                                 "in_flight_incoming < MAXIMUM_PIECES_IN_FLIGHT"), "named-kept"),
    "each-counts-its-own": (("\t\tif (!other->outgoing)\n\t\t\tin_flight_incoming += other->request_count;\n", ""),
                            "named-kept"),
    "named-held-back-too": (("connection->outgoing || in_flight_incoming", "in_flight_incoming"), "named-kept"),
    "named-counted-as-connected": (("\t\tif (!other->outgoing)\n\t\t\tin_flight_incoming += other->request_count;\n",
                                    "\t\tin_flight_incoming += other->request_count;\n"), "named-first"),
    "nothing-of-whoever-connects": (("in_flight_incoming < MAXIMUM_PIECES_IN_FLIGHT_INCOMING", "in_flight_incoming < 0"), "named-kept"),
}


def build(work, fault=None):
    if not cc.available():
        pytest.skip("clang is needed")
    header = read("port/linux/game/map_share.h")
    share = read("port/linux/game/map_share.c")
    config = ""
    for name in ("P2P_MAP_SHARE_PORT", "P2P_PLAYER_KEY_HASH_SIZE"):
        config += "#define %s %s\n" % (name, constant(read("port/linux/src/p2p.h"), name))
    config += "#define HALO_PORT_MAXIMUM_NETWORK_MACHINES %d\n" % constant(
        read("port/linux/include/halo_port_limits.h"), "HALO_PORT_MAXIMUM_NETWORK_MACHINES")
    config += enum_with(header, "MAP_SHARE_HASH_BYTES") + "\n"
    for member in ("OFFER_TIMEOUT", "_frame_request", "_have_all", "_connection_open", "_download_none", "_file_transferring",
                   "_sendable_unknown"):
        config += enum_with(share, member) + "\n"
    for name in ("distributed_map_share_request", "download_file", "source", "download", "request", "serving",
                 "connection", "host_machine", "map_share_globals"):
        config += structure(share, name) + "\n"
    text = ""
    for name in FUNCTIONS:
        code = function(share, name)
        text += (mutated(code, *fault) if fault and name == "connection_ask" else code) + "\n"
    (work / "config.inc").write_text(config)
    (work / "under_test.inc").write_text(text)
    executable = work / "map_share_slots"
    try:
        cc.build([FIXTURE], output=executable, std="gnu99", includes=[ROOT / "tools/harness/include", work],
                 relaxed=["unused-function", "unused-variable"], options=["-O1", "-g"], port_stubs=True)
    except cc.BuildError as error:
        pytest.fail(f"map_share_slots.c does not compile:\n{error}")
    return executable


def run(executable, case):
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("map-share-slots"))


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case):
    status, output = run(executable, case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, case = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault), case)
    assert status == CHECK_FAILED, f"map_share.c with a fault ({control}) passed '{case}': the test cannot see it"
