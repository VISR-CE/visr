"""A saved game this build cannot load is kept under another name, never lost to the level's first checkpoint.

The class of bug: a file the game cannot read is taken for one the player does not need. A profile's saved game of
another build's layout, or a damaged one, was left in place, where the first checkpoint of the level replaced it. The
game's real loader, reader, checksum and set-aside run here against real files; the rest of the game is stubs."""
from pathlib import Path
import struct
import subprocess
import sys
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402
from test_saved_game_reader import PREAMBLE  # noqa: E402

STATE = "source/saved games/game_state.c"
STATE_HEADER = "source/saved games/game_state.h"
XBOX = "source/saved games/game_state_xbox.c"
IMAGE_SIZE = 300 * 1024 + 77
LAYOUT = 0x67EC7664
HEADER_SIZE, CHECKSUM_AT = 0x14C, 0x148

STUBS = r"""
#undef match_vassert
#define match_vassert(file, line, condition, message) ((void)(condition), (void)(message))
#define csstrcmp strcmp
#define GAME_STATE_SIZE (300 * 1024 + 77)
static int player_spawn_count = 1, global_scenario_index, loaded, refuse_image, not_the_players_game;
static struct { int allocation_size_checksum; void *base_address; } game_state_globals = { 0x67EC7664, NULL };
static const char *tag_get_name(int index) { (void)index; return "a30"; }
static int cache_files_get_checksum(void) { return 77; }
static short main_get_difficulty(void) { return 2; }
static void game_difficulty_level_set(int difficulty) { (void)difficulty; }
static void game_state_note_event(const char *event) { (void)event; }
static void game_state_call_before_load_procs(void) { }
static void game_state_call_after_load_procs(void) { }
static void game_state_save(void) { loaded = 1; }
static boolean game_state_image_accept(void *image, int size) { (void)image; (void)size; return !refuse_image; }
static boolean saved_game_persist_allowed(void) { return !not_the_players_game; }
static boolean game_state_get_persistent_storage_path(char *path)
{
	strcpy(path, saved_game_path);
	*(strrchr(path, '/') + 1) = 0;
	return TRUE;
}
#define MOVEFILE_REPLACE_EXISTING 1
static boolean MoveFileExA(const char *from, const char *to, unsigned long flags)
{
	return ((flags & MOVEFILE_REPLACE_EXISTING) || access(to, F_OK) != 0) && rename(from, to) == 0;
}
static void saved_game_persist_note_failure(void) { }
static unsigned long GetFileAttributesA(const char *path) { return access(path, F_OK) == 0 ? 0 : (unsigned long)-1; }
void game_state_set_persistent_storage_aside(boolean damaged);
"""

MAIN = r"""
int main(int argc, char **argv)
{
	assert(argc == 3 && sizeof(struct game_state_header) == SAVED_GAME_HEADER_SIZE);
	strcpy(saved_game_path, argv[1]);
	refuse_image = !strcmp(argv[2], "refused");
	not_the_players_game = !strcmp(argv[2], "replay");
	game_state_try_and_load_from_persistent_storage();
	printf("%d", loaded);
	return 0;
}
"""


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("saved-game-aside")
    text = {path: (ROOT / path).read_text(encoding="latin-1") for path in (STATE, STATE_HEADER, XBOX)}
    crc = (ROOT / "source/memory/crc.c").read_text(encoding="latin-1")
    names = (ROOT / "port/runtime/include/halo_saved_game_names.h").read_text()
    # (unistd.h before the preamble, whose `#define long int` breaks glibc's `long int` declarations)
    parts = ["#include <unistd.h>", PREAMBLE, STUBS, names,
             probe_source.structure_in(text[STATE_HEADER], "game_state_header") + ";",
             probe_source.structure_in(crc, "crc_globals") + ";", "static struct crc_globals crc_globals;"]
    parts += [probe_source.function_in(crc, name) for name in ("crc_new", "build_crc_table", "crc_checksum_buffer")]
    parts += [probe_source.function_in(text[XBOX], name) for name in (
        "game_state_header_terminate", "move_persistent_storage_aside", "game_state_set_persistent_storage_aside",
        "game_state_read_header_from_persistent_storage", "game_state_read_from_persistent_storage")
        if probe_source.defined_in(text[XBOX], name)]
    parts += [probe_source.function_in(text[STATE], name) for name in (
        "game_state_header_valid", "game_state_try_and_load_from_persistent_storage")]
    source = folder / "probe.c"
    source.write_text("\n".join([*parts, MAIN]))
    assert cc.available(), "clang is required for the set-aside test"
    return cc.build([source], output=folder / "probe", std="gnu11", includes=[ROOT / "port/runtime"],
                    relaxed=["unused-function", "unused-parameter", "unused-variable", "unused-value", "sign-compare"])


