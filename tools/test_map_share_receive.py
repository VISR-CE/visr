"""What a map received from another machine may be called (port/linux/game/map_share.c, map_share_files.c,
map_share_policy.c). One rule (map_share_policy_name_of) knows the names of the game's own files: Custom Edition's
resource maps, which no map is received as, and the game's own maps, under whose names a community map is kept with its
hash's digits. The real code is compiled against tools/harness/tests/map_share_receive.c, with the real
map_share_policy.c and cache_file_formats.c beside it."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, constant, enum_with, function, mutated, read, structure  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402

GAME = ROOT / "port/linux/game"
FIXTURE = ROOT / "tools/harness/tests/map_share_receive.c"
CASES = ["names", "begin", "offered", "offered-resource-map", "offered-without-map", "named-back"]
FILES_FUNCTIONS = ("hex_digit", "map_share_name_hashed", "name_device", "map_share_name_safe",
                   "map_share_name_base_length", "map_share_name_receivable", "map_share_name_free",
                   "map_share_hash_digits", "map_share_piece_count", "map_share_hash_version", "naming_key",
                   "naming_remember", "map_share_path_in_use", "rename_beside", "naming_finish")
SHARE_FUNCTIONS = ("level_name_copy", "map_share_download_begin", "download_offered")

# a fault, the function it is in (None: map_share_policy.c), and the case that must catch it
NEGATIVE_CONTROLS = {
    "begins-with-any-name": ((" || !map_share_name_receivable(name))", ")"), "map_share_download_begin", "begin"),
    "stock-name-alone": (("!map_share_name_free(name) || ", ""), "download_offered", "offered"),
    "offer-without-map": (("TEST_FLAG(download->wanted, _map_share_file_map) && !TEST_FLAG(offered, _map_share_file_map)",
                           "FALSE"), "download_offered", "offered-without-map"),
    "any-name-back": (("\tif (!map_share_name_free(base))\n\t\treturn;\n", ""), "naming_finish", "named-back"),
    "one-hash-taken-off": (("\t\tif (!map_share_name_hashed(base))\n\t\t\treturn TRUE;\n"
                            "\t\tbase[map_share_name_base_length(base)] = 0;\n",
                            "\t\tif (!map_share_name_hashed(base) || strlen(base) < strlen(name))\n\t\t\treturn TRUE;\n"
                            "\t\tbase[map_share_name_base_length(base)] = 0;\n"),
                           "map_share_name_receivable", "names"),
    "any-bytes": (("!map_share_name_safe(name)", "FALSE"), "map_share_name_receivable", "names"),
    "ends-counted": (("\twhile (length && (name[length - 1] == '.' || name[length - 1] == ' '))\n\t\tlength--;\n", ""),
                     None, "names"),
    "case-counted": (("\t\t\tif (character >= 'A' && character <= 'Z')\n"
                      "\t\t\t\tcharacter = (char)(character - 'A' + 'a');\n\t\t\tif (character != resource[position])",
                      "\t\t\tif (character != resource[position])"), None, "names"),
}


def build(work, fault=None, faulty_function=None):
    if not cc.available():
        pytest.skip("clang is needed")
    header = read("port/linux/game/map_share.h")
    share = read("port/linux/game/map_share.c")
    files = read("port/linux/game/map_share_files.c")
    policy = read("port/linux/game/map_share_policy.c")
    p2p = read("port/linux/src/p2p.h")
    config = "#define NUMBEROF(array) ((int)(sizeof(array) / sizeof((array)[0])))\n"
    for name in ("P2P_MAP_SHARE_PORT", "P2P_PLAYER_KEY_HASH_SIZE"):
        config += "#define %s %s\n" % (name, constant(p2p, name))
    config += "#define HALO_PORT_MAXIMUM_NETWORK_MACHINES %d\n" % constant(
        read("port/linux/include/halo_port_limits.h"), "HALO_PORT_MAXIMUM_NETWORK_MACHINES")
    config += enum_with(header, "MAP_SHARE_HASH_BYTES") + "\n"
    for member in ("OFFER_TIMEOUT", "_offer_ok", "_offer_in_progress_bit", "_download_none", "_file_awaiting_hashes"):
        config += enum_with(share, member) + "\n"
    for name in ("distributed_map_share_request", "distributed_map_share_offer", "distributed_map_share_offer_file",
                 "download_file", "source", "download", "request", "serving", "connection", "host_machine",
                 "map_share_globals"):
        config += structure(share, name) + "\n"
    config += structure(header, "map_share_file") + "\n"
    for member in ("MAXIMUM_SHARE_FILES", "_hash_job_file"):
        config += enum_with(files, member) + "\n"
    for name in ("hash_job", "naming", "known_hash", "map_share_files_globals"):
        config += structure(files, name) + "\n"
    text = ""
    for source, names in ((files, FILES_FUNCTIONS), (share, SHARE_FUNCTIONS)):
        for name in names:
            code = function(source, name)
            text += (mutated(code, *fault) if fault and name == faulty_function else code) + "\n"
    if fault and faulty_function is None:
        policy = mutated(policy, *fault)
    (work / "config.inc").write_text(config)
    (work / "under_test.inc").write_text(text)
    # (the policy where the game has it, beside the stock table it includes)
    (work / "port/linux/game").mkdir(parents=True)
    (work / "port/runtime").mkdir(parents=True)
    (work / "port/linux/game/map_share_policy.c").write_text(policy)
    (work / "port/runtime/stock_maps.h").write_text(read("port/runtime/stock_maps.h"))
    executable = work / "map_share_receive"
    try:
        cc.build([FIXTURE, work / "port/linux/game/map_share_policy.c", GAME / "cache_file_formats.c",
                  ROOT / "port/linux/src/player_text.c"],
                 output=executable, std="gnu99",
                 includes=[ROOT / "tools/harness/include", work, GAME],
                 relaxed=["unused-function", "unused-variable"], options=["-O1", "-g"], port_stubs=True)
    except cc.BuildError as error:
        pytest.fail(f"map_share_receive.c does not compile:\n{error}")
    return executable


def run(executable, case, folder):
    result = subprocess.run([str(executable), case], cwd=folder, capture_output=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).decode("latin-1").strip()


@pytest.fixture(scope="module")
def executable(tmp_path_factory):
    return build(tmp_path_factory.mktemp("map-share-receive"))


@pytest.mark.parametrize("case", CASES)
def test_case(executable, case, tmp_path):
    status, output = run(executable, case, tmp_path)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control, tmp_path):
    fault, faulty_function, case = NEGATIVE_CONTROLS[control]
    folder = tmp_path / "custom_maps"
    folder.mkdir()
    status, output = run(build(tmp_path, fault, faulty_function), case, folder)
    assert status == CHECK_FAILED, f"a fault ({control}) passed '{case}': the test cannot see it"

