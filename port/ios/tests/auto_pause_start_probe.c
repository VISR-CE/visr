/* The host's Start for a player taken away from the game (host_auto_pause.c), as Apple TV, Vision Pro and the Mac
   press it: one press per pause whatever reports the event and however often, none where Start would not pause, and
   the press waits for the game to read it. */
#include "host_auto_pause.h"
#include <assert.h>

/* fake: the platform's Start for player one, as host_tv.m and the Mac define it */
int host_ios_touch_pause(void) { return host_auto_pause_press(); }

/* one game frame: input is polled, the game reads player one's pad, and the frame reports what Start would do next */
static int frame(int allow_pause)
{
	int start;

	host_auto_pause_input_frame();
	host_auto_pause_start_does(allow_pause);
	start = host_auto_pause_start();
	host_lifecycle_pause_frame(allow_pause);
	return start;
}

static void settle(int allow_pause)
{
	for (int count = 0; count <= HOST_AUTO_PAUSE_SETTLE_FRAMES; count++)
		assert(!frame(allow_pause));
}

int main(void)
{
	int presses = 0;

	/* no frame yet, then a menu, a loading screen or a cutscene: nothing to pause, and no press left waiting */
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(0));
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(0));

	/* a network game offers its menu only: a caller that needs the game to stop does not press */
	assert(!frame(HOST_AUTO_PAUSE_MENU));
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(HOST_AUTO_PAUSE_MENU));

	/* the player leaves a network game: no press then, and none from the frames that run while away */
	assert(!host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP));
	assert(!frame(HOST_AUTO_PAUSE_MENU));
	assert(!frame(HOST_AUTO_PAUSE_MENU));
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	assert(!frame(HOST_AUTO_PAUSE_MENU));

	/* a local game: the app resigns, then is hidden, then its window is covered, all for one event */
	assert(!frame(HOST_AUTO_PAUSE_STOPS));
	assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	/* Start is down for one read and up at the next, so the game sees one press */
	presses += frame(HOST_AUTO_PAUSE_STOPS) != 0;
	assert(presses == 1);
	assert(!frame(0));
	/* the pause menu is up while the player is away: later events add nothing */
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	settle(0);

	/* the player closes the menu and plays on: nothing reopens it */
	settle(HOST_AUTO_PAUSE_STOPS);

	/* taken away again with no frames drawn (the headset is off): the request repeats while it lasts, the press
	   waits, and the game reads it once on the way back */
	assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	for (int recheck = 0; recheck < 100; recheck++)
		assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	host_auto_pause_input_frame();
	host_auto_pause_input_frame();
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(0));
	settle(0);

	/* a replay owns the input: the host does not press into it */
	settle(HOST_AUTO_PAUSE_STOPS);
	host_auto_pause_replay(1);
	assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	settle(HOST_AUTO_PAUSE_STOPS);
	host_auto_pause_replay(0);
	assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
	assert(frame(HOST_AUTO_PAUSE_STOPS));

	/* sent away during a load, where frames go on and nothing can pause: the request is kept, the first frame that
	   could pause presses, and the game reads that press once */
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	assert(!host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP));
	settle(0);
	assert(!frame(HOST_AUTO_PAUSE_STOPS));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(0));
	settle(0);
	/* still away when the player's menu closes (a controller did it): not reopened */
	settle(HOST_AUTO_PAUSE_STOPS);
	/* back before the load ends: a player who has returned is never paused */
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(0);
	assert(!host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP));
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(HOST_AUTO_PAUSE_STOPS);

	/* granted, but when the game reads its pad Start would no longer stop the game (a menu opened, a load began):
	   the press is dropped unread, and the player who is still away is asked again by the first frame that allows it */
	assert(host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP));
	assert(!frame(0));
	assert(!frame(HOST_AUTO_PAUSE_MENU));
	assert(!frame(HOST_AUTO_PAUSE_STOPS));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	assert(!frame(0));
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(HOST_AUTO_PAUSE_STOPS);
	/* dropped, and the player is back before a frame could ask again: no pause */
	assert(host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP));
	assert(!frame(0));
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(HOST_AUTO_PAUSE_STOPS);
	/* a press the gate did not grant (the player's own) is read whatever Start would do */
	assert(host_auto_pause_press());
	assert(frame(0));
	assert(!frame(0));
	settle(HOST_AUTO_PAUSE_STOPS);

	/* Vision Pro puts its window away to open VR, and the scene that closes with it says it is inactive. That is
	   not the player leaving, in either order: put away first (the scene's news is then ignored) ... */
	assert(!host_lifecycle_scene_inactive(1));
	assert(!host_lifecycle_scene_inactive(1));
	settle(HOST_AUTO_PAUSE_STOPS);
	/* ... or the scene's news first, in the menu the game was started from: the refusal kept for a player who
	   is away is dropped when the window is put away, so the first frame of the game does not pause */
	assert(!frame(0));
	assert(!host_lifecycle_scene_inactive(0));
	assert(!frame(0));
	assert(!host_lifecycle_scene_inactive(1));
	settle(HOST_AUTO_PAUSE_STOPS);
	/* ... or the scene's news first in the middle of play, where its press is granted at once: it is taken back
	   before the game reads it, and the gate is open for the next absence */
	assert(host_lifecycle_scene_inactive(0));
	assert(!host_lifecycle_scene_inactive(1));
	assert(!frame(HOST_AUTO_PAUSE_STOPS));
	assert(host_lifecycle_scene_inactive(0));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(HOST_AUTO_PAUSE_STOPS);
	/* the press of a headset that is off stays, and so does one nothing granted (the player's own) */
	assert(host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_LAYER));
	assert(!host_lifecycle_scene_inactive(1));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_LAYER);
	settle(HOST_AUTO_PAUSE_STOPS);
	assert(host_auto_pause_press());
	assert(!host_lifecycle_scene_inactive(1));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	settle(HOST_AUTO_PAUSE_STOPS);
	/* a scene that goes inactive with its window still up is the player leaving, as before */
	assert(host_lifecycle_scene_inactive(0));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	settle(0);
	host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
	settle(HOST_AUTO_PAUSE_STOPS);

	/* The Mac: out of sight is away whatever else is true; in view and in front is not; in view behind another
	   app is away unless a controller could still play it, which needs input delivered in the background. */
	for (int bits = 0; bits < 32; bits++)
		for (int pads = 0; pads < 3; pads++)
			for (int background = 0; background < 2; background++) {
				int active = bits & 1, hidden = bits >> 1 & 1, miniaturized = bits >> 2 & 1, asleep = (bits >> 3 & 1) * (1 + pads % 2);
				unsigned long seen = bits & 16 ? HOST_AUTO_PAUSE_MAC_SEEN | 1 : 1; /* other bits say nothing */
				int unseen = hidden || miniaturized || asleep || !(seen & HOST_AUTO_PAUSE_MAC_SEEN);
				assert(host_auto_pause_mac_away(active, hidden, miniaturized, seen, asleep, pads, background) ==
					(unseen || (!active && !(pads && background))));
			}
	return 0;
}
