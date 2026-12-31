"""An Apple TV purge of Caches leaves the player's settings, profiles and game types to come back from the backup.

The class of bug: tvOS keeps no Documents folder, so everything VISR writes lives in Library/Caches, which the
system empties when it wants the space. config.toml, the last-profile pointers, every profile and every game type
went with it. port/runtime/defaults_backup.c keeps a copy of them in the app's user defaults (the store tvOS keeps)
and puts back what is missing at launch.

The probe (tools/harness/tests/defaults_backup.c) runs that module against real files and a store kept in a file:
a purge deletes the whole folder, and a restore must bring every file back byte for byte with its time, never
replace a file that is there, and keep the archive under the budget in the order settings, profiles, game types.
DEFAULTS_BACKUP_SOURCE_ROOT points the probe at another checkout."""
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

SOURCE_ROOT = Path(os.environ.get("DEFAULTS_BACKUP_SOURCE_ROOT", ROOT))
MODULE = "port/runtime/defaults_backup.c"
HOST = "port/ios/host/host_defaults_backup.m"
# Apple's tvOS guide gives 500 KB for an app's user defaults; the budget leaves room under it
DOCUMENTED_LIMIT = 500 * 1024
SETTINGS = {"config.toml": b"[display]\nmenus = \"xbox\"\n", "save/z/lastprof.txt": b"u/UDATA/0001\n",
            "save/z/lastmpvr.txt": b"u/UDATA/0003\n"}
UDATA = "save/u/UDATA"


def build_probe(folder, module_text, relaxed=()):
    module = folder / "defaults_backup.c"
    module.write_text(module_text)
    assert cc.available(), "clang is required for the defaults backup regression"
    return cc.build([ROOT / "tools/harness/tests/defaults_backup.c", module], output=folder / "probe", std="gnu11",
                    includes=[SOURCE_ROOT / "port/runtime"], relaxed=["unused-parameter", "sign-compare", *relaxed])


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    return build_probe(tmp_path_factory.mktemp("defaults-backup-probe"), (SOURCE_ROOT / MODULE).read_text())


@pytest.fixture(scope="module")
def no_restore_probe(tmp_path_factory):
    """The same module with the restore taken out: the purge test must fail against it."""
    text = (SOURCE_ROOT / MODULE).read_text()
    function = probe_source.function_in(text, "defaults_backup_restore", MODULE)
    stub = function[:function.index("{")] + "{\n\t(void)data_root; (void)store; if (summary) summary->files = 0;\n\treturn 0;\n}"
    return build_probe(tmp_path_factory.mktemp("defaults-backup-mutant"), text.replace(function, stub),
                       relaxed=["unused-function"])


