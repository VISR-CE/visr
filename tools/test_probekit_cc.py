#!/usr/bin/env python3
"""tools/probekit/cc.py: the one probe build function's command, its errors, and a probe it builds running."""
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc


def test_the_defaults_are_gnu11_wall_werror_and_lm_after_the_sources(monkeypatch):
    monkeypatch.setenv('CC', 'clang')
    assert cc.command(['a.c', 'b.c'], output='out') == ['clang', '-std=gnu11', '-Wall', '-Werror', 'a.c', 'b.c',
                                                       '-o', 'out', '-lm']
    assert cc.command(['a.c'], output='out', std='c11', extra_warnings=True, relaxed=('unused-function',),
                      sanitize=True, bits=32, defines=('X=1',), includes=('inc',), libs=('z',),
                      language='c') == [
        'clang', '-std=c11', '-Wall', '-Werror', '-Wextra', '-Wno-unused-function', '-m32',
        '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined', '-DX=1', '-Iinc',
        '-x', 'c', 'a.c', '-o', 'out', '-lz', '-lm']


def test_an_apple_build_uses_xcrun_and_a_mac_build_the_strict_wrapper(monkeypatch):
    monkeypatch.delenv('CC', raising=False)
    monkeypatch.delenv('HALO_LINUX_STRICT', raising=False)
    assert cc.command(['a.c'], output='out', apple=True)[:2] == ['xcrun', 'clang']
    monkeypatch.setattr(platform, 'system', lambda: 'Darwin')
    assert cc.command(['a.c'], output='out')[0] == str(cc.STRICT_CLANG)
    monkeypatch.setattr(platform, 'system', lambda: 'Linux')
    assert cc.command(['a.c'], output='out')[0] == 'clang'


def test_flags_replace_every_default_and_keep_their_order():
    flags = ['-O2', '-framework', 'Foundation', '-Iport/ios/host']
    assert cc.command(['port/ios/tests/a_probe.c'], output='out', flags=flags, apple=True) == [
        'xcrun', 'clang', '-O2', '-framework', 'Foundation', '-Iport/ios/host', 'port/ios/tests/a_probe.c',
        '-o', 'out']
    with pytest.raises(ValueError, match='replaces every default'):
        cc.command(['a.c'], output='out', flags=['-O2'], sanitize=True)


def test_host_stubs_match_the_probes_defines_and_standard():
    assert cc.stub_flags(['xcrun', 'clang', '-std=c11', '-O2', '-DB=1', '-DA', 'a.c']) == ['-DA', '-DB=1', '-std=c11']
    with pytest.raises(ValueError, match='needs apple=True'):
        cc.build(['a.c'], output='out', host_stubs=True)


@pytest.mark.skipif(not shutil.which('clang'), reason='needs clang')
def test_a_probe_builds_and_runs_and_a_failure_names_the_command(tmp_path):
    source = tmp_path / 'sqrt_probe.c'
    source.write_text('#include <math.h>\n#include <stdio.h>\nint main(int c, char **v) {\n'
                      '    (void)v; printf("%.1f\\n", sqrt((double)c + 3.0)); return 0;\n}\n')
    probe = cc.build([source], output=tmp_path / 'sqrt-probe', cwd=tmp_path)
    assert subprocess.run([str(probe)], capture_output=True, text=True, check=True).stdout == '2.0\n'
    broken = tmp_path / 'broken_probe.c'
    broken.write_text('int main(void) { int unused; return 0; }\n')
    with pytest.raises(cc.BuildError) as failure:
        cc.build([broken], output=tmp_path / 'broken-probe', cwd=tmp_path)
    message = str(failure.value)
    assert str(tmp_path / 'broken-probe') in message and '-Werror' in message and 'unused' in message


def test_port_stubs_match_the_probes_defines_standard_and_target():
    assert cc_stubs().port_stub_flags(['-std=c11', '-O2', '-DB=1', '-m32', '-arch', 'arm64', 'a.c']) == [
        '-std=c11', '-DB=1', '-m32', '-arch', 'arm64']


