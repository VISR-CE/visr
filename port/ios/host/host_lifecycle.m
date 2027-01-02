/* The app in the background: iOS ends an app that submits GPU work there, and
on visionOS closing the window only backgrounds the app, with the game still
playing. So while the scene is in the background the game's audio is paused
and the game holds at its next Present (host_gpu_dispatch.c), pumping the run
loop until the scene returns; the game resumes where it was. With
 debug.game_thread, the worker waits for foreground publication instead.
 What holds and wakes the game is the state of its scene
 (host_lifecycle_state.h): the notifications only say when to look, and a hold
 looks again on a timer until it ends. Not on a Mac. */
#import <UIKit/UIKit.h>
#include "ios_host.h"
#include "host_socket_revival.h"
#include "host_config.h"
#include "host_game_thread.h"
#include "host_auto_pause.h"
#include "host_main_thread.h"
#include "host_lifecycle_state.h"
#include "host_lifecycle_wait.h"
#include "host_save_writer.h"
#include <string.h>
#include <stdatomic.h>
#include <time.h>
#include <pthread.h>

static _Atomic int backgrounded;
/* main thread only; backgrounded is its held for the other threads */
static struct host_lifecycle_state lifecycle;
/* host_lifecycle_hold_suspect for the present stall watchdog's thread */
static _Atomic int hold_suspect;
static NSTimer *recheck_timer;
static struct host_lifecycle_wait foreground_wait = HOST_LIFECYCLE_WAIT_INIT;
/* the time spent in the background: finished stays (ms), and when the one
under way began (CLOCK_MONOTONIC ms, 0 for none), for the game's clock, which
stands still there (posix_background_milliseconds, xbox_kernel.c) */
static unsigned long long background_total, background_began;
static pthread_mutex_t background_lock=PTHREAD_MUTEX_INITIALIZER;

static unsigned long long monotonic_milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC,&now);
    return (unsigned long long)now.tv_sec*1000ULL+(unsigned long long)now.tv_nsec/1000000ULL;
}

unsigned long long host_lifecycle_background_milliseconds(void) {
    unsigned long long total;
    pthread_mutex_lock(&background_lock);
    total=background_total+(background_began?monotonic_milliseconds()-background_began:0);
    pthread_mutex_unlock(&background_lock);
    return total;
}
/* the time the system gives an app going to the background before it is
suspended (about 30 seconds, less if it needs it), asked for so that
internet play can tell its peers it is away and keep its tunnel up as long
as it may (p2p.c, posix_app_in_background) */
static UIBackgroundTaskIdentifier background_task;
static int background_task_held;

static void background_task_end(void) {
    if(background_task_held){
        [UIApplication.sharedApplication endBackgroundTask:background_task];
        background_task_held=0;
    }
}

/* host_main.m: whether a scene is the game's window's (any of SDL's window
scenes before the window exists). Another scene going to the background (an
extra window scene being closed) leaves the game playing */
int host_scene_is_games(void *scene);
/* host_main.m: the state now of the scene the game is seen in (enum
host_lifecycle_scene); main thread */
int host_game_scene_state(void);
#if TARGET_OS_VISION
/* host_theater.m: the game's window is put away while VR is open; its scene
going to the background and closing isn't the game going to the background */
int host_theater_window_parked(void);
/* host_theater.m: what the space's layer says of the player seeing the game (enum host_lifecycle_layer) */
int host_theater_layer_state(void);
#else
static int host_theater_window_parked(void) { return 0; }
static int host_theater_layer_state(void) { return HOST_LIFECYCLE_LAYER_NONE; }
#endif

static void lifecycle_event(enum host_lifecycle_event event);

