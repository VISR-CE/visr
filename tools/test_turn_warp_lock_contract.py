"""The turn warp's present-thread state is touched only under its lock (host_turn_warp.m).

The game thread and the display-link thread share the statics declared right after `lock` (up to the next blank line)
and every other static marked "under the lock". A function that touches one must take the lock, or say in the comment
above it that it is called with the lock held, and then be called only from functions that take it. The class of bug
this guards: a one-line accessor (`host_turn_warp_rate`, `host_turn_warp_age`) reading shared state bare.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'port/ios/host/host_turn_warp.m'
DECLARED = re.compile(r'^static\s+(?:const\s+)?(?:struct\s+\w+|[\w<>* ]+?)\s+([^;=(]+?)(?:=[^;]*)?;', re.M)
FUNCTION = re.compile(r'^(?:static\s+)?[\w ]+?\*?\s*\b(\w+)\s*\([^;{]*\)\s*\n?\{', re.M)
METHOD = re.compile(r'^- \([^)]*\)(\w+)[^{]*\{', re.M)
HELD = 'with the lock held'


def _names(declaration):
    names = []
    for part in re.sub(r'=[^,;]*', '', declaration).split(','):
        match = re.search(r'(\w+)\s*(?:\[[^\]]*\])?\s*$', part.strip())
        if match:
            names.append(match.group(1))
    return names


def _guarded(text):
    start = text.index('static os_unfair_lock lock')
    block = text[start:text.index('\n\n', start)]
    names = set()
    for line in block.splitlines()[1:]:
        match = DECLARED.match(line)
        if match:
            names.update(_names(match.group(1)))
    for line in text.splitlines():
        if line.startswith('static') and 'under the lock' in line:
            match = DECLARED.match(line)
            assert match, f'a static marked under the lock does not parse: {line}'
            names.update(_names(match.group(1)))
    return names


def _bodies(text):
    """Each top-level C function and Objective-C method: name, the comment above it and its body."""
    found = []
    for pattern in (FUNCTION, METHOD):
        for match in pattern.finditer(text):
            depth, end = 0, match.end() - 1
            for end in range(match.end() - 1, len(text)):
                depth += {'{': 1, '}': -1}.get(text[end], 0)
                if depth == 0:
                    break
            before = text[max(0, match.start() - 400):match.start()]
            comment = before[before.rfind('/*'):] if before.rstrip().endswith('*/') else ''
            found.append((match.group(1), comment, text[match.end():end]))
    return found


def _strip(body):
    body = re.sub(r'/\*.*?\*/', '', body, flags=re.S)
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', body)


def test_the_guarded_set_is_found():
    guarded = _guarded(SOURCE.read_text())
    for name in ('integral', 'integral_pitch', 'making', 'pitch_scale', 'taken_pitch', 'game_look', 'mouse_fed'):
        assert name in guarded, f'{name} is no longer found as guarded: the parser no longer matches the source'
    assert 'screen_rate' not in guarded


def test_every_function_touching_guarded_state_takes_the_lock():
    text = SOURCE.read_text()
    guarded = _guarded(text)
    held, bare = set(), []
    bodies = _bodies(text)
    assert len(bodies) > 30, 'too few functions found: the parser no longer matches the source'
    for name, comment, body in bodies:
        code = _strip(body)
        touched = sorted(g for g in guarded if re.search(rf'(?<![\w.>]){g}\b', code))
        if not touched:
            continue
        if 'os_unfair_lock_lock(&lock)' in code:
            continue
        if HELD in comment:
            held.add(name)
            continue
        bare.append(f'{name} touches {", ".join(touched)} without the lock')
    assert not bare, '\n'.join(bare)
    for name, comment, body in bodies:
        code = _strip(body)
        for callee in held:
            if name != callee and re.search(rf'\b{callee}\s*\(', code):
                assert 'os_unfair_lock_lock(&lock)' in code or name in held, \
                    f'{name} calls {callee}, which needs the lock held, without taking it'