def cc_stubs():
    import host_stubs
    return host_stubs


@pytest.mark.skipif(not shutil.which('clang'), reason='needs clang')
def test_port_stubs_give_a_plain_c_probe_the_seams_and_its_own_definition_wins(tmp_path):
    source = tmp_path / 'seam_probe.c'
    source.write_text('#include <stdio.h>\n#include "port_config.h"\nvoid platform_log(const char *format, ...);\n'
                      'long config_integer(const char *name) { (void)name; return 7; }  /* fake: wins over the default */\n'
                      'int main(void) {\n    platform_log("quiet %d", 1);\n'
                      '    printf("%d %ld [%s]\\n", config_boolean("a"), config_integer("b"), config_string("c"));\n'
                      '    return 0;\n}\n')
    probe = cc.build([source], output=tmp_path / 'seam-probe', includes=[cc.ROOT / 'port/linux/src'],
                     port_stubs=True)
    assert subprocess.run([str(probe)], capture_output=True, text=True, check=True).stdout == '0 7 []\n'


def test_options_add_to_the_defaults_and_refuse_what_replaces_them():
    command = cc.command(['a.c'], output='out', std='c11', options=['-O2', '-iquote', 'port/linux/src', '-pthread'])
    assert command[1:4] == ['-std=c11', '-Wall', '-Werror']
    assert command[4:8] == ['-O2', '-iquote', 'port/linux/src', '-pthread'] and command[-1] == '-lm'
    assert cc.command(['a.c'], output='out', options=['-framework', 'Foundation', '-fobjc-arc', '-g3', '-Lsdl/lib'])
    for wrong in (['-std=c99'], ['--std=c99'], ['-c'], ['-Wno-error'], ['-Wno-everything'], ['-w'], ['-DX=1'],
                  ['-Iport'], ['-lm'], ['-m32'], ['-x', 'c'], ['--output=x'], ['-fsyntax-only'], ['extra.c']):
        with pytest.raises(ValueError, match='belong elsewhere'):
            cc.command(['a.c'], output='out', options=wrong)


def test_package_sorts_pkg_config_flags_into_build_parameters_and_refuses_the_rest(monkeypatch):
    """Bug class: hand-split pkg-config output kept some flags and silently dropped others (an rpath, the defines)."""
    def fake(output):
        monkeypatch.setattr(cc.subprocess, "check_output", lambda query, text: output)

    fake("-I/opt/sdl/include -D_THREAD_SAFE -L/opt/sdl/lib -Wl,-rpath,/opt/sdl/lib -lSDL3 -pthread\n")
    assert cc.package("sdl3") == {"includes": ["/opt/sdl/include"], "defines": ["_THREAD_SAFE"], "libs": ["SDL3"],
                                  "options": ["-L/opt/sdl/lib", "-Wl,-rpath,/opt/sdl/lib", "-pthread"]}
    fake("-I/opt/sdl/include -isystem /opt/sdl/other\n")
    with pytest.raises(ValueError, match="-isystem /opt/sdl/other"):
        cc.package("sdl3", link=False)


def test_has_package_needs_pkg_config_and_the_package(monkeypatch):
    monkeypatch.setattr(cc.shutil, "which", lambda name: None)
    assert not cc.has_package("sdl3")
    monkeypatch.setattr(cc.shutil, "which", lambda name: "/usr/bin/pkg-config")
    monkeypatch.setattr(cc.subprocess, "run", lambda query: subprocess.CompletedProcess(query, int(query[-1] != "sdl3")))
    assert cc.has_package("sdl3") and not cc.has_package("missing")


