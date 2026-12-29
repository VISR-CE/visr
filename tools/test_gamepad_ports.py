#!/usr/bin/env python3
"""A gamepad stays its player's: the guest keeps the host's seats, held empty ones included, as ports."""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest

from probekit import cc, source as probe_source


SOURCE = "port/linux/src/xinput_sdl.c"

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_ILP32 1
#define PORT_COUNT 4
#define TRUE 1
#define FALSE 0
typedef int BOOL;
typedef unsigned int SDL_JoystickID;
typedef struct { int id, held; } SDL_Gamepad;
typedef int SDL_GamepadType, SDL_GamepadButton, SDL_GamepadAxis;
enum { SDL_GAMEPAD_TYPE_UNKNOWN, SDL_GAMEPAD_TYPE_STANDARD, SDL_GAMEPAD_TYPE_XBOXONE };
#define SDL_GAMEPAD_BUTTON_COUNT 4
#define SDL_GAMEPAD_AXIS_COUNT 2
#define STICK_REST 8000
static SDL_JoystickID seats[PORT_COUNT];
static int seat_count, split_players;
static BOOL lone_gamepad_split;
static SDL_Gamepad pads[8];
/* fake: the host's list, by port, 0 for a held empty seat */
static SDL_JoystickID *SDL_GetGamepads(int *count)
{
	SDL_JoystickID *ids = malloc(sizeof(seats));

	memcpy(ids, seats, sizeof(seats));
	*count = seat_count;
	return ids;
}
static void SDL_free(void *memory) { free(memory); }
static SDL_Gamepad *SDL_GetGamepadFromID(SDL_JoystickID id) { return id ? &pads[id] : NULL; }
SDL_GamepadType SDL_GetGamepadType(SDL_Gamepad *pad) { (void)pad; return SDL_GAMEPAD_TYPE_XBOXONE; }
static BOOL SDL_GetGamepadButton(SDL_Gamepad *pad, SDL_GamepadButton button) { return pad->held && !button; }
static short SDL_GetGamepadAxis(SDL_Gamepad *pad, SDL_GamepadAxis axis) { (void)pad; (void)axis; return 0; }
static int pc_menu_split_players(void) { return split_players; }
__SDL_GAMEPADS__
__GAMEPAD_IDLE__
__PORT_GAMEPAD__
static int pad_on(int port)
{
	SDL_Gamepad *gamepads[PORT_COUNT];
	int count = sdl_gamepads(gamepads);
	SDL_Gamepad *pad = port_gamepad(gamepads, count, port);

	return pad ? pad->id : 0;
}
static void seat(int count, SDL_JoystickID first, SDL_JoystickID second, SDL_JoystickID third)
{
	seat_count = count;
	seats[0] = first;
	seats[1] = second;
	seats[2] = third;
}
static int failures;
#define CHECK(condition) do { if (!(condition)) { \
	fprintf(stderr, "gamepad ports line %d: %s\n", __LINE__, #condition); failures++; \
} } while (0)
int main(void)
{
	for (int id = 0; id < 8; id++)
		pads[id].id = id;

	/* two players, a pad each: either pad leaving moves neither player */
	split_players = 1;
	seat(2, 1, 2, 0);
	CHECK(pad_on(0) == 1 && pad_on(1) == 2);
	seat(2, 1, 0, 0);
	CHECK(pad_on(0) == 1 && pad_on(1) == 0);
	seat(2, 0, 2, 0);
	CHECK(pad_on(0) == 0 && pad_on(1) == 2);
	seat(2, 3, 2, 0);
	CHECK(pad_on(0) == 3 && pad_on(1) == 2);

	/* three players: the later ones stay */
	seat(3, 1, 0, 4);
	CHECK(pad_on(0) == 1 && pad_on(1) == 0 && pad_on(2) == 4);

	/* the keyboard's player and one pad: the pad is player two's, only once it is at rest */
	split_players = 0;
	seat(1, 1, 0, 0);
	CHECK(pad_on(0) == 1 && pad_on(1) == 0);
	split_players = 1;
	pads[1].held = 1;
	CHECK(pad_on(0) == 1 && pad_on(1) == 0);
	pads[1].held = 0;
	CHECK(pad_on(0) == 0 && pad_on(1) == 1);

	/* a second pad is player one's, and player two's stays, whichever leaves */
	seat(2, 1, 2, 0);
	CHECK(pad_on(0) == 2 && pad_on(1) == 1);
	seat(2, 0, 2, 0);
	CHECK(pad_on(0) == 2 && pad_on(1) == 0);
	seat(1, 1, 0, 0);
	CHECK(pad_on(0) == 0 && pad_on(1) == 1);

	/* the game over: one player's pad is player one's again */
	split_players = 0;
	CHECK(pad_on(0) == 1 && pad_on(1) == 0);
	seat(0, 0, 0, 0);
	CHECK(pad_on(0) == 0 && pad_on(1) == 0);
	return failures != 0;
}
'''


def test_a_gamepad_stays_on_its_players_port() -> None:
    if not cc.available():
        raise SkipTest("A C compiler is required for the gamepad port probe")
    source = HARNESS
    for name in ("sdl_gamepads", "gamepad_idle", "port_gamepad"):
        source = source.replace(f"__{name.upper()}__", probe_source.function(SOURCE, name))
    with tempfile.TemporaryDirectory(prefix="gamepad-ports-") as temporary:
        path = Path(temporary) / "gamepad_ports.c"
        executable = Path(temporary) / "gamepad_ports"
        path.write_text(source)
        cc.build([path], output=executable, options=["-O1"], port_stubs=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    test_a_gamepad_stays_on_its_players_port()
