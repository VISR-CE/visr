/* host_lifecycle.m itself, with host_main.m's scene lookup, driven by scenes and notifications as UIKit posts them.
Bug class: the hold followed a pair of notifications filtered by scene identity, so one naming another scene object, or
arriving while the game's window had no scene, left the game held on screen for good with its audio paused. The game
thread here really waits in host_lifecycle_hold. The opposite error is checked too: no other scene wakes the game.
Arguments: "main" for a game on the main thread (Vision Pro's only way: the hold pumps the run loop, and all that can end
it must run in there), then "launch-background", "launch-missing" or "launch-unattached" for what install finds; one run
of the program each, since install happens once. */
#include "test_wait.h"
#import <UIKit/UIKit.h>
#include "host_config.h"
#include "host_game_thread.h"
#include "host_lifecycle_state.h"
#include "host_main_thread.h"
#include "host_save_writer.h"
#include "host_socket_revival.h"
#include "ios_host.h"
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <string.h>

@implementation UISceneSession
@end
@implementation UIScene
@end
@implementation UIWindowScene
@end
static int tasks_open;
@implementation UIApplication
+ (UIApplication *)sharedApplication {
    static UIApplication *application;
    if (!application) application = [UIApplication new];
    return application;
}
- (UIApplicationState)applicationState {
    UIApplicationState state = UIApplicationStateBackground;
    for (UIScene *scene in self.connectedScenes) {
        if (scene.activationState == UISceneActivationStateForegroundActive) return UIApplicationStateActive;
        if (scene.activationState == UISceneActivationStateForegroundInactive) state = UIApplicationStateInactive;
    }
    return state;
}
- (NSTimeInterval)backgroundTimeRemaining { return 30; }
- (UIBackgroundTaskIdentifier)beginBackgroundTaskWithName:(NSString *)name expirationHandler:(void (^)(void))handler {
    (void)name; (void)handler;
    tasks_open++;
    return 1;
}
- (void)endBackgroundTask:(UIBackgroundTaskIdentifier)task { (void)task; tasks_open--; }
@end
@implementation NSProcessInfo (LifecycleProbe)
- (BOOL)isiOSAppOnMac { return NO; }
- (BOOL)isMacCatalystApp { return NO; }
@end
@interface SDLUIKitSceneDelegate : NSObject
@end
@implementation SDLUIKitSceneDelegate
@end

static int audio_paused, rumble_held, revived, warnings, logged;
/* fake: the state a hold leaves the game's audio in, for the checks */
void host_sdl_audio_pause(int paused) { audio_paused = paused; }
/* fake: the same for rumble */
void host_spatial_rumble_hold(int hold) { rumble_held = hold; }
/* fake: counts the looks for sockets taken back */
int host_socket_revive(int force) { (void)force; revived++; return 0; }
static int threaded = 1;
/* fake: whether the game has its own thread, per run */
int host_game_thread_enabled(void) { return threaded; }
/* fake: the real answer */
int host_on_main_thread(void) { return pthread_main_np(); }
/* fake: every setting reads its fallback */
int host_config_boolean(const char *key, int fallback) { (void)key; return fallback; }
/* fake: prints the log and counts the warnings for the checks */
void host_logf(int level, const char *format, ...) {
    va_list arguments;
    logged++;
    if (level == HOST_LOG_WARN) warnings++;
    va_start(arguments, format);
    printf("    ");
    vprintf(format, arguments);
    printf("\n");
    va_end(arguments);
}

static UIWindowScene *window_scene;   /* the scene of the game's window now */
static UIWindowScene *game_window_scene(void) { return window_scene; }
#include "host_scene_role.h"
#include "lifecycle_scene_extract.inc"
#include "host_lifecycle.m"

static int failures;
#define CHECK(condition) do { if (!(condition)) { failures++; printf("  FAILED line %d: %s\n", __LINE__, #condition); } } while (0)