def test_game_unit_compiles_as_the_linux_game_build_does():
    """Bug class: a probe of the game's own code built strictly where the game is not, so it failed on Linux only
    (glibc hides the C99 functions the game calls under gnu89 with `__STRICT_ANSI__`)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools import linux_build

    assert f"-std={cc.GAME_UNIT_STD}" in linux_build.GAME_FLAGS
    assert all(f"-D{define}" in linux_build.GAME_FLAGS for define in cc.GAME_UNIT_DEFINES)
    assert all(f"-Wno-error={warning}" in linux_build.GAME_FLAGS for warning in cc.GAME_UNIT_RELAXED)
    built = cc.command(["probe.c"], output="probe", std="gnu89", game_unit=True, relaxed=["c99-extensions"])
    assert built[built.index("-std=gnu89"):built.index("probe.c")] == [
        "-std=gnu89", "-Wall", "-Werror", "-Wno-implicit-function-declaration", "-Wno-c99-extensions",
        "-D__STRICT_ANSI__"]
    with pytest.raises(ValueError, match="compiles as gnu89"):
        cc.command(["probe.c"], output="probe", std="c11", game_unit=True)


def test_an_object_build_compiles_with_added_warnings_and_links_nothing(monkeypatch, tmp_path):
    """Bug class: a compile-only check (`-c`, an extra `-W...`) had no structured form, so it went to `flags=`."""
    monkeypatch.setenv('CC', 'clang')
    assert cc.command(['a.c'], output='a.o', std='gnu89', warnings=['declaration-after-statement'], product="object") == [
        'clang', '-std=gnu89', '-Wall', '-Werror', '-Wdeclaration-after-statement', '-c', 'a.c', '-o', 'a.o']
    with pytest.raises(ValueError, match='links no libraries'):
        cc.command(['a.c'], output='a.o', libs=['z'], product="object")
    with pytest.raises(ValueError, match='programs only'):
        cc.build(['a.c'], output=tmp_path / 'a.o', product="object", port_stubs=True)
    with pytest.raises(ValueError, match='may not hold what product= and output= say'):
        cc.command(['a.c'], output='a.o', flags=['-c'], product="object")


def test_a_syntax_check_writes_nothing_and_needs_no_output(monkeypatch):
    """Bug class: a `-fsyntax-only` check had no structured form, so it wrote its own compiler command."""
    monkeypatch.setenv('CC', 'clang')
    assert cc.command(['a.c'], std='c11', options=['-ffreestanding'], product="syntax") == [
        'clang', '-std=c11', '-Wall', '-Werror', '-ffreestanding', '-fsyntax-only', 'a.c']
    with pytest.raises(ValueError, match='takes no output'):
        cc.command(['a.c'], output='a', product="syntax")
    with pytest.raises(ValueError, match='needs an output'):
        cc.command(['a.c'])
    with pytest.raises(ValueError, match='programs only'):
        cc.build(['a.c'], product="syntax", port_stubs=True)


def test_a_language_closes_only_before_the_stub_objects(monkeypatch):
    """Bug class: a closing `-x none` after the last input is an error under -Werror, so `language=` failed with
    `product="object"` and `product="syntax"`."""
    monkeypatch.setenv('CC', 'clang')
    assert cc.command(['a.m'], output='a.o', language='objective-c', product="object")[-6:] == [
        '-c', '-x', 'objective-c', 'a.m', '-o', 'a.o']
    assert cc.command(['a.m'], language='objective-c', product="syntax")[-3:] == ['-x', 'objective-c', 'a.m']


def test_a_build_error_keeps_the_compiler_output_apart_from_the_command(tmp_path):
    """Bug class: a test matched a word in the BuildError text, which also holds the command and its options, so a
    `-fsanitize=` option read as the compiler's sanitizer complaint."""
    if not cc.available():
        pytest.skip('A C compiler is required')
    source = tmp_path / 'broken.c'
    source.write_text('int main(void) { return missing_name; }\n')
    with pytest.raises(cc.BuildError) as failure:
        cc.build([source], output=tmp_path / 'broken', sanitize=True)
    assert 'missing_name' in failure.value.output and '-fsanitize' in ' '.join(failure.value.command)
    assert '-fsanitize' not in failure.value.output


def test_quiet_builds_frozen_code_without_warnings_and_refuses_warning_parameters(monkeypatch):
    monkeypatch.setenv('CC', 'clang')
    assert cc.command(['a.c'], output='a', quiet=True)[:3] == ['clang', '-std=gnu11', '-w']
    with pytest.raises(ValueError, match='no warning parameters'):
        cc.command(['a.c'], output='a', quiet=True, relaxed=['unused-function'])


