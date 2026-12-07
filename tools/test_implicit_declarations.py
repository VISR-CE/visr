"""Bug class: a guest source calls a function it never declared. The game's sources build as gnu89 with warnings
off, so the call compiles as `int name()`: a float goes over as a double, a variadic function's arguments go in
registers, the result is read as an int. The glass shader's camouflage fade passed 1.0 and its callee read 0.0."""
from pathlib import Path
import shutil

import pytest

import implicit_declarations

from probekit import cc

HAS_COMPILER = cc.available()


def guest_like_command(source: str) -> list[str]:
    """a compile as the guest's are: gnu89 lets the call through, -w hides every warning about it"""
    return cc.command([source], output="x.o", std="gnu89", quiet=True, product="object")


def scan(tmp_path: Path, source: str) -> set[tuple[str, str]]:
    (tmp_path / "x.c").write_text(source)
    status, found, messages = implicit_declarations.scan(guest_like_command("x.c"), tmp_path)
    assert status == 0, messages
    return found


@pytest.mark.skipif(not HAS_COMPILER, reason="needs a C compiler")
def test_an_undeclared_call_with_a_float_is_found_despite_the_flags_that_hide_it(tmp_path):
    assert scan(tmp_path, "unsigned f(float alpha) { return pin(alpha); }\n") == {("x.c", "pin")}


@pytest.mark.skipif(not HAS_COMPILER, reason="needs a C compiler")
def test_a_declared_call_is_not_reported(tmp_path):
    """the negative control: the same call with its declaration in view"""
    assert scan(tmp_path, "unsigned pin(float alpha);\nunsigned f(float alpha) { return pin(alpha); }\n") == set()


@pytest.mark.skipif(not HAS_COMPILER, reason="needs a C compiler")
def test_the_syntax_command_drops_the_flag_that_silences_warnings():
    written = guest_like_command("x.c")
    assert "-w" in written and "-c" in written
    command = implicit_declarations.syntax_command(written)
    assert "-w" not in command and "-c" not in command and "x.o" not in command
    assert command[-1] == "x.c" and "-Wimplicit-function-declaration" in command and "-std=gnu89" in command


def test_a_call_outside_the_ledger_and_a_stale_ledger_line_are_both_reported():
    ledger = {("a.c", "known"), ("b.c", "gone")}
    new, stale = implicit_declarations.compare({("a.c", "known"), ("a.c", "fresh")}, ledger)
    assert new == [("a.c", "fresh")] and stale == [("b.c", "gone")]
    assert implicit_declarations.compare(ledger, ledger) == ([], [])


def test_the_ledger_is_sorted_and_holds_no_function_known_to_break():
    ledger = implicit_declarations.LEDGER.read_text().splitlines()
    lines = [line for line in ledger if line and not line.startswith("#")]
    assert lines == sorted(set(lines))
    names = {name for _, name in implicit_declarations.read_ledger()}
    # a float parameter and a variadic function: the two calls this check was written for
    assert not names & {"real_alpha_to_pixel32_pinned", "usnprintf"}


@pytest.mark.skipif(not (implicit_declarations.ROOT / "build.ninja").exists() or not shutil.which("ninja"),
                    reason="needs a configured guest build (the iOS workflow runs tools/implicit_declarations.py --check)")
def test_the_configured_guest_makes_no_undeclared_call_outside_the_ledger():
    try:
        commands = implicit_declarations.guest_commands(implicit_declarations.ROOT)
    except (Exception, SystemExit) as error:  # a build.ninja of another configuration, or one that no longer loads
        pytest.skip(f"no guest compile commands: {error}")
    if not Path(commands[0][1][0]).exists() and not shutil.which(commands[0][1][0]):
        pytest.skip("the guest's compiler is not installed")
    found, failed = implicit_declarations.sweep(implicit_declarations.ROOT, 8)
    new, stale = implicit_declarations.compare(found, implicit_declarations.read_ledger())
    assert not new, f"undeclared calls (include the header): {new}"
    # (a file that did not compile here, a generated one not yet built, reports nothing: only a full build's check
    # can call a ledger line stale)
    assert not stale or failed, f"stale ledger lines: {stale}"
