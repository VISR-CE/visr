/* The player taken away from a Mac game, and back: every piece of news asks one question of the present state
   (host_auto_pause_mac_away), so no event carries a meaning of its own and an event that undoes another needs
   no pairing. The answer goes to the gate as "away" or "back" (host_auto_pause.h); a local game pauses once per
   absence, at the first frame that can. No window or app is touched here: the reader supplies the state, and
   tools/test_macos_pause.py posts the notifications at this file as built. */
#import <AppKit/AppKit.h>

#include "host_auto_pause.h"
#include "host_macos_pause.h"

_Static_assert(HOST_AUTO_PAUSE_MAC_SEEN == NSWindowOcclusionStateVisible, "the policy reads AppKit's bit");

/* asleep, which neither the app nor the window reports: it lasts from the news of sleep to the news of waking */
enum { asleep_screens = 1, asleep_system = 2 };

static host_macos_pause_reader state_reader;
static int asleep;

static void recheck(void) {
    struct host_macos_pause_state state = {0};
    state_reader(&state);
    if (state.window && host_auto_pause_mac_away(state.active, state.hidden, state.miniaturized, state.occlusion,
            asleep, state.pads, state.background_input))
        host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP, HOST_AUTO_PAUSE_STOPS);
    else
        host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
}

void host_macos_pause_watch(host_macos_pause_reader reader) {
    static NSMutableArray *observers;
    if (observers) return;
    observers = [NSMutableArray array];
    state_reader = reader;
    NSNotificationCenter *app = NSNotificationCenter.defaultCenter, *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    void (^watch)(NSNotificationCenter *, NSNotificationName, int, int) =
        ^(NSNotificationCenter *center, NSNotificationName name, int sleeps, int wakes) {
            [observers addObject:[center addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
                usingBlock:^(NSNotification *note) {
                    (void)note;
                    asleep = (asleep | sleeps) & ~wakes;
                    recheck();
                }]];
        };
    watch(app, NSApplicationDidResignActiveNotification, 0, 0);
    watch(app, NSApplicationDidBecomeActiveNotification, 0, 0);
    watch(app, NSApplicationDidHideNotification, 0, 0);
    watch(app, NSApplicationDidUnhideNotification, 0, 0);
    watch(app, NSWindowDidMiniaturizeNotification, 0, 0);
    watch(app, NSWindowDidDeminiaturizeNotification, 0, 0);
    watch(app, NSWindowDidChangeOcclusionStateNotification, 0, 0);
    watch(workspace, NSWorkspaceScreensDidSleepNotification, asleep_screens, 0);
    watch(workspace, NSWorkspaceScreensDidWakeNotification, 0, asleep_screens);
    watch(workspace, NSWorkspaceWillSleepNotification, asleep_system, 0);
    watch(workspace, NSWorkspaceDidWakeNotification, 0, asleep_system);
}