/* The game holds from here on. Again for a second background notification in
one hold: the system's time is asked for anew. layer_paused: held because the headset is off. */
static void background_enter(int layer_paused) {
    if(host_game_thread_enabled())host_lifecycle_wait_set(&foreground_wait,&backgrounded,1);
    else atomic_store(&backgrounded,1);
    pthread_mutex_lock(&background_lock);
    if(!background_began)background_began=monotonic_milliseconds();
    pthread_mutex_unlock(&background_lock);
    host_sdl_audio_pause(1);
    host_spatial_rumble_hold(1);
    background_task_end();
    background_task=[UIApplication.sharedApplication beginBackgroundTaskWithName:@"network game"
        expirationHandler:^{
            host_logf(HOST_LOG_INFO,"in the background: the system's time for it is up; it is suspended");
            background_task_end();
        }];
    background_task_held=background_task!=UIBackgroundTaskInvalid;
    /* A profile, a game type or a saved game still on its way to the disk: the game's own threads write
       on inside the background task above while the game's thread holds. This only waits for them, off
       this thread, so the log says whether anything was still being written. */
    host_save_writer_wait_in_background(10);
    /* (common modes: it also fires in the loop host_lifecycle_hold pumps, and under a UIKit dialog) */
    if(!recheck_timer){
        recheck_timer=[NSTimer timerWithTimeInterval:
            (layer_paused?HOST_LIFECYCLE_LAYER_RECHECK_MS:HOST_LIFECYCLE_RECHECK_MS)/1000.0 repeats:YES
            block:^(NSTimer *timer){(void)timer;lifecycle_event(HOST_LIFECYCLE_RECHECK);}];
        [NSRunLoop.mainRunLoop addTimer:recheck_timer forMode:NSRunLoopCommonModes];
    }
    if(layer_paused){
        host_logf(HOST_LOG_INFO,"the headset is off (the space's layer is paused): audio paused, the game holds at its next frame");
        return;
    }
    NSTimeInterval remaining=UIApplication.sharedApplication.backgroundTimeRemaining;
    /* (the system says how long only once the app is in the background: a huge number before) */
    if(remaining<3600)
        host_logf(HOST_LOG_INFO,"in the background: audio paused, the game holds at its next frame (%.0f s "
            "before it is suspended)",remaining);
    else
        host_logf(HOST_LOG_INFO,"in the background: audio paused, the game holds at its next frame");
}

/* the one way out of a hold, whatever found that the game's scene is back */
static void background_leave(const char *found_by) {
    [recheck_timer invalidate];
    recheck_timer=nil;
    pthread_mutex_lock(&background_lock);
    if(background_began){
        background_total+=monotonic_milliseconds()-background_began;
        background_began=0;
    }
    pthread_mutex_unlock(&background_lock);
    if(host_game_thread_enabled())host_lifecycle_wait_set(&foreground_wait,&backgrounded,0);
    else atomic_store(&backgrounded,0);
    host_sdl_audio_pause(0);
    host_spatial_rumble_hold(0);
    background_task_end();
    host_logf(HOST_LOG_INFO,"in the foreground: the game resumes%s",found_by);
}

static const char *scene_state_name(enum host_lifecycle_scene scene) {
    switch(scene){
        case HOST_LIFECYCLE_SCENE_BACKGROUND:return "in the background";
        case HOST_LIFECYCLE_SCENE_INACTIVE:return "inactive";
        case HOST_LIFECYCLE_SCENE_ACTIVE:return "active";
        default:return "missing or not attached";
    }
}

static void lifecycle_event(enum host_lifecycle_event event) {
    struct host_lifecycle_view view={
        .scene=(enum host_lifecycle_scene)host_game_scene_state(),
        .window_parked=host_theater_window_parked(),
        .app_active=UIApplication.sharedApplication.applicationState==UIApplicationStateActive,
        .now=monotonic_milliseconds(),
        .layer=(enum host_lifecycle_layer)host_theater_layer_state(),
    };
    enum host_lifecycle_step step=host_lifecycle_decide(&lifecycle,event,&view);
    if(step==HOST_LIFECYCLE_HOLD)
        background_enter(view.layer==HOST_LIFECYCLE_LAYER_PAUSED);
    else if(step==HOST_LIFECYCLE_WAKE)
        background_leave(event==HOST_LIFECYCLE_GAME_FOREGROUND?"":
            view.layer==HOST_LIFECYCLE_LAYER_LIVE?" (the space's layer is no longer paused)":
            " (its scene is in the foreground, though no notification said so)");
    else if(event==HOST_LIFECYCLE_GAME_BACKGROUND)
        host_logf(HOST_LOG_INFO,"the game's put-away window went to the background; VR plays on");
    /* (the sockets the system took back while the app was suspended,
       made again: host_socket_revival.c; with debug.test_reclaim_sockets,
       all of them, as if it had, since a simulator's app keeps its sockets.
       Also without a hold: the app can be suspended while VR plays on) */
    if(step==HOST_LIFECYCLE_WAKE || event==HOST_LIFECYCLE_GAME_FOREGROUND)
        host_socket_revive(host_config_boolean("debug.test_reclaim_sockets",0) ? 2 : 0);
    /* (a state that contradicts the notification isn't believed until it settles, so look once more then: a scene
       that went back to the background meanwhile, unannounced, holds. Only this once: later than that, a background
       is seen when a notification comes) */
    if(event==HOST_LIFECYCLE_GAME_FOREGROUND)
        [NSRunLoop.mainRunLoop addTimer:[NSTimer timerWithTimeInterval:(HOST_LIFECYCLE_SETTLE_MS+HOST_LIFECYCLE_SETTLE_MARGIN_MS)/1000.0 repeats:NO
            block:^(NSTimer *timer){(void)timer;lifecycle_event(HOST_LIFECYCLE_RECHECK);}] forMode:NSRunLoopCommonModes];
    int suspect=host_lifecycle_hold_suspect(&lifecycle,view.now);
    if(suspect && !atomic_load(&hold_suspect))
        host_logf(HOST_LOG_WARN,"the game still holds as if in the background though the app has been active for "
            "%llu ms: the game's scene is %s%s",view.now-lifecycle.active_since,scene_state_name(view.scene),
            view.window_parked?" (its window is put away for VR)":"");
    atomic_store(&hold_suspect,suspect);
}

