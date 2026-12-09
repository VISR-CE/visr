/* debug.test_input "zoom:" (test_input_zoom.h): the swaps', clicks', lights' and unclicks' presses come at the polls the
script always used, with or without <turn>, and <turn> swings the right stick left, rests, swings it right and rests, over
and over, only once the presses are done. */
#include "../../linux/include/test_input_zoom.h"
#include <assert.h>
#include <stdio.h>

/* the script as it read before it moved into the header: the presses this probe holds the header to */
static enum test_input_zoom_press reference(struct test_input_zoom const *z, unsigned long poll)
{
	long since = (long)poll - z->start;
	long swaps_end = z->swaps * 90;
	long clicks_end = swaps_end + z->clicks * 24;
	long lights_end = clicks_end + z->lights * 24;

	if (since < 0)
		return TEST_ZOOM_NONE;
	if (since < swaps_end)
		return since % 90 < 4 ? TEST_ZOOM_SWAP : TEST_ZOOM_NONE;
	if (since - swaps_end < z->clicks * 24)
		return (since - swaps_end) % 24 < 4 ? TEST_ZOOM_CLICK : TEST_ZOOM_NONE;
	if (since - clicks_end < z->lights * 24)
		return (since - clicks_end) % 24 < 4 ? TEST_ZOOM_LIGHT : TEST_ZOOM_NONE;
	if (since - lights_end < z->unclicks * 24)
		return (since - lights_end) % 24 < 4 ? TEST_ZOOM_CLICK : TEST_ZOOM_NONE;
	return TEST_ZOOM_NONE;
}

static void check_presses(char const *setting)
{
	struct test_input_zoom z;
	short stick;

	test_input_zoom_parse(&z, setting);
	for (unsigned long poll = 0; poll < 5000; poll++)
		assert(test_input_zoom_poll(&z, poll, &stick) == reference(&z, poll));
}

int main(void)
{
	struct test_input_zoom z;
	short stick;
	long done;

	/* fields left out are zero */
	test_input_zoom_parse(&z, "100,1,2");
	assert(z.start == 100 && z.swaps == 1 && z.clicks == 2 && z.lights == 0 && z.unclicks == 0 && z.turn == 0);
	test_input_zoom_parse(&z, "garbage");
	assert(z.start == 0 && z.swaps == 0 && z.clicks == 0 && z.turn == 0);

	check_presses("100,1,2");
	check_presses("50,2,2,1,1");
	check_presses("50,2,2,1,1,1");
	check_presses("0,0,3,0,0,1");

	/* without <turn> the stick never moves */
	test_input_zoom_parse(&z, "50,2,2,1,1");
	for (unsigned long poll = 0; poll < 5000; poll++)
	{
		test_input_zoom_poll(&z, poll, &stick);
		assert(stick == 0);
	}

	/* with <turn>: still through the presses, then left, rest, right, rest from the poll the last unclick's step ends */
	test_input_zoom_parse(&z, "50,2,2,1,1,1");
	done = 50 + 2 * ZOOM_SWAP_POLLS + (2 + 1 + 1) * ZOOM_STEP_POLLS;
	for (long poll = 0; poll < done; poll++)
	{
		test_input_zoom_poll(&z, (unsigned long)poll, &stick);
		assert(stick == 0);
	}
	for (long cycle = 0; cycle < 3; cycle++)
	{
		long base = done + cycle * 2 * (ZOOM_TURN_POLLS + ZOOM_REST_POLLS);

		for (long at = 0; at < 2 * (ZOOM_TURN_POLLS + ZOOM_REST_POLLS); at++)
		{
			short want = at < ZOOM_TURN_POLLS ? -ZOOM_TURN_STICK
				: at < ZOOM_TURN_POLLS + ZOOM_REST_POLLS ? 0
				: at < 2 * ZOOM_TURN_POLLS + ZOOM_REST_POLLS ? ZOOM_TURN_STICK : 0;

			assert(test_input_zoom_poll(&z, (unsigned long)(base + at), &stick) == TEST_ZOOM_NONE);
			assert(stick == want);
		}
	}
	puts("test_input_zoom: ok");
	return 0;
}
