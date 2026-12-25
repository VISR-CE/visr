"""A press script reaches the controllers it names, from the moment it is timed from (the bug class: presses timed from the
first screen landing before the game they were meant for, or on a player they were not meant for)."""
import re
import subprocess

import pytest

from probekit import cc, source

PROGRAM = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "test_focus_walk.h"
#include "test_input_zoom.h"
#include "halo_virtual_clock.h"
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; short sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
enum { XINPUT_GAMEPAD_A, XINPUT_GAMEPAD_B, XINPUT_GAMEPAD_X, XINPUT_GAMEPAD_Y };
enum { XINPUT_GAMEPAD_START = 1, XINPUT_GAMEPAD_BACK = 2, XINPUT_GAMEPAD_DPAD_UP = 4, XINPUT_GAMEPAD_DPAD_DOWN = 8,
	XINPUT_GAMEPAD_DPAD_LEFT = 16, XINPUT_GAMEPAD_DPAD_RIGHT = 32 };
#define PORT_COUNT 4
static const char *script, *from = "screen";
static int only = -1, screen_up, game_up;
static unsigned long frame;
/* fake: the two settings the probe sets */
static const char *config_string(const char *name) { return !strcmp(name, "debug.test_input") ? script : from; }
/* fake: the controller the probe sets */
static int config_integer(const char *name) { (void)name; return only; }
static int menu_test_screen_ready(void) { return screen_up || game_up; }
static int menu_test_game_ready(void) { return game_up; }
static unsigned long platform_clock_frames(void) { return frame; }
/* fake: the log and the run's deadline are not checked */
static void platform_log(const char *format, ...) { (void)format; }
static void platform_exit_after_script_began(unsigned long began) { (void)began; }
static int menu_test_focus_text(char *text, int size) { (void)text; (void)size; return 0; }
/* INPUT */
int main(int argc, char **argv)
{
	script = argv[1];
	from = argv[2];
	only = atoi(argv[3]);
	assert(argc >= 4);
	int repeat = argc > 4 ? atoi(argv[4]) : 1;
	for (frame = 0; frame < 60; frame++)
	{
		screen_up = frame >= 10;
		game_up = frame >= 30;
		for (short port = 0; port < 2; port++)
		{
			XINPUT_GAMEPAD pad = {0};

			for (int again = 0; again < repeat; again++)   /* (a frame that polls more than once) */
				test_input_gamepad(&pad, port);
			if (pad.wButtons & XINPUT_GAMEPAD_START) printf("%d:%lu ", port, frame);
		}
	}
	return 0;
}
'''


@pytest.fixture(scope='module')
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip('A C compiler is required for the press script probe')
    path = 'port/linux/src/xinput_sdl.c'
    body = source.span(path, 'TEST_PRESS_POLLS', 'test_input_gamepad')
    # (the press branch is what runs here; the other scripts' state is declared above it)
    others = ('fire_hold fire_period fire_polls unarmed_start unarmed_polls seed looking walklooking walklook_polls zooming '
              'zoom_script zoom_polls chording chord_start chord_period chord_polls').split()
    body, count = re.subn(r'\n\tif \(fire_start >= 0\).*\Z',
                          ''.join(f'\n\t(void){name};' for name in others) + '\n\tt = 0;\n\t(void)t;\n}\n', body, flags=re.S)
    assert count == 1
    folder = tmp_path_factory.mktemp('press')
    header = str(source.ROOT / 'port/linux/include/test_focus_walk.h')   # (its folder's stdio.h is the guest's)
    program = PROGRAM.replace('test_focus_walk.h', header)
    for name, folder_of in (('test_input_zoom.h', 'port/linux/include'), ('halo_virtual_clock.h', 'port/linux/src')):
        program = program.replace(f'"{name}"', f'"{source.ROOT / folder_of / name}"')
    (folder / 'probe.c').write_text(program.replace('/* INPUT */', body))
    cc.build([folder / 'probe.c'], output=folder / 'probe', port_stubs=True)
    return lambda *arguments: subprocess.run([folder / 'probe', *arguments], check=True, capture_output=True,
                                             text=True).stdout.split()


def held(port, first):
    return {f'{port}:{first + i}' for i in range(4)}


def test_a_numbered_press_is_that_controllers_alone(probe):
    assert set(probe('press: 2start@3 1start@9', 'screen', '-1')) == held(1, 13) | held(0, 19)


def test_an_unnumbered_press_of_a_numbered_script_is_everyones(probe):
    assert set(probe('press: start@3 2start@20', 'screen', '-1')) == held(0, 13) | held(1, 13) | held(1, 30)


def test_a_script_timed_from_the_game_waits_for_it(probe):
    assert set(probe('press: 2start@3', 'game', '-1')) == held(1, 33)
    assert set(probe('press: 2start@3', 'game', '-1', '3')) == held(1, 33)   # frames, not polls
    assert set(probe('press: start@3', 'game', '1')) == held(1, 33)
    assert set(probe('press: start@3', 'screen', '0')) == held(0, 13)


def test_a_map_pictures_level_is_no_game():
    """The class: a script's clock begun by a level no player started (the pictures rendered at a first launch)."""
    for other in ('main_port_main_menu_loaded()', 'map_pictures_render_active()'):
        source.assert_reaches('port/linux/game/menu_functions.c', 'menu_test_game_ready', other)