def image(layout=LAYOUT, level=b"a30", difficulty=2, players=1, damaged=False):
    data = bytearray((index * 7 + 1) & 0xFF for index in range(IMAGE_SIZE))
    data[:HEADER_SIZE] = bytes(HEADER_SIZE)
    struct.pack_into("<I256s32shhI", data, 0, layout, level, b"build", players, difficulty, 77)
    data[CHECKSUM_AT:CHECKSUM_AT + 4] = bytes(4)
    struct.pack_into("<I", data, CHECKSUM_AT, zlib.crc32(data) ^ 0xFFFFFFFF)
    if damaged:
        data[IMAGE_SIZE // 2] ^= 1
    return bytes(data)


def load(probe, folder, contents, mode="play", kept=None):
    path, aside = folder / "savegame.bin", folder / "savegame.bin.old"
    path.write_bytes(contents)
    if kept is not None:
        aside.write_bytes(kept)
    result = subprocess.run([str(probe), str(path), mode], capture_output=True, text=True, check=True)
    assert sorted(entry.name for entry in folder.iterdir()) == sorted(
        entry.name for entry in (path, aside) if entry.exists())
    return (result.stdout == "1", path.read_bytes() if path.exists() else None,
            aside.read_bytes() if aside.exists() else None)


def test_a_saved_game_this_build_can_load_is_loaded_and_stays(probe, tmp_path):
    data = image()
    assert load(probe, tmp_path, data) == (True, data, None)


@pytest.mark.parametrize("level", [b"a30", b"b30"])
@pytest.mark.parametrize("kept", [None, b"an earlier one"])
def test_another_layouts_saved_game_is_set_aside(probe, tmp_path, level, kept):
    """One per slot, the newest: whatever level is started, this build has no use for it but another build has."""
    data = image(layout=LAYOUT ^ 1, level=level)
    assert load(probe, tmp_path, data, kept=kept) == (False, None, data)


def test_a_damaged_saved_game_is_set_aside_but_never_over_one_already_kept(probe, tmp_path):
    data = image(damaged=True)
    assert load(probe, tmp_path, data) == (False, None, data)
    assert load(probe, tmp_path, data, kept=b"whole") == (False, data, b"whole")


def test_an_image_the_game_refuses_is_set_aside(probe, tmp_path):
    data = image()
    assert load(probe, tmp_path, data, mode="refused")[1:] == (None, data)


@pytest.mark.parametrize("other", [{"level": b"b30"}, {"difficulty": 1}, {"players": 2}])
def test_a_saved_game_this_build_could_load_is_the_players_to_replace(probe, tmp_path, other):
    data = image(**other)
    assert load(probe, tmp_path, data) == (False, data, None)


def test_a_new_profiles_blank_file_is_nothing_to_keep(probe, tmp_path):
    assert load(probe, tmp_path, bytes(IMAGE_SIZE)) == (False, bytes(IMAGE_SIZE), None)


# (the image is made in the test: as a parameter it would be the test's name, which pytest puts in the environment, and
# Linux starts no program with a variable that long)
@pytest.mark.parametrize("other", [{"layout": 1}, {"damaged": True}])
def test_a_replay_moves_nothing(probe, tmp_path, other):
    contents = image(**other)
    assert load(probe, tmp_path, contents, mode="replay") == (False, contents, None)