def run(probe, root, *arguments):
    result = subprocess.run([str(probe), str(root), *map(str, arguments)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    fields = {key: int(value) for key, value in (item.split("=") for item in result.stdout.split())}
    return fields, result.stderr


def write(root, relative, data, mtime):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, ns=(mtime, mtime))


def player_files(root, profile_size=4096, game_type_size=1024):
    """Settings, two profiles, two game types and a campaign checkpoint, each with its own time."""
    files, mtime = {}, 1_765_000_000_123_456_789
    for relative, data in SETTINGS.items():
        files[relative] = data
    for number, folder in enumerate(("0001", "0002")):
        files[f"{UDATA}/{folder}/blam.sav"] = bytes([number + 1]) * profile_size
        files[f"{UDATA}/{folder}/SaveMeta.xbx"] = f"profile {folder}".encode("utf-16-le")
    for number, folder in enumerate(("0003", "0004")):
        files[f"{UDATA}/{folder}/blam.lst"] = bytes([number + 0x40]) * game_type_size
        files[f"{UDATA}/{folder}/SaveMeta.xbx"] = f"game type {folder}".encode("utf-16-le")
    for index, (relative, data) in enumerate(files.items()):
        write(root, relative, data, mtime + index * 1_000_000_007)
    write(root, f"{UDATA}/0005/savegame.bin", b"\0" * 65536, mtime)
    write(root, f"{UDATA}/0005/SaveMeta.xbx", b"checkpoint", mtime)
    return files


def snapshot(root, files):
    return {relative: ((root / relative).read_bytes(), (root / relative).stat().st_mtime_ns) for relative in files}


def purge_and_restore(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    before = snapshot(root, files)
    saved, _ = run(probe, root, "save", store, 393216)
    assert saved["status"] == 0 and saved["stored"] == 1 and saved["files"] == len(files), saved
    shutil.rmtree(root)
    restored, _ = run(probe, root, "restore", store)
    return root, files, before, restored


def test_a_purge_brings_every_file_back_byte_for_byte_with_its_time(probe, tmp_path):
    root, files, before, restored = purge_and_restore(probe, tmp_path)
    assert restored == {"files": len(files), "failed": 0, "status": 0}
    assert snapshot(root, files) == before
    # the checkpoint is not backed up, nor a folder that holds only it
    assert not (root / UDATA / "0005").exists()
    assert not [path for path in root.rglob("*.restoring")]


def test_the_restore_check_fails_without_the_restore(no_restore_probe, tmp_path):
    root, files, before, restored = purge_and_restore(no_restore_probe, tmp_path)
    assert restored["files"] == 0
    assert not (root / "config.toml").exists()


def test_a_restore_never_replaces_a_file_that_is_there(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    newer = b"[display]\nmenus = \"newer\"\n"
    write(root, "config.toml", newer, 1_900_000_000_000_000_000)
    (root / UDATA / "0002" / "blam.sav").unlink()
    restored, _ = run(probe, root, "restore", store)
    assert restored == {"files": 1, "failed": 0, "status": 0}
    assert (root / "config.toml").read_bytes() == newer
    assert (root / UDATA / "0002" / "blam.sav").exists()


def test_the_archive_stays_under_the_budget_in_priority_order(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root, profile_size=6000, game_type_size=6000)
    settings_size = sum(18 + len(name) + len(data) for name, data in SETTINGS.items()) + 12
    unit = lambda folder, main: 2 * 18 + len(f"{UDATA}/{folder}/{main}") + len(f"{UDATA}/{folder}/SaveMeta.xbx") \
        + len(files[f"{UDATA}/{folder}/{main}"]) + len(files[f"{UDATA}/{folder}/SaveMeta.xbx"])
    # room for the settings, both profiles and one game type
    limit = settings_size + unit("0001", "blam.sav") + unit("0002", "blam.sav") + unit("0003", "blam.lst") + 100
    saved, log = run(probe, root, "save", store, limit)
    assert saved["status"] == 0 and saved["left_out"] == 1, saved
    assert saved["bytes"] <= limit and store.stat().st_size == saved["bytes"]
    assert re.search(r"game type save/u/UDATA/000[34]/blam\.lst left out", log), log
    shutil.rmtree(root)
    run(probe, root, "restore", store)
    for relative in [*SETTINGS, f"{UDATA}/0001/blam.sav", f"{UDATA}/0002/blam.sav"]:
        assert (root / relative).read_bytes() == files[relative]
    kept = [folder for folder in ("0003", "0004") if (root / UDATA / folder / "blam.lst").exists()]
    # the newest game type is the one kept, whole
    assert kept == ["0004"] and (root / UDATA / "0004" / "SaveMeta.xbx").exists()


def test_a_tight_budget_keeps_settings_before_profiles(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root, profile_size=6000)
    saved, log = run(probe, root, "save", store, 1024)
    assert saved["files"] == len(SETTINGS) and saved["left_out"] == 4 and saved["bytes"] <= 1024, saved
    assert log.count("profile ") == 2 and log.count("game type ") == 2


def test_an_unchanged_backup_is_not_stored_again(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 0
    write(root, "config.toml", b"changed\n", 1_900_000_000_000_000_000)
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1


@pytest.mark.parametrize("name", ["../outside", "/absolute", "save/../../outside", "save//z"])
def test_a_damaged_archive_writes_nothing_outside_the_folder(probe, tmp_path, name):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    root.mkdir()
    encoded = name.encode()
    store.write_bytes(b"VISRBAK1" + struct.pack("<IH", 1, len(encoded)) + encoded
                      + struct.pack("<qII", 0, 0, 3) + b"bad")
    restored, log = run(probe, root, "restore", store)
    assert restored == {"files": 0, "failed": 0, "status": -1} and "damaged" in log
    assert not (tmp_path / "outside").exists() and not Path("/absolute").exists()


def test_a_missing_backup_restores_nothing(probe, tmp_path):
    assert run(probe, tmp_path / "Halo", "restore", tmp_path / "none.bin")[0] == {"files": 0, "failed": 0, "status": 0}


def test_the_budget_sits_under_the_tvos_limit_and_the_host_uses_it(probe, tmp_path):
    assert 0 < run(probe, tmp_path, "limit")[0]["limit"] <= DOCUMENTED_LIMIT * 4 // 5
    probe_source.assert_reaches(SOURCE_ROOT / HOST, "backup_pass", "DEFAULTS_BACKUP_LIMIT", depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / HOST, "host_defaults_backup_restore", "defaults_backup_restore(",
                                depth=0)
    # the restore runs before anything reads config.toml
    main = probe_source.body(SOURCE_ROOT / "port/ios/host/host_main.m", "main")
    assert probe_source.calls_in_order(main, "host_defaults_backup_restore(", "host_config_string(")


def test_the_host_refuses_an_archive_the_system_would_end_the_app_for(probe, tmp_path):
    """Bug class: a budget for the archive alone. tvOS counts all of the app's defaults and calls abort() inside
    setObject:forKey: past its limit, so other keys that grew made every launch crash."""
    refuse = probe_source.body(SOURCE_ROOT / HOST, "backup_set")
    assert probe_source.calls_in_order(refuse, "backup_room(", "return -1;", "setObject:")
    for call in ("defaults_backup_room(", "other_defaults_size("):
        probe_source.assert_reaches(SOURCE_ROOT / HOST, "backup_room", call, depth=0)
    # measured on an Apple TV HD: 1,024,000 bytes were stored, 1,109,264 ended the app
    limits = run(probe, tmp_path, "limit")[0]
    assert DOCUMENTED_LIMIT < limits["system_limit"] <= limits["system_stored"] == 1_024_000


@pytest.mark.parametrize("written_since", [
    {},
    {"save/z/lastprof.txt": b"x"},
    # a setting the player changed, or a profile iCloud brought, before the next pass
    {"config.toml": b"[display]\nmenus = \"since\"\n"},
    {"config.toml": b"[display]\nmenus = \"since\"\n", f"{UDATA}/0009/blam.sav": b"n" * 4096,
     f"{UDATA}/0009/SaveMeta.xbx": b"new"},
])
def test_a_purge_while_suspended_never_costs_a_stored_file(probe, tmp_path, written_since):
    """Bug class: a backup pass after the system purged the folder overwrites the only copy with what the running app
    has written there since."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    before = snapshot(root, files)
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1
    shutil.rmtree(root)
    for relative, data in written_since.items():
        write(root, relative, data, 1_765_500_000_000_000_000)
    for _ in range(2):
        assert run(probe, root, "save", store, 393216)[0]["status"] == 0
    expected = {**{relative: held[0] for relative, held in before.items()}, **written_since}
    # in the folder at once, and again from the archive after another purge
    for _ in range(2):
        assert {relative: (root / relative).read_bytes() for relative in expected} == expected
        shutil.rmtree(root)
        assert run(probe, root, "restore", store)[0]["files"] == len(expected)


def test_coming_back_to_the_app_runs_a_pass_before_the_game_writes_again():
    text = (SOURCE_ROOT / HOST).read_text()
    start = probe_source.body_in(text, "host_defaults_backup_start")
    observer = start[start.index("UIApplicationWillEnterForegroundNotification"):]
    assert probe_source.calls_in_order(observer.split("}];")[0], "backup_pass()")


def test_a_purge_whose_files_cannot_go_back_keeps_the_archive(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    good = store.read_bytes()
    shutil.rmtree(root)
    write(root, "config.toml", b"[display]\n", 1_765_500_000_000_000_000)
    (root / "save").mkdir()
    (root / "save").chmod(0o500)
    saved, _ = run(probe, root, "save", store, 393216)
    (root / "save").chmod(0o700)
    assert saved["stored"] == 0 and saved["kept"] == 1 and store.read_bytes() == good
    assert run(probe, root, "save", store, 393216)[0]["kept"] == 0
    assert (root / UDATA / "0001" / "blam.sav").exists()


def test_a_player_deleting_a_profile_still_updates_the_archive(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    before = store.read_bytes()
    shutil.rmtree(root / UDATA / "0001")
    saved, _ = run(probe, root, "save", store, 393216)
    assert saved["stored"] == 1 and saved["kept"] == 0 and store.read_bytes() != before


def test_a_failed_put_back_is_a_status_not_a_log_phrase(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    run(probe, root, "save", store, 393216)
    shutil.rmtree(root)
    (root / "save").mkdir(parents=True)
    (root / "save").chmod(0o500)  # the folder every save file goes under cannot be written
    try:
        restored, _ = run(probe, root, "restore", store)
    finally:
        (root / "save").chmod(0o700)
    assert restored["status"] == -1 and restored["failed"] >= 1 and restored["files"] < len(files)
    host = (SOURCE_ROOT / HOST).read_text()
    assert "strstr" not in host and "backup_write_failed" not in host and "summary.failed" in host


@pytest.mark.parametrize("rename", [False, True])
def test_a_deleted_or_renamed_profile_stays_gone_after_the_app_ends(probe, tmp_path, rename):
    """Bug class: a restore brings back what the player removed. Every launch restores whatever the archive has and
    the folder lacks, purged or not, so the archive has to forget a removed folder before the app can end."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    if rename:  # the game makes the new folder first, then deletes the old one
        shutil.copytree(root / UDATA / "0002", root / UDATA / "0009")
    shutil.rmtree(root / UDATA / "0002")
    # the pass host_save_folder_removed asks for; without it this is the bug
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1
    assert run(probe, root, "restore", store)[0]["files"] == 0
    assert not (root / UDATA / "0002").exists()
    assert (root / UDATA / "0009" / "blam.sav").exists() == rename


REMOVED_NOTES = "save/.defaults-backup-removed"


def noted(root):
    return sorted(path.name for path in (root / REMOVED_NOTES).iterdir()) if (root / REMOVED_NOTES).exists() else []


@pytest.fixture
def backed_up(probe, tmp_path):
    """A player's files and the archive of them, with profile 0002 announced as being removed."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    run(probe, root, "save", store, 393216)
    assert run(probe, root, "removing", f"{root}/{UDATA}/0002/")[0]["status"] == 0
    assert noted(root) == ["0002"]
    return root, store, files


@pytest.mark.parametrize("left", [(), ("blam.sav",), ("SaveMeta.xbx",)])
def test_an_app_that_ends_before_the_pass_does_not_bring_a_removed_profile_back(probe, backed_up, left):
    """Bug class: a restore brings back what the player removed. The app can end at any point between the first file
    going and the pass that takes the folder out of the archive; the next launches put none of its files back."""
    root, store, _ = backed_up
    for path in list((root / UDATA / "0002").iterdir()):
        if path.name not in left:
            path.unlink()
    if not left:
        (root / UDATA / "0002").rmdir()
    for _ in range(2):
        assert run(probe, root, "restore", store)[0] == {"files": 0, "failed": 0, "status": 0}
        folder = root / UDATA / "0002"
        assert sorted(path.name for path in folder.iterdir()) == sorted(left) if left else not folder.exists()


def test_a_purge_brings_a_profile_that_was_being_removed_back_with_the_rest(probe, backed_up):
    """The notes are in the folder tvOS empties, so a purge cannot leave some files out."""
    root, store, files = backed_up
    before = snapshot(root, files)
    shutil.rmtree(root)
    assert run(probe, root, "restore", store)[0]["status"] == 0
    assert snapshot(root, files) == before


def test_a_note_lasts_until_the_archive_forgets_the_folder(probe, backed_up):
    root, store, _ = backed_up
    good = store.read_bytes()
    shutil.rmtree(root / UDATA / "0002")
    # a store that takes nothing keeps the archive that still holds the folder
    limits = run(probe, root, "limit")[0]
    assert run(probe, root, "save", store, 393216, limits["system_stored"])[0]["status"] == -1
    assert store.read_bytes() == good and noted(root) == ["0002"]
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1
    assert noted(root) == []


def test_a_profile_made_again_under_a_removed_name_comes_back(probe, backed_up):
    """Bug class: a note outlives what it is about. The player removes a profile and makes one with the same name before
    the next pass; the pass stores the new one, and a purge of some of its files must not leave it without them."""
    root, store, _ = backed_up
    folder = root / UDATA / "0002"
    shutil.rmtree(folder)
    folder.mkdir()
    new = {name: name.encode() * 40 for name in ("SaveMeta.xbx", "blam.sav")}
    for name, data in new.items():
        (folder / name).write_bytes(data)
    assert run(probe, root, "save", store, 393216)[0]["stored"] == 1
    assert noted(root) == []
    (folder / "blam.sav").unlink()
    assert run(probe, root, "restore", store)[0]["files"] == 1
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == new


def test_a_pass_before_the_first_file_goes_keeps_the_note(probe, backed_up):
    """The folder is still whole and the archive holds it: it is the one being removed, also when the note was there
    from an earlier removal of a profile with that name."""
    root, store, _ = backed_up
    folder = root / UDATA / "0002"
    for again in (False, True):
        if again:
            for path in list(folder.iterdir()):
                data = path.read_bytes()
                path.unlink()
                path.write_bytes(data)
            assert run(probe, root, "removing", f"{root}/{UDATA}/0002/")[0]["status"] == 0
        run(probe, root, "save", store, 393216)
        assert noted(root) == ["0002"]
    shutil.rmtree(folder)
    assert run(probe, root, "restore", store)[0]["files"] == 0
    assert not folder.exists()


def test_a_folder_that_was_not_removed_after_all_is_backed_up_again(probe, backed_up):
    """The app ended before the first file went: the folder is whole, so the next launch takes the note away."""
    root, store, files = backed_up
    before = snapshot(root, files)
    assert run(probe, root, "restore", store)[0]["files"] == 0
    assert noted(root) == []
    shutil.rmtree(root)
    run(probe, root, "restore", store)
    assert snapshot(root, files) == before


@pytest.mark.parametrize("folder", ["save/z", UDATA, f"{UDATA}/", f"{UDATA}/../x"])
def test_only_a_folder_of_the_archive_gets_a_note(probe, tmp_path, folder):
    root = tmp_path / "Halo"
    player_files(root)
    assert run(probe, root, "removing", root / folder if not folder.endswith("/") else f"{root}/{folder}")[0]["status"] == 0
    assert noted(root) == []


@pytest.mark.parametrize("rename", [False, True])
def test_a_removed_profile_leaves_the_archive_when_the_store_has_no_more_room(probe, tmp_path, rename):
    """Bug class: a restore brings back what the player removed. With the app's other defaults grown past the system's
    limit the store takes no larger archive, and the old one, kept whole, restored every folder removed since. A
    renamed profile is in the archive under its new name."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    stored = store.stat().st_size
    if rename:
        shutil.copytree(root / UDATA / "0002", root / UDATA / "0009")
    shutil.rmtree(root / UDATA / "0002")
    write(root, f"{UDATA}/0010/blam.sav", b"n" * 4096, 1_765_000_900_000_000_000)  # no room for every file
    write(root, f"{UDATA}/0010/SaveMeta.xbx", b"n", 1_765_000_900_000_000_000)
    others = run(probe, root, "limit")[0]["system_stored"] - stored
    saved, _ = run(probe, root, "save", store, 393216, others)
    assert saved["status"] == 0 and saved["stored"] == 1 and saved["left_out"] == int(rename), saved
    assert store.stat().st_size <= stored
    shutil.rmtree(root)
    assert run(probe, root, "restore", store)[0]["status"] == 0
    back = {path.name for path in (root / UDATA).iterdir()}
    assert "0002" not in back and "0010" in back and ("0009" in back or not rename), back


def test_no_archive_is_stored_past_what_the_system_was_seen_to_take(probe, tmp_path):
    """An archive smaller than the stored one is no exception: nothing measured says the system looks at the growth."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    run(probe, root, "save", store, 393216)
    good, limits = store.read_bytes(), run(probe, root, "limit")[0]
    shutil.rmtree(root / UDATA / "0002")
    for others in range(limits["system_limit"] - 2 * len(good), limits["system_stored"] + 2000, 997):
        store.write_bytes(good)
        run(probe, root, "save", store, 393216, others)
        assert store.read_bytes() == good or others + store.stat().st_size <= limits["system_stored"], others
    assert run(probe, root, "save", store, 393216, limits["system_stored"])[0]["status"] == -1


def test_a_store_with_room_for_a_few_files_keeps_the_archive_of_all(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    player_files(root)
    for index in range(8):
        write(root, f"{UDATA}/002{index}/blam.sav", b"p" * 4096, 1_765_000_800_000_000_000)
    run(probe, root, "save", store, 393216)
    good, limits = store.read_bytes(), run(probe, root, "limit")[0]
    write(root, f"{UDATA}/0010/blam.sav", b"n" * 64, 1_765_000_900_000_000_000)
    others = limits["system_limit"] - 1000
    assert len(good) > 1000 and others + len(good) > limits["system_stored"], "the stored archive is past the limit"
    assert run(probe, root, "save", store, 393216, others)[0]["status"] == -1 and store.read_bytes() == good


def test_a_purge_with_no_room_stores_what_an_unpurged_folder_would(probe, tmp_path):
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    before = snapshot(root, files)
    run(probe, root, "save", store, 393216)
    good = store.read_bytes()
    others = run(probe, root, "limit")[0]["system_stored"] - len(good)
    archives = []
    for purged in (False, True):
        store.write_bytes(good)
        if purged:
            shutil.rmtree(root)
        write(root, f"{UDATA}/0009/blam.sav", b"n" * 512, 1_765_000_900_000_000_000)
        assert run(probe, root, "save", store, 393216, others)[0]["status"] == 0
        assert snapshot(root, files) == before
        archives.append(store.read_bytes())
    assert archives[0] == archives[1] and len(archives[0]) <= len(good)


def test_removing_a_folder_brings_the_backup_up_to_date_at_once():
    """XDeleteSaveGame is where the game removes a profile's or game type's folder (a rename ends there too):
    tools/test_saved_game_persist.py runs it. iCloud removes one between local_write_begin and local_write_end. From
    both the host's pass is asked for, on its own queue."""
    cloud = SOURCE_ROOT / "port/runtime/cloud_saves.c"
    text = cloud.read_text()
    calls = {name: probe_source.called_names(probe_source.body_in(text, name))
             for name, *_ in probe_source.definitions(text)}
    removers = [name for name, called in calls.items() if "local_remove_slot" in called]
    assert removers and [name for name, called in calls.items() if "rmdir" in called] == ["local_remove_slot"]
    for name in removers:
        assert probe_source.calls_in_order(probe_source.body_in(text, name), "config.local_write_begin(",
                                           "local_remove_slot(", "config.local_write_end(")
    probe_source.assert_reaches(SOURCE_ROOT / "port/ios/host/host_cloud_saves.m", "cloud_slot_removing",
                                "host_save_folder_removing(", depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / "port/ios/host/host_save_writer.c", "host_save_folder_removing",
                                "host_defaults_backup_removing(", depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / HOST, "host_defaults_backup_removing", "defaults_backup_removing(",
                                depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / "port/ios/host/host_cloud_saves.m", "cloud_write_end",
                                "host_save_folder_removed(", depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / "port/linux/src/xbox_xapi.c", "XDeleteSaveGame",
                                "host_save_folder_removed(", depth=0)
    probe_source.assert_reaches(SOURCE_ROOT / "port/ios/host/host_save_writer.c", "host_save_folder_removed",
                                "host_defaults_backup_soon(", depth=0)
    soon = probe_source.body(SOURCE_ROOT / HOST, "host_defaults_backup_soon")
    assert probe_source.calls_in_order(soon, "dispatch_async(", "backup_pass(")


@pytest.mark.parametrize("unreadable", [False, True])
def test_a_config_file_over_the_budget_never_freezes_the_archive(probe, tmp_path, unreadable):
    """Bug class: one oversized file stops the backup of all the others. The archive is kept as it was only when
    config.toml is gone from the folder (a purge), not when it is there and did not go in."""
    root, store = tmp_path / "Halo", tmp_path / "defaults.bin"
    files = player_files(root)
    run(probe, root, "save", store, 393216)
    if unreadable:
        (root / "config.toml").chmod(0)
    else:
        write(root, "config.toml", b"#" * 393217, 1_900_000_000_000_000_000)
    made = f"{UDATA}/0006/blam.sav"
    write(root, made, b"made later", 1_900_000_000_000_000_000)
    saved, log = run(probe, root, "save", store, 393216)
    assert saved["stored"] == 1 and saved["kept"] == 0 and saved["left_out"] == 1, saved
    assert "setting config.toml left out" in log
    shutil.rmtree(root)
    # the folder is purged now: this archive, though it has no config.toml, is the one to keep
    assert run(probe, root, "save", store, 393216)[0]["kept"] == 1
    run(probe, root, "restore", store)
    assert (root / made).read_bytes() == b"made later"
    assert (root / UDATA / "0001" / "blam.sav").read_bytes() == files[f"{UDATA}/0001/blam.sav"]


def test_the_default_config_file_leaves_half_the_budget_to_the_profiles(probe, tmp_path):
    """config.toml goes in first and grows with every setting. All the text of the settings table is more than the
    file the game writes; past half the budget, shorten comments or change how the archive stores the file."""
    table = probe_source.block("port/linux/src/port_config.c", "config_settings[] =")
    written = sum(len(literal) - 2 for literal in re.findall(r'"(?:[^"\\]|\\.)*"', table))
    assert 50_000 < written <= run(probe, tmp_path, "limit")[0]["limit"] // 2
