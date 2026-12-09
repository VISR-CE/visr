/* debug.test_input "zoom:<start>,<swaps>,<clicks>[,<lights>[,<unclicks>[,<turn>]]]": the script's decision for one poll,
counted from poll <start>. The caller (xinput_sdl.c) turns it into the pad's buttons and right stick; the script is here so a
probe can check its timing without a game. */
#ifndef TEST_INPUT_ZOOM_H
#define TEST_INPUT_ZOOM_H

#include <stdio.h>

/* a press lasts ZOOM_PRESS_POLLS polls and the next waits ZOOM_GAP_POLLS after it; a weapon swap's animation is given
ZOOM_SWAP_POLLS before the next press */
#define ZOOM_PRESS_POLLS 4
#define ZOOM_GAP_POLLS 20
#define ZOOM_STEP_POLLS (ZOOM_PRESS_POLLS + ZOOM_GAP_POLLS)
#define ZOOM_SWAP_POLLS 90

/* with <turn>: each swing of the right stick, the rest after it, and how far the stick is pushed */
#define ZOOM_TURN_POLLS 90
#define ZOOM_REST_POLLS 60
#define ZOOM_TURN_STICK 16000

struct test_input_zoom
{
	long start, swaps, clicks, lights, unclicks, turn;
};

enum test_input_zoom_press
{
	TEST_ZOOM_NONE,
	TEST_ZOOM_SWAP,   /* Y: the next weapon */
	TEST_ZOOM_CLICK,  /* the right stick's click: a zoom level, or out of the zoom past the last */
	TEST_ZOOM_LIGHT,  /* White: the flashlight (zoomed: the sniper's night vision) */
};

/* reads the setting's text after "zoom:"; fields left out are zero, and fewer than three leave the whole script zero */
static inline void test_input_zoom_parse(struct test_input_zoom *zoom, char const *text)
{
	int fields = sscanf(text, "%ld,%ld,%ld,%ld,%ld,%ld", &zoom->start, &zoom->swaps, &zoom->clicks, &zoom->lights,
		&zoom->unclicks, &zoom->turn);

	if (fields < 3)
		zoom->start = zoom->swaps = zoom->clicks = 0;
	if (fields < 4)
		zoom->lights = 0;
	if (fields < 5)
		zoom->unclicks = 0;
	if (fields < 6)
		zoom->turn = 0;
}

/* poll number <poll> (from 0): the swaps' presses, then the clicks', then the lights', then the unclicks'; after them the
pad holds still, or with a nonzero <turn> swings the right stick left, rests, swings it right, rests, over and over. Sets
*stick_x to the right stick's X (0 when still) and returns the button pressed this poll. */
static inline enum test_input_zoom_press test_input_zoom_poll(struct test_input_zoom const *zoom, unsigned long poll,
	short *stick_x)
{
	long since = (long)poll - zoom->start;
	long swaps_end = zoom->swaps * ZOOM_SWAP_POLLS;
	long clicks_end = swaps_end + zoom->clicks * ZOOM_STEP_POLLS;
	long lights_end = clicks_end + zoom->lights * ZOOM_STEP_POLLS;
	long unclicks_end = lights_end + zoom->unclicks * ZOOM_STEP_POLLS;

	*stick_x = 0;
	if (since < 0)
		return TEST_ZOOM_NONE;
	if (since < swaps_end)
		return since % ZOOM_SWAP_POLLS < ZOOM_PRESS_POLLS ? TEST_ZOOM_SWAP : TEST_ZOOM_NONE;
	if (since < clicks_end)
		return (since - swaps_end) % ZOOM_STEP_POLLS < ZOOM_PRESS_POLLS ? TEST_ZOOM_CLICK : TEST_ZOOM_NONE;
	if (since < lights_end)
		return (since - clicks_end) % ZOOM_STEP_POLLS < ZOOM_PRESS_POLLS ? TEST_ZOOM_LIGHT : TEST_ZOOM_NONE;
	if (since < unclicks_end)
		return (since - lights_end) % ZOOM_STEP_POLLS < ZOOM_PRESS_POLLS ? TEST_ZOOM_CLICK : TEST_ZOOM_NONE;
	if (zoom->turn)
	{
		long at = (since - unclicks_end) % (2 * (ZOOM_TURN_POLLS + ZOOM_REST_POLLS));

		if (at < ZOOM_TURN_POLLS)
			*stick_x = -ZOOM_TURN_STICK;
		else if (at >= ZOOM_TURN_POLLS + ZOOM_REST_POLLS && at < 2 * ZOOM_TURN_POLLS + ZOOM_REST_POLLS)
			*stick_x = ZOOM_TURN_STICK;
	}
	return TEST_ZOOM_NONE;
}

#endif
