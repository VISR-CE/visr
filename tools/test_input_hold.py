"""A button press a menu takes does not reach the player's controls (port/linux/include/input_hold.h).

The class guarded: a press or release edge a screen consumes (B closing the pause menu, and every other screen that
returns to play, for any input that reaches the pad: a controller, or Escape mapped to B) also acting as a game
control on the same press. One latch (`input_hold`) holds the press out until release; the pad's copy is in the one
place the pad becomes the player's controls (source/input/input_abstraction.c, under
`ui_widgets_hold_player_input`), the keys' and mouse's in the platform's pad poll (port/linux/src/xinput_sdl.c).
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc  # noqa: E402


def test_latch_probe_passes_with_a_negative_control(tmp_path):
    if not cc.available():
        pytest.skip('A C compiler is required')
    binary = tmp_path / 'probe'
    cc.build([ROOT / 'port/ios/tests/input_hold_probe.c'], output=binary, std='gnu89', sanitize=True,
             options=['-iquote', str(ROOT / 'source'), '-iquote', str(ROOT / 'port/linux/include')])
    subprocess.run([str(binary)], check=True)


def test_the_latch_is_wired_where_the_pad_and_keys_become_controls():
    from probekit import source
    abstraction = ROOT / 'source/input/input_abstraction.c'
    # the pad, on every poll of the one update that makes the player's controls, under the one screen predicate
    assert source.reach_contains(abstraction, 'input_abstraction_update', 'input_hold_apply(')
    assert source.reach_contains(abstraction, 'gamepad_hold_apply', 'ui_widgets_hold_player_input(')
    # the keyboard and the mouse, in the platform's poll of the pad
    assert source.reach_contains(ROOT / 'port/linux/src/xinput_sdl.c', 'XInputGetState', 'input_hold_apply(')
    # the screens that hold every pad
    assert source.reach_contains(ROOT / 'source/interface/ui_widget.c', 'ui_widgets_hold_player_input',
                                 'game_engine_showing_postgame')
    assert source.reach_contains(ROOT / 'source/interface/ui_widget.c', 'ui_widgets_hold_player_input',
                                 'virtual_keyboard_active')
