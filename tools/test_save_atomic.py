"""A profile's or a game type's file is the old one or the new one, whenever the app ends.

The class of bug: a save file changed in place. The game wrote a profile's or a game type's block into the open
file at offset 0, deleted the file when the write failed, made a new file by truncating, opening again and
writing, and renamed one by copying it a piece at a time. An app ended at any of those moments (a phone, a headset
and an Apple TV end one without warning) left half a block, an empty file, or no file where a good one had been.

The probe (tools/harness/tests/save_atomic.c) runs the game's own functions against real files and the host's real
writer (port/runtime/save_writer.c). Every call that changes the disk is a step; each run ends the process before
one step, ends it partway through that step's bytes, or fails that step. After every such run the file must be,
byte for byte, the one from before or the one a clean run leaves; a file being made must be absent or the whole
new one. No step is listed by hand: a write added to these functions is a step the test tries.

SAVE_ATOMIC_SOURCE_ROOT points the same probe at another checkout (the build before this one, to see it fail)."""
import os
import re
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

SOURCE_ROOT = Path(os.environ.get("SAVE_ATOMIC_SOURCE_ROOT", ROOT))
SAVED_GAMES = "source/saved games"
KILLED = 9
SAVED_GAME = b"the campaign's saved game"
PROFILE, GAME_TYPE = "u/UDATA/old/blam.sav", "u/UDATA/oldtype/blam.lst"
# run -> (the file, relative to the run's folder; whether an earlier run left one there; which kind it is)
RUNS = {
    "profile": (PROFILE, True, "profile"),
    "gametype": (GAME_TYPE, True, "gametype"),
    "new_profile": ("u/UDATA/another/blam.sav", False, "profile"),
    "new_gametype": ("u/UDATA/another/blam.lst", False, "gametype"),
    "defaults": ("z/saved/player_profiles/default_profile/00.sav", True, "profile"),
    # a launch's listing, with the profile as a build before the signature left it: its checksum is rewritten
    "list": (PROFILE, True, "profile"),
}
# run -> (the file before, the file after, which kind): a new name is a new folder
RENAMES = {
    "rename_profile": (PROFILE, "u/UDATA/renamed/blam.sav", "profile"),
    "rename_gametype": (GAME_TYPE, "u/UDATA/renamedtype/blam.lst", "gametype"),
}
FOLDER_LOOKS = ("save_file_is_blank", "save_files_are_same", "save_folder_is_spare", "halo_save_folder_holds_nothing",
                "halo_save_folder_is_copied")
