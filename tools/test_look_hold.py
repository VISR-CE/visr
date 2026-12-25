"""A screen that holds the player's input holds every look source, and nothing gathered under it turns the player later.

Bug class: a look source that does not come through the pad's abstracted state (which `input_abstraction_update` clears
under a screen) turning the player behind a menu, or on the frame the menu closes: the mouse's motion, the turn warp's
own integral of the stick. All of them meet in one place, `get_local_player_input_blob`; the probe runs that block of
the engine with each source, in a network game (which runs on behind its menu) and in the campaign's pause. The head's
turn on a headset is added after the hold and always moves the view.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source  # noqa: E402

CONTROL = ROOT / 'source/game/player_control.c'
# (the first of the function's two blocks under this condition: its first line tells it from the other)
LOOK = 'if (player_control_camera_control_is_active())\n\t\t\t\t{\n\t\t\t\t\tlong doubled_spin;'
PROBE = ROOT / 'port/ios/tests/look_hold_probe.c'


def _run(tmp_path, before=None, after=None):
    hold = (source.function(CONTROL, 'player_look_held') if source.defined(CONTROL, 'player_look_held') else
            'static boolean player_look_held(short index) { (void)index; return FALSE; }')
    look = source.block_in(source.function(CONTROL, 'get_local_player_input_blob'), LOOK)
    # (the curves the block reads the stick through)
    curves = '\n'.join(source.function(CONTROL, name) for name in ('player_look_function', 'player_look_acceleration'))
    if before:
        assert before in hold + look, before
        hold, look = hold.replace(before, after), look.replace(before, after)
    program = PROBE.read_text().replace('/* PRODUCTION_HOLD */', curves + '\n' + hold)
    program = program.replace('/* PRODUCTION_LOOK */', look)
    path = tmp_path / 'probe.c'
    path.write_text(program)
    binary = tmp_path / 'probe'
    cc.build([path], output=binary, std='gnu99', sanitize=True, defines=['HALO_ILP32=1'], apple=True, host_stubs=True,
             relaxed=['unused-function', 'unused-variable', 'unused-but-set-variable'])
    return subprocess.run([str(binary)], capture_output=True, text=True)


@pytest.mark.skipif(not cc.available(), reason='A C compiler is required')
def test_no_look_source_turns_the_player_behind_a_screen(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not cc.available(), reason='A C compiler is required')
@pytest.mark.parametrize('before, after, caught', [
    ('if (look_held)', 'if (0)', 'network menu, mouse:'),
    (' || held_before[gamepad_index]', '', 'resume:'),
    (' || game_time_get_paused()', '', "resume from another player's pause:"),
    ('player_control_camera_control_disabled() || look_held', 'player_control_camera_control_disabled()',
     'the warp is held:'),
])
def test_the_probe_notices_each_part_of_the_hold_gone(tmp_path, before, after, caught):
    result = _run(tmp_path, before, after)
    assert result.returncode != 0 and caught in result.stderr, result.stderr


def test_the_hold_is_read_every_frame_under_the_one_screen_predicate():
    blob = source.function(CONTROL, 'get_local_player_input_blob')
    assert source.calls_in_order(blob, 'player_look_held', 'player_control_camera_control_is_active')
    assert source.reach_contains(CONTROL, 'player_look_held', 'ui_widgets_hold_player_input(')