def test_cxx_target_sdk_and_shared_products(monkeypatch):
    """Bug class: C++ links, other targets and shared libraries had no structured form, so they kept raw commands."""
    monkeypatch.setenv('CC', 'clang')
    monkeypatch.delenv('CXX', raising=False)
    assert cc.command(['a.cpp', 'b.o'], output='a', cxx=True)[:5] == ['clang++', '-std=gnu++14', '-Wall', '-Werror',
                                                                        'a.cpp']
    assert cc.command(['a.c'], output='a', apple=True, sdk='iphonesimulator')[:4] == [
        'xcrun', '--sdk', 'iphonesimulator', 'clang']
    assert cc.command(['a.c'], output='a.o', target='i386-unknown-none', product='object')[:3] == [
        'clang', '--target=i386-unknown-none', '-std=gnu11']
    assert cc.command(['a.c'], output='a.so', product='shared')[-6:] == ['-shared', '-fPIC', 'a.c', '-o', 'a.so', '-lm']
    with pytest.raises(ValueError, match='needs apple=True'):
        cc.command(['a.c'], output='a', sdk='iphonesimulator')
    with pytest.raises(ValueError, match='programs only'):
        cc.build(['a.c'], output='a.so', product='shared', port_stubs=True)


def test_stubs_follow_the_probes_target_and_never_take_a_cxx_standard(monkeypatch, tmp_path):
    """Bug class: the stubs were built for the host whatever the probe's target, and could get its C++ standard."""
    import host_stubs
    calls = []
    monkeypatch.setattr(host_stubs, 'port_stub_object', lambda directory, compiler, flags: calls.append(
        (compiler, flags)) or tmp_path / 'port.o')
    monkeypatch.setattr(cc.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, ''))
    monkeypatch.setenv('CC', 'clang')
    cc.build(['a.c'], output=tmp_path / 'a', target='i686-linux-gnu', port_stubs=True)
    cc.build(['a.cpp'], output=tmp_path / 'b', cxx=True, port_stubs=True)
    assert '--target=i686-linux-gnu' in calls[0][1]
    assert not any(flag.startswith('-std=') and '++' in flag for flag in calls[1][1])
    with pytest.raises(ValueError, match='takes no target'):
        cc.build(['a.m'], output=tmp_path / 'c', apple=True, sdk='iphonesimulator', host_stubs=True)