PRODUCTION = (
    ("port/linux/game/saved_game_persist.c", ("saved_game_persist_replace_file", "saved_game_persist_copy_file",
                                                   "saved_game_persist_writes_pending")),
    ("port/linux/src/xbox_xapi.c", FOLDER_LOOKS),
    (f"{SAVED_GAMES}/saved_game_files.c", (
        "saved_game_file_write_block", "copy_saved_game_if_any", "finish_rename_cut_short",
        "synchronize_metadata_display_name_with_profile_name", "create_enumerated_saved_game_file",
        "create_enumerated_saved_game_file_with_block", "create_enumerated_saved_game_file_locked", "enumerate_memory_units")),
    (f"{SAVED_GAMES}/player_profile.c", ("player_profile_new", "player_profile_write_thread_proc",
                                         "player_profile_create_default_profiles_on_disk", "player_profile_write")),
    (f"{SAVED_GAMES}/playlist_profile.c", ("playlist_profile_new", "playlist_profile_write_thread_proc",
                                           "playlist_profile_write", "playlist_profile_options_to_block",
                                           "playlist_profile_options_keep_newer")),
)
# The functions under source/saved games (and the desktop's persist file) that may write a file themselves, and why.
# Everything else there goes through the one writer (test_no_other_function_writes_a_file_itself).
WRITES_IN_PLACE = {
    ("playlist_profile.c", "playlist_profile_create_default_profiles_on_disk"):
        "the built-in game types: deleted and made again at every launch, they hold nothing of the player's",
    ("saved_game_files.c", "saved_game_file_remember_player1_last_used_profile_directory"):
        "a pointer to the last profile used; without it the menus ask",
    ("saved_game_files.c", "saved_game_file_remember_last_used_multiplayer_variant_directory"):
        "a pointer to the last game type used",
    ("saved_game_files.c", "saved_game_file_remember_last_used_multiplayer_map"): "the last map's name",
    ("saved_game_files.c", "find_and_create_directory_if_necessary"): "makes a folder, not a file",
    ("saved_game_files.c", "enumerate_saved_game_files_start"): "the mapfile: the session's list, made again at every listing",
    ("saved_game_files.c", "enumerate_saved_game_file"): "the mapfile",
    ("saved_game_files.c", "set_nth_entry_in_mapfile"): "the mapfile",
    ("saved_game_files.c", "append_entry_to_mapfile"): "the mapfile",
    ("saved_game_files.c", "remove_nth_entry_in_mapfile"): "the mapfile",
    ("game_state_xbox.c", "move_persistent_storage_aside"):
        "moves a saved game of another size aside as .old; it writes no bytes",
    ("game_state_xbox.c", "open_persistent_storage"): "zero-fills a file it has just created, before anything is kept in it",
    ("game_state_xbox.c", "game_state_write_to_file"):
        "the session's checkpoint file outside the Apple build; there the host's writer keeps the checkpoint",
    ("game_state_xbox.c", "game_state_write_core"): "a debug core dump",
    ("game_state.c", "game_state_allocation_record"): "a debug text dump",
    ("saved_game_persist.c", "persist_replace_host_file"): "the desktop's one writer: temp file, fsync, rename",
}
FILE_WRITERS = {"file_write", "file_write_to_position", "file_create", "CopyFileA", "MoveFileA", "MoveFileExA",
                "WriteFile", "fopen", "fwrite", "rename", "posix_replace_file"}
# the desktop build's save writers live outside source/saved games
DESKTOP_PERSIST = "port/linux/game/saved_game_persist.c"


def production_functions(source_root=SOURCE_ROOT):
    """The game's functions as the checkout has them; the ones this fix added are absent from an older one."""
    found = []
    for path, names in PRODUCTION:
        text = (source_root / path).read_text(encoding="latin-1")
        found += [probe_source.function_in(text, name, path) for name in names if probe_source.defined_in(text, name)]
    return "\n".join(found)


def options_layout(source_root=SOURCE_ROOT):
    """Where a game type's options are in its file, and the version this build writes."""
    text = (source_root / SAVED_GAMES / "playlist_profile.c").read_text(encoding="latin-1")
    return {f"OPTIONS_{name}": int(re.search(rf"PLAYLIST_PROFILE_OPTIONS_{name} = (\w+)", text).group(1), 0)
            for name in ("OFFSET", "MAGIC", "VERSION")}


def build_probe(folder, functions, host_writer=True, source_root=SOURCE_ROOT, defines=(), includes=(), objects=()):
    """`host_writer` False is a build without the host (the desktop builds), where the file is written in place."""
    writer = source_root / "port/runtime/save_writer.c"
    host_writer = host_writer and probe_source.defined_in(writer.read_text(), "save_writer_replace_file")
    harness = (ROOT / "tools/harness/tests/save_atomic.c").read_text()
    source = folder / "probe.c"
    source.write_text(harness.replace("/* PRODUCTION FUNCTIONS */", functions))
    assert cc.available(), "clang is required for the save-file regression"
    return cc.build([source, *([writer] if host_writer else []), *objects], output=folder / "probe", std="gnu11",
                    includes=[source_root / "port/runtime", source_root / "port/runtime/include", ROOT / "port/ios/tests",
                              *includes],
                    defines=[*defines, *(["HALO_IOS=1", "SAVE_ATOMIC_HOST_WRITER=1"] if host_writer else []),
                             *(f"{name}={value:#x}" for name, value in options_layout(source_root).items())],
                    # (format: the game's long is 32 bits, and it prints one with %d and a message as a format;
                    # undefined-internal: a function an older checkout does not have)
                    relaxed=["format", "format-security", "undefined-internal", "unused-function", "unused-parameter",
                             "unused-variable", "sign-compare"])


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    return build_probe(tmp_path_factory.mktemp("save-atomic-probe"), production_functions())