static UIWindowScene *scene_make(NSString *role, id delegate) {
    UIWindowScene *scene = [UIWindowScene new];
    scene.session = [UISceneSession new];
    scene.session.role = role;
    scene.delegate = delegate;
    scene.activationState = UISceneActivationStateForegroundActive;
    return scene;
}
static void post(NSNotificationName name, id object) {
    [NSNotificationCenter.defaultCenter postNotificationName:name object:object];
}
static void run_for(double seconds) {
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
    while (end.timeIntervalSinceNow > 0) [NSRunLoop.mainRunLoop runUntilDate:end];
}
static _Atomic int frames, stopping;
static void *game(void *unused) {
    (void)unused;
    while (!atomic_load(&stopping)) {
        host_lifecycle_hold(NULL);
        atomic_fetch_add(&frames, 1);
        usleep(2000);
    }
    return NULL;
}
/* whether the game's thread gets past its hold */
static int plays(void) {
    usleep(20000);
    int before = atomic_load(&frames);
    usleep(150000);
    return atomic_load(&frames) > before + 1;
}
static void check_playing(void) {
    CHECK(plays());
    CHECK(!audio_paused && !rumble_held && !tasks_open && !host_lifecycle_in_background());
    unsigned long long away = host_lifecycle_background_milliseconds();
    usleep(5000);
    CHECK(host_lifecycle_background_milliseconds() == away);
}
static void check_held(void) {
    CHECK(!plays());
    CHECK(audio_paused && rumble_held && tasks_open == 1 && host_lifecycle_in_background());
}
static void background(UIWindowScene *scene) {
    scene.activationState = UISceneActivationStateBackground;
    post(UISceneDidEnterBackgroundNotification, scene);
}

static void after(double seconds, void (^act)(void)) {
    [NSRunLoop.mainRunLoop addTimer:[NSTimer timerWithTimeInterval:seconds repeats:NO
        block:^(NSTimer *timer) { (void)timer; act(); }] forMode:NSRunLoopCommonModes];
}
/* The next frame's hold on the main thread, which must end between the two times. Whatever changes meanwhile was set up
with after(), and runs in the hold's own pump. Returns 0 (and frees the game) when the hold is still on at the later. */
static int main_hold_ends(double earliest, double latest) {
    __block int gave_up = 0;
    NSDate *began = [NSDate date];
    NSTimer *limit = [NSTimer timerWithTimeInterval:latest repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        gave_up = 1;
        atomic_store(&backgrounded, 0);
    }];
    CHECK(audio_paused && rumble_held && tasks_open == 1 && host_lifecycle_in_background());
    [NSRunLoop.mainRunLoop addTimer:limit forMode:NSRunLoopCommonModes];
    host_lifecycle_hold(NULL);
    [limit invalidate];
    double held = -began.timeIntervalSinceNow;
    printf("    held %.2f s%s\n", held, gave_up ? ", STILL HELD" : "");
    return !gave_up && held >= earliest && !audio_paused && !rumble_held && !tasks_open;
}

/* The game on the main thread. In each case the last thing that happens is a change of state no notification tells of,
so only the recheck timer, firing inside the hold's pump, can end the hold. */
static void main_thread_cases(UIWindowScene *game_scene, UIWindowScene *second, id sdl) {
    printf("main thread: the foreground notification names another scene\n");
    background(game_scene);
    after(0.7, ^{
        post(UISceneWillEnterForegroundNotification, second);
        post(UISceneDidActivateNotification, second);
    });
    after(0.8, ^{ game_scene.activationState = UISceneActivationStateForegroundActive; });
    CHECK(main_hold_ends(0.8, 3));

    printf("main thread: the window has no scene at the foreground, and a new one later\n");
    background(game_scene);
    after(0.6, ^{
        window_scene = nil;
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObject:second];
        post(UISceneWillEnterForegroundNotification, second);
        post(UIApplicationDidBecomeActiveNotification, nil);
    });
    after(1.3, ^{
        UIWindowScene *made = scene_make(@"UIWindowSceneSessionRoleApplication", sdl);
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObjects:made, second, nil];
        window_scene = made;
    });
    CHECK(main_hold_ends(1.3, 4));
}

/* The game's scene is in the background before anything listens: held from the first frame, until its state alone says
it is back. */
static void launch_background(UIWindowScene *game_scene) {
    printf("launch: the game's scene is in the background\n");
    game_scene.activationState = UISceneActivationStateBackground;
    host_lifecycle_install();
    if (!threaded) {
        after(0.8, ^{ game_scene.activationState = UISceneActivationStateForegroundActive; });
        CHECK(main_hold_ends(0.8, 3));
        return;
    }
    pthread_t thread;
    pthread_create(&thread, NULL, game, NULL);
    check_held();
    run_for(0.7);
    check_held();
    game_scene.activationState = UISceneActivationStateForegroundActive;
    run_for(0.7);
    check_playing();
    atomic_store(&stopping, 1);
    atomic_store(&backgrounded, 0);   /* (so a failure ends too) */
    pthread_join(thread, NULL);
}

