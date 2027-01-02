"""Bug class: a guest source calls a function through a declaration that is not the function's. The game's sources
compile one by one with their warnings off, so an undeclared call (`int name()`, a float sent as a double) and a wrong
hand-written prototype both build and link silently. The glass shader's camouflage fade passed 1.0 and its callee read
0.0; libtiff's `extern long lseek();` sent a negative 32-bit offset where musl reads a 64-bit one."""
from collections import Counter
import functools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest

import game_flags
import guest_signatures
from probekit import cc

sys.path.insert(0, str(guest_signatures.ROOT))
from tools import ios_guest_build  # noqa: E402

TARGET = "arm64_32-apple-watchos"
OPTIONS = ("-ffreestanding", "-O2")


def guest_like_command(source: str) -> list[str]:
    """a compile as the guest's are: gnu89, optimized, and quiet about everything"""
    return cc.command([source], output="x.o", std="gnu89", quiet=True, target=TARGET, product="object",
                      options=OPTIONS)


@functools.cache
def compiles_for_the_guest() -> bool:
    if not cc.available():
        return False
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "x.c").write_text("void f(void) {}")
        return not guest_signatures.compile_unit("x.c", guest_like_command("x.c"), Path(folder)).error


needs_guest_compiler = pytest.mark.skipif(not compiles_for_the_guest(), reason="needs a clang with the arm64_32 target")


def findings(tmp_path: Path, **sources: str) -> guest_signatures.Findings:
    units = []
    for name, text in sources.items():
        (tmp_path / f"{name}.c").write_text(text)
        units.append(guest_signatures.compile_unit(f"{name}.c", guest_like_command(f"{name}.c"), tmp_path))
        assert not units[-1].error, units[-1].error
    return guest_signatures.compare(units, guest_like_command("x.c")[0])


def compile_strictly(tmp_path: Path, text: str, source: str = "source/game/x.c") -> str:
    """the compiler's messages for a game unit under the guest's flags, empty when it compiles"""
    path = tmp_path / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    command = [*guest_signatures.syntax_command(guest_like_command(source)), *game_flags.game_flags(ios_guest_build.GAME_WARNING_FLAGS),
               *game_flags.source_flags(source)]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert bool(result.returncode) == bool(result.stderr), result.stderr
    return result.stderr


@needs_guest_compiler
@pytest.mark.parametrize("text, message", [
    ("unsigned f(float alpha) { return pin(alpha); }", "implicit declaration of function 'pin'"),
    ("int g(void); char *f(void) { char *p = g(); return p; }", "incompatible integer to pointer conversion"),
    ("f(void) { return 1; }", "type specifier missing"),
    ("int f(void) { }", "non-void function does not return a value"),
])
def test_the_guest_compile_refuses_each_kind_the_tree_has_none_of(tmp_path, text, message):
    assert f": error: {message}" in compile_strictly(tmp_path, text + "\n")


@needs_guest_compiler
def test_the_sweep_refuses_what_the_guest_compile_refuses(tmp_path):
    """an undeclared call whose guessed type happens to fit the definition is still one the build stops at"""
    command = [*guest_like_command("x.c"), *game_flags.game_flags(ios_guest_build.GAME_WARNING_FLAGS)]
    (tmp_path / "x.c").write_text("void f(void) { set_target(1); }\n")
    assert "implicit declaration of function 'set_target'" in guest_signatures.compile_unit("x.c", command, tmp_path).error
    (tmp_path / "x.c").write_text("void set_target(int target); void f(void) { set_target(1); }\n")
    assert not guest_signatures.compile_unit("x.c", command, tmp_path).error
    # and libtiff keeps its own style
    (tmp_path / "x.c").write_text("f(tif) char *tif; { }\n")
    knr = [*command, *game_flags.source_flags("source/bitmaps/libtiff/x.c")]
    assert not guest_signatures.compile_unit("x.c", knr, tmp_path).error


@needs_guest_compiler
def test_the_guest_compile_takes_the_same_code_declared_and_libtiffs_own_style(tmp_path):
    """the negative controls; other warnings stay silent"""
    declared = "unsigned pin(float alpha); unsigned f(float alpha) { int unused; return pin(alpha); }\n"
    assert compile_strictly(tmp_path, declared) == ""
    knr = "f(tif) char *tif; { }\n"
    assert compile_strictly(tmp_path, knr, "source/bitmaps/libtiff/tif_x.c") == ""
    assert compile_strictly(tmp_path, knr) != ""


def test_every_build_takes_its_game_flags_from_the_one_list():
    """a build with a list of its own would keep permitting what the others refuse"""
    for name in ("ios_guest_build.py", "linux_build.py", "windows_build.py"):
        text = (guest_signatures.ROOT / "tools" / name).read_text()
        assert "game_flags(" in text and "-std=gnu89" not in text, name
    assert "game_flags(GAME_WARNING_FLAGS)" in (guest_signatures.ROOT / "tools" / "ios_guest_build.py").read_text()