def run(probe, folder, name, fault="none", check=True):
    result = subprocess.run([str(probe), str(folder), name, fault], capture_output=True, text=True)
    if check:
        assert result.returncode == 0, result.stderr
    return result


def fields(result):
    return dict(item.split("=") for item in result.stdout.split())


def fresh(probe, folder, name=None):
    """A folder as an earlier run of the game left it: a profile with its campaign's saved game, a game type and a
    default profile, all valid. For the listing, the profile has the checksum of a build before the signature."""
    folder.mkdir()
    run(probe, folder, "setup")
    if name == "list":
        run(probe, folder, "setup_old_checksum")
    return folder


def state(probe, folder, path, kind):
    """The file's bytes (None when there is none) and whether the game would take it for a valid file."""
    path = folder / path
    if not path.exists():
        return None, False
    out = run(probe, folder, "valid_" + kind, str(path)).stdout
    return path.read_bytes(), out.strip() == "valid=1"


def each_fault(probe, tmp_path, name):
    """Every fault the run has: (fault, the folder it left). The clean run comes first and says how many steps
    there are; its folder is yielded as fault "none"."""
    clean = fresh(probe, tmp_path / f"{name}-clean", name)
    steps = int(fields(run(probe, clean, name))["steps"])
    assert steps > 0, name
    yield "none", clean
    for step in range(1, steps + 1):
        for kind in ("kill", "tear", "fail"):
            folder = fresh(probe, tmp_path / f"{name}-{kind}-{step}", name)
            result = run(probe, folder, name, f"{kind}:{step}", check=False)
            assert result.returncode == (0 if kind == "fail" else KILLED), (name, kind, step, result.stderr)
            yield f"{kind}:{step}", folder


def violations(probe, tmp_path, name):
    """The faults that left the file neither the old one nor the new one (for a file being made: neither absent
    nor the whole new one)."""
    path, had_old, kind = RUNS[name]
    old, _ = state(probe, fresh(probe, tmp_path / f"{name}-before", name), path, kind)
    assert (old is not None) == had_old
    new, bad = None, []
    for fault, folder in each_fault(probe, tmp_path, name):
        data, valid = state(probe, folder, path, kind)
        if fault == "none":
            new = data
            assert new is not None and valid and new != old, name
        elif data not in (old, new):
            bad.append(f"{name} {fault}: " + ("no file" if data is None else f"{len(data)} bytes, valid={int(valid)}"))
    return bad


def rename_violations(probe, tmp_path, name):
    """A rename makes a folder under the new name, copies the file into it and removes the old folder. Whenever it
    ends there is a whole file under one name or the other, and no file that is not whole; a folder left with no
    file in it is gone after the next launch's listing."""
    before, after, kind = RENAMES[name]
    bad = []
    for fault, folder in each_fault(probe, tmp_path, name):
        old, old_valid = state(probe, folder, before, kind)
        new, new_valid = state(probe, folder, after, kind)
        if fault == "none":
            assert old is None and new_valid, name
            assert not (folder / before).parent.exists()
            if kind == "profile":
                assert (folder / after).with_name("savegame.bin").read_bytes() == SAVED_GAME
            continue
        if (old is None and new is None) or (old is not None and not old_valid) or (new is not None and not new_valid):
            bad.append(f"{name} {fault}: old " + ("gone" if old is None else f"valid={int(old_valid)}")
                       + ", new " + ("none" if new is None else f"{len(new)} bytes, valid={int(new_valid)}"))
        if kind == "profile":
            # the campaign's saved game is whole wherever there is one (a short one is refused by every later
            # checkpoint as another build's), and is never lost: the profile it belongs to still has it
            saved = [(folder / path).with_name("savegame.bin") for path in (before, after)]
            short = [path.parent.name for path in saved if path.exists() and path.read_bytes() != SAVED_GAME]
            if short or not any(path.exists() for path in saved):
                bad.append(f"{name} {fault}: saved game " + (f"short under {short}" if short else "lost"))
        if new is None and (folder / after).parent.exists():
            run(probe, folder, "list")
            if (folder / after).parent.exists():
                bad.append(f"{name} {fault}: the new name's folder holds no file and outlived a listing")
    return bad


