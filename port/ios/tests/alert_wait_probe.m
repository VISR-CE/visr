/* A message box whose window goes away before a button is pressed (host_share.m's real host_alert, and the real
   functions of host_sdl.c that call it, with UIKit's classes stood in for). The caller waits on the game thread or
   on main; when the scene is closed under the alert, or something else dismisses it, the wait must end with an
   answer that is no button. The class: a wait for the player ends too when what the player would answer is gone. */
#include "test_wait.h"
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <SDL3/SDL.h>
#include "ios_host.h"
#include "host_modal_wait.h"
#include "host_alert_wait.h"
#include "host_game_thread.h"
#include "host_text.h"
#include "../../linux/include/halo_player_text.h"

#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "FAIL: %s:%d: %s\n", __FILE__, __LINE__, #condition); exit(1); } } while (0)

typedef enum { UISceneActivationStateUnattached = -1, UISceneActivationStateForegroundActive, UISceneActivationStateForegroundInactive,
	UISceneActivationStateBackground } UISceneActivationState;
enum { UIAlertControllerStyleAlert, UIAlertActionStyleDefault, UIAlertActionStyleCancel };
@interface UIWindowScene : NSObject
@property(nonatomic) UISceneActivationState activationState;
@end
@implementation UIWindowScene
@end
@class HostAlert;
@interface UIViewController : NSObject
@property(nonatomic, strong) HostAlert *presented;
- (void)presentViewController:(HostAlert *)alert animated:(BOOL)animated completion:(void (^)(void))completion;
@end
@interface UIAlertAction : NSObject
@property(nonatomic, copy) void (^handler)(UIAlertAction *);
@end
@implementation UIAlertAction
+ (instancetype)actionWithTitle:(NSString *)title style:(int)style handler:(void (^)(UIAlertAction *))handler
{
	UIAlertAction *action = [self new];

	CHECK(title);
	(void)style;
	action.handler = handler;
	return action;
}
@end
@interface HostAlert : NSObject
@property(nonatomic, strong) NSMutableArray<UIAlertAction *> *actions;
@property(nonatomic, strong) UIAlertAction *preferredAction;
@property(nonatomic, weak) UIViewController *presentingViewController;
@property(nonatomic) BOOL beingPresented, beingDismissed;
@end
@implementation HostAlert
+ (instancetype)alertControllerWithTitle:(NSString *)title message:(NSString *)message preferredStyle:(int)style
{
	HostAlert *alert = [self new];

	CHECK(title && message);
	(void)style;
	alert.actions = [NSMutableArray array];
	return alert;
}
- (void)addAction:(UIAlertAction *)action { [self.actions addObject:action]; }
@end
typedef HostAlert UIAlertController;
@implementation UIViewController
- (void)presentViewController:(HostAlert *)alert animated:(BOOL)animated completion:(void (^)(void))completion
{
	(void)animated; (void)completion;
	self.presented = alert;
	alert.presentingViewController = self;
}
@end
@interface UIWindow : NSObject
@property(nonatomic, strong) UIWindowScene *windowScene;
@property(nonatomic, strong) UIViewController *rootViewController;
@end
@implementation UIWindow
@end

/* the window up now, and how many were put away; main's alone */
static UIWindow *up;
static int windows, dismissed;
/* fake: a window the probe can take the scene from */
UIWindow *host_present_window(void)
{
	CHECK(pthread_main_np() && !up);
	up = [UIWindow new];
	up.windowScene = [UIWindowScene new];
	up.rootViewController = [UIViewController new];
	windows++;
	return up;
}
/* fake: counts what is put away */
void host_dismiss_window(UIWindow *window)
{
	CHECK(pthread_main_np() && window && window == up);
	up = nil;
	dismissed++;
}
/* fake: the game has its own thread */
int host_game_thread_enabled(void) { return 1; }
/* fake: nothing draws here */
void gpu_metal_frame_deadline_leave(void) {}
/* fake: the box's parent window, which the stand-in below ignores */
SDL_Window *host_sdl_window(void) { return NULL; }
static atomic_int sdl_boxes;
/* fake: SDL's own box, which must not follow an alert that was shown */
bool SDL_ShowSimpleMessageBox(SDL_MessageBoxFlags flags, const char *title, const char *message, SDL_Window *window)
{ (void)flags; (void)title; (void)message; (void)window; atomic_fetch_add(&sdl_boxes, 1); return true; }
/* fake: SDL's own box, which must not follow an alert that was shown */
bool SDL_ShowMessageBox(const SDL_MessageBoxData *data, int *button)
{ (void)data; *button = 0; atomic_fetch_add(&sdl_boxes, 1); return true; }