@needs_guest_compiler
@pytest.mark.parametrize("definition, prototype", [
    ("void f(float a) { (void)a; }", "void f(long a);"),
    ("void f(float a) { (void)a; }", "void f(double a);"),
    ("void f(unsigned long color) { (void)color; }", "void f(unsigned char color);"),
    ("void f(long a, long b) { (void)a; (void)b; }", "void f(long a);"),
    ("long long f(void) { return 0; }", "long f(void);"),
    ("int f(void) { return 256; }", "unsigned char f(void);"),
])
def test_a_prototype_that_differs_in_the_registers_fails(tmp_path, definition, prototype):
    arguments = {"void f(long a, long b)": "1"}.get(definition.split(" {")[0], "" if "(void) {" in definition else "1")
    wrong = findings(tmp_path, defines=definition + "\n", calls=f"{prototype}\nvoid g(void) {{ f({arguments}); }}\n")
    assert len(wrong.failures) == 1 and "calls.c declares f" in wrong.failures[0]
    right = findings(tmp_path, defines=definition + "\n",
                     calls=f"{definition.split(' {')[0]};\nvoid *g(void) {{ return (void *)f; }}\n")
    assert right.failures == [] and not right.counts and right.checked == 1


@needs_guest_compiler
def test_a_prototype_that_differs_behind_a_pointer_is_counted(tmp_path):
    found = findings(tmp_path, defines="struct a { int x; }; void f(struct a *p) { (void)p; }\n",
                     calls="struct b { int x; }; void f(struct b *p);\nvoid g(struct b *p) { f(p); }\n")
    assert found.failures == []
    assert found.counts == Counter({(guest_signatures.PROTOTYPE, "calls.c", "f"): 1})


@needs_guest_compiler
@pytest.mark.parametrize("definition, call, wrong", [
    ("long long seek(int fd, long long offset, int from) { return offset; }", "seek(1, -4, 1)", True),
    ("void fade(float alpha) { (void)alpha; }", "fade(1.0f)", True),
    ("int format(char *s, ...) { return 0; }", "format(0, 1)", True),
    ("int plain(int a, char *b, short c) { return a; }", "plain(1, 0, 2)", False),
])
def test_a_call_through_a_declaration_without_parameters_is_held_to_the_definition(tmp_path, definition, call, wrong):
    name = call.split("(")[0]
    found = findings(tmp_path, defines=definition + "\n",
                     calls=f"extern long {name}();\nvoid g(void) {{ {call.replace('(0', '((char *)0').replace(', 0', ', (char *)0')}; }}\n")
    assert bool(found.failures) == wrong, found.failures


@needs_guest_compiler
def test_a_function_the_guest_does_not_define_is_held_to_its_other_declarations(tmp_path):
    """lseek's own case: musl's public name is an alias the IR does not show, and only the declarations have its type"""
    found = findings(tmp_path, libc="long long lseek(int, long long, int);\nvoid r(void) { lseek(1, 0, 0); }\n",
                     tif="extern long lseek();\nvoid s(void) { lseek(1, -4, 1); }\n")
    assert len(found.failures) == 1 and "tif.c calls lseek(i32, i32, i32)" in found.failures[0]


def test_a_prototype_whose_function_nothing_defines_fails():
    """`ui_surface.c` declared `network_game_is_shared` and called it, and no file had the function: every unit compiled,
    and only the app's link said so"""
    def unit(source, text):
        return guest_signatures.parse_ir(guest_signatures.Unit(source), text)
    used = ("network_game_is_shared", "host_log", "clock_gettime", "setjmp", "SDL_ReadIO", "defined")
    units = [
        unit("port/linux/game/ui_surface.c", "".join(f"declare i32 @{name}(i32)\n" for name in used)),
        unit("source/game/x.c", "define i32 @defined(i32 %0) {\n"),
        unit("build/third_party/musl-1.2.5/src/time/x.c",
             "@__guest_alias_clock_gettime = internal constant ptr @__clock_gettime, align 4\ndeclare i32 @setjmp(i32)\n"),
    ]
    undefined = guest_signatures.compare(units, "clang").undefined
    failures = guest_signatures.missing(units, undefined, {"host_log"})
    assert len(failures) == 1 and failures[0].startswith("port/linux/game/ui_surface.c uses network_game_is_shared,")


