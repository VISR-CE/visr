"""Which file is Custom Edition's bitmaps.map, sounds.map or loc.map (port/linux/game/custom_edition_cache.c,
custom_edition_resource_map_file_path): the first maps folder's whose header says it is that resource map. A file of
the name that is anything else is passed over, so it does not stand in for the one the player has. The real lookup and
the real cache_file_formats.c on files in a folder of the test's."""

import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from harness import CHECK_FAILED, function, mutated, read, structure  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source  # noqa: E402

GAME = ROOT / "port/linux/game"
CACHE = "port/linux/game/custom_edition_cache.c"
FUNCTIONS = ("custom_edition_file_read", "custom_edition_file_open", "custom_edition_file_close", "maps_folder",
             "maps_folder_has", "custom_edition_resource_map_is", "custom_edition_resource_map_file_path")
NAMES = {1: "bitmaps", 2: "sounds", 3: "loc"}

PROBE = r'''
#include "harness.h"
#include <stdint.h>
#include <unistd.h>
#include "cache_file_formats.h"
#define MAP_FILE_EXTENSION ".map"
#define MAP_PATH_SIZE 256
#define NUMBER_OF_MAPS_FOLDERS 2
#define CUSTOM_EDITION_MAP_DIRECTORY "custom_maps/"
#define CUSTOM_EDITION_INSTALL_MAP_DIRECTORY "install/"
#define file_path_exists(path) (access(path, F_OK) == 0)
#define custom_edition_install_present() (access("install", F_OK) == 0)
%s
/* the path found of a resource map type, or - */
int main(int argc, char **argv)
{
	char path[MAP_PATH_SIZE];

	(void)argc;
	puts(custom_edition_resource_map_file_path((short)atoi(argv[1]), path) ? path : "-");
	return 0;
}
'''


def build(work, fault=None, faulty_function=None):
    if not cc.available():
        pytest.skip("clang is needed")
    cache = read(CACHE)
    text = structure(cache, "custom_edition_file") + "\n"
    for name in FUNCTIONS:
        code = function(cache, name)
        text += (mutated(code, *fault) if name == faulty_function else code) + "\n"
    (work / "probe.c").write_text(PROBE % text)
    cc.build([work / "probe.c", GAME / "cache_file_formats.c"], output=work / "probe", std="gnu99",
             includes=[ROOT / "tools/harness/include", GAME], relaxed=["unused-function", "unused-variable"],
             port_stubs=True)
    return work / "probe"


def resource_map(kind):
    """an empty resource map: its type, where its names and its index are, and how many items it has"""
    return struct.pack("<IIII", kind, 16, 16, 0)


def map_file():
    """a Custom Edition cache's header, all that is looked at of it"""
    header = bytearray(0x800)
    header[0:12] = struct.pack("<III", 0x68656164, 609, 0x800)
    header[0x7FC:] = struct.pack("<I", 0x666F6F74)
    return bytes(header)


def find(probe, folder, kind, custom=None, install=None):
    for name, content in (("custom_maps", custom), ("install", install)):
        (folder / name).mkdir(exist_ok=True)
        path = folder / name / (NAMES[kind] + ".map")
        path.unlink(missing_ok=True)
        if content is not None:
            path.write_bytes(content)
    result = subprocess.run([str(probe), str(kind)], cwd=folder, capture_output=True, text=True, check=True,
                            timeout=PROBE_RUN_SECONDS)
    return result.stdout.strip()


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    return build(tmp_path_factory.mktemp("resource-maps"))


@pytest.mark.parametrize("kind", NAMES)
def test_the_players_own_is_found(probe, tmp_path, kind):
    good = resource_map(kind)
    name = NAMES[kind] + ".map"
    assert find(probe, tmp_path, kind, custom=good) == f"custom_maps/{name}"
    assert find(probe, tmp_path, kind, install=good) == f"install/{name}"
    assert find(probe, tmp_path, kind, custom=good, install=good) == f"custom_maps/{name}"
    assert find(probe, tmp_path, kind) == "-"


@pytest.mark.parametrize("kind", NAMES)
def test_another_file_of_its_name_is_passed_over(probe, tmp_path, kind):
    good = resource_map(kind)
    others = [map_file(), b"", b"\0" * 64, resource_map(kind % 3 + 1), b"not a map at all"]
    for other in others:
        assert find(probe, tmp_path, kind, custom=other, install=good) == f"install/{NAMES[kind]}.map"
        assert find(probe, tmp_path, kind, custom=other) == "-"


def test_the_check_is_what_passes_it_over(tmp_path):
    probe = build(tmp_path, (" && custom_edition_resource_map_is(path, type))", ")"),
                  "custom_edition_resource_map_file_path")
    assert find(probe, tmp_path, 1, custom=map_file(), install=resource_map(1)) == "custom_maps/bitmaps.map"


def test_the_loader_and_the_check_of_a_maps_needs_ask_the_lookup():
    for name in ("custom_edition_cache_present", "custom_edition_cache_tags_load"):
        assert source.reach_contains(CACHE, name, "custom_edition_resource_map_file_path(", depth=0), name
