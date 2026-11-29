#!/usr/bin/env python3
"""tools/probe_ledger.py's record of a run (HALO_PROBE_LEDGER) and its comparison: the proof that a change to how
tools/ios_test.py builds its probes built and ran the same ones the same way."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_ledger import ProbeLedger, compare, link_parts, main


def test_the_record_leaves_out_the_checkout_path(tmp_path, monkeypatch):
    record = tmp_path / 'ledger.json'
    monkeypatch.setenv('HALO_PROBE_LEDGER', str(record))
    probes = ProbeLedger(root=tmp_path)
    probes.note_built(tmp_path / 'build/a-probe', ('xcrun', 'clang', f'-I{tmp_path}/build', 'port/ios/tests/a.c',
                                                    '-o', tmp_path / 'build/a-probe'))
    probes.note_ran(tmp_path / 'build/a-probe', ('true', tmp_path))
    probes.check()
    assert json.loads(record.read_text()) == [
        ['built', 'build/a-probe', ['xcrun', 'clang', '-Ibuild', 'port/ios/tests/a.c', '-o', 'build/a-probe']],
        ['ran', 'build/a-probe', ['true', '.']]]


def test_inputs_may_move_among_the_options_but_not_change_order():
    before = ['xcrun', 'clang', '-O2', 'port/ios/tests/a.c', '-o', 'out', '-framework', 'Foundation', 'b.c']
    moved = ['xcrun', 'clang', '-O2', '-framework', 'Foundation', 'port/ios/tests/a.c', 'b.c', '--output=out']
    assert link_parts(before) == link_parts(moved)
    assert link_parts(before)['inputs'] == ['port/ios/tests/a.c', 'b.c']
    assert link_parts(before)['options'] == ['-O2', '-framework Foundation']
    swapped = ['xcrun', 'clang', '-O2', '-framework', 'Foundation', 'b.c', 'port/ios/tests/a.c', '-o', 'out']
    assert link_parts(before) != link_parts(swapped)
    reordered = ['xcrun', 'clang', '-framework', 'Foundation', '-O2', 'port/ios/tests/a.c', 'b.c', '-o', 'out']
    assert link_parts(before) != link_parts(reordered)


def test_a_changed_flag_or_a_missing_run_is_a_difference(tmp_path, capsys):
    built = ['built', 'build/a', ['xcrun', 'clang', '-O2', 'port/ios/tests/a.c', '-o', 'build/a']]
    ran = ['ran', 'build/a', []]
    assert compare([built, ran], [built, ran]) == []
    assert compare([built, ran], [built])
    changed = ['built', 'build/a', ['xcrun', 'clang', '-O0', 'port/ios/tests/a.c', '-o', 'build/a']]
    assert compare([built, ran], [changed, ran])
    first, second = tmp_path / 'first.json', tmp_path / 'second.json'
    first.write_text(json.dumps([built, ran]))
    second.write_text(json.dumps([changed, ran]))
    assert main(['--compare', str(first), str(first)]) == 0
    assert main(['--compare', str(first), str(second)]) == 1
    assert 'probe ledgers differ' in capsys.readouterr().out


def test_a_link_noted_as_a_run_of_xcrun_is_not_a_run():
    link = ['ran', 'xcrun', ['clang', '-O2', 'tools/crt_stills.m', '-o', 'build/crt-stills']]
    compile_only = ['ran', 'xcrun', ['clang', '-c', 'port/ios/host/a.c', '-o', 'build/a.o']]
    assert compare([link, compile_only], [compile_only]) == []
    assert compare([compile_only], [])


def test_a_compile_step_s_product_option_may_move_but_nothing_else():
    """Bug class: cc.build's flags= path writes the product option (-E, -fsyntax-only, -c, -S) after the flags, where a
    hand-written run() had it first, so a ledger comparison across that move showed differences for the same builds."""
    def ran(*arguments):
        return [['ran', '/repo/xcrun', list(arguments)]]
    before = ran('--sdk', 'xros', 'clang', '-target', 'arm64-apple-xros26.0', '-E', '-P', '-x', 'objective-c', 's.m', '-o', 's.i')
    after = ran('--sdk', 'xros', 'clang', '-target', 'arm64-apple-xros26.0', '-P', '-x', 'objective-c', '-E', 's.m', '-o', 's.i')
    assert compare(before, after) == []
    syntax = lambda *a: [['ran', '/opt/llvm/bin/clang', ['--target=arm64_32-apple-watchos', *a]]]
    assert compare(syntax('-fsyntax-only', '-x', 'c', 'h.h'), syntax('-x', 'c', '-fsyntax-only', 'h.h')) == []
    # a changed option, a different product or a run of something else is still a difference
    assert compare(before, ran('--sdk', 'xros', 'clang', '-target', 'arm64-apple-xros26.0', '-P', '-x', 'objective-c',
                               '-c', 's.m', '-o', 's.i'))
    assert compare(syntax('-fsyntax-only', '-x', 'c', 'h.h'), syntax('-fsyntax-only', '-x', 'c', '-O2', 'h.h'))
    assert compare([['ran', '/bin/nm', ['-g', 'a.o']]], [['ran', '/bin/nm', ['a.o', '-g']]])
    # any other moved argument in a compiler run is a difference too
    assert compare(before, ran('--sdk', 'xros', 'clang', '-target', 'arm64-apple-xros26.0', '-x', 'objective-c', '-P',
                               '-E', 's.m', '-o', 's.i'))
    assert compare(syntax('-fsyntax-only', '-x', 'c', 'a.h', '-x', 'c++', 'b.h'),
                   syntax('-fsyntax-only', '-x', 'c', '-x', 'c++', 'a.h', 'b.h'))
    # a run of xcrun metal is not a compiler run: its -c does not move
    metal = lambda *a: [['ran', '/usr/bin/xcrun', ['--sdk', 'xros', 'metal', *a]]]
    assert compare(metal('-c', 's.metal', '-o', 's.air'), metal('s.metal', '-c', '-o', 's.air'))
    # a link's -shared may move like its inputs
    link = lambda *a: [['built', 'build/x.dylib', ['clang', *a]]]
    assert compare(link('-shared', '-O2', 'a.c', '-o', 'build/x.dylib'), link('-O2', 'a.c', '-shared', '-o', 'build/x.dylib')) == []

