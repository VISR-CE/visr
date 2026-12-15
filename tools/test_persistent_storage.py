"""Run the real save opener and Save and Quit call chain against temporary files."""
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIZE = 65536


def function(source, name):
    match = re.search(r"^(?:static )?[\w *]+\b" + name + r"\(\s*[^;{]*\)\s*\{", source, re.M)
    assert match, name
    start = source.index("{", match.start())
    depth, end = 1, start + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("persistent-storage-probe")
    source_root = Path(os.environ.get("PERSISTENT_STORAGE_SOURCE_ROOT", ROOT))
    storage = (source_root / "source/saved games/game_state_xbox.c").read_text()
    state = (source_root / "source/saved games/game_state.c").read_text()
    ui = (source_root / "source/interface/ui_widget_event_handler_functions.c").read_text()
    persist = (source_root / "port/linux/game/saved_game_persist.c").read_text()
    # (Save and Quit's opener, which moves a saved game of another size aside, where the source has one)
    openers = ["move_persistent_storage_aside", "open_persistent_storage",
               "game_state_open_persistent_storage", "game_state_open_persistent_storage_for_save"]
    functions = "\n".join([
        *(function(storage, name) for name in openers
          if re.search(r"^(?:static )?[\w *]+\b" + name + r"\(\s*[^;{]*\)\s*\{", storage, re.M)),
        function(persist, "saved_game_persist_allowed"),
        function(state, "game_state_save_to_persistent_storage"),
        function(ui, "pause_game_quit_to_main_menu"),
    ])
    harness = (ROOT / "tools/harness/tests/persistent_storage.c").read_text()
    source = folder / "probe.c"
    # (the Apple path: the host writes the file; the desktop builds keep the in-place write)
    # (the opener's relative include of the shared aside name, inlined where the source has the header)
    names = source_root / "port/runtime/include/halo_saved_game_names.h"
    shared = names.read_text() if names.exists() else ""
    source.write_text(harness.replace("/* PRODUCTION FUNCTIONS */", "#define HALO_IOS 1\n" + shared + functions))
    binary = folder / ("probe.exe" if os.name == "nt" else "probe")
    compiler = shutil.which(os.environ.get("CC", "clang"))
    assert compiler, "clang is required for the persistent-storage regression"
    baseline_flags = ["-Wno-error=format"] if source_root != ROOT else []
    subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", *baseline_flags, "-Wno-unused-function",
                    "-Wno-unused-parameter", "-Wno-sign-compare", str(source), "-o", str(binary)], check=True)
    return binary


def run(probe, folder, mode="open", fault="none"):
    result = subprocess.run([str(probe), str(folder) + os.sep, mode, fault],
                            capture_output=True, text=True, check=True)
    return dict(item.split("=") for item in result.stdout.strip().split()), result.stderr


@pytest.mark.parametrize("size", [0, 31, SIZE - 1, SIZE + 1])
def test_existing_wrong_size_preserved(probe, tmp_path, size, mode="open"):
    path = tmp_path / "savegame.bin"
    original = bytes((i % 251) + 1 for i in range(size))
    path.write_bytes(original)
    result, message = run(probe, tmp_path, mode=mode)
    assert path.read_bytes() == original
    assert result["ok"] == "0"
    assert result["writes"] == "0"
    assert result["live"] == "0"
    assert message


@pytest.mark.parametrize("fault", ["size", "high", "denied"])
def test_existing_file_io_errors_preserve_bytes(probe, tmp_path, fault):
    path = tmp_path / "savegame.bin"
    original = b"p" * SIZE
    path.write_bytes(original)
    result, message = run(probe, tmp_path, fault=fault)
    assert result["ok"] == "0"
    assert path.read_bytes() == original
    assert result["writes"] == result["live"] == "0"
    assert message


def test_existing_valid_file_not_initialized(probe, tmp_path):
    path = tmp_path / "savegame.bin"
    original = b"v" * SIZE
    path.write_bytes(original)
    result, _ = run(probe, tmp_path)
    assert result["ok"] == "1"
    assert result["writes"] == result["live"] == "0"
    assert path.read_bytes() == original


def test_missing_file_created(probe, tmp_path):
    result, _ = run(probe, tmp_path)
    assert result["ok"] == "1"
    assert result["live"] == "0"
    assert (tmp_path / "savegame.bin").read_bytes() == bytes(SIZE)


def test_file_appearing_during_create_is_not_replaced(probe, tmp_path):
    result, message = run(probe, tmp_path, fault="race")
    assert result["ok"] == "0"
    assert result["writes"] == result["live"] == "0"
    assert (tmp_path / "savegame.bin").read_bytes() == b"racing save"
    assert message


@pytest.mark.parametrize("fault", ["write", "short", "seek", "truncate"])
def test_new_file_initialization_failure_closes_without_deletion(probe, tmp_path, fault):
    result, message = run(probe, tmp_path, fault=fault)
    assert result["ok"] == "0"
    assert result["live"] == result["deletes"] == "0"
    assert message


@pytest.mark.parametrize("fault", ["size", "denied", "move"])
def test_save_quit_preflight_failure_keeps_session(probe, tmp_path, fault):
    path = tmp_path / "savegame.bin"
    original = b"old incompatible save"
    path.write_bytes(original)
    result, _ = run(probe, tmp_path, mode="quit", fault=fault)
    assert result["ok"] == "0"
    assert result["notes"] == result["reverts"] == result["menus"] == result["writes"] == result["host_writes"] == "0"
    assert result["dialogs"] == result["paused"] == "1"
    assert result["live"] == "0"
    assert path.read_bytes() == original
    assert not (tmp_path / "savegame.bin.old").exists()


