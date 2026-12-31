/* A press a screen took stays out of the player's controls until let go of (port/linux/include/input_hold.h).
The rows are the game's own: the pad's buttons (input.h) and the keyboard's actions (halo_keyboard.h). Each poll is
played as the main loop plays it: input_hold_apply is given the poll's bytes and whether a screen holds the input,
and what it leaves is what the controls see. */
#include <assert.h>
#include <string.h>
/* (input.h takes the game's scalar types; the rest of cseries is not needed for its enums) */
typedef unsigned char byte;
typedef unsigned short word;
typedef unsigned long dword;
typedef int boolean;
typedef short int16;
#include "input/input.h"
#include "halo_keyboard.h"
#include "../../linux/include/input_hold.h"

#define A _gamepad_analog_button_a
#define B _gamepad_analog_button_b
#define RIGHT_TRIGGER _gamepad_analog_button_right_trigger
#define START _gamepad_binary_button_start
#define ROWS NUMBER_OF_GAMEPAD_BUTTONS

struct poll { unsigned char down[INPUT_HOLD_MAX]; };

static struct poll with(int first, int second)
{
	struct poll p;

	memset(&p, 0, sizeof(p));
	if (first >= 0) p.down[first] = 1;
	if (second >= 0) p.down[second] = 1;
	return p;
}

/* what the controls see for one poll; the screen is up as given. latching 0 is the control: no latch at all */
static struct poll see(struct input_hold *hold, struct poll raw, int rows, int screen_up, int latching)
{
	if (latching)
		input_hold_apply(hold, raw.down, rows, screen_up);
	return raw;
}

/* B closes the pause menu: the poll the screen is up and the polls it is gone but B is still down */
static int melee_polls(int latching)
{
	struct input_hold hold;
	int melee = 0, poll;

	memset(&hold, 0, sizeof(hold));
	/* (the screen reads the pad while it is up: the polls under it count nothing) */
	see(&hold, with(-1, -1), ROWS, 1, latching);
	see(&hold, with(B, -1), ROWS, 1, latching); /* B pressed under the menu: it closes */
	for (poll = 0; poll < 6; poll++)
		melee += see(&hold, with(B, -1), ROWS, 0, latching).down[B];
	return melee;
}

