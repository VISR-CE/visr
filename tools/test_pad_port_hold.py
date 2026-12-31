"""A button held while its pad changes ports is one press (source/input/input_xbox.c, `pad_hold_arrive`).

The class guarded: one physical press seen as an edge on two ports. The ports close up when a pad leaves and the first
pad used takes the first port, so a pad can move with a button down; without its hold it would press again for the
player of the new port.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source  # noqa: E402

INPUT = ROOT / 'source/input/input_xbox.c'
HEADER = ROOT / 'source/input/input.h'
XINPUT_CONSTANTS = """
enum { XINPUT_GAMEPAD_A, XINPUT_GAMEPAD_B, XINPUT_GAMEPAD_X, XINPUT_GAMEPAD_Y, XINPUT_GAMEPAD_BLACK,
	XINPUT_GAMEPAD_WHITE, XINPUT_GAMEPAD_LEFT_TRIGGER, XINPUT_GAMEPAD_RIGHT_TRIGGER };
enum { XINPUT_GAMEPAD_DPAD_UP = 1, XINPUT_GAMEPAD_DPAD_DOWN = 2, XINPUT_GAMEPAD_DPAD_LEFT = 4,
	XINPUT_GAMEPAD_DPAD_RIGHT = 8, XINPUT_GAMEPAD_START = 0x10, XINPUT_GAMEPAD_BACK = 0x20,
	XINPUT_GAMEPAD_LEFT_THUMB = 0x40, XINPUT_GAMEPAD_RIGHT_THUMB = 0x80 };
"""
GLOBALS = """
static struct
{
	struct raw_gamepad_state raw_gamepad_states[MAXIMUM_GAMEPADS];
	struct gamepad_state gamepad_states[MAXIMUM_GAMEPADS];
} input_globals;
static long gamepad_button_down_times[MAXIMUM_GAMEPADS][NUMBER_OF_GAMEPAD_BUTTONS];
"""
# the body `input_get_device_states` runs for a port whose pad answered
READ_PORT = '{\n\t\t\t\textern unsigned long halo_linux_port_pad(short gamepad_index);'


def extracted() -> str:
    return '\n'.join([
        XINPUT_CONSTANTS,
        source.enumeration(HEADER, '_gamepad_analog_button_a') + ';',
        source.enumeration(HEADER, '_gamepad_stick_left') + ';',
        source.enumeration(INPUT, 'ANALOG_BUTTON_PRESS_THRESHOLD_OFFSET') + ';',
        source.structure(HEADER, 'gamepad_state') + ';',
        source.structure(INPUT, 'raw_gamepad_state') + ';',
        GLOBALS,
        source.structure(INPUT, 'pad_hold') + ';',
        'static struct pad_hold pad_holds[2 * MAXIMUM_GAMEPADS];\nstatic long pad_hold_update;',
        source.enumeration(INPUT, 'MAXIMUM_PAD_HOLD_AGE') + ';',
        source.block(INPUT, 'static const byte gamepad_analog_button_indices[') + ';',
        source.block(INPUT, 'static const byte gamepad_binary_button_masks[') + ';',
        source.function(INPUT, 'pad_hold_arrive'),
        source.function(INPUT, 'pad_hold_remember'),
        source.function(INPUT, 'update_hold_ticks'),
        source.function(INPUT, 'input_update_analog_button_state'),
        'static void read_port(short gamepad_index, XINPUT_STATE input_state)',
        source.block(INPUT, READ_PORT),
    ]) + '\n'


def run(directory: Path, text: str) -> subprocess.CompletedProcess:
    if not cc.available():
        pytest.skip('A C compiler is required')
    (directory / 'pad_port_hold.inc').write_text(text)
    binary = directory / 'probe'
    cc.build([ROOT / 'port/ios/tests/pad_port_hold_probe.c'], output=binary, std='gnu89', sanitize=True,
             includes=[directory])
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_a_held_button_is_not_pressed_again_on_the_new_port(tmp_path):
    result = run(tmp_path, extracted())
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('before, after', [
    # no hold comes along
    ('pad_hold_arrive(pad, gamepad_index, gamepad_state, gamepad_button_down_times[gamepad_index]);',
     '(void)pad_hold_arrive;'),
    # the hold of a pad that left long ago comes along
    ('MAXIMUM_PAD_HOLD_AGE = 2', 'MAXIMUM_PAD_HOLD_AGE = 100'),
    # ports without a pad share one
    ('if (!pad)\n\t\treturn;', ''),
], ids=['no carry', 'stale carry', 'no pad'])
def test_negative_control(tmp_path, before, after):
    assert run(tmp_path, source.mutated(extracted(), before, after)).returncode != 0


def test_the_pad_of_a_port_comes_from_the_host():
    assert source.reach_contains(ROOT / 'port/linux/src/xinput_sdl.c', 'XInputGetState', 'SDL_GetGamepadID(')
    assert source.reach_contains(INPUT, 'input_get_device_states', 'pad_hold_remember(')
