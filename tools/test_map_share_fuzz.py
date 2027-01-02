"""The frames a map download reads from another machine (port/linux/game/map_share.c, connection_read and the frame_*
functions it calls), fed changed and random frames under the address and undefined behavior sanitizers: whatever
arrives, nothing is read or written out of bounds, and nothing of the download is left pointing at freed memory. The
real code against the fake download of tools/harness/tests/map_share_fuzz.c."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, enum_with, function, mutated, read, structure  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402

FIXTURE = ROOT / "tools/harness/tests/map_share_fuzz.c"
# (seed, downloads): each download is one connection's worth of frames
RUNS = [("1", "150"), ("20261231", "150")]
ENUMS = ("OFFER_TIMEOUT", "_frame_request", "_have_all", "_connection_open", "_download_none", "_file_transferring",
         "_sendable_unknown")
STRUCTURES = ("distributed_map_share_request", "download_file", "source", "download", "request", "serving",
              "connection", "host_machine", "map_share_globals")
FUNCTIONS = ("put_long", "get_long", "elapsed", "current_file_with_hash", "download_file_with_hash",
             "download_file_has_pieces", "sent_catalog_file", "sent_download_file", "frame_room", "frame_begin",
             "frame_piece", "send_hello", "send_state", "connection_match_files", "remote_piece_had",
             "connection_new", "download_address_refused", "connection_accept", "connection_distrust",
             "remote_pieces_forget", "connection_free", "connection_close", "request_remove", "download_piece_had",
             "piece_judges_file", "piece_choose", "download_unasked_pieces", "connection_ask", "frame_hello",
             "frame_state", "frame_have", "piece_sendable", "frame_request", "frame_block", "frame_refuse",
             "frame_hashes_request", "frame_hashes", "connection_read", "connection_flush",
             "connection_send_hashes", "serving_file_size", "block_read", "serve_blocks", "hashes_source",
             "connections_update")

# a check taken out of the code and the function it is in: the sanitizers must stop the run
# the limit on the frames of one connection handled in one update, taken away
FRAME_LIMIT = ("frames < MAXIMUM_FRAMES_PER_READ && ", "")
# ... and made far too small, to show the count of updates below can see a limit
FRAME_LIMIT_OF_ONE = ("frames < MAXIMUM_FRAMES_PER_READ && ", "frames < 1 && ")

NEGATIVE_CONTROLS = {
    "block_past_piece": (("bytes > piece_bytes - offset || ", ""), "frame_block"),
    "hashes_past_file": (("count > file->piece_count - file->hashes_received)", "0)"), "frame_hashes"),
    "frames_without_limit": (FRAME_LIMIT, "connection_read"),
    "refused_address_let_in": ((" ||\n\t\t\tdownload_address_refused(address.address.long_words[0]))", ")"), "connection_accept"),
    "repeated_file_matched": (("if (earlier < index)", "if (FALSE)"), "connection_match_files"),
    # the sending side: a line of pieces to serve without an end, and blocks that cost nothing
    "serving_past_limit": ((" || connection->serving_count >= SERVING_PER_CONNECTION", ""), "frame_request"),
    "upload_without_limit": (("globals->upload_tokens -= (long)bytes;", "(void)bytes;"), "serve_blocks"),
    # the timers: a piece that never comes, and a connection never heard from again
    "request_never_times_out": (
        ("connection->request_count && elapsed(connection->requests[0].asked_at, now, REQUEST_TIMEOUT)", "FALSE"),
        "connections_update",
    ),
    "silent_never_closed": (
        ("elapsed(connection->heard_at, now, CONNECTION_IDLE_TIMEOUT)", "FALSE"),
        "connections_update",
    ),
}


def build(work, fault=None, faulty_function=None):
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
    for name in ("FRAME_MAGIC", "FRAME_VERSION"):
        (line,) = [line for line in share.splitlines() if line.startswith("#define %s " % name)]
        config += line + "\n"
    config += structure(header, "map_share_file") + "\n"
    for member in ENUMS:
        config += enum_with(share, member) + "\n"
    for name in STRUCTURES:
        config += structure(share, name) + "\n"
    text = ""
    for name in FUNCTIONS:
        code = function(share, name)
        text += (mutated(code, *fault) if fault and name == faulty_function else code) + "\n"
    (work / "config.inc").write_text(config)
    (work / "under_test.inc").write_text(text)
    executable = work / "map_share_fuzz"
    try:
        cc.build([FIXTURE], output=executable, std="gnu99", includes=[ROOT / "tools/harness/include", work],
                 relaxed=["unused-function", "unused-variable"], options=["-O1", "-g"], sanitize=True,
                 port_stubs=True)
    except cc.BuildError as error:
        pytest.fail(f"map_share_fuzz.c does not compile:\n{error}")
    return executable


def run(executable, *arguments):
    result = subprocess.run([str(executable), *arguments], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).strip()[-4000:]


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("map-share-fuzz"))


@pytest.mark.parametrize("seed,downloads", RUNS)
def test_frames(executable, seed, downloads):
    status, output = run(executable, seed, downloads)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, faulty_function = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault, faulty_function), *RUNS[0])
    assert status != 0, f"map_share.c with a fault ({control}) ran clean: the test cannot see it"


def honest_updates(output):
    """The updates the fixture's full-speed download took."""
    found = re.search(r"^honest (\d+) updates$", output, re.MULTILINE)
    assert found, output
    return int(found.group(1))


def test_frame_limit_does_not_slow_a_download(executable, tmp_path):
    """A machine that answers every request whole before the next update is the
    fastest a download can go. With the limit it must take the same number of
    updates as without, and the count must be able to show a limit that is too
    small."""
    limited = honest_updates(run(executable, *RUNS[0])[1])
    for name in ("unlimited", "one"):
        (tmp_path / name).mkdir()
    unlimited = honest_updates(run(build(tmp_path / "unlimited", FRAME_LIMIT, "connection_read"), *RUNS[0])[1])
    one = honest_updates(run(build(tmp_path / "one", FRAME_LIMIT_OF_ONE, "connection_read"), *RUNS[0])[1])
    assert limited == unlimited, f"the limit slows a download: {limited} updates, {unlimited} without it"
    assert one > unlimited, "a limit of one frame an update did not slow the download: the count cannot see one"
