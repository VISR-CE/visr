/* The pause for a player taken away from a game (host_auto_pause.h): one Start press per pause, whatever asks. */
#include "host_auto_pause.h"
#include <assert.h>
#include <stdio.h>

/* A player who is away keeps a refused request until a frame grants it or they are back. */
static void away(void)
{
	struct host_auto_pause pause = { 0 };
	int frame;

	/* sent away during a load: nothing to pause yet, and nothing is forgotten */
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	assert(!host_auto_pause_frame(&pause, 0));
	/* a game that goes on under its menu is not what this absence asked for */
	assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_MENU));
	/* the first frame Start stops the game: the press, once */
	assert(host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	/* the menu is up, then closed while still away (a controller reaches the game): not reopened */
	assert(!host_auto_pause_frame(&pause, 0));
	for (frame = 0; frame < HOST_AUTO_PAUSE_SETTLE_FRAMES + 2; frame++)
		assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	/* the same absence told again (the scene resigns twice on some paths): still nothing */
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	/* back, and away again in play: paused at once, by the request itself */
	host_auto_pause_back(&pause, HOST_AUTO_PAUSE_AWAY_APP);
	assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	assert(host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	host_auto_pause_back(&pause, HOST_AUTO_PAUSE_AWAY_APP);

	/* away during a cutscene and back before it ends: a player who is back is never paused */
	pause = (struct host_auto_pause){ 0 };
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	assert(!host_auto_pause_frame(&pause, 0));
	host_auto_pause_back(&pause, HOST_AUTO_PAUSE_AWAY_APP);
	for (frame = 0; frame < 4; frame++)
		assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));

	/* two causes at once: back from one is not back */
	pause = (struct host_auto_pause){ 0 };
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_LAYER, HOST_AUTO_PAUSE_STOPS));
	host_auto_pause_back(&pause, HOST_AUTO_PAUSE_AWAY_APP);
	assert(host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	/* and one press serves both: the second cause leaving and coming does not press again */
	host_auto_pause_frame(&pause, 0);
	for (frame = 0; frame < HOST_AUTO_PAUSE_SETTLE_FRAMES + 2; frame++)
		assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
	host_auto_pause_back(&pause, HOST_AUTO_PAUSE_AWAY_LAYER);
	assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));

	/* a network game is never paused for an absence, however long it lasts */
	pause = (struct host_auto_pause){ 0 };
	host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_MENU);
	assert(!host_auto_pause_away(&pause, HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS));
	for (frame = 0; frame < 8; frame++)
		assert(!host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_MENU));
	/* a one-time request made meanwhile (the game's display went) takes nothing from the absence */
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	host_auto_pause_frame(&pause, 0);
	assert(host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS) || host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS));
}

int main(void)
{
	struct host_auto_pause pause = { 0 };
	int frame;

	/* nothing has been drawn: no game to pause */
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* a menu, a cutscene, a game already paused: Start would do something else */
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* a game in play: the scene resigns and Start is pressed */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* the display the game was on goes with the same event: a second Start would close the menu again */
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* held in the background (no frames), the scene resigns again on the way back: still one press */
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* the game takes the press a frame or two later; until it has, its answer is still "in play" */
	host_auto_pause_frame(&pause, 1);
	host_auto_pause_frame(&pause, 1);
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* the pause menu is up */
	host_auto_pause_frame(&pause, 0);
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* the player resumes, and is taken away again */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* a press the game never took (it was dropped) does not stop the next one for good */
	for (frame = 0; frame < HOST_AUTO_PAUSE_SETTLE_FRAMES - 1; frame++) {
		host_auto_pause_frame(&pause, 1);
		assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	}
	host_auto_pause_frame(&pause, 1);
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU)); /* the last settling frame says nothing about play */
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* play ended while the press was pending, and a new game began */
	host_auto_pause_frame(&pause, 0);
	host_auto_pause_frame(&pause, 1);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	/* a caller that needs the game stopped leaves a game that goes on under its menu alone, and
	   takes nothing from a caller that only needs the menu */
	host_auto_pause_frame(&pause, 0);
	host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_MENU);
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_STOPS));
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	host_auto_pause_frame(&pause, 0);
	host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_STOPS));
	assert(!host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	host_auto_pause_frame(&pause, 0);
	host_auto_pause_frame(&pause, HOST_AUTO_PAUSE_STOPS);
	assert(host_auto_pause_request(&pause, HOST_AUTO_PAUSE_MENU));
	away();
	puts("auto pause probe: ok");
	return 0;
}