/* No scene, or one not attached yet, is evidence of nothing: install and what follows do nothing, up to and including
the scene's normal arrival. */
static void launch_unknown(UIWindowScene *game_scene, UIWindowScene *second, int missing) {
    printf("launch: the game's scene is %s\n", missing ? "missing" : "not attached");
    game_scene.activationState = UISceneActivationStateUnattached;
    if (missing) {
        window_scene = nil;
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObject:second];
    }
    host_lifecycle_install();
    post(UISceneDidActivateNotification, second);
    post(UIApplicationDidBecomeActiveNotification, nil);
    run_for(0.7);
    CHECK(!host_lifecycle_in_background());
    window_scene = game_scene;
    UIApplication.sharedApplication.connectedScenes = [NSSet setWithObjects:game_scene, second, nil];
    post(UISceneDidActivateNotification, second);
    game_scene.activationState = UISceneActivationStateForegroundActive;
    post(UISceneDidActivateNotification, game_scene);
    run_for(0.7);
    CHECK(!host_lifecycle_in_background() && !audio_paused && !rumble_held && !tasks_open);
    CHECK(!logged && !revived && !host_lifecycle_background_milliseconds());
    host_lifecycle_hold(NULL);   /* (returns at once) */
}

int main(int count, char **arguments) {
    @autoreleasepool {
        alarm(TEST_WAIT_WATCHDOG_SECONDS);
        setbuf(stdout, NULL);
        const char *launch = count > 1 ? arguments[count - 1] : "";
        threaded = !(count > 1 && !strcmp(arguments[1], "main"));
        id sdl = [SDLUIKitSceneDelegate new];
        UIWindowScene *game_scene = scene_make(@"UIWindowSceneSessionRoleApplication", sdl);
        UIWindowScene *second = scene_make(@"UIWindowSceneSessionRoleExternalDisplayNonInteractive", [NSObject new]);
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObjects:game_scene, second, nil];
        window_scene = game_scene;
        if (!strncmp(launch, "launch-", 7)) {
            if (!strcmp(launch, "launch-background")) launch_background(game_scene);
            else launch_unknown(game_scene, second, !strcmp(launch, "launch-missing"));
        } else {
            host_lifecycle_install();
            host_lifecycle_install();   /* (a second one adds nothing: one look for sockets a return, below) */
            if (!threaded) main_thread_cases(game_scene, second, sdl);
        }
        if (!threaded || *launch) {
            if (failures) return 1;
            printf("lifecycle_scene_probe: ok\n");
            return 0;
        }
        pthread_t thread;
        pthread_create(&thread, NULL, game, NULL);
        check_playing();

        printf("both notifications for the game's scene\n");
        background(game_scene);
        check_held();
        run_for(0.7);
        check_held();
        int looked = revived;
        post(UISceneWillEnterForegroundNotification, game_scene);   /* (the state still says background here) */
        check_playing();
        CHECK(revived == looked + 1);
        game_scene.activationState = UISceneActivationStateForegroundActive;
        run_for(0.7);
        check_playing();

        printf("the foreground notification names another scene\n");
        background(game_scene);
        check_held();
        game_scene.activationState = UISceneActivationStateForegroundActive;
        post(UISceneWillEnterForegroundNotification, second);
        run_for(1.1);
        check_playing();

        printf("the window has no scene at the foreground, and a new one later\n");
        background(game_scene);
        window_scene = nil;
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObject:second];
        post(UISceneWillEnterForegroundNotification, second);
        post(UIApplicationDidBecomeActiveNotification, nil);
        run_for(1.1);
        check_held();
        game_scene = scene_make(@"UIWindowSceneSessionRoleApplication", sdl);
        UIApplication.sharedApplication.connectedScenes = [NSSet setWithObjects:game_scene, second, nil];
        window_scene = game_scene;
        run_for(1.1);
        check_playing();

        printf("another scene stays active while the game's is in the background\n");
        warnings = 0;
        background(game_scene);
        post(UISceneDidActivateNotification, second);
        CHECK(!host_lifecycle_held_on_screen());
        run_for(3.2);
        check_held();
        CHECK(warnings == 1 && host_lifecycle_held_on_screen());
        game_scene.activationState = UISceneActivationStateForegroundInactive;
        run_for(0.7);
        check_playing();
        CHECK(!host_lifecycle_held_on_screen());

        printf("another scene goes to the background\n");
        game_scene.activationState = UISceneActivationStateForegroundActive;
        background(second);
        run_for(0.7);
        check_playing();

        printf("there, back and there again, the last unannounced\n");
        background(game_scene);
        post(UISceneWillEnterForegroundNotification, game_scene);
        check_playing();
        run_for(0.9);
        check_held();
        game_scene.activationState = UISceneActivationStateForegroundActive;
        post(UISceneDidActivateNotification, game_scene);
        check_playing();

        atomic_store(&stopping, 1);
        pthread_join(thread, NULL);
        if (failures) return 1;
        printf("lifecycle_scene_probe: ok\n");
    }
    return 0;
}