def test_a_runner_build_keeps_its_flags_with_a_product_sdk_or_compiler():
    """Bug class: the runners' own compile steps (an object to `nm`, a header syntax check, the guest's assembly, a
    visionOS preprocess, a macOS SDK build) had no cc.build form with their pass-through flags, so they ran clang by
    hand. `flags=` composes with product, sdk and compiler, and emits compiler, flags, product option, sources, -o."""
    llvm = ['/opt/llvm/bin/clang']
    assert cc.command(['g.c'], output='g.s', flags=['--target=arm64_32-apple-watchos', '-O2'], product='assembly',
                      compiler=llvm) == [*llvm, '--target=arm64_32-apple-watchos', '-O2', '-S', 'g.c', '-o', 'g.s']
    assert cc.command(['h.h'], flags=['-x', 'c'], product='syntax', compiler=llvm) == [
        *llvm, '-x', 'c', '-fsyntax-only', 'h.h']
    assert cc.command(['s.m'], output='s.i', flags=['-target', 'arm64-apple-xros26.0', '-P'], product='preprocess',
                      apple=True, sdk='xros') == [
        'xcrun', '--sdk', 'xros', 'clang', '-target', 'arm64-apple-xros26.0', '-P', '-E', 's.m', '-o', 's.i']
    assert cc.command(['v.c'], output='v.o', flags=['-O2'], product='object', apple=True) == [
        'xcrun', 'clang', '-O2', '-c', 'v.c', '-o', 'v.o']
    assert cc.command(['m.m'], output='m', flags=['-O2', '-framework', 'AppKit'], apple=True, sdk='macosx') == [
        'xcrun', '--sdk', 'macosx', 'clang', '-O2', '-framework', 'AppKit', 'm.m', '-o', 'm']
    # refusals: a target outside flags, a product's own option or an output inside them, compiler with apple or cxx
    with pytest.raises(ValueError, match='a target too'):
        cc.command(['g.c'], output='g.o', flags=['-O2'], product='object', target='aarch64-none-elf', compiler=llvm)
    for repeated in ('-S', '-E', '-fsyntax-only', '-o', '-shared'):
        with pytest.raises(ValueError, match='may not hold'):
            cc.command(['g.c'], output='g.s', flags=['-O2', repeated], product='assembly', compiler=llvm)
    with pytest.raises(ValueError, match='whole compiler choice'):
        cc.command(['g.c'], output='g.s', flags=['-O2'], product='assembly', compiler=llvm, apple=True)
    with pytest.raises(ValueError, match='whole compiler choice'):
        cc.command(['g.c'], output='g', compiler=llvm, cxx=True)
    with pytest.raises(ValueError, match='links no stubs'):
        cc.build(['g.c'], output='g', flags=['-O2'], compiler=llvm, port_stubs=True)
    with pytest.raises(ValueError, match='may not hold'):
        cc.command(['g.c'], output='g', flags=['-O2', '-c'])     # the default program: the one an old caller could hit
    for bad in ('clang', [], ()):
        with pytest.raises(ValueError, match='compiler argv'):
            cc.command(['g.c'], output='g', compiler=bad)
    # compiler= on the structured path too
    assert cc.command(['g.c'], output='g.o', std='c11', product='object', compiler=llvm) == [
        *llvm, '-std=c11', '-Wall', '-Werror', '-c', 'g.c', '-o', 'g.o']
    # every product's selecting option is refused inside flags
    assert {option for made in cc.PRODUCTS.values() for option in made['option']} - {'-fPIC'} <= cc.PRODUCT_OPTIONS


def test_port_stubs_follow_a_flags_build_s_sdk(monkeypatch, tmp_path):
    """Bug class: a flags= build with sdk= links the port stubs, which must build with the same SDK's compiler."""
    seen = []
    import host_stubs
    monkeypatch.setattr(host_stubs, 'port_stub_object', lambda directory, compiler, flags: seen.append(compiler) or
                        tmp_path / 'stubs.o')
    monkeypatch.setattr(cc.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, ''))
    cc.build(['g.c'], output=tmp_path / 'g', flags=['-O2'], apple=True, sdk='macosx', port_stubs=True)
    assert seen == [['xcrun', '--sdk', 'macosx', 'clang']]


def test_the_guest_compiler_is_the_llvm_clang(monkeypatch):
    """The guest steps' compiler is one place's choice (tools/host_toolchain.py's LLVM), not a list a runner writes."""
    import host_toolchain
    monkeypatch.setattr(host_toolchain, 'find_llvm', lambda **kwargs: '/opt/llvm')
    assert cc.llvm_compiler() == ['/opt/llvm/bin/clang']


def test_a_runner_build_echoes_and_fails_with_the_runner_s_line(monkeypatch, capsys, tmp_path):
    """The runners' one build, echo and failure handler (cc.runner_build), shared by ios_test.py and macos_test.py."""
    monkeypatch.setattr(cc.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 1, 'm.m:1: error: no\n'))
    with pytest.raises(SystemExit, match=r'^macos_test.py: failed: xcrun --sdk macosx clang -O2 m.m -o '):
        cc.runner_build('macos_test.py', ['m.m'], output=tmp_path / 'm', flags=['-O2'], apple=True, sdk='macosx',
                        echo=True)
    printed = capsys.readouterr().out
    assert printed.startswith('+ xcrun --sdk macosx clang -O2 m.m -o ') and printed.endswith('m.m:1: error: no\n')


