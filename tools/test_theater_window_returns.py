"""The game's window comes back when VR closes, and only then.

Bug class: an answer that arrives after the state it was asked in. Leaving VR asks for a window scene, and a controller's
chord can open VR again before that scene connects. The scene used to take the game's window anyway: the window and its
Enter VR button sat in the space, and closing it quit the game. A refused scene also quit the game while it was being
played in VR.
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
FUNCTIONS = ('window_adopt', 'scenes_close', 'scene_is_window', 'window_scene_arrived', 'window_park', 'window_unpark')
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
@property int requests;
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
static _Atomic int renderer_open;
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
static void host_exit(int code) { quits++; }
/* fake: no log */
static void host_logf(int level, const char *format, ...) { }
/* fake: no extra scene */
static void host_extra_scene_restore_watch(void) { }
/* fake: no ornament */
static void host_theater_ornament(void *controller, int shown) { }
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
static void vr_opens(void) { atomic_store(&renderer_open, 1); window_park(); }
static void vr_closes(void) { atomic_store(&renderer_open, 0); window_hidden(NO); window_unpark(); }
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
			vr_opens();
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
			bad |= check(!quits, "the game goes on in VR");
			vr_closes();
			bad |= check(app.requests == 2, "leaving VR asks for a window again");
		}
		else if (!strcmp(argv[1], "refused"))
		{
			app.refused([NSError errorWithDomain:@"x" code:1 userInfo:nil]);
			bad |= check(quits == 1, "no window to come back to ends the game");
		}
		else
			bad = 2;
		return bad;
	}
}
'''
needs_apple = pytest.mark.skipif(not cc.available(apple=True), reason='needs the Apple toolchain')


def _build(tmp_path, edit=None):
    text = 'static void scenes_close(BOOL (*which)(UIScene *), const char *what);\n'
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


@needs_apple
def test_the_window_comes_back_only_when_vr_is_closed(tmp_path):
    probe = _build(tmp_path)
    for case in ('leave', 'reopen', 'reopen-close', 'refused-in-vr', 'refused'):
        result = _run(probe, case)
        assert result.returncode == 0, (case, result.stdout + result.stderr)


@needs_apple
@pytest.mark.parametrize('edit, case', [
    (('window_scene_arrived((UIWindowScene *)scene);', 'window_adopt((UIWindowScene *)scene);'), 'reopen'),
    (('if (atomic_load(&renderer_open))', 'if (0)'), 'refused-in-vr'),
])
def test_the_probe_sees_the_old_behavior(tmp_path, edit, case):
    """Without the fix the late scene takes the window into VR, and a refusal quits the game."""
    assert _run(_build(tmp_path, edit), case).returncode == 1
