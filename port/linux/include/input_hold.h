/* A press a screen took stays out of the player's controls until it is let go of.

One latch for every input that can both act in a screen and be a game control: a gamepad's buttons, the keyboard's
keys and the mouse's buttons. Each input is a row of bytes, nonzero while down (a gamepad's tick counts, a key's flag).
input_hold_apply is called once a poll with whether a screen holds the input:

- a press that happens while the screen is up is latched when the screen goes away, so the press that picks RESUME
  or closes a dialog is not also jump, melee or fire;
- what was already down when the screen came up is not latched: it is held out while the screen is up (a key that
  opened it must not also act in it) and goes back to the controls the moment the screen is gone, as the stick does,
  so a held trigger, crouch or movement key does not stop for a dialog;
- a latched or held-out input reads as up until it is let go of, by the same test the controls use (the caller
  passes bytes already thresholded, so an analog trigger resting at 1-3 is up once the controls say it is).
Inputs pressed while the screen is up are not touched here: the screen reads them (the keys drive the menus).

input_hold_under is the same latch for a screen that lies under another one (the scores after a game under a dialog).
Nothing under a screen goes back to it: every input down while it was covered, before the cover or since, stays out
until it is let go of, because there one held button is a whole choice, not a movement to go on with. A cover that comes
and goes between two polls is noted with input_hold_note_cover.

Plain C with no game types, so a probe can run it. */
#ifndef GAMEPAD_LATCH_H
#define GAMEPAD_LATCH_H

#define INPUT_HOLD_MAX 512

struct input_hold
{
	int screen_up;
	unsigned char entry[INPUT_HOLD_MAX];   /* down when the screen came up and not let go of since */
	unsigned char latched[INPUT_HOLD_MAX]; /* pressed under the screen and not let go of since */
};

/* the inputs that are up are free again, and the held ones read as up */
static inline void input_hold_filter(
	struct input_hold *hold,
	unsigned char *down,
	int count)
{
	int index;

	for (index = 0; index < count; index++)
	{
		if (!down[index])
		{
			hold->entry[index] = 0;
			hold->latched[index] = 0;
		}
		else if (hold->entry[index] || hold->latched[index])
		{
			down[index] = 0;
		}
	}
}

static inline void input_hold_apply(
	struct input_hold *hold,
	unsigned char *down,
	int count,
	int screen_up)
{
	int index;

	screen_up = screen_up != 0;
	if (hold->screen_up != screen_up)
	{
		for (index = 0; index < count; index++)
		{
			if (screen_up)
			{
				hold->entry[index] = down[index] != 0;
			}
			else
			{
				if (down[index] && !hold->entry[index])
					hold->latched[index] = 1;
				hold->entry[index] = 0;
			}
		}
		hold->screen_up = screen_up;
	}
	input_hold_filter(hold, down, count);
}

static inline void input_hold_note_cover(
	struct input_hold *hold)
{
	hold->screen_up = 1;
}

static inline void input_hold_under(
	struct input_hold *hold,
	unsigned char *down,
	int count,
	int covered)
{
	int index;

	/* (covered at the last poll or since counts too: the press that took the cover away is down now) */
	if (covered || hold->screen_up)
	{
		for (index = 0; index < count; index++)
			hold->latched[index] = down[index] != 0;
	}
	hold->screen_up = covered != 0;
	input_hold_filter(hold, down, count);
}

#endif
