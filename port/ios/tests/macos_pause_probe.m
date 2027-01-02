/* The Mac's pause observers as built (port/macos/host_macos_pause.m), with the real gate behind them: each piece of
   news is posted on the center AppKit posts it on, and what counts is whether the game reads a Start. */
#import <AppKit/AppKit.h>
#include "host_auto_pause.h"
#include "host_macos_pause.h"
#include <assert.h>

/* fake: the Mac's Start for player one, as host_macos_services.m defines it */
int host_ios_touch_pause(void) { return host_auto_pause_press(); }

static struct host_macos_pause_state now;
static int window, reads;

static void read_state(struct host_macos_pause_state *state) { reads++; *state = now; }

/* one game frame: 1 if the game read a Start */
static int frame(int allow_pause)
{
	int start;

	host_auto_pause_input_frame();
	host_auto_pause_start_does(allow_pause);
	start = host_auto_pause_start();
	host_lifecycle_pause_frame(allow_pause);
	return start;
}

static void play(void)
{
	for (int count = 0; count <= HOST_AUTO_PAUSE_SETTLE_FRAMES; count++)
		assert(!frame(HOST_AUTO_PAUSE_STOPS));
}

/* the news goes out and the main queue runs; 1 if the observers looked at the state because of it */
static int post(NSNotificationCenter *center, NSNotificationName name)
{
	int before = reads;

	[center postNotificationName:name object:nil];
	for (int turn = 0; turn < 20 && reads == before; turn++)
		[NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.005]];
	return reads != before;
}

/* the game pauses at this news, once, and plays on after the news that undoes it */
static void pauses(NSNotificationCenter *center, NSNotificationName away, NSNotificationName back,
	struct host_macos_pause_state while_away)
{
	struct host_macos_pause_state before = now;
	NSNotificationCenter *other = center == NSNotificationCenter.defaultCenter
		? NSWorkspace.sharedWorkspace.notificationCenter : NSNotificationCenter.defaultCenter;

	play();
	now = while_away;
	assert(!post(other, away)); /* nobody listens on the other center */
	assert(!frame(HOST_AUTO_PAUSE_STOPS));
	assert(post(center, away));
	assert(frame(HOST_AUTO_PAUSE_STOPS));
	for (int count = 0; count < 4; count++)
		assert(!frame(0)); /* paused */
	assert(post(center, away)); /* told again: the same absence */
	play();
	now = before;
	assert(!post(other, back));
	assert(post(center, back));
	play();
}

int main(void)
{
	@autoreleasepool {
		NSNotificationCenter *app = NSNotificationCenter.defaultCenter;
		NSNotificationCenter *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
		struct host_macos_pause_state front = { &window, 1, 0, 0, HOST_AUTO_PAUSE_MAC_SEEN, 0, 0 }, away;

		now = front;
		host_macos_pause_watch(read_state);
		host_macos_pause_watch(read_state); /* installing twice still listens once */
		assert(post(app, NSApplicationDidBecomeActiveNotification) && reads == 1);

		away = front, away.active = 0;
		pauses(app, NSApplicationDidResignActiveNotification, NSApplicationDidBecomeActiveNotification, away);
		away = front, away.hidden = 1;
		pauses(app, NSApplicationDidHideNotification, NSApplicationDidUnhideNotification, away);
		away = front, away.miniaturized = 1;
		pauses(app, NSWindowDidMiniaturizeNotification, NSWindowDidDeminiaturizeNotification, away);
		away = front, away.occlusion = 1; /* a bit that says nothing of being in view */
		pauses(app, NSWindowDidChangeOcclusionStateNotification, NSWindowDidChangeOcclusionStateNotification, away);
		/* asleep is known only from the news: the window and the app report nothing different */
		pauses(workspace, NSWorkspaceScreensDidSleepNotification, NSWorkspaceScreensDidWakeNotification, front);
		pauses(workspace, NSWorkspaceWillSleepNotification, NSWorkspaceDidWakeNotification, front);

		/* both asleep: waking one of them is not being back */
		play();
		assert(post(workspace, NSWorkspaceScreensDidSleepNotification) && frame(HOST_AUTO_PAUSE_STOPS));
		assert(post(workspace, NSWorkspaceWillSleepNotification));
		assert(post(workspace, NSWorkspaceScreensDidWakeNotification));
		play(); /* the same absence: no second pause */
		assert(post(workspace, NSWorkspaceDidWakeNotification));
		play();

		/* news that changes nothing: occlusion while still in view, another app in front while a controller could
		   still play, and a game with no window yet */
		assert(post(app, NSWindowDidChangeOcclusionStateNotification));
		play();
		now = front, now.active = 0, now.pads = 1, now.background_input = 1;
		assert(post(app, NSApplicationDidResignActiveNotification));
		play();
		now.background_input = 0; /* today: the controller is not heard in the background */
		assert(post(app, NSApplicationDidResignActiveNotification) && frame(HOST_AUTO_PAUSE_STOPS));
		now = front;
		assert(post(app, NSApplicationDidBecomeActiveNotification));
		play();
		now = front, now.active = 0, now.window = NULL;
		assert(post(app, NSApplicationDidResignActiveNotification));
		play();
		now = front;
		assert(post(app, NSApplicationDidBecomeActiveNotification));

		/* away during a load or a cutscene: the pause waits for the first frame that can take it */
		play();
		assert(!frame(0));
		now.active = 0;
		assert(post(app, NSApplicationDidResignActiveNotification));
		for (int count = 0; count < 8; count++)
			assert(!frame(0));
		assert(!frame(HOST_AUTO_PAUSE_STOPS)); /* the frame that reports play asks */
		assert(frame(HOST_AUTO_PAUSE_STOPS));
		assert(!frame(0));
		now = front;
		assert(post(app, NSApplicationDidBecomeActiveNotification));

		/* the same, but the player is back before the load ends: nothing pauses */
		play();
		assert(!frame(0));
		now.active = 0;
		assert(post(app, NSApplicationDidResignActiveNotification));
		assert(!frame(0));
		now = front;
		assert(post(app, NSApplicationDidBecomeActiveNotification));
		play();

		/* a network game never pauses for it, however long the player is away */
		for (int count = 0; count <= HOST_AUTO_PAUSE_SETTLE_FRAMES; count++)
			assert(!frame(HOST_AUTO_PAUSE_MENU));
		now.active = 0;
		assert(post(app, NSApplicationDidResignActiveNotification));
		for (int count = 0; count < 8; count++)
			assert(!frame(HOST_AUTO_PAUSE_MENU));
	}
	return 0;
}
