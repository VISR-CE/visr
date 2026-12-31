/* The pause for a player taken away from a game (host_auto_pause.h): one Start press per pause, whatever asks. */
#include "host_auto_pause.h"
#include <assert.h>
#include <stdio.h>

int main(void)
{
	struct host_auto_pause pause = { 0 };
	int frame;

	/* nothing has been drawn: no game to pause */
	assert(!host_auto_pause_request(&pause));
	/* a menu, a cutscene, a game already paused: Start would do something else */
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_request(&pause));
	/* a game in play: the scene resigns and Start is pressed */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause));
	/* the display the game was on goes with the same event: a second Start would close the menu again */
	assert(!host_auto_pause_request(&pause));
	/* held in the background (no frames), the scene resigns again on the way back: still one press */
	assert(!host_auto_pause_request(&pause));
	/* the game takes the press a frame or two later; until it has, its answer is still "in play" */
	host_auto_pause_frame(&pause, 1);
	host_auto_pause_frame(&pause, 1);
	assert(!host_auto_pause_request(&pause));
	/* the pause menu is up */
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_request(&pause));
	/* the player resumes, and is taken away again */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause));
	/* a press the game never took (it was dropped) does not stop the next one for good */
	for (frame = 0; frame < HOST_AUTO_PAUSE_SETTLE_FRAMES - 1; frame++) {
		host_auto_pause_frame(&pause, 1);
		assert(!host_auto_pause_request(&pause));
	}
	host_auto_pause_frame(&pause, 1);
	assert(!host_auto_pause_request(&pause)); /* the last settling frame says nothing about play */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause));
	/* play ended while the press was pending, and a new game began */
	host_auto_pause_frame(&pause, 0);
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause));
	puts("auto pause probe: ok");
	return 0;
}
