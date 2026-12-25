"""The game's file search keeps its place per thread, so two threads can each list a folder at once.

The class of bug: state that a function keeps between calls in one file-scope variable, used by more than one thread.
`find_files_start` closes the handles the last search left open and `find_files_next` keeps its handle, path and entry
between calls. The launch's listing thread (`filesystem_initialization_thread_proc` in `ui_widget.c`) deletes a
folder's files through such a search (`directory_create_or_delete_contents`), and a menu opened while it runs lists
files as well. With one shared copy each thread closed and read the other's handles: a handle closed twice (a fault in
`CloseHandle`, seen right after a game type list opened), and files of the wrong folder returned, which the listing
thread then deletes.

The original game never has two searches at once, because its menus take no input until the listing's thread ends; a
screen opened any other way (at launch for a capture, or by a join that arrives during the intro) does.

The probe (tools/harness/tests/file_search_threads.c) runs the game's own two functions and its own search state,
pasted from the source, on two threads under ThreadSanitizer.

FILE_SEARCH_SOURCE_ROOT points the same probe at another checkout (the build before this one, to see it fail)."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import save_test_source as probe_source  # noqa: E402

SOURCE_ROOT = Path(os.environ.get("FILE_SEARCH_SOURCE_ROOT", ROOT))
FILES_WINDOWS = "source/tag_files/files_windows.c"
SEARCH = ("find_files_start", "find_files_next")
STATE_NAME = "find_files_globals"
STATE = f"struct find_files_state {STATE_NAME} ="
PROBE_RUN_SECONDS = 180
PASSED = "wrong=0 closed_twice=0 read_closed=0 open=0"


def source_text():
    return (SOURCE_ROOT / FILES_WINDOWS).read_text(encoding="latin-1")


def search_state(text):
    """(storage words, whole definition) of the search state, initializer included"""
    found = re.findall(r"^([\w \t]*)" + re.escape(STATE) + r"(\s*\{.*?^\};)", text, re.M | re.S)
    assert len(found) == 1, f"{FILES_WINDOWS} defines {STATE_NAME} {len(found)} times"
    storage, value = found[0]
    return storage.split(), storage + STATE + value


def static_variables_in(text):
    return re.findall(r"^static\s[^;(){}=]*?\b(\w+)\s*(?:\[[^\]]*\]\s*)*[=;]", text, re.M)


def sanitizer_links(sanitizer):
    """whether an empty program builds and runs under it (a Linux host may refuse the sanitizer's address space)"""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "empty.c"
        source.write_text("int main(void) { return 0; }\n")
        try:
            program = probe_source.build([source], source.with_suffix(""), options=[f"-fsanitize={sanitizer}"])
        except RuntimeError:
            return False
        return subprocess.run([str(program)], capture_output=True).returncode == 0


def build(folder, sanitizer):
    text = source_text()
    production = "\n".join([probe_source.structure_in(text, "find_files_state", FILES_WINDOWS) + ";", search_state(text)[1],
                            *(probe_source.function_in(text, name, FILES_WINDOWS) for name in SEARCH)])
    source = folder / "probe.c"
    source.write_text((ROOT / "tools/harness/tests/file_search_threads.c").read_text().replace("/* PRODUCTION SEARCH */", production))
    assert probe_source.available(), "clang is required for the file search regression"
    return probe_source.build([source], folder / f"probe-{sanitizer or 'plain'}", libs=["pthread"],
                    options=["-O1", "-g", *([f"-fsanitize={sanitizer}"] if sanitizer else [])],
                    relaxed=["unused-function", "unused-parameter", "unused-variable", "sign-compare"])


def run(probe, mode):
    return subprocess.run([str(probe), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS,
                          env={**os.environ, "TSAN_OPTIONS": "halt_on_error=1 exitcode=66"})


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    return build(tmp_path_factory.mktemp("file-search-probe"), None)


def test_one_thread_lists_its_folder(plain):
    """the control: the stand-in listing and the pasted search agree when nothing is shared"""
    result = run(plain, "alone")
    assert (result.returncode, result.stdout.strip()) == (0, PASSED), (result.stdout, result.stderr)


def test_two_threads_each_get_their_own_folder(plain):
    result = run(plain, "together")
    assert (result.returncode, result.stdout.strip()) == (0, PASSED), (result.stdout, result.stderr)


def test_two_searches_share_nothing_under_the_thread_sanitizer(tmp_path):
    if not sanitizer_links("thread"):
        pytest.skip("ThreadSanitizer does not build or run here")
    result = run(build(tmp_path, "thread"), "together")
    assert (result.returncode, result.stdout.strip()) == (0, PASSED), (result.returncode, result.stdout, result.stderr[-3000:])


def test_the_search_state_is_each_threads_own():
    """the rule in the source, where no compiler or sanitizer is at hand"""
    storage, definition = search_state(source_text())
    assert storage[:1] == ["static"] and {"__thread", "_Thread_local"} & set(storage), (
        "the file search's state is one copy for every thread: " + definition.splitlines()[0])


def test_the_search_functions_keep_their_place_only_in_that_state():
    """a second variable holding a search's place would need the same rule"""
    text = source_text()
    names = set(static_variables_in(text))
    assert STATE_NAME in names
    search_state(text)   # (the state is there under its name)
    for function in SEARCH:
        body = probe_source._uncommented(probe_source.function_in(text, function, FILES_WINDOWS))
        used = {other for other in names - {STATE_NAME} if re.search(rf"\b{re.escape(other)}\b", body)}
        assert not used, f"{function} also keeps state in {sorted(used)}"