@pytest.mark.parametrize("name", RUNS)
def test_the_file_is_the_old_one_or_the_new_one_wherever_the_app_ends(probe, tmp_path, name):
    assert violations(probe, tmp_path, name) == []


@pytest.mark.parametrize("name", RENAMES)
def test_a_rename_leaves_a_whole_file_under_one_name_wherever_the_app_ends(probe, tmp_path, name):
    assert rename_violations(probe, tmp_path, name) == []


@pytest.mark.parametrize("name", ["profile", "gametype"])
def test_a_write_that_fails_keeps_the_old_file_and_ends_the_pending_write(probe, tmp_path, name):
    """The game deleted a profile whose write failed. Whatever comes of the write, its thread says it is done (the
    host waits for pending writes when the app goes to the background)."""
    path, _, kind = RUNS[name]
    folder = fresh(probe, tmp_path / "fail")
    old = state(probe, folder, path, kind)
    result = fields(run(probe, folder, name, "fail:1"))
    assert state(probe, folder, path, kind) == old and old[1]
    assert result["deletes"] == "0" and result["pending"] == "0"
    assert fields(run(probe, fresh(probe, tmp_path / "clean"), name))["pending"] == "0"


@pytest.mark.parametrize("name", ["profile", "gametype"])
def test_a_write_whose_thread_cannot_be_made_is_not_left_pending(probe, tmp_path, name):
    """A write that stayed pending would hold up every later wait for the saves (the app's exit, the background)."""
    path, _, kind = RUNS[name]
    folder = fresh(probe, tmp_path / "no-thread")
    old = state(probe, folder, path, kind)
    result = fields(run(probe, folder, name + "_no_thread"))
    assert result["pending"] == "0" and result["steps"] == "0" and state(probe, folder, path, kind) == old


@pytest.mark.parametrize("cause", ["no_mutex", "no_thread", "no_file", "fail:1"])
@pytest.mark.parametrize("name", ["profile", "gametype"])
def test_a_write_that_does_not_happen_is_told_to_the_player(probe, tmp_path, name, cause):
    """The menu shows the new setting before its write runs, so whatever stops the write has to be told
    (saved_game_persist_update shows it): not only a file the disk refuses, also a write that never starts."""
    path, _, kind = RUNS[name]
    folder = fresh(probe, tmp_path / "told")
    assert fields(run(probe, fresh(probe, tmp_path / "clean"), name))["told"] == "0"
    if cause == "no_file":
        (folder / path).unlink()
        (folder / path).mkdir()
    old = None if cause == "no_file" else state(probe, folder, path, kind)
    result = fields(run(probe, folder, *([name, cause] if ":" in cause else
                                         [name if cause == "no_file" else f"{name}_{cause}"])))
    assert result["told"] == "1" and result["pending"] == "0"
    assert old is None or state(probe, folder, path, kind) == old


@pytest.mark.parametrize("name", ["new_profile", "new_gametype"])
def test_a_file_that_cannot_be_made_is_not_listed_and_leaves_no_folder(probe, tmp_path, name):
    path, _, kind = RUNS[name]
    failed = 0
    for fault, folder in each_fault(probe, tmp_path, name):
        if not fault.startswith("fail"):
            continue
        result = fields(run(probe, fresh(probe, tmp_path / f"again-{fault.replace(':', '-')}"), name, fault))
        if result["result"] == "-1":
            failed += 1
            assert state(probe, folder, path, kind) == (None, False) and not (folder / path).parent.exists(), fault
        else:
            assert state(probe, folder, path, kind)[1], fault
    assert failed >= 4, "the folder, the temporary file, its write and its sync each fail the new file"