@pytest.mark.parametrize("earlier", [None, b"an earlier set-aside save"])
@pytest.mark.parametrize("size", [31, SIZE - 1, SIZE + 1])
def test_save_quit_moves_a_save_of_another_size_aside(probe, tmp_path, size, earlier):
    """Save and Quit keeps a saved game of another layout as savegame.bin.old (one per slot) and saves."""
    path = tmp_path / "savegame.bin"
    original = bytes((i % 251) + 1 for i in range(size))
    path.write_bytes(original)
    if earlier is not None:
        (tmp_path / "savegame.bin.old").write_bytes(earlier)
    result, _ = run(probe, tmp_path, mode="quit")
    assert result["ok"] == result["notes"] == result["reverts"] == result["menus"] == result["host_writes"] == "1"
    assert result["dialogs"] == result["live"] == "0"
    assert path.read_bytes() == b"c" * SIZE
    assert (tmp_path / "savegame.bin.old").read_bytes() == original


# Bug class: a Save and Quit cut short leaves a file that passes for a saved game. Its preflight
# once created savegame.bin as a full-size file of zeros, which the size check then took as a save;
# an empty one left there was moved aside over the save already kept as savegame.bin.old.
@pytest.mark.parametrize("before", [None, b"", b"old incompatible save"])
def test_save_quit_cut_short_leaves_nothing_that_passes_for_a_save(probe, tmp_path, before):
    path = tmp_path / "savegame.bin"
    aside = tmp_path / "savegame.bin.old"
    kept = b"an earlier set-aside save"
    if before is not None:
        path.write_bytes(before)
    if before != b"old incompatible save":
        aside.write_bytes(kept)
    result, _ = run(probe, tmp_path, mode="quit", fault="crash")
    assert result["ok"] == "0" and result["host_writes"] == "1"
    assert result["writes"] == "0"
    assert path.read_bytes() == b""
    expected_aside = before if before == b"old incompatible save" else kept
    assert aside.read_bytes() == expected_aside
    # the next Save and Quit replaces the empty file and keeps what was moved aside
    result, _ = run(probe, tmp_path, mode="quit")
    assert result["ok"] == result["host_writes"] == "1"
    assert path.read_bytes() == b"c" * SIZE
    assert aside.read_bytes() == expected_aside
    # and an ordinary open never takes the empty file for a saved game
    path.write_bytes(b"")
    result, _ = run(probe, tmp_path)
    assert result["ok"] == "0"
    assert path.read_bytes() == b""


@pytest.mark.parametrize("exists", [False, True])
def test_successful_save_quit(probe, tmp_path, exists):
    path = tmp_path / "savegame.bin"
    if exists:
        path.write_bytes(b"v" * SIZE)
    result, _ = run(probe, tmp_path, mode="quit")
    assert result["ok"] == result["notes"] == result["reverts"] == result["menus"] == result["host_writes"] == "1"
    assert result["dialogs"] == result["live"] == "0"
    # the game itself writes nothing into the saved game: the host's writer replaces it whole
    assert result["writes"] == "0"
    assert path.read_bytes() == b"c" * SIZE


def test_save_quit_without_profile_returns_to_menu(probe, tmp_path):
    path = tmp_path / "savegame.bin"
    original = b"campaign save"
    path.write_bytes(original)
    result, _ = run(probe, tmp_path, mode="quit", fault="no_profile")
    assert result["ok"] == result["menus"] == "1"
    assert result["writes"] == result["notes"] == result["reverts"] == result["dialogs"] == result["host_writes"] == "0"
    assert result["live"] == "0"
    assert path.read_bytes() == original


@pytest.mark.parametrize("fault", ["replay", "scripted"])
def test_save_quit_in_a_replay_or_scripted_run_leaves_the_saved_game(probe, tmp_path, fault):
    """A replay plays under the device's own profile: Save and Quit there must not replace its saved game."""
    path = tmp_path / "savegame.bin"
    original = b"v" * SIZE
    path.write_bytes(original)
    result, _ = run(probe, tmp_path, mode="quit", fault=fault)
    assert result["ok"] == result["menus"] == "1"
    assert result["writes"] == result["host_writes"] == result["reverts"] == result["dialogs"] == result["live"] == "0"
    assert path.read_bytes() == original


@pytest.mark.parametrize("fault", ["write", "short", "seek", "header_write"])
def test_write_failure_does_not_quit(probe, tmp_path, fault):
    path = tmp_path / "savegame.bin"
    path.write_bytes(b"v" * SIZE)
    result, _ = run(probe, tmp_path, mode="quit", fault=fault)
    assert result["ok"] == result["menus"] == result["live"] == "0"
    assert result["dialogs"] == result["reverts"] == result["paused"] == result["host_writes"] == "1"
    # the game writes nothing in place, so a failed save leaves the saved game that was there
    assert result["writes"] == "0"
    assert path.read_bytes() == b"v" * SIZE


def test_save_replaces_whatever_is_at_the_path(probe, tmp_path):
    """The saved game is replaced whole by path; the handle of the check before the revert is closed, not written."""
    (tmp_path / "savegame.bin").write_bytes(b"v" * SIZE)
    result, _ = run(probe, tmp_path, mode="quit", fault="replace")
    assert result["ok"] == result["host_writes"] == "1"
    assert (tmp_path / "savegame.bin").read_bytes() == b"c" * SIZE
    assert (tmp_path / "original.bin").read_bytes() == b"v" * SIZE
    assert result["live"] == result["writes"] == "0"


def test_explicit_directory_rejected(probe, tmp_path):
    test_existing_wrong_size_preserved(probe, tmp_path, 31, mode="directory")
