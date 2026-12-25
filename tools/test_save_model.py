"""What the player should still have, whatever a single call to the disk does.

The class of bug: a step between two states of the player's files that nobody thought of. Every save fix so far was one
step of one operation (a rename cut short, a name with no file, a file with no sync, a failure nobody heard of). Here
every operation on saves, profiles, game types, settings and checkpoints runs with every one of its writes, syncs,
closes, renames, new and removed names failed, torn, met by a full disk, or the last before the app or the power goes;
then the game is launched again, and what it lists is compared with a model of what the player should still have
(tools/harness/tests/save_model.h has the rules). The functions are the game's and the host's own; the probe is
save_atomic.c. No step is listed by hand: a call added to an operation is a step the model tries.

SAVE_ATOMIC_SOURCE_ROOT points it at another checkout."""
import re
import subprocess

import pytest

import test_save_atomic as save_atomic
from probekit import cc
from probekit import source as probe_source

TESTS = save_atomic.ROOT / "tools/harness/tests"
FOLDERS = "port/linux/src/xbox_xapi.c"
FOLDER_FUNCTIONS = ("save_name_hash", "save_directory_for", "save_read_name", "save_file_is_blank",
                    "save_files_are_same", "save_folder_is_spare", "halo_save_folder_holds_nothing",
                    "halo_save_folder_is_copied", "save_write_name", "XCreateSaveGame", "save_delete_pass",
                    "delete_tree", "XDeleteSaveGame", "save_game_find_destroy", "save_game_find_fill",
                    "XFindFirstSaveGame", "XFindNextSaveGame", "XFindClose")
ASIDE = "source/saved games/game_state_xbox.c"
ASIDE_FUNCTIONS = ("move_persistent_storage_aside", "game_state_set_persistent_storage_aside")
DESKTOP_CALLS = ("write", "fsync", "close", "rename", "unlink")


def folder_functions(source_root):
    text = (source_root / FOLDERS).read_text(encoding="latin-1")
    return "\n".join([
        probe_source.structure_in(text, "save_game_find", FOLDERS), probe_source.function_in(text, "delete_tree", FOLDERS).split("{")[0].split("*/")[-1].strip() + ";",
        "enum { SAVE_DELETE_PASSES = 3 };",
        *(probe_source.function_in(text, name, FOLDERS) for name in FOLDER_FUNCTIONS if probe_source.defined_in(text, name))]
    ).replace("extern unsigned char saved_game", "extern boolean saved_game")


def desktop_writer():
    """`posix_replace_file` with its calls to the disk made the model's."""
    writer = save_atomic.desktop_writer()
    for name in ("write", "fsync", "rename"):
        writer = writer.replace(f"fault_{name}(", f"{name}(")
    return re.sub(r"(?<![\w>.])(" + "|".join(DESKTOP_CALLS) + r")\s*\(", r"model_\1(", writer.replace(
        "fault_mkstemp(", "model_mkstemp("))


def build_model(folder, host_writer=True, source_root=save_atomic.SOURCE_ROOT, change=lambda text: text):
    production = save_atomic.production_functions(source_root)
    for name in save_atomic.FOLDER_LOOKS:  # (with the folder functions here)
        if probe_source.defined_in(production, name):
            production = production.replace(probe_source.function_in(production, name), "")
    # (the game's long is 32 bits, as a DWORD is)
    aside = (source_root / ASIDE).read_text(encoding="latin-1").replace("(unsigned long)-1", "(DWORD)-1")
    functions = change("\n".join([
        "" if host_writer else desktop_writer(), folder_functions(source_root), production,
        *(probe_source.function_in(aside, name, ASIDE) for name in ASIDE_FUNCTIONS)]))
    backup = cc.build([source_root / "port/runtime/defaults_backup.c"], output=folder / "defaults_backup.o",
                      std="gnu11", product="object", includes=[source_root / "port/runtime"],
                      options=["-include", str(TESTS / "save_model_shim.h")])
    return save_atomic.build_probe(folder, functions, host_writer=host_writer, source_root=source_root,
                                   defines=["SAVE_MODEL=1"], includes=[TESTS],
                                   objects=[backup])


def findings(probe, folder, *only):
    result = subprocess.run([str(probe), str(folder / "case"), *only], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = result.stdout.splitlines()
    return lines[:-1], int(re.fullmatch(r"runs=(\d+) findings=\d+", lines[-1]).group(1))


@pytest.mark.parametrize("host_writer", [True, False], ids=["host", "desktop"])
def test_the_player_keeps_what_the_model_says(tmp_path, host_writer):
    found, runs = findings(build_model(tmp_path, host_writer), tmp_path)
    assert found == []
    assert runs > 400, "every operation has a dozen steps or more, each tried in several ways"


@pytest.mark.parametrize("into", ["old", "new"])
def test_a_rename_is_not_finished_while_a_checkpoint_for_either_folder_is_with_the_writer(tmp_path, into):
    """Both folders of a rename that was cut short, and the one a listing would remove has a checkpoint coming that is
    not in it yet. The delete would withdraw the checkpoint: the folder stays until it is written, and then differs."""
    result = subprocess.run([str(build_model(tmp_path)), str(tmp_path / "case"), "queued-checkpoint", into],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.split() == ["kept=1", "listed=2", "then=2"]