def test_an_apple_build_without_xcrun_skips_the_test_and_any_other_missing_program_fails(monkeypatch, tmp_path):
    """Bug class: a test that builds with Apple's toolchain and has no guard of its own failed the Linux runner with
    FileNotFoundError: 'xcrun'. `build` skips the calling test there instead, for the probe's own compile and for the
    stub objects built before it, so a new Apple-only test cannot fail where there is no xcrun."""
    import unittest

    def missing(arguments, **keywords):
        raise FileNotFoundError(2, 'No such file or directory', arguments[0])

    monkeypatch.setattr(cc.subprocess, 'run', missing)
    with pytest.raises(unittest.SkipTest, match='xcrun'):
        cc.build(['a.c'], output=tmp_path / 'a', apple=True)
    with pytest.raises(unittest.SkipTest, match='xcrun'):
        cc.build(['a.c'], output=tmp_path / 'b', apple=True, sdk='iphonesimulator')
    # (the stubs are built first, through xcrun too: tools/host_stubs.py, which runs the same subprocess.run)
    for stubs in ({'port_stubs': True}, {'host_stubs': True}):
        with pytest.raises(unittest.SkipTest, match='xcrun'):
            cc.build(['a.c'], output=tmp_path / 'c', apple=True, stub_directory=tmp_path / 'fresh', **stubs)
    # a build that is not Apple's, or a missing program that is not xcrun, is a broken environment and says so
    with pytest.raises(FileNotFoundError):
        cc.build(['a.c'], output=tmp_path / 'd')
    with pytest.raises(FileNotFoundError):
        cc.build(['a.c'], output=tmp_path / 'e', compiler=['no-such-clang'])


def test_a_test_skipped_for_xcrun_is_reported_skipped_not_failed(tmp_path):
    """The same through pytest itself: a test file with no guard, run where xcrun is not on PATH, has its Apple
    build skipped and its portable build still run."""
    test = tmp_path / 'test_unguarded.py'
    test.write_text('import sys\nsys.path.insert(0, %r)\nfrom probekit import cc\n'
                    'def test_apple(tmp_path, monkeypatch):\n'
                    '    def missing(arguments, **keywords):\n'
                    '        raise FileNotFoundError(2, "No such file or directory", arguments[0])\n'
                    '    monkeypatch.setattr(cc.subprocess, "run", missing)\n'
                    '    cc.build(["a.c"], output=tmp_path / "a", apple=True)\n'
                    'def test_portable():\n    assert cc.available() in (True, False)\n'
                    % str(Path(__file__).resolve().parent))
    result = subprocess.run([sys.executable, '-m', 'pytest', '--quiet', '-p', 'no:cacheprovider', str(test)],
                            capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 0 and '1 passed, 1 skipped' in result.stdout, result.stdout + result.stderr


def test_a_probe_that_shows_catalog_text_links_player_text(tmp_path):
    """Whichever file reaches the header, and only for a product that is linked."""
    text = str(cc.PLAYER_TEXT)
    header = tmp_path / 'halo_player_text.h'
    header.write_text('')
    (tmp_path / 'shows.m').write_text('#import "halo_player_text.h"\n')
    (tmp_path / 'probe.m').write_text('#include "shows.m"\n')
    (tmp_path / 'plain.c').write_text('#include <stdio.h>\n#include "missing.h"\n')
    probe, plain = str(tmp_path / 'probe.m'), str(tmp_path / 'plain.c')
    assert text in cc.command([plain, probe], output='out')
    assert text in cc.command([probe], output='out', includes=['include'])
    assert text not in cc.command([plain], output='out')
    (tmp_path / 'host').mkdir()
    (tmp_path / 'host/missing.h').write_text('#include "../shows.m"\n')
    assert text in cc.command([plain], output='out', includes=[tmp_path / 'host'])
    assert cc.player_text_source([plain], cc.include_folders(['-O2', f'-I{tmp_path}/host'])) == [text]
    assert text not in cc.command([probe], output='out', product='object')
    listed = cc.command([probe, 'port/linux/src/player_text.c'], output='out')
    assert sum(part.endswith('player_text.c') for part in listed) == 1
