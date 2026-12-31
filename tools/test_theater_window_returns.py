"""The game's window comes back when VR closes, and only then.

Bug class: an answer that arrives after the state it was asked in. Leaving VR asks for a window scene, and a controller's
chord can open VR again before that scene connects. The scene used to take the game's window anyway: the window and its
Enter VR button sat in the space, and closing it quit the game. A refused scene also quit the game while it was being
played in VR or while VR was opening, and a request nobody answered left the player with neither VR nor a window.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source  # noqa: E402

THEATER = ROOT / 'port/ios/host/host_theater.m'
HOST_MAIN = ROOT / 'port/ios/host/host_main.m'
FUNCTIONS = ('window_adopt', 'scenes_close', 'scene_is_window', 'window_scene_arrived', 'window_scene_watch', 'window_park', 'vr_open_or_opening',
             'answer_wait_tick', 'answer_wait', 'window_wait_start', 'window_request', 'window_unpark',
             'space_open_over', 'space_attached', 'space_open', 'host_theater_open_failed')
PRELUDE = r'''
#import <Foundation/Foundation.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#define HOST_LOG_INFO 0
#define HOST_LOG_WARN 1
#define HOST_LOG_FAILURE "%ld"
#define HOST_LOG_FAILURE_OF(error) (long)(error).code
#define HOST_LAUNCH_PARK 1
#define HOST_LAUNCH_OPEN 2
#define UIApplicationStateActive 0
#define UISceneWillConnectNotification @"connect"
@interface UISceneSession : NSObject
@property BOOL space;
@end
@implementation UISceneSession
@end
@class UIWindow;
@interface Space : NSObject
@property CGRect bounds;
@end
@implementation Space
@end
@interface UIScene : NSObject
@property UISceneSession *session;
@end
@implementation UIScene
@end
@interface UIWindowSceneGeometryPreferencesVision : NSObject
@property CGSize size;
@end
@implementation UIWindowSceneGeometryPreferencesVision
- (instancetype)initWithSize:(CGSize)size { self = [super init]; _size = size; return self; }
@end
@interface UIWindowScene : UIScene
@property NSArray<UIWindow *> *windows;
@property Space *coordinateSpace;
@property CGSize asked;
@end
@implementation UIWindowScene
- (void)requestGeometryUpdateWithPreferences:(UIWindowSceneGeometryPreferencesVision *)wanted
    errorHandler:(void (^)(NSError *))handler { self.asked = wanted.size; }
@end
@interface UIWindow : NSObject
@property BOOL hidden;
@property UIWindowScene *windowScene;
@property id rootViewController;
@end
@implementation UIWindow
- (void)makeKeyAndVisible { self.hidden = NO; }
@end
@interface UIApplication : NSObject
@property NSMutableSet<UIScene *> *connectedScenes;
@property int requests, applicationState;
@property (copy) void (^refused)(NSError *);
@property (class, readonly) UIApplication *sharedApplication;
@end
@implementation UIApplication
+ (UIApplication *)sharedApplication
{
	static UIApplication *app;
	if (!app) { app = [UIApplication new]; app.connectedScenes = [NSMutableSet set]; }
	return app;
}
/* the system closes the scene on a later turn */
- (void)requestSceneSessionDestruction:(UISceneSession *)session options:(id)options errorHandler:(id)handler
{
	dispatch_async(dispatch_get_main_queue(), ^{
		for (UIScene *scene in self.connectedScenes.allObjects)
			if (scene.session == session)
				[self.connectedScenes removeObject:scene];
	});
}
- (void)requestSceneSessionActivation:(id)session userActivity:(id)activity options:(id)options
    errorHandler:(void (^)(NSError *))handler { self.requests++; self.refused = handler; }
@end
#define ANSWER_TICK_SECONDS 0.1
#define WINDOW_ANSWER_TICKS 4
#define SPACE_ANSWER_TICKS 4
static _Atomic int renderer_open, space_opening, opening_enters;
static unsigned window_wait, opening_wait;
static BOOL launch_enter_waiting;
static UIWindow *parked_window, *game_window;
static CGSize parked_size;
static BOOL window_restoring, ornament_shown;
static id scene_connect_observer;
static int quits;
/* fake: the session's role */
static BOOL scene_is_space(UIScene *scene) { return scene.session.space; }
/* fake: everything here is on the main thread, where the real one runs the block at once */
static void host_main_async(void (^block)(void)) { block(); }
/* fake: the launch has settled */
static BOOL launch_unsettled_defer(unsigned action, const char *what) { return NO; }
/* fake: SDL's window */
static UIWindow *sdl_window(void) { return game_window; }
/* fake: hides the window under VR */
static void window_hidden(BOOL hidden) { game_window.hidden = hidden; }
/* fake: counts, where the real one ends the game */
static void host_game_quit(const char *why) { quits++; }
/* fake: no log */
static void host_logf(int level, const char *format, ...) { }
/* fake: no extra scene */
static void host_extra_scene_restore_watch(void) { }
/* fake: no ornament */
static void host_theater_ornament(void *controller, int shown) { }
/* fake: records the stereo mode */
static int stereo_entered;
static void host_stereo_set_entered(int entered) { stereo_entered = entered; }
/* fake: counts the openings asked for, which nothing answers */
static int openings;
static void host_theater_open(void) { openings++; }
/* fake: counts the absences taken back, where the real one tells the pausing code */
static int absences_over;
int host_lifecycle_scene_inactive(int put_away) { absences_over += put_away; return put_away; }
/* fake: records whether the Enter VR button is up */
static void enter_ornament_shown(BOOL shown) { ornament_shown = shown; }
'''
MAIN = r'''
static UIWindowScene *scene_new(double width)
{
	UIWindowScene *scene = [UIWindowScene new];
	scene.session = [UISceneSession new];
	scene.coordinateSpace = [Space new];
	scene.coordinateSpace.bounds = CGRectMake(0, 0, width, 700);
	scene.windows = @[[UIWindow new]];
	return scene;
}
static void turns(void) { [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]]; }
/* until `want` requests or quits have been counted, for at most 20 waits */
static int reaches(const int *count_of_quits, int want)
{
	for (int turn = 0; turn < 160; turn++)
	{
		if ((count_of_quits ? *count_of_quits : UIApplication.sharedApplication.requests) >= want)
			return 1;
		turns();
	}
	return 0;
}
static void waits(double count)
{
	[NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:count * WINDOW_ANSWER_TICKS * ANSWER_TICK_SECONDS]];
}
static void vr_opens(void) { atomic_store(&renderer_open, 1); atomic_store(&space_opening, 0); window_park(); }
static void vr_closes(void) { atomic_store(&renderer_open, 0); window_hidden(NO); window_unpark(); }
/* an opening nobody answers is given up */
static int opening_given_up(void)
{
	for (int turn = 0; turn < 160 && atomic_load(&space_opening); turn++)
		turns();
	return !atomic_load(&space_opening);
}
static UIWindowScene *scene_connects(void)
{
	UIWindowScene *scene = scene_new(400);
	[UIApplication.sharedApplication.connectedScenes addObject:scene];
	[NSNotificationCenter.defaultCenter postNotificationName:UISceneWillConnectNotification object:scene];
	return scene;
}
static int check(int ok, const char *what) { if (!ok) printf("FAILED: %s\n", what); return !ok; }
/* the window is up in `scene` at the size it was put away at */
static int back_in(UIWindowScene *scene)
{
	return !parked_window && !window_restoring && game_window.windowScene == scene && !game_window.hidden &&
		ornament_shown && scene.asked.width == 1280;
}
int main(int argc, char **argv)
{
	@autoreleasepool
	{
		UIApplication *app = UIApplication.sharedApplication;
		UIWindowScene *first = scene_new(1280), *space = scene_new(1), *scene;
		int bad = 0;

		space.session.space = YES;
		[app.connectedScenes addObject:first];
		[app.connectedScenes addObject:space];
		game_window = [UIWindow new];
		game_window.windowScene = first;
		vr_opens();
		turns();
		vr_closes();
		if (!strcmp(argv[1], "leave"))
		{
			scene = scene_connects();
			turns();
			bad |= check(back_in(scene), "the window came back");
		}
		else if (!strcmp(argv[1], "reopen"))
		{
			absences_over = 0;
			vr_opens();
			bad |= check(absences_over == 1, "opening VR with the window away takes the absence back");
			scene = scene_connects();
			turns();
			bad |= check(parked_window && game_window.hidden && !ornament_shown, "the window stays away in VR");
			bad |= check(![app.connectedScenes containsObject:scene], "the late scene closes");
			bad |= check([app.connectedScenes containsObject:space], "the space stays open");
			vr_closes();
			bad |= check(app.requests == 2, "leaving VR asks for a window again");
			scene = scene_connects();
			turns();
			bad |= check(back_in(scene), "the window came back at its old size");
		}
		else if (!strcmp(argv[1], "reopen-close"))
		{
			vr_opens();
			scene = scene_connects();
			vr_closes();
			turns();
			bad |= check(back_in(scene) && [app.connectedScenes containsObject:scene], "the late scene is used after all");
		}
		else if (!strcmp(argv[1], "refused-in-vr"))
		{
			vr_opens();
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			waits(2.5);
			bad |= check(!quits && app.requests == 1, "the game goes on in VR, and no window is asked for");
			vr_closes();
			bad |= check(app.requests == 2, "leaving VR asks for a window again");
		}
		else if (!strcmp(argv[1], "granted-after-refusal"))
		{
			vr_opens();
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			scene = scene_connects();
			turns();
			bad |= check(parked_window && game_window.hidden, "the window stays away in VR");
			bad |= check(![app.connectedScenes containsObject:scene], "a scene nobody waits for closes");
			bad |= check([app.connectedScenes containsObject:space], "the space stays open");
		}
		else if (!strcmp(argv[1], "refused"))
		{
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			bad |= check(!quits && app.requests == 1, "a refusal doesn't end the game");
			bad |= check(reaches(NULL, 2) && !quits, "the window is asked for once more");
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			bad |= check(!quits, "the last wait runs its time too");
			bad |= check(reaches(&quits, 1) && app.requests == 2, "no window to come back to ends the game");
		}
		else if (!strcmp(argv[1], "refused-then-back"))
		{
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			scene = scene_connects();
			waits(2.5);
			bad |= check(back_in(scene) && !quits && app.requests == 1, "a window that comes after a refusal is taken");
		}
		else if (!strcmp(argv[1], "inactive"))
		{
			app.applicationState = 1;
			waits(2.5);
			bad |= check(!quits && app.requests == 1, "nothing is asked with the headset off");
			app.applicationState = UIApplicationStateActive;
			bad |= check(reaches(NULL, 2) && !quits, "the wait goes on once the app is active");
			app.applicationState = 1;
			waits(2.5);
			bad |= check(!quits, "the game doesn't end with the headset off");
			app.applicationState = UIApplicationStateActive;
			bad |= check(reaches(&quits, 1) && app.requests == 2, "the last wait ends in active time");
		}
		else if (!strcmp(argv[1], "refused-opening"))
		{
			atomic_store(&space_opening, 1);
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			waits(2.5);
			bad |= check(!quits && app.requests == 1, "the game goes on while VR opens, and no window is asked for");
		}
		else if (!strcmp(argv[1], "opening-fails"))
		{
			atomic_store(&space_opening, 1);
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			host_theater_open_failed();
			bad |= check(!quits && app.requests == 2, "a failed opening asks for the window again");
			scene = scene_connects();
			turns();
			bad |= check(back_in(scene), "the window came back");
		}
		else if (!strcmp(argv[1], "unanswered-once"))
		{
			void (^late)(NSError *) = app.refused;

			bad |= check(reaches(NULL, 2) && !quits, "an unanswered request is made again");
			late([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			bad |= check(!quits, "the first request's late refusal doesn't count");
			scene = scene_connects();
			waits(2.5);
			bad |= check(back_in(scene) && !quits && app.requests == 2, "the window came back and stays");
		}
		else if (!strcmp(argv[1], "unanswered-twice"))
		{
			bad |= check(reaches(&quits, 1) && app.requests == 2, "two unanswered requests are a refusal");
		}
		else if (!strcmp(argv[1], "unanswered-in-vr"))
		{
			vr_opens();
			waits(2.5);
			bad |= check(!quits && app.requests == 1, "nothing is asked while VR is open");
			vr_closes();
			bad |= check(reaches(NULL, 2), "leaving VR starts the wait again");
			scene = scene_connects();
			turns();
			bad |= check(back_in(scene), "the window came back");
		}
		else if (!strcmp(argv[1], "unanswered-opening-fails"))
		{
			atomic_store(&space_opening, 1);
			waits(2.5);
			bad |= check(!quits && app.requests == 1, "nothing is asked while VR opens");
			host_theater_open_failed();
			bad |= check(reaches(NULL, 2), "the failed opening starts the wait again");
		}
		else if (!strcmp(argv[1], "suspended"))
		{
			[NSThread sleepForTimeInterval:2.5 * WINDOW_ANSWER_TICKS * ANSWER_TICK_SECONDS];
			turns();
			bad |= check(app.requests == 1 && !quits, "time spent suspended is not time to answer");
			bad |= check(reaches(NULL, 2), "the wait starts over");
		}
		else if (!strcmp(argv[1], "space-unanswered"))
		{
			space_open(YES);
			bad |= check(openings == 1 && stereo_entered && atomic_load(&space_opening), "Enter VR asks for the space");
			bad |= check(opening_given_up(), "silence ends the opening");
			bad |= check(!stereo_entered && ornament_shown, "Enter VR is offered again");
			scene = scene_connects();
			turns();
			bad |= check(back_in(scene), "the window came back");
			space_open(YES);
			bad |= check(openings == 2 && stereo_entered, "Enter VR asks again");
		}
		else if (!strcmp(argv[1], "space-late"))
		{
			space_open(YES);
			bad |= check(opening_given_up() && !stereo_entered, "silence ends the opening");
			atomic_store(&renderer_open, 1);
			space_attached();
			bad |= check(stereo_entered, "a space that opens after all is entered");
		}
		else if (!strcmp(argv[1], "space-inactive"))
		{
			app.applicationState = 1;
			space_open(YES);
			waits(2.5);
			bad |= check(atomic_load(&space_opening) && stereo_entered, "time behind a system prompt is not time to answer");
			app.applicationState = UIApplicationStateActive;
			bad |= check(opening_given_up(), "the wait goes on once the app is active");
		}
		else
			bad = 2;
		return bad;
	}
}
'''
needs_apple = pytest.mark.skipif(not cc.available(apple=True), reason='needs the Apple toolchain')


def _build(tmp_path, edit=None):
    text = 'static void scenes_close(BOOL (*which)(UIScene *), const char *what);\nstatic void window_request(BOOL last);\n'
    text += ''.join(source.function(THEATER, name) for name in FUNCTIONS)
    if edit:
        assert edit[0] in text, edit[0]
        text = text.replace(*edit)
    path = tmp_path / 'window_returns.m'
    path.write_text(PRELUDE + text + MAIN)
    probe = tmp_path / 'window_returns'
    cc.build([path], output=probe, std='gnu11', relaxed=['unused-function', 'unused-parameter'],
             options=['-fobjc-arc', '-framework', 'Foundation'])
    return probe


def _run(probe, case):
    return subprocess.run([str(probe), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


CASES = ('leave', 'reopen', 'reopen-close', 'refused-in-vr', 'granted-after-refusal', 'refused',
         'refused-opening', 'opening-fails', 'unanswered-once', 'unanswered-twice', 'unanswered-in-vr', 'unanswered-opening-fails',
         'suspended', 'inactive', 'refused-then-back', 'space-unanswered', 'space-late', 'space-inactive')


@needs_apple
def test_the_window_comes_back_only_when_vr_is_closed(tmp_path):
    probe = _build(tmp_path)
    for case in CASES:
        result = _run(probe, case)
        assert result.returncode == 0, (case, result.stdout + result.stderr)


@needs_apple
@pytest.mark.parametrize('edit, case', [
    (('window_scene_arrived((UIWindowScene *)scene);', 'window_adopt((UIWindowScene *)scene);'), 'reopen'),
    (('return atomic_load(&renderer_open) || ', 'return '), 'refused-in-vr'),
    (('if (parked_window && scene_is_window', 'if (window_restoring && scene_is_window'), 'granted-after-refusal'),
    ((' || atomic_load(&space_opening);', ';'), 'refused-opening'),
    (('enter_ornament_shown(YES);\n\t/*', 'enter_ornament_shown(YES);\n\treturn;\n\t/*'), 'opening-fails'),
    (('window_request(YES);', ';'), 'unanswered-once'),
    (('window_request(YES);', 'host_game_quit("");'), 'refused'),
    (('if (last)', 'if (0)'), 'unanswered-twice'),
    (('window_wait_start(NO);', ';'), 'unanswered-in-vr'),
    (('window_wait_start(NO);', ';'), 'unanswered-opening-fails'),
    (('return;\n\t\t\tif (remaining > 0)', 'return;\n\t\t\tif (0)'), 'suspended'),
    (('.applicationState == UIApplicationStateActive', '.applicationState >= 0'), 'inactive'),
    (('\t\t\tspace_open_over();\n', ''), 'space-unanswered'),
    (('atomic_exchange(&opening_enters, 0)', '0'), 'space-late'),
    (('.applicationState == UIApplicationStateActive', '.applicationState >= 0'), 'space-inactive'),
])
def test_the_probe_sees_the_old_behavior(tmp_path, edit, case):
    """Without the fix the late scene takes the window into VR, a refusal quits the game, and silence is forever
    for the window and for the space."""
    assert _run(_build(tmp_path, edit), case).returncode == 1


@needs_apple
def test_the_game_is_asked_to_quit_and_not_cut_off(tmp_path):
    """Giving up on the window goes the way of a closed window: the game gets its quit event and saves. Without
    the game thread there is nobody to ask, and the app exits: once, also when the exit's own waits run the
    main run loop and the window is given up on, or closes, during them."""
    path = tmp_path / 'quit.c'
    path.write_text('''#include <stdatomic.h>
#include <stdlib.h>
#define HOST_LOG_INFO 4
#define host_logf(...) ((void)0) /* fake: the log is not under test */
static int thread, asked, exited;
static atomic_int exit_begun;
void host_game_quit(const char *why);
static int host_game_thread_enabled(void) { return thread; } /* fake: the setting, chosen by the test */
static void quit_request(void) { asked++; }                  /* fake: counts the quit events */
/* fake: the probe must outlive the exit; its waits bring another reason to leave */
static void host_exit(int code)
{
	atomic_store(&exit_begun, 1);
	if (++exited == 1 && !code)
		host_game_quit("during the exit");
}
''' + source.function(HOST_MAIN, 'host_exit_once') + source.function(HOST_MAIN, 'host_game_quit') + '''
int main(void)
{
	thread = 1;
	host_game_quit("test");
	if (asked != 1 || exited)
		return 1;
	thread = 0;
	host_game_quit("test");
	return asked != 1 || exited != 1;
}
''')
    probe = tmp_path / 'quit'
    cc.build([path], output=probe, std='gnu11', relaxed=['missing-prototypes'])
    assert subprocess.run([str(probe)], timeout=PROBE_RUN_SECONDS).returncode == 0
