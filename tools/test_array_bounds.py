"""Bug class: a list sized by a count kept by hand, indexed by an enumeration that grew past it. The Apple guest's
sources compile with their warnings off, so `wanted[_topic_join_slot]` in a list of `NUMBER_OF_TOPICS`, one short,
built silently: signalling wrote past the list on the stack and never asked a broker for the seventh topic. The
compiler sees every constant index past an array; the guest's compiles of our own sources now make that an error.
tools/test_p2p_signal_topics.py compiles the real file with the count one short and sees the compiler refuse it.

A second class rides on the fix: `-w` cannot stay beside the new error (it would silence it), and `-Wno-everything`,
which replaces it, also turns off what the compiler refuses by default and `-w` left refused. So the flags name
those groups errors again, and the tests here compare the new flags with `-w` in the compiler's own list."""
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import game_flags, guest_signatures, ios_guest_build  # noqa: E402
from tools.probekit import cc  # noqa: E402

# code `-w` never let through in the platform layer (C of 2011): each line must stay refused
REFUSED = {
    "an undeclared function": "int caller(void) { return nobody_declared_this(3); }\n",
    "an integer for a pointer": "char *taken(int number) { char *text = number; return text; }\n",
    "a pointer for an integer": "int taken(char *text) { int number = text; return number; }\n",
    "a pointer of another type": "long *taken(short *small) { long *large = small; return large; }\n",
    "a function of another type": "int f(int a); void (*taken(void))(char *) { void (*g)(char *) = f; return g; }\n",
    "no return type": "f(void) { return 1; }\n",
    "a value returned from a void function": "void f(void) { return 1; }\n",
    "an index past an array": "int f(void) { int list[6]; list[6] = 1; return list[0]; }\n",
}
# code `-w` kept quiet, which must stay quiet: an error here would stop the build over what was never one
ALLOWED = {
    "a const dropped": "char *taken(const char *text) { char *other = text; return other; }\n",
    "an unused variable": "int f(void) { int unused; return 0; }\n",
    "a signed comparison": "int f(int a, unsigned b) { return a < b; }\n",
}
# default errors of other languages and tools, which `-Wno-everything` turns off and the flags do not name again;
# the last three are C's, in groups that also hold plain warnings, which naming the group would make errors
NOT_RESTORED = {
    "address-of-temporary", "array-compare-cxx26", "c++11-narrowing", "c++11-narrowing-const-reference",
    "delegating-ctor-cycles", "dtor-typedef", "dynamic-exception-spec", "elaborated-enum-base",
    "elaborated-enum-class", "enum-enum-conversion", "extraneous-template-head", "gnu-array-member-paren-init",
    "groupshared-initializer", "hip-omp-target-directives", "hlsl-availability", "incompatible-ms-struct",
    "increment-bool", "init-priority-reserved", "invalid-constexpr", "invalid-ios-deployment-target",
    "invalid-partial-specialization", "invalid-specialization", "invalid-static-assert-message",
    "legacy-constant-register-binding", "missing-template-arg-list-after-template-kw", "module-file-config-mismatch",
    "modules-import-nested-redundant", "nonportable-sycl", "nullability-declspec", "odr",
    "openacc-var-lacks-operation", "out-of-line-declaration", "private-header", "register",
    "reserved-user-defined-literal", "scalable-static-analysis-framework", "signed-unsigned-wchar",
    "static-float-init", "strict-primary-template-shadow", "unusable-partial-specialization",
    "parentheses", "initializer-overrides", "attribute-statement",
}
# C of 1989's spellings of an undeclared function and a missing type, which C of 2011 never gives: the platform
# layer's flags make them errors with the rest of their groups
OLD_DIALECT_ONLY = {"ext_implicit_lib_function_decl", "warn_implicit_function_decl", "warn_missing_type_specifier"}
GAME_TOLERATED_FLAGS = [f"-Wno-error={group}" for group in ios_guest_build.GAME_TOLERATED]
FLAG_SETS = {
    # name: (the flags before the array check, the flags now)
    "platform": (["-std=gnu11", "-w"], ["-std=gnu11", *ios_guest_build.OWN_WARNING_FLAGS]),
    "game": (["-std=gnu89", "-w", *GAME_TOLERATED_FLAGS], ["-std=gnu89", *ios_guest_build.GAME_WARNING_FLAGS]),
}


def warning_names(flags):
    """the names `probekit.cc` takes as `warnings=`: each `-W<name>` flag, in order"""
    assert all(flag.startswith("-W") for flag in flags), flags
    return [flag[2:] for flag in flags]


def compiles(tmp_path, code, warnings):
    source = tmp_path / "unit.c"
    source.write_text(code)
    try:
        cc.build([source], product="syntax", std="gnu11", warnings=warnings, compiler=cc.llvm_compiler())
    except cc.BuildError as error:
        return False, error.output
    return True, ""