@pytest.mark.parametrize("name", ["new_profile", "new_gametype", "rename_profile", "rename_gametype", "list"])
def test_a_folder_is_made_and_filled_only_under_the_files_mutex(probe, tmp_path, name):
    """A listing removes a folder that holds only its name, so nothing may list while another thread is between
    making a folder and putting its first file in it: making a profile, renaming one and listing all change the
    disk only with the files' mutex held."""
    assert fields(run(probe, fresh(probe, tmp_path / "held", name), name))["unguarded"] == "0"


def test_a_new_file_is_not_made_while_the_files_mutex_cannot_be_had(probe, tmp_path):
    folder = fresh(probe, tmp_path / "refused")
    result = fields(run(probe, folder, "new_profile_no_mutex"))
    assert result["result"] == "-1" and result["steps"] == "0" and not (folder / "u/UDATA/another").exists()


def test_a_new_file_holds_its_record_from_the_start(probe, tmp_path):
    """One replacement makes the file with its record in it: no fault leaves the blank block the game used to write
    first (a listed profile with no name and no levels). `violations` holds a new file to absent or the whole new one;
    here, that the whole new one is not blank."""
    folder = fresh(probe, tmp_path / "new")
    run(probe, folder, "new_profile")
    data, valid = state(probe, folder, *RUNS["new_profile"][::2])
    assert valid and "another".encode("utf-32-le") in data


def test_a_listing_removes_a_saved_game_folder_that_holds_only_its_name(probe, tmp_path):
    """What an app ended while it made or renamed a profile leaves: the folder and its metadata file, never listed,
    the name taken for good. The folders that hold a profile or a game type stay."""
    folder = fresh(probe, tmp_path / "ghost")
    (folder / "u/UDATA/ghost").mkdir()
    (folder / "u/UDATA/ghost/SaveMeta.xbx").write_bytes(b"ghost")
    (folder / "u/UDATA/another").mkdir()
    (folder / "u/UDATA/another/savemeta.xbx").write_bytes(b"another")
    before = [state(probe, folder, *RUNS[name][::2]) for name in ("profile", "gametype")]
    assert fields(run(probe, folder, "list"))["result"] == "2"
    assert sorted(path.name for path in (folder / "u/UDATA").iterdir()) == ["old", "oldtype"]
    assert [state(probe, folder, *RUNS[name][::2]) for name in ("profile", "gametype")] == before
    # the name is free again
    assert fields(run(probe, folder, "new_profile"))["result"] != "-1"


@pytest.mark.parametrize("size", [0, 5, 16 * 1024, 16 * 1024 * 3 + 7])
def test_a_listing_removes_a_new_profiles_folder_that_got_no_further_than_its_blank_saved_game(probe, tmp_path, size):
    """A new profile's folder gets its saved game file, of zeros, before the profile's own: an app ended between the
    two leaves both, and nothing of the player's."""
    folder = fresh(probe, tmp_path / "blank")
    half = folder / "u/UDATA/another"
    half.mkdir()
    (half / "SaveMeta.xbx").write_bytes(b"another")
    (half / "savegame.bin").write_bytes(bytes(size))
    assert fields(run(probe, folder, "list"))["result"] == "2" and not half.exists()
    assert fields(run(probe, folder, "new_profile"))["result"] != "-1"


@pytest.mark.parametrize("at", [0, 16 * 1024, 16 * 1024 * 3 + 6])
def test_one_byte_of_a_saved_game_keeps_its_folder(probe, tmp_path, at):
    folder = fresh(probe, tmp_path / "one-byte")
    half = folder / "u/UDATA/half"
    half.mkdir()
    (half / "SaveMeta.xbx").write_bytes(b"half")
    saved_game = bytearray(16 * 1024 * 3 + 7)
    saved_game[at] = 1
    (half / "savegame.bin").write_bytes(saved_game)
    assert fields(run(probe, folder, "list"))["deletes"] == "0"
    assert (half / "savegame.bin").read_bytes() == saved_game and (half / "SaveMeta.xbx").exists()