#include "alert_wait.inc"

/* what happens to the alert once it is up */
enum fate { PRESS_FIRST, PRESS_SECOND, SCENE_CLOSED, DISMISSED, BUTTON_AFTER_DISMISSAL };
static void meet(enum fate fate)
{
	HostAlert *alert = up.rootViewController.presented;

	CHECK(alert);
	switch (fate)
	{
	case PRESS_FIRST:
	case PRESS_SECOND:
		alert.presentingViewController = nil;
		alert.actions[fate == PRESS_SECOND].handler(alert.actions[fate == PRESS_SECOND]);
		break;
	case SCENE_CLOSED:   /* the alert itself is never told */
		up.windowScene.activationState = UISceneActivationStateUnattached;
		up.windowScene = nil;
		break;
	case DISMISSED:
		alert.presentingViewController = nil;
		break;
	case BUTTON_AFTER_DISMISSAL:
		alert.presentingViewController = nil;
		dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(),
			^{ alert.actions[0].handler(alert.actions[0]); });
		break;
	}
}

static int ask(void) { return host_sdl_show_message_box(0, "title", "message", "Join", "Cancel"); }
static int tell(void) { return host_sdl_show_simple_message_box(0, "title", "message"); }

/* asks from the game thread or on main, and lets the alert meet its fate */
static int answer_to(int (*question)(void), BOOL on_main, enum fate fate)
{
	__block int answer = -100;
	atomic_int finished = 0, *done = &finished;
	int before = windows;

	if (on_main)
	{
		dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 120 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ meet(fate); });
		answer = question();
	}
	else
	{
		[NSThread detachNewThreadWithBlock:^{ answer = question(); atomic_store(done, 1); }];
		CHECK(TEST_WAIT_PUMPING_UNTIL(windows == before + 1 && up));
		meet(fate);
		/* (a hang here is the bug) */
		CHECK(TEST_WAIT_PUMPING_UNTIL(atomic_load(done)));
	}
	CHECK(!up && dismissed == windows && !atomic_load(&sdl_boxes));
	return answer;
}

int main(void)
{
	@autoreleasepool
	{
		alarm(TEST_WAIT_WATCHDOG_SECONDS);
		for (int on_main = 0; on_main < 2; on_main++)
		{
			CHECK(answer_to(ask, on_main, PRESS_FIRST) == 0);
			CHECK(answer_to(ask, on_main, PRESS_SECOND) == 1);
			CHECK(answer_to(ask, on_main, BUTTON_AFTER_DISMISSAL) == 0);
			/* a question: no button, so the guest's SDL_ShowMessageBox is false and the answer is no */
			CHECK(answer_to(ask, on_main, SCENE_CLOSED) == -1);
			CHECK(answer_to(ask, on_main, DISMISSED) == -1);
			/* a message with an OK: shown, and not shown again */
			CHECK(answer_to(tell, on_main, PRESS_FIRST) == 1);
			CHECK(answer_to(tell, on_main, SCENE_CLOSED) == 1);
		}

		struct host_alert_watch watch = { 0 };
		/* an alert raised in the background waits for the return, then has 5 s to appear */
		for (double now = 100; now < 400; now += 0.05) CHECK(!host_alert_gone(&watch, now, 1, 0, 0));
		for (double now = 400; now < 404.9; now += 0.05) CHECK(!host_alert_gone(&watch, now, 1, 1, 0));
		CHECK(host_alert_gone(&watch, 405.1, 1, 1, 0));
		/* up, and left up behind another app for as long as it takes */
		watch = (struct host_alert_watch){ 0 };
		CHECK(!host_alert_gone(&watch, 500, 1, 1, 1));
		for (double now = 500; now < 900; now += 0.05) CHECK(!host_alert_gone(&watch, now, 1, 0, 1));
		puts("PASS: a message box whose window goes away ends its wait with no button, on the game thread and on main");
	}
	return 0;
}
