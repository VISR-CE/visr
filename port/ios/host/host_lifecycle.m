/* The app in the background: iOS ends an app that submits GPU work there, and
on visionOS closing the window only backgrounds the app, with the game still
playing. So while the scene is in the background the game's audio is paused
and the game holds at its next Present (host_gpu_dispatch.c), pumping the run
loop until the scene returns; the game resumes where it was. With
 debug.game_thread, the worker waits for foreground publication instead.
 Not on a Mac. */
#import <UIKit/UIKit.h>
#include "ios_host.h"
#include "host_socket_revival.h"
#include "host_config.h"
#include "host_game_thread.h"
#include "host_main_thread.h"
#include "host_lifecycle_wait.h"
#include "host_save_writer.h"
#include <string.h>
#include <stdatomic.h>
#include <time.h>
#include <pthread.h>

static _Atomic int backgrounded;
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
#if TARGET_OS_VISION
/* host_theater.m: the game's window is put away while VR is open; its scene
going to the background and closing isn't the game going to the background */
int host_theater_window_parked(void);
#else
static int host_theater_window_parked(void) { return 0; }
#endif

void host_lifecycle_install(void) {
    if(host_game_thread_enabled() && !host_on_main_thread()){
        host_main_sync(^{ host_lifecycle_install(); });
        return;
    }
    /* an iPad app on a Mac (tools/mac_run.py) may draw in the background, and
       a test run must not stop because its window went behind another */
    if(NSProcessInfo.processInfo.isiOSAppOnMac || NSProcessInfo.processInfo.isMacCatalystApp)return;
    [NSNotificationCenter.defaultCenter addObserverForName:UISceneDidEnterBackgroundNotification object:nil
        queue:nil usingBlock:^(NSNotification *notification){
            if(!host_scene_is_games((__bridge void *)notification.object))return;
            if(host_theater_window_parked()){
                host_logf(HOST_LOG_INFO,"the game's put-away window went to the background; VR plays on");
                return;
            }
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
            NSTimeInterval remaining=UIApplication.sharedApplication.backgroundTimeRemaining;
            /* (the system says how long only once the app is in the background: a huge number before) */
            if(remaining<3600)
                host_logf(HOST_LOG_INFO,"in the background: audio paused, the game holds at its next frame (%.0f s "
                    "before it is suspended)",remaining);
            else
                host_logf(HOST_LOG_INFO,"in the background: audio paused, the game holds at its next frame");
        }];
    [NSNotificationCenter.defaultCenter addObserverForName:UISceneWillEnterForegroundNotification object:nil
        queue:nil usingBlock:^(NSNotification *notification){
            if(!host_scene_is_games((__bridge void *)notification.object))return;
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
            host_logf(HOST_LOG_INFO,"in the foreground: the game resumes");
            /* (the sockets the system took back while the app was suspended,
               made again: host_socket_revival.c; with debug.test_reclaim_sockets,
               all of them, as if it had, since a simulator's app keeps its sockets) */
            char test[8];
            host_config_string("debug.test_reclaim_sockets","false",test,sizeof(test));
            host_socket_revive(strcmp(test,"true") ? 0 : 2);
        }];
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
