"""Every use of the tick rate is classified in tools/tick_inventory.tsv.

A session that runs faster than the 30 Hz world tick advances only the own player's movement,
aim, shots and projectiles in shorter steps. Code that reads TICKS_PER_SECOND, or one of the
names made from it (TICKS_PER_MINUTE, seconds_per_tick), therefore has to be known as one of:
the clock, a world timer, fast-step code, network, presentation, input or tooling. A new use
that nobody classified would silently run at the wrong rate in such a session, so this test
fails until the table accounts for every use in every file.

What it does not see: a literal 30 that means the rate, and a use that moves from one class to
another inside a file whose total stays the same. Both are left to review.
"""
import collections
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / 'tools/tick_inventory.tsv'
# TICKS_PER_SECOND and TICKS_PER_MINUTE inside any longer name count too (a file's own
# PROJECTILE_TICKS_PER_SECOND); seconds_per_tick only as a whole word start, so a
# microseconds_per_tick that has nothing to do with the game's tick does not.
NAMES = re.compile(rb'TICKS_PER_SECOND|TICKS_PER_MINUTE|(?<![A-Za-z0-9])seconds_per_tick')
FUNCTION = re.compile(r'[A-Za-z_][A-Za-z0-9_]*_[A-Za-z0-9_]+')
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
            count = len(NAMES.findall((ROOT / path).read_bytes()))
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
            found.append('%s: %d use(s) of the tick rate in the file, %d in the table' % (
                path, uses.get(path, 0), listed[path]))
    return found


def fast_functions(note):
    """The functions a fast row names: the list before the colon that opens its note."""
    head, colon, _ = note.partition(':')
    names = [name.strip() for name in head.split(',')] if colon else []
    return names if names and all(FUNCTION.fullmatch(name) for name in names) else []


def unnamed_fast_rows(rows, text_of):
    """One line for each fast row that does not say which functions hold its uses."""
    found = []
    for path, kind, _, note in rows:
        if kind == 'fast':
            names = fast_functions(note)
            if not names:
                found.append('%s: a fast row starts its note with the functions that hold its uses, '
                             '"first_function, second_function: what they do"' % path)
                continue
            text = text_of(path)
            for name in names:
                if not re.search(r'\b%s\s*\(' % re.escape(name), text):
                    found.append('%s: no function %s in the file' % (path, name))
    return found


def test_every_use_is_classified():
    found = problems(parse(TABLE.read_text()), uses_in_tree())
    assert not found, (
        'tools/tick_inventory.tsv is out of date: a file gained or lost a use of TICKS_PER_SECOND, '
        'TICKS_PER_MINUTE or seconds_per_tick. Change the count on that file\'s row (add a row for a new '
        'file; with several rows for one file, pick the row of the right class). The classes are '
        'described at the top of the table; most uses are a timer of the 30 Hz world tick (world) or '
        'seconds shown by a tool (tooling):\n  ' + '\n  '.join(found))


def test_the_check_sees_each_kind_of_drift():
    rows = [('a.c', 'world', 2, 'timers'), ('a.c', 'fast', 1, 'movement')]
    assert problems(rows, {'a.c': 3}) == []
    assert problems(rows, {'a.c': 4}) == ['a.c: 4 use(s) of the tick rate in the file, 3 in the table']
    assert problems(rows, {'a.c': 3, 'b.c': 1}) == ['b.c: 1 use(s) of the tick rate in the file, 0 in the table']
    assert problems(rows, {}) == ['a.c: 0 use(s) of the tick rate in the file, 3 in the table']
    assert problems([('a.c', 'slow', 1, 'x')], {'a.c': 1}) == ["a.c: unknown class 'slow'"]
    assert problems([('a.c', 'world', 1, ' ')], {'a.c': 1}) == ['a.c: a row needs a count of at least 1 and a note']


def test_fast_code_is_named():
    """The fast class is the work list for the fast phase: it keeps its known members, and every
    row says which functions the work is in."""
    rows = parse(TABLE.read_text())
    fast = {path for path, kind, _, _ in rows if kind == 'fast'}
    assert {'source/units/bipeds.c', 'source/game/player_control.c', 'source/items/projectiles.c'} <= fast
    found = unnamed_fast_rows(rows, lambda path: (ROOT / path).read_text(encoding='latin-1'))
    assert not found, 'tools/tick_inventory.tsv:\n  ' + '\n  '.join(found)


def test_the_check_sees_an_unnamed_fast_row():
    text = 'void biped_update_physics(\n\tlong unit_index)\n{\n}\n'
    hint = ('a.c: a fast row starts its note with the functions that hold its uses, '
            '"first_function, second_function: what they do"')

    def rows(note, kind='fast'):
        return [('a.c', kind, 1, note)]

    assert unnamed_fast_rows(rows('biped_update_physics: gravity'), lambda path: text) == []
    assert unnamed_fast_rows(rows('biped movement and gravity'), lambda path: text) == [hint]
    assert unnamed_fast_rows(rows('movement: gravity'), lambda path: text) == [hint]
    assert unnamed_fast_rows(rows('biped_update_turning: turning'), lambda path: text) == [
        'a.c: no function biped_update_turning in the file']
    assert unnamed_fast_rows(rows('timers', 'world'), lambda path: text) == []


def test_the_derived_names_count():
    assert len(NAMES.findall(b'TICKS_PER_SECOND PROJECTILE_TICKS_PER_SECOND TICKS_PER_MINUTE')) == 3
    assert len(NAMES.findall(b'real seconds_per_tick = 1.0f / x; dt*seconds_per_tick')) == 2
    assert NAMES.findall(b'microseconds_per_tick TICKS_PER_HOUR ticks_per_second') == []