needs_llvm = pytest.mark.skipif(not cc.available(), reason="needs a C compiler")


def llvm_or_skip():
    try:
        clang = Path(cc.llvm_compiler()[0])
    except (Exception, SystemExit) as error:
        pytest.skip(f"no LLVM clang: {error}")
    if not clang.exists():  # (the name Homebrew gives it on a Mac, wherever this runs)
        pytest.skip(f"no LLVM clang at {clang}")
    return clang


@needs_llvm
@pytest.mark.parametrize("case", REFUSED)
def test_the_platform_layers_flags_refuse(case, tmp_path):
    llvm_or_skip()
    built, output = compiles(tmp_path, REFUSED[case], warning_names(ios_guest_build.OWN_WARNING_FLAGS))
    assert not built, f"{case} compiles"
    assert "error:" in output, output


@needs_llvm
@pytest.mark.parametrize("case", [case for case in REFUSED if case != "an index past an array"])
def test_no_everything_alone_lets_it_through(case, tmp_path):
    """the fault: the flags as they were first, which turned the default errors off with the warnings"""
    llvm_or_skip()
    built, output = compiles(tmp_path, REFUSED[case], ["no-everything", "error=array-bounds"])
    assert built, output


@needs_llvm
@pytest.mark.parametrize("case", ALLOWED)
def test_the_platform_layers_flags_keep_quiet_about(case, tmp_path):
    llvm_or_skip()
    built, output = compiles(tmp_path, ALLOWED[case], warning_names(ios_guest_build.OWN_WARNING_FLAGS))
    assert built, output


def enabled(diagtool, flags, source):
    """diagnostic: (level, group), as the compiler's `diagtool show-enabled` lists what the flags leave on"""
    listing = subprocess.run([str(diagtool), "show-enabled", *flags, str(source)], capture_output=True, text=True, check=True)
    found = {}
    for line in listing.stdout.splitlines():
        match = re.match(r"([A-Z])\s+(\S+)(?: \[-W(.+)\])?", line)
        if match:
            found[match[2]] = (match[1], match[3] or "")
    return found


@pytest.mark.parametrize("name", FLAG_SETS)
def test_the_flags_refuse_what_w_refused_and_nothing_more(name, tmp_path):
    """every diagnostic, not the handful of samples above: against the compiler's own list of what is on"""
    diagtool = llvm_or_skip().with_name("diagtool")
    if not diagtool.exists():
        pytest.skip("no diagtool beside the LLVM clang")
    source = tmp_path / "unit.c"
    source.write_text("int unit;\n")
    before, now = (enabled(diagtool, flags, source) for flags in FLAG_SETS[name])
    assert len(before) > 20, before
    lost = {diagnostic: group for diagnostic, (level, group) in before.items() if diagnostic not in now and group}
    unknown = {diagnostic: group for diagnostic, group in lost.items() if group not in NOT_RESTORED}
    assert not unknown, f"errors by default that the flags turn off: {unknown}"
    assert not set(ios_guest_build.DEFAULT_ERRORS) & set(lost.values())
    more = {diagnostic: group for diagnostic, (level, group) in now.items()
            if diagnostic not in before and group != "array-bounds"}
    if name == "platform":
        more = {diagnostic: group for diagnostic, group in more.items() if diagnostic not in OLD_DIALECT_ONLY}
    if name == "game":  # what the game's flags refuse beyond the compiler's defaults, on purpose
        # (`return-type-c-linkage` is C++'s, inside `return-type`)
        meant = {*game_flags.GAME_WARNING_ERRORS, "return-type-c-linkage"}
        more = {diagnostic: group for diagnostic, group in more.items() if group not in meant}
    assert not more, f"quiet under -w, on under the flags: {more}"
    shown = {diagnostic: group for diagnostic, (level, group) in now.items() if level == "W"}
    assert not shown, f"warnings the flags show: {shown}"


def test_the_flags_turn_warnings_off_before_they_make_the_error():
    """`-Wno-everything` after `-Werror=array-bounds` would turn it off again, as `-w` anywhere does"""
    assert ios_guest_build.OWN_WARNING_FLAGS[:2] == ("-Wno-everything", "-Werror=array-bounds")
    assert ios_guest_build.GAME_WARNING_FLAGS[:2] == ("-Wno-everything", "-Werror=array-bounds")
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
        commands = guest_signatures.guest_commands(ROOT)
    except (Exception, SystemExit) as error:  # a build.ninja of another configuration, or one that no longer loads
        pytest.skip(f"no guest compile commands: {error}")
    # (the C library, musl and its math, is built as its authors wrote it)
    ours = [(source, command) for source, command in commands if "/musl-" not in source.replace("\\", "/")]
    assert len(ours) > 500, len(ours)
    missing = [source for source, command in ours if ios_guest_build.OUT_OF_BOUNDS_ERROR not in command or "-w" in command]
    assert not missing, missing[:20]
