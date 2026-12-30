/*
PAD_NEUTRAL.H

A controller the game does not hear for a while: released while it is held
back, and afterward each control stays released until the player has let go of
it once, so nothing held through the change acts when it ends.
*/

#ifndef PAD_NEUTRAL_H
#define PAD_NEUTRAL_H

#include <string.h>

enum { PAD_NEUTRAL_ANALOG = 8, PAD_NEUTRAL_STICK = 7849, PAD_NEUTRAL_PRESS = 32 };

struct pad_neutral
{
	unsigned short buttons;          /* waiting to be let go, a bit a button */
	unsigned char analog, sticks;    /* a bit a button, a bit a stick */
};

static void pad_neutral_stick(short *x, short *y, struct pad_neutral *neutral, unsigned char bit)
{
	if (*x > -PAD_NEUTRAL_STICK && *x < PAD_NEUTRAL_STICK && *y > -PAD_NEUTRAL_STICK && *y < PAD_NEUTRAL_STICK)
		neutral->sticks &= (unsigned char)~bit;
	else if (neutral->sticks & bit)
		*x = *y = 0;
}

/* each poll of one controller; hold: the game must not hear it now */
static void pad_neutral_filter(struct pad_neutral *neutral, int hold, XINPUT_GAMEPAD *pad)
{
	int index;

	if (hold)
	{
		neutral->buttons = 0xffff;
		neutral->analog = 0xff;
		neutral->sticks = 3;
		memset(pad, 0, sizeof(*pad));
		return;
	}
	if (!neutral->buttons && !neutral->analog && !neutral->sticks)
		return;
	neutral->buttons &= (unsigned short)pad->wButtons;
	pad->wButtons &= (unsigned short)~neutral->buttons;
	for (index = 0; index < PAD_NEUTRAL_ANALOG; index++)
	{
		if (pad->bAnalogButtons[index] < PAD_NEUTRAL_PRESS)
			neutral->analog &= (unsigned char)~(1 << index);
		else if (neutral->analog >> index & 1)
			pad->bAnalogButtons[index] = 0;
	}
	pad_neutral_stick(&pad->sThumbLX, &pad->sThumbLY, neutral, 1);
	pad_neutral_stick(&pad->sThumbRX, &pad->sThumbRY, neutral, 2);
}

#endif