@pytest.mark.parametrize("left", ["savegame.bin", "notes.txt", "SAVEGAME.BIN"])
def test_a_listing_never_removes_a_folder_that_holds_anything_else(probe, tmp_path, left):
    """A folder with a campaign's saved game and no profile file is not a profile the game can list, and it is not
    the game's to delete either: removing it deletes the save, here and (through the delete's journal) in iCloud."""
    folder = fresh(probe, tmp_path / "kept")
    (folder / "u/UDATA/half").mkdir()
    (folder / "u/UDATA/half/SaveMeta.xbx").write_bytes(b"half")
    (folder / "u/UDATA/half" / left).write_bytes(SAVED_GAME)
    for _ in range(2):
        result = fields(run(probe, folder, "list"))
        assert result["result"] == "2" and result["deletes"] == "0"
        assert (folder / "u/UDATA/half" / left).read_bytes() == SAVED_GAME
        assert (folder / "u/UDATA/half/SaveMeta.xbx").exists()


def test_an_unchanged_default_profile_is_not_written_again(probe, tmp_path):
    """The default profiles are checked at every launch, on the game's thread: only a changed one costs a write."""
    folder = fresh(probe, tmp_path / "twice")
    assert "steps=0" not in run(probe, folder, "defaults").stdout
    assert "steps=0" in run(probe, folder, "defaults").stdout


def test_the_next_launch_removes_what_an_ended_write_left(probe, tmp_path):
    """A write ended before its rename leaves its temporary file in the session folder, where nothing reads it;
    each file has its own (a profile's file and its saved game share a folder)."""
    for name in RUNS:
        path = Path(RUNS[name][0])
        for fault, folder in each_fault(probe, tmp_path, name):
            left = sorted(found.name for found in (folder / "z").glob("persist-*"))
            if left:
                assert left == [f"persist-{path.parent.name}-{path.name}.new"], fault
                run(probe, folder, "clean")
                assert not list((folder / "z").glob("persist-*"))
                break
        else:
            raise AssertionError(f"{name}: no fault left a temporary file, so none ended a write before its rename")


# The desktop builds' writer (port/linux/src/posix_files.c): its calls that change the disk are renamed to the
# harness's, so each is a step the probe can end or fail.
DESKTOP_WRITER = "port/linux/src/posix_files.c"
DESKTOP_STEPS = {"mkstemp": "fault_mkstemp", "write": "fault_write", "fsync": "fault_fsync", "rename": "fault_rename"}
# a desktop writer that opens the file and writes at offset 0, as every build did before: the negative control
IN_PLACE_WRITER = """
static boolean persist_replace_host_file(const char *host_path, const void *data, long size)
{
	int descriptor, action;

	if (step(0) == STEP_FAIL)
		return FALSE;
	descriptor = open(host_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (descriptor < 0)
		return FALSE;
	action = step(1);
	if (action == STEP_FAIL)
	{
		close(descriptor);
		return FALSE;
	}
	if (action == STEP_TEAR)
	{
		(void)!write(descriptor, data, size / TORN_PART);
		_exit(9);
	}
	(void)!write(descriptor, data, size);
	close(descriptor);
	return TRUE;
}
"""


def desktop_writer(root=ROOT):
    """`posix_replace_file` and `persist_replace_host_file` as the checkout has them, with each disk call a step."""

    text = (root / DESKTOP_WRITER).read_text(encoding="latin-1")
    writer = "\n".join(probe_source.function_in(text, name, DESKTOP_WRITER)
                       for name in ("sync_parent_directory", "posix_replace_file"))
    writer = re.sub(r"\b(" + "|".join(DESKTOP_STEPS) + r")\s*\(", lambda found: DESKTOP_STEPS[found[1]] + "(", writer)
    persist = (root / "port/linux/game/saved_game_persist.c").read_text(encoding="latin-1")
    return "typedef unsigned long posix_ulong;\n" + writer + "\n" + probe_source.function_in(
        persist, "persist_replace_host_file", "saved_game_persist.c")


