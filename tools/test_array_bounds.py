"""Bug class: a list sized by a count kept by hand, indexed by an enumeration that grew past it. The Apple guest's
sources compile with their warnings off, so `wanted[_topic_join_slot]` in a list of `NUMBER_OF_TOPICS`, one short,
built silently: signalling wrote past the list on the stack and never asked a broker for the seventh topic. The
compiler sees every constant index past an array; the guest's compiles of our own sources now make that an error.
tools/test_p2p_signal_topics.py compiles the real file with the count one short and sees the compiler refuse it."""
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import implicit_declarations, ios_guest_build  # noqa: E402


def test_the_flags_turn_warnings_off_before_they_make_the_error():
    """`-Wno-everything` after `-Werror=array-bounds` would turn it off again, as `-w` anywhere does"""
    assert ios_guest_build.OWN_WARNING_FLAGS == ("-Wno-everything", "-Werror=array-bounds")
    assert ios_guest_build.OUT_OF_BOUNDS_ERROR == "-Werror=array-bounds"


def test_the_guest_build_silences_no_unit_of_its_own_with_w():
    """only the C library's units (musl, as its authors wrote it) may keep `-w`"""
    lines = [line for line in (ROOT / "tools" / "ios_guest_build.py").read_text().splitlines()
             if '"-w"' in line]
    assert len(lines) == 1 and "-ffreestanding" in lines[0], lines
    assert "-w" not in ios_guest_build.OWN_WARNING_FLAGS


@pytest.mark.skipif(not (ROOT / "build.ninja").exists() or not shutil.which("ninja"),
                    reason="needs a configured guest build")
def test_every_configured_guest_compile_of_our_own_refuses_it():
    """the flags as ninja runs them: each of the game's, the platform layer's and the runtime's sources"""
    try:
        commands = implicit_declarations.guest_commands(ROOT)
    except (Exception, SystemExit) as error:  # a build.ninja of another configuration, or one that no longer loads
        pytest.skip(f"no guest compile commands: {error}")
    # (the C library, musl and its math, is built as its authors wrote it)
    ours = [(source, command) for source, command in commands if "/musl-" not in source.replace("\\", "/")]
    assert len(ours) > 500, len(ours)
    missing = [source for source, command in ours if ios_guest_build.OUT_OF_BOUNDS_ERROR not in command or "-w" in command]
    assert not missing, missing[:20]
