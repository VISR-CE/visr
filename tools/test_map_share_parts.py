"""The part files that map downloads stopped in earlier runs left in custom_maps (port/linux/game/map_share.c,
part_files_clean): deleted when old or too large together, and nothing else. The real code against the fake folder and
clock of tools/harness/tests/map_share_parts.c."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, enum_with, function, mutated, read, structure  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source  # noqa: E402

FIXTURE = ROOT / "tools/harness/tests/map_share_parts.c"
CASES = ["old", "others", "bounded", "in-use", "once", "stuck"]

# a fault, the function it is in, and the case that must catch it
NEGATIVE_CONTROLS = {
    "never-old": (("age >= PART_FILE_KEPT_SECONDS || ", ""), "part_files_clean", "old"),
    "any-name": (("!map_share_name_safe(name)", "FALSE"), "part_file_oldest", "others"),
    "any-extension": ((" || csstrcmp(name + length, extension)", ""), "part_file_oldest", "others"),
    "folders-too": (("(data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || ", ""), "part_file_oldest", "others"),
    "unbounded": ((" || total_bytes > PART_FILES_MAXIMUM_BYTES", ""), "part_files_clean", "bounded"),
    "newest-first": (("age <= *oldest_age", "age >= *oldest_age"), "part_file_oldest", "bounded"),
    "in-use-too": (("age < PART_FILE_IN_USE_SECONDS || ", ""), "part_file_oldest", "in-use"),
    "again-and-again": (("globals->part_files_cleaned = TRUE;", ""), "part_files_clean", "once"),
    "with-a-download": ((" || globals->download.state != _download_none", ""), "part_files_clean", "once"),
}


def build(work, fault=None, faulty_function=None):
    if not cc.available():
        pytest.skip("clang is needed")
    header = read("port/linux/game/map_share.h")
    share = read("port/linux/game/map_share.c")
    files = read("port/linux/game/map_share_files.c")
    config = ""
    for name in ("P2P_MAP_SHARE_PORT", "P2P_PLAYER_KEY_HASH_SIZE"):
        config += "#define %s %s\n" % (name, constant(read("port/linux/src/p2p.h"), name))
    config += "#define HALO_PORT_MAXIMUM_NETWORK_MACHINES %d\n" % constant(
        read("port/linux/include/halo_port_limits.h"), "HALO_PORT_MAXIMUM_NETWORK_MACHINES")
    config += enum_with(header, "MAP_SHARE_HASH_BYTES") + "\n"
    for member in ("OFFER_TIMEOUT", "_download_none"):
        config += enum_with(share, member) + "\n"
    for name in ("distributed_map_share_request", "download_file", "source", "download", "request", "serving",
                 "connection", "host_machine", "map_share_globals"):
        config += structure(share, name) + "\n"
    text = ""
    for origin, name in ((files, "name_device"), (files, "map_share_name_safe"), (share, "part_file_oldest"),
                         (share, "part_files_clean")):
        code = function(origin, name)
        text += (mutated(code, *fault) if name == faulty_function else code) + "\n"
    (work / "config.inc").write_text(config)
    (work / "under_test.inc").write_text(text)
    executable = work / "map_share_parts"
    try:
        cc.build([FIXTURE], output=executable, std="gnu99", includes=[ROOT / "tools/harness/include", work],
                 relaxed=["unused-function", "unused-variable"], options=["-O1", "-g"], port_stubs=True)
    except cc.BuildError as error:
        pytest.fail(f"map_share_parts.c does not compile:\n{error}")
    return executable


def run(executable, case):
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("map-share-parts"))


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case):
    status, output = run(executable, case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, faulty_function, case = NEGATIVE_CONTROLS[control]
    status, output = run(build(tmp_path, fault, faulty_function), case)
    assert status == CHECK_FAILED, f"map_share.c with a fault ({control}) passed '{case}': the test cannot see it"


def test_cleaned_before_a_download_can_begin():
    """the first frame's update cleans before anything else of map sharing runs"""
    update = source.reach("port/linux/game/map_share.c", "map_share_update", depth=0)["map_share_update"]
    assert source.calls_in_order(update, "part_files_clean(", "map_share_files_update(", "download_update(")