@pytest.fixture(scope="module")
def desktop_probe(tmp_path_factory):
    """The same functions without the host's writer: the desktop builds' path, through `posix_replace_file`."""
    return build_probe(tmp_path_factory.mktemp("save-desktop-probe"), desktop_writer() + production_functions(ROOT),
                       host_writer=False, source_root=ROOT)


@pytest.fixture(scope="module")
def in_place_probe(tmp_path_factory):
    """The desktop path with a writer that changes the file in place: what the probe must catch."""
    return build_probe(tmp_path_factory.mktemp("save-in-place-probe"), IN_PLACE_WRITER + production_functions(ROOT),
                       host_writer=False, source_root=ROOT)


@pytest.mark.parametrize("name", RUNS)
def test_the_desktop_file_is_the_old_one_or_the_new_one_wherever_the_app_ends(desktop_probe, tmp_path, name):
    assert violations(desktop_probe, tmp_path, name) == []


@pytest.mark.parametrize("name", RENAMES)
def test_a_desktop_rename_leaves_a_whole_file_under_one_name_wherever_the_app_ends(desktop_probe, tmp_path, name):
    assert rename_violations(desktop_probe, tmp_path, name) == []


@pytest.mark.parametrize("name", RUNS)
def test_the_probe_catches_a_file_written_in_place(in_place_probe, tmp_path, name):
    assert violations(in_place_probe, tmp_path, name)


@pytest.mark.parametrize("name", RENAMES)
def test_the_probe_catches_a_rename_written_in_place(in_place_probe, tmp_path, name):
    assert rename_violations(in_place_probe, tmp_path, name)


def direct_writers(root=ROOT, texts=None):
    """{(file, function): the file-writing calls it makes} over every function under source/saved games and the
    desktop's persist file. texts maps a file name to text that stands in for the file's own."""
    found = {}
    texts = texts or {}
    for path in sorted((root / SAVED_GAMES).glob("*.c")) + [root / DESKTOP_PERSIST]:
        text = texts.get(path.name) or path.read_text(encoding="latin-1")
        for name in {definition[0] for definition in probe_source.definitions(text, str(path))}:
            calls = FILE_WRITERS & set(probe_source.called_names(probe_source.function_in(text, name, str(path))))
            if calls:
                found[(path.name, name)] = sorted(calls)
    return found


@pytest.mark.parametrize("file, call", [("player_profile.c", "fwrite(buffer, 1, size, stream);"),
                                        ("saved_game_files.c", "file_write(&file, size, buffer);"),
                                        ("saved_game_persist.c", "rename(temporary, path);")])
def test_the_scan_catches_a_new_writer(file, call):
    """A function that writes a save itself, added to a scanned file, is found."""
    path = next(p for p in sorted((ROOT / SAVED_GAMES).glob("*.c")) + [ROOT / DESKTOP_PERSIST] if p.name == file)
    text = path.read_text(encoding="latin-1") + f"\nvoid scan_probe_writer(void)\n{{\n\t{call}\n}}\n"
    assert (file, "scan_probe_writer") in direct_writers(texts={file: text})