void host_lifecycle_install(void) {
    if(host_game_thread_enabled() && !host_on_main_thread()){
        host_main_sync(^{ host_lifecycle_install(); });
        return;
    }
    /* an iPad app on a Mac (tools/mac_run.py) may draw in the background, and
       a test run must not stop because its window went behind another */
    if(NSProcessInfo.processInfo.isiOSAppOnMac || NSProcessInfo.processInfo.isMacCatalystApp)return;
    static BOOL installed;
    if(installed)return;
    installed=YES;
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    /* (a notification about a scene that isn't the game's proves nothing about the game's: it only says to look) */
    [center addObserverForName:UISceneDidEnterBackgroundNotification object:nil queue:nil
        usingBlock:^(NSNotification *notification){
            lifecycle_event(host_scene_is_games((__bridge void *)notification.object)?
                HOST_LIFECYCLE_GAME_BACKGROUND:HOST_LIFECYCLE_RECHECK);
        }];
    [center addObserverForName:UISceneWillEnterForegroundNotification object:nil queue:nil
        usingBlock:^(NSNotification *notification){
            lifecycle_event(host_scene_is_games((__bridge void *)notification.object)?
                HOST_LIFECYCLE_GAME_FOREGROUND:HOST_LIFECYCLE_RECHECK);
        }];
    /* Control Center, the app switcher, a call or the lock button over a game that Start stops: the
       player comes back to the pause menu, not to a game that went on without them. A network game
       cannot stop, so it is left alone. A game that cannot pause yet (a load, a cutscene) pauses on
       its first frame that can while the player is still away (host_auto_pause.h). */
    [center addObserverForName:UISceneWillDeactivateNotification object:nil queue:nil
        usingBlock:^(NSNotification *notification){
            /* (not the scene of a window the app put away itself: Vision Pro's VR, host_theater.m) */
            if(host_scene_is_games((__bridge void *)notification.object) &&
                    host_lifecycle_scene_inactive(host_theater_window_parked()))
                host_logf(HOST_LOG_INFO,"lifecycle: the game's scene is no longer active; paused");
        }];
    /* back when the scene is active again, and when it is gone: a scene that closed while its player was
       away never says it is active, and the scene the game shows in next was never the one that left */
    for(NSNotificationName name in @[UISceneDidActivateNotification,UISceneDidDisconnectNotification])
        [center addObserverForName:name object:nil queue:nil
            usingBlock:^(NSNotification *notification){
                if(host_scene_is_games((__bridge void *)notification.object))
                    host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
            }];
    for(NSNotificationName name in @[UISceneDidActivateNotification,UIApplicationDidBecomeActiveNotification,
        UIApplicationDidEnterBackgroundNotification])
        [center addObserverForName:name object:nil queue:nil
            usingBlock:^(NSNotification *notification){(void)notification;lifecycle_event(HOST_LIFECYCLE_RECHECK);}];
    /* the game's scene may have gone to the background before anything listened */
    lifecycle_event(HOST_LIFECYCLE_RECHECK);
}

/* (visionOS; the game's thread) the headset going on or off changes no scene of ours, so no notification says it */
void host_lifecycle_layer_paused(void) {
    host_main_async(^{ lifecycle_event(HOST_LIFECYCLE_RECHECK); });
}

int host_lifecycle_held_on_screen(void) {
    return atomic_load(&hold_suspect);
}

int host_lifecycle_in_background(void) {
    return atomic_load(&backgrounded);
}

void host_lifecycle_hold(void (*before_waiting)(void)) {
    if(host_game_thread_enabled() && !host_on_main_thread()){
        host_lifecycle_wait_until_foreground(&foreground_wait,&backgrounded,before_waiting);
        return;
    }
    if(before_waiting && atomic_load(&backgrounded))
        before_waiting();
    while(atomic_load(&backgrounded)) {
        @autoreleasepool {
            CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.1,true);
        }
    }
}