def test_a_unit_with_its_own_clock_is_swept_like_any_other(tmp_path, monkeypatch):
    """The build sets a unit's clock with `env SOURCE_DATE_EPOCH=...` before the compiler (tools/guest_epoch.py)."""
    compile_words = "clang -target i386-pc-win32 -c source/main/main.c -o build/ios/guest/obj/main.o"
    entries = [{"file": "source/main/main.c", "command": f"{clock}{compile_words} && true"}
               for clock in ("", "env SOURCE_DATE_EPOCH=1 ", "env SOURCE_DATE_EPOCH=1 SOURCE_DATE_EPOCH=2 ")]
    (tmp_path / "build.ninja").touch()
    monkeypatch.setattr(guest_signatures.subprocess, "run",
                        lambda command, **_: subprocess.CompletedProcess(command, 0, stdout=json.dumps(entries)))
    swept = guest_signatures.guest_commands(tmp_path)
    assert swept == [("source/main/main.c", compile_words.split())] * 3


def test_undefined_names_are_left_out_and_reported_until_the_guest_is_built(tmp_path):
    runtime = tmp_path / "port/runtime"
    runtime.mkdir(parents=True)
    (runtime / "host_imports.list").write_text("# the host's\nhost_log\n")
    unit = guest_signatures.parse_ir(guest_signatures.Unit("source/game/x.c"),
                                     "declare i32 @host_log(i32)\ndeclare i32 @open(i32)\ndeclare i32 @gone(i32)\n")
    undefined = guest_signatures.compare([unit], "clang").undefined
    # configured, not built: nothing is judged, and the reason is one --check fails on
    failures, unchecked = guest_signatures.undefined_names([unit], undefined, tmp_path)
    assert not failures and len(unchecked) == 1 and guest_signatures.GENERATED_IMPORTS in unchecked[0]
    # built: strict
    generated = tmp_path / guest_signatures.GENERATED_IMPORTS
    generated.parent.mkdir(parents=True)
    generated.write_text("open\n")
    failures, unchecked = guest_signatures.undefined_names([unit], undefined, tmp_path)
    assert not unchecked and len(failures) == 1 and "uses gone, which nothing defines" in failures[0]
    # a source that did not compile may define it, and is a failure of its own in the sweep
    broken = guest_signatures.Unit("source/game/y.c")
    broken.error = "no such header"
    assert guest_signatures.undefined_names([unit, broken], undefined, tmp_path) == ([], [])


@pytest.mark.parametrize("failed, status", [(["posix_imports.list: not built"], 1), ([], 0)])
def test_check_fails_on_an_incomplete_sweep(monkeypatch, failed, status):
    found = guest_signatures.compare([], "clang")
    monkeypatch.setattr(guest_signatures, "sweep", lambda root, jobs: (found, failed))
    monkeypatch.setattr(guest_signatures, "read_ledger", Counter)
    monkeypatch.setattr("sys.argv", ["guest_signatures.py", "--check"])
    if status:
        with pytest.raises(SystemExit) as stopped:
            guest_signatures.main()
        assert stopped.value.code == status
    else:
        guest_signatures.main()


def test_the_ledger_only_shrinks():
    ledger = Counter({("prototype", "a.c", "f"): 1, ("incompatible-pointer-types", "b.c", "-"): 3})
    assert guest_signatures.compare_ledger(ledger, ledger) == ([], [])
    grown, shrunk = guest_signatures.compare_ledger(
        Counter({("prototype", "a.c", "f"): 1, ("prototype", "a.c", "new"): 1, ("incompatible-pointer-types", "b.c", "-"): 2}), ledger)
    assert len(grown) == 1 and "a.c: new" in grown[0]
    assert len(shrunk) == 1 and "b.c" in shrunk[0]


def test_the_ledger_round_trips_a_name_with_spaces(tmp_path):
    counts = Counter({("prototype", "source/saved games/x.c", "f"): 2})
    path = tmp_path / "ledger.txt"
    path.write_text("# header\n")
    guest_signatures.write_ledger(counts, path)
    assert path.read_text().startswith("# header\n") and guest_signatures.read_ledger(path) == counts


@pytest.mark.skipif(not (guest_signatures.ROOT / "build.ninja").exists() or not shutil.which("ninja"),
                    reason="needs a configured guest build (the iOS workflow runs tools/guest_signatures.py --check)")
def test_the_configured_guest_declares_every_function_as_it_is_defined():
    """About a minute: every guest source, compiled to IR"""
    try:
        commands = guest_signatures.guest_commands(guest_signatures.ROOT)
    except (Exception, SystemExit) as error:  # a build.ninja of another configuration, or one that no longer loads
        pytest.skip(f"no guest compile commands: {error}")
    if not Path(commands[0][1][0]).exists() and not shutil.which(commands[0][1][0]):
        pytest.skip("the guest's compiler is not installed")
    found, failed = guest_signatures.sweep(guest_signatures.ROOT, 2)
    grown, shrunk = guest_signatures.compare_ledger(found.counts, guest_signatures.read_ledger())
    assert not found.failures and not grown, [*found.failures, *grown]
    # (a generated source not yet built does not compile here and counts nothing: only a full build's check can call
    # the ledger too high)
    assert not shrunk or failed, shrunk