def test_no_other_function_writes_a_file_itself():
    """Every function under source/saved games (and the desktop's persist file) that creates, writes, copies or
    renames a file itself is named in WRITES_IN_PLACE with its reason; a new one, or one that no longer does, fails here."""
    found = direct_writers()
    assert {key: calls for key, calls in found.items() if key not in WRITES_IN_PLACE} == {}
    assert sorted(set(WRITES_IN_PLACE) - set(found)) == [], "these no longer write a file: drop them from WRITES_IN_PLACE"
    # the block writes and the listing's checksum rewrite go through the writer, and a rename's copies too
    files = (ROOT / SAVED_GAMES / "saved_game_files.c").read_text(encoding="latin-1")
    for name in ("saved_game_file_write_block", "enumerate_memory_units", "create_enumerated_saved_game_file_locked"):
        assert "saved_game_persist_replace_file" in probe_source.called_names(probe_source.function_in(files, name))
    assert "saved_game_persist_copy_file" in probe_source.called_names(
        probe_source.function_in(files, "synchronize_metadata_display_name_with_profile_name"))


ASIDE_NAME = "port/runtime/include/halo_saved_game_names.h"
# save code that may move a file aside; the updater's own ".old" is its binary swap, not a save
# (moves a player's map file aside, not a save, and never looks for it again)
MAP_ASIDE = "port/linux/game/map_share.c"
ASIDE_SCAN = (SAVED_GAMES, "port/runtime", "port/linux/game", "port/linux/src/posix_files.c")


def aside_literals(texts=None):
    """Files outside the shared header that spell a save's aside suffix as a string literal (comments ignored)."""
    texts = texts or {}
    paths = []
    for entry in ASIDE_SCAN:
        root = ROOT / entry
        paths += [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.suffix in (".c", ".h", ".m"))
    found = []
    for path in paths:
        relative = path.relative_to(ROOT).as_posix()
        if relative in (ASIDE_NAME, MAP_ASIDE):
            continue
        text = texts.get(relative) or path.read_text(encoding="latin-1")
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.DOTALL)
        if re.search(r'"[^"\n]*\.old"', code):
            found.append(relative)
    return found


def test_one_name_for_a_save_moved_aside():
    """Bug class: two writers spelling the moved-aside name themselves can drift apart, so one would miss or
    clobber the other's copy. Only the shared header spells it; the host writer and the game's opener use it."""
    assert '#define SAVED_GAME_ASIDE_SUFFIX ".old"' in (ROOT / ASIDE_NAME).read_text()
    assert aside_literals() == []
    assert "SAVED_GAME_ASIDE_SUFFIX" in (ROOT / SAVED_GAMES / "game_state_xbox.c").read_text(encoding="latin-1")
    assert "SAVED_GAME_ASIDE_SUFFIX" in (ROOT / "port/runtime/save_writer.h").read_text()


def test_the_aside_scan_catches_a_literal():
    path = f"{SAVED_GAMES}/game_state_xbox.c"
    text = (ROOT / path).read_text(encoding="latin-1") + '\nstatic const char *probe_suffix = ".old";\n'
    assert path in aside_literals(texts={path: text})


@pytest.mark.parametrize("newer", [True, False])
@pytest.mark.parametrize("name, after", [("gametype", GAME_TYPE), ("rename_gametype", RENAMES["rename_gametype"][1])])
def test_a_save_keeps_a_newer_builds_options(probe, tmp_path, name, after, newer):
    """Bug class: an older build rewrites a newer build's data. A game type whose options are of a later version keeps
    them byte for byte, whatever that version put there, while the game type itself is saved; options this build
    understands are written as ever."""
    run(probe, tmp_path, "setup")
    layout = options_layout()
    offset, version = layout["OPTIONS_OFFSET"], layout["OPTIONS_VERSION"] + newer
    path = tmp_path / GAME_TYPE
    block = bytearray(path.read_bytes())
    region = struct.pack("<IHH", layout["OPTIONS_MAGIC"], version, 60)
    region += bytes((7 * index) % 251 for index in range(len(block) - offset - len(region)))
    block[offset:] = region
    path.write_bytes(block)
    run(probe, tmp_path, name)
    saved = (tmp_path / after).read_bytes()
    assert saved[:offset] != bytes(block[:offset]) and len(saved) == len(block)
    assert (saved[offset:] == region) == newer
    if not newer:
        assert struct.unpack_from("<IHH", saved, offset)[:2] == (layout["OPTIONS_MAGIC"], version)