int main(void)
{
	struct input_hold hold, other;
	struct poll seen;
	int poll;

	assert(NUMBER_OF_GAMEPAD_BUTTONS <= INPUT_HOLD_MAX && NUMBER_OF_HALO_KEYBOARD_ACTIONS <= INPUT_HOLD_MAX);

	/* the bug and its control: with no latch every poll B stays down reaches melee, with it none does */
	assert(melee_polls(0) == 6);
	assert(melee_polls(1) == 0);

	/* let go and pressed again: the player's press counts */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(-1, -1), ROWS, 1, 1);
	see(&hold, with(B, -1), ROWS, 1, 1);
	see(&hold, with(B, -1), ROWS, 0, 1);
	assert(!see(&hold, with(B, -1), ROWS, 0, 1).down[B]);
	see(&hold, with(-1, -1), ROWS, 0, 1);
	assert(see(&hold, with(B, -1), ROWS, 0, 1).down[B]);

	/* only the press under the screen is held out: A pressed after it closed is the player's */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(-1, -1), ROWS, 1, 1);
	see(&hold, with(B, -1), ROWS, 1, 1);
	see(&hold, with(B, -1), ROWS, 0, 1);
	seen = see(&hold, with(B, A), ROWS, 0, 1);
	assert(seen.down[A] && !seen.down[B]);

	/* a trigger held through a dialog goes on at once when it closes, and is held out while the screen reads the pad */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 0, 1);
	assert(!see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 1, 1).down[RIGHT_TRIGGER]);
	assert(see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 0, 1).down[RIGHT_TRIGGER]);

	/* the button that opened the screen (Start) does not act in it, and is not a game press once it is gone */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(START, -1), ROWS, 0, 1);
	assert(!see(&hold, with(START, -1), ROWS, 1, 1).down[START]);

	/* a held trigger let go under the screen and pressed again there is a press under the screen */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 0, 1);
	see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 1, 1);
	see(&hold, with(-1, -1), ROWS, 1, 1);
	see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 1, 1);
	assert(!see(&hold, with(RIGHT_TRIGGER, -1), ROWS, 0, 1).down[RIGHT_TRIGGER]);

	/* the keyboard: Space picks RESUME and is also jump; a held movement key goes on. The rows here are the action
indices of halo_keyboard.h; the real code latches scancodes (xinput_sdl.c), the same rows of bytes to the latch */
	memset(&hold, 0, sizeof(hold));
	see(&hold, with(HALO_KEYBOARD_MOVE_FORWARD, -1), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 0, 1);
	see(&hold, with(HALO_KEYBOARD_MOVE_FORWARD, -1), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 1, 1);
	see(&hold, with(HALO_KEYBOARD_MOVE_FORWARD, HALO_KEYBOARD_JUMP), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 1, 1);
	seen = see(&hold, with(HALO_KEYBOARD_MOVE_FORWARD, HALO_KEYBOARD_JUMP), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 0, 1);
	assert(seen.down[HALO_KEYBOARD_MOVE_FORWARD] && !seen.down[HALO_KEYBOARD_JUMP]);
	seen = see(&hold, with(HALO_KEYBOARD_MOVE_FORWARD, -1), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 0, 1);
	assert(seen.down[HALO_KEYBOARD_MOVE_FORWARD]);
	assert(see(&hold, with(HALO_KEYBOARD_JUMP, -1), NUMBER_OF_HALO_KEYBOARD_ACTIONS, 0, 1).down[HALO_KEYBOARD_JUMP]);

	/* each local player has their own latch: player two's B is untouched by player one's screen */
	memset(&hold, 0, sizeof(hold));
	memset(&other, 0, sizeof(other));
	see(&hold, with(-1, -1), ROWS, 1, 1);
	see(&hold, with(B, -1), ROWS, 1, 1);
	assert(!see(&hold, with(B, -1), ROWS, 0, 1).down[B]);
	for (poll = 0; poll < 3; poll++)
		assert(see(&other, with(B, -1), ROWS, 0, 1).down[B]);

	/* a screen under another one gets nothing back: what was down before the cover and what was pressed under it both
	stay out until they are let go of, and an input pressed after it is the screen's */
	memset(&hold, 0, sizeof(hold));
	seen = with(RIGHT_TRIGGER, -1);
	input_hold_under(&hold, seen.down, ROWS, 0);
	assert(seen.down[RIGHT_TRIGGER]);
	seen = with(RIGHT_TRIGGER, A);
	input_hold_under(&hold, seen.down, ROWS, 1);
	assert(!seen.down[RIGHT_TRIGGER] && !seen.down[A]);
	for (poll = 0; poll < 3; poll++)
	{
		seen = with(RIGHT_TRIGGER, A);
		seen.down[B] = 1;
		input_hold_under(&hold, seen.down, ROWS, 0);
		/* (the first poll after the cover cannot tell B from the press that took the cover away) */
		assert(!seen.down[RIGHT_TRIGGER] && !seen.down[A] && !seen.down[B]);
	}
	seen = with(-1, -1);
	input_hold_under(&hold, seen.down, ROWS, 0);
	seen = with(A, -1);
	input_hold_under(&hold, seen.down, ROWS, 0);
	assert(seen.down[A]);

	/* a cover that came and went between two polls counts */
	memset(&hold, 0, sizeof(hold));
	input_hold_note_cover(&hold);
	seen = with(A, -1);
	input_hold_under(&hold, seen.down, ROWS, 0);
	assert(!seen.down[A]);
	return 0;
}
