"""Every use of TICKS_PER_SECOND is classified in tools/tick_inventory.tsv.

A session that runs faster than the 30 Hz world tick advances only the own player's movement,
aim, shots and projectiles in shorter steps. Code that reads TICKS_PER_SECOND therefore has to
be known as one of: the clock, a world timer, fast-step code, network, presentation, input or
tooling. A new use that nobody classified would silently run at the wrong rate in such a
session, so this test fails until the table accounts for every use in every file.
"""
import collections
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / 'tools/tick_inventory.tsv'
NAME = b'TICKS_PER_SECOND'
FOLDERS = ('source', 'port', 'tools')
SUFFIXES = {'.c', '.h', '.m', '.mm', '.cpp', '.hpp', '.inc', '.metal', '.swift', '.py', '.sh'}
SKIPPED_FOLDERS = {'build', '__pycache__', 'node_modules'}
CLASSES = {'clock', 'world', 'fast', 'net', 'present', 'input', 'tooling'}


def source_files():
    """Source files under FOLDERS, relative to the repository root (no git: a synced copy has none)."""
    for folder in FOLDERS:
        for directory, names, files in os.walk(ROOT / folder):
            names[:] = [name for name in names if name not in SKIPPED_FOLDERS and not name.startswith('.')]
            for file in files:
                if Path(file).suffix in SUFFIXES:
                    yield (Path(directory) / file).relative_to(ROOT).as_posix()


def counted(path):
    """Tests quote the name in assertions about other files, and the table is not a use."""
    return not (path.startswith('tools/test_') or path == 'tools/tick_inventory.tsv')


def uses_in_tree():
    uses = {}
    for path in source_files():
        if counted(path):
            count = (ROOT / path).read_bytes().count(NAME)
            if count:
                uses[path] = count
    return uses


def parse(text):
    rows = []
    for number, line in enumerate(text.split('\n'), 1):
        if line and not line.startswith('#'):
            fields = line.split('\t')
            assert len(fields) == 4, 'tick_inventory.tsv line %d: want path, class, uses, note' % number
            rows.append((fields[0], fields[1], int(fields[2]), fields[3]))
    return rows


def problems(rows, uses):
    """One line for each file whose uses the table does not account for."""
    listed = collections.Counter()
    found = []
    for path, kind, count, note in rows:
        if kind not in CLASSES:
            found.append('%s: unknown class %r' % (path, kind))
        if count < 1 or not note.strip():
            found.append('%s: a row needs a count of at least 1 and a note' % path)
        listed[path] += count
    for path in sorted(set(listed) | set(uses)):
        if listed[path] != uses.get(path, 0):
            found.append('%s: %d use(s) of TICKS_PER_SECOND in the file, %d in the table' % (
                path, uses.get(path, 0), listed[path]))
    return found


def test_every_use_is_classified():
    found = problems(parse(TABLE.read_text()), uses_in_tree())
    assert not found, (
        'tools/tick_inventory.tsv is out of date. Decide the class of each new use (the classes are '
        'described at the top of the table) and fix the counts:\n  ' + '\n  '.join(found))


def test_the_check_sees_each_kind_of_drift():
    rows = [('a.c', 'world', 2, 'timers'), ('a.c', 'fast', 1, 'movement')]
    assert problems(rows, {'a.c': 3}) == []
    assert problems(rows, {'a.c': 4}) == ['a.c: 4 use(s) of TICKS_PER_SECOND in the file, 3 in the table']
    assert problems(rows, {'a.c': 3, 'b.c': 1}) == ['b.c: 1 use(s) of TICKS_PER_SECOND in the file, 0 in the table']
    assert problems(rows, {}) == ['a.c: 0 use(s) of TICKS_PER_SECOND in the file, 3 in the table']
    assert problems([('a.c', 'slow', 1, 'x')], {'a.c': 1}) == ["a.c: unknown class 'slow'"]
    assert problems([('a.c', 'world', 1, ' ')], {'a.c': 1}) == ['a.c: a row needs a count of at least 1 and a note']


def test_fast_code_is_named():
    """The fast class is the work list for the fast phase: it must not be empty or lose a known member."""
    fast = {path for path, kind, _, _ in parse(TABLE.read_text()) if kind == 'fast'}
    assert {'source/units/bipeds.c', 'source/game/player_control.c', 'source/items/projectiles.c'} <= fast
