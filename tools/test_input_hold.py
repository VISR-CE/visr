"""A button press a menu takes does not reach the player's controls (port/linux/include/input_hold.h).

The class guarded: a press or release edge a screen consumes (B closing the pause menu, and every other screen that
returns to play, for any input that reaches the pad: a controller, or Escape mapped to B) also acting as a game
control on the same press. One latch (`input_hold`) holds the press out until release; the pad's copy is in the one
place the pad becomes the player's controls (source/input/input_abstraction.c, under
`ui_widgets_hold_player_input`), the keys' and mouse's in the platform's pad poll (port/linux/src/xinput_sdl.c).
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _function_body(path, name):
    """The text of the C function `name` defined in `path`, from its opening brace to the matching close."""
    text = Path(path).read_text()
    match = re.search(r'^[A-Za-z_][^;{}]*\b' + re.escape(name) + r'\s*\([^;{)]*\)\s*\{', text, re.MULTILINE)
    assert match, f'{name} is not defined in {path}'
    depth, index = 1, match.end()
    while depth:
        depth += {'{': 1, '}': -1}.get(text[index], 0)
        index += 1
    return text[match.end():index]


def _body_contains(path, name, needle, _seen=None):
    """True when `name` contains `needle`, directly or through functions of the same file it calls."""
    seen = _seen if _seen is not None else set()
    seen.add(name)
    body = _function_body(path, name)
    if needle in body:
        return True
    text = Path(path).read_text()
    for callee in set(re.findall(r'\b([A-Za-z_]\w*)\s*\(', body)) - seen:
        if re.search(r'^[A-Za-z_][^;{}]*\b' + callee + r'\s*\([^;{)]*\)\s*\{', text, re.MULTILINE):
            if _body_contains(path, callee, needle, seen):
                return True
    return False


def test_latch_probe_passes_with_a_negative_control(tmp_path):
    compiler = os.environ.get('CC') or shutil.which('cc') or shutil.which('clang')
    if not compiler:
        pytest.skip('A C compiler is required')
    binary = tmp_path / 'probe'
    subprocess.run([compiler, '-std=gnu89', '-fsanitize=address,undefined', '-o', str(binary),
                    str(ROOT / 'port/ios/tests/input_hold_probe.c'),
                    '-iquote', str(ROOT / 'source'), '-iquote', str(ROOT / 'port/linux/include')], check=True)
    subprocess.run([str(binary)], check=True)


def test_the_latch_is_wired_where_the_pad_and_keys_become_controls():
    abstraction = ROOT / 'source/input/input_abstraction.c'
    # the pad, on every poll of the one update that makes the player's controls, under the one screen predicate
    assert _body_contains(abstraction, 'input_abstraction_update', 'input_hold_apply(')
    assert _body_contains(abstraction, 'gamepad_hold_apply', 'ui_widgets_hold_player_input(')
    # the keyboard and the mouse, in the platform's poll of the pad
    assert _body_contains(ROOT / 'port/linux/src/xinput_sdl.c', 'XInputGetState', 'input_hold_apply(')
    # the screens that hold every pad
    assert _body_contains(ROOT / 'source/interface/ui_widget.c', 'ui_widgets_hold_player_input',
                                 'game_engine_showing_postgame')
    assert _body_contains(ROOT / 'source/interface/ui_widget.c', 'ui_widgets_hold_player_input',
                                 'virtual_keyboard_active')
