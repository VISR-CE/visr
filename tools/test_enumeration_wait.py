"""A menu that reads a saved game's name while the launch's listing runs waits for the listing.

The class of bug: the list of saved games (the mapfile) is written by a listing on its own thread at launch, and the functions
that read or change an entry asserted `!enumeration_in_progress` before taking the mapfile's mutex. A screen that drew a game
type's or a profile's name during the listing halted the game (`saved_game_files.c,#1961`, from a game type list's row). The
original game never draws such a screen then, because its menus take no input until the listing's thread ends; a screen opened
any other way (a debug screen at launch, anything a later change opens without input) did.

The rule: the listing holds the mapfile's mutex from its start to its end, and every function that takes that mutex checks the
flag only once it holds it. Another thread then waits; only the listing's own thread can still fail the assertion.

The probe (tools/harness/tests/enumeration_wait.c) runs the game's own functions on two threads. No function is listed by hand:
the ones probed are every function in the file that takes the mapfile's mutex and checks the flag, so a new one must be given a
call in the probe.

ENUMERATION_WAIT_SOURCE_ROOT points the same probe at another checkout (the build before this one, to see it fail)."""
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402

SOURCE_ROOT = Path(os.environ.get("ENUMERATION_WAIT_SOURCE_ROOT", ROOT))
SAVED_GAME_FILES = "source/saved games/saved_game_files.c"
FLAG = "!saved_game_files_globals.enumeration_in_progress"
TAKE, RELEASE = "saved_game_files_take_mapfile_mutex()", "saved_game_files_release_mapfile_mutex()"
LISTING = ("enumerate_saved_game_files_start", "enumerate_saved_game_files_end", "enumerate_saved_game_file")
HELPERS = ("saved_game_files_take_mapfile_mutex", "saved_game_files_release_mapfile_mutex")


def source_text():
    return (SOURCE_ROOT / SAVED_GAME_FILES).read_text(encoding="latin-1")


def bodies(text):
    """name -> the function's text with its comments blanked, for every function the file defines"""
    return {name: probe_source.mask(text[start:end], strings=False) for name, start, _, end in probe_source.definitions(text)}


def accessors(text):
    """the functions that take the mapfile's mutex themselves and check the listing flag: the mapfile's readers and writers"""
    return sorted(name for name, body in bodies(text).items() if TAKE in body and FLAG in body and name not in LISTING)


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    text = source_text()
    names = [*HELPERS, *LISTING, *accessors(text)]
    functions = "\n".join(probe_source.function_in(text, name, SAVED_GAME_FILES) for name in names)
    folder = tmp_path_factory.mktemp("enumeration-wait-probe")
    source = folder / "probe.c"
    source.write_text((ROOT / "tools/harness/tests/enumeration_wait.c").read_text().replace("/* PRODUCTION FUNCTIONS */", functions))
    assert cc.available(), "clang is required for the saved-game listing regression"
    return cc.build([source], output=folder / "probe", std="gnu11", libs=["pthread"],
                    relaxed=["format", "format-security", "unused-function", "unused-parameter", "unused-variable", "sign-compare"])


def run(probe, *arguments):
    return subprocess.run([str(probe), *arguments], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_the_file_has_mapfile_accessors():
    found = accessors(source_text())
    assert "get_nth_entry_in_mapfile" in found and len(found) >= 4, found


@pytest.mark.parametrize("name", accessors(source_text()))
def test_a_call_from_another_thread_waits_for_the_listing(probe, name):
    result = run(probe, "wait", name)
    assert result.returncode == 0, (name, result.returncode, result.stdout, result.stderr)
    assert result.stdout.strip() == "waited=1 ok=1 overlaps=0"


def test_the_listing_thread_itself_still_halts(probe):
    """the assertion keeps its meaning: the listing must not read the list it is writing"""
    result = run(probe, "own_thread")
    assert result.returncode == -signal.SIGABRT, (result.returncode, result.stdout, result.stderr)
    assert "enumeration_in_progress" in result.stderr


def test_a_listing_that_fails_to_start_holds_nothing(probe):
    result = run(probe, "failed_start")
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)


@pytest.mark.parametrize("name", accessors(source_text()))
def test_the_flag_is_checked_with_the_mutex_held(name):
    body = bodies(source_text())[name]
    assert body.index(TAKE) < body.index(FLAG), f"{name} checks the listing flag before it holds the mapfile's mutex"


def test_the_listing_holds_the_mutex_from_start_to_end():
    found = bodies(source_text())
    start, end = found["enumerate_saved_game_files_start"], found["enumerate_saved_game_files_end"]
    assert TAKE in start and start.index(TAKE) < start.index("enumeration_in_progress = TRUE")
    assert RELEASE in end and end.index("enumeration_in_progress = FALSE") < end.index(RELEASE)
