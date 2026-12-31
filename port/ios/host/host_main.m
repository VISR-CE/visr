/* Start the statically compiled guest and persist its log. */
#include "host_startup.h"
#import <Foundation/Foundation.h>
#if HALO_NATIVE_MAC
#import <AppKit/AppKit.h>
#include "host_macos.h"
#else
#import <UIKit/UIKit.h>
#include "host_scene_role.h"
#endif
#import <Metal/Metal.h>
#include "ios_host.h"
#include "host_lifecycle_state.h"
#include "host_main_thread.h"
#include "host_present_stall.h"
#include "host_game_thread.h"
#if TARGET_OS_VISION
#include "host_theater.h"
#endif
#if HALO_NATIVE_MAC || TARGET_OS_TV || TARGET_OS_VISION || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
#include <pthread.h>
#endif
#include "guest_image.h"
#include "host_display_pin.h"
#include "host_output_cap.h"
#include "host_config.h"
#include "host_player_text.h"
#include "host_guest_environment.h"
#include "host_profile.h"
#include "host_join_link.h"
#include "host_benchmark.h"
#include "host_external.h"
#include "host_cloud_saves.h"
#include "host_save_writer.h"
#include "host_turn_warp.h"
#include "host_shader_upload.h"
#include "host_perf_reports.h"
#include "host_perf_hooks.h"
#include "host_crash.h"
#include "renderer_build.h"
#if !TARGET_OS_TV && !HALO_NATIVE_MAC
#include "host_texture_settings.h"
#include "host_orientation.h"
#endif
#include "host_astc_store.h"
#include "host_texture_upscale.h"
#include "host_data_updates.h"
#include "host_quit_signals.h"
#if TARGET_OS_TV
/* host_defaults_backup.m: settings, profiles and game types kept in NSUserDefaults, since Caches can be emptied */
void host_defaults_backup_restore(const char *data_root);
void host_defaults_backup_start(void);
void host_defaults_backup_leaving(double seconds);
#endif
/* The Mac Catalyst build is a test host (tools/mac_run.py, check-metal's GL records), never a
   player's app: the Mac app is the AppKit host (HALO_NATIVE_MAC). Only port/ios/CMakeLists.txt's HALO_MAC
   configuration, which refuses tester builds and archives, defines HALO_MAC_TEST_HOST. */
#if TARGET_OS_MACCATALYST && !HALO_MAC_TEST_HOST
#error "Mac Catalyst builds are test hosts only (tools/ios_build.py --mac); the Mac app is tools/macos_build.py"
#endif
#include "../../linux/include/halo_port_limits.h" /* HALO_PORT_NETWORK_VERSION, for the log */
#include <SDL3/SDL.h>
#include <SDL3/SDL_main.h>
#include <objc/message.h> /* objc_msgSend: the Catalyst host and the iOS keyboard check */
#include <mach/mach.h>
#include <os/proc.h>
#include <errno.h>
#include <fcntl.h>
#include "host_log_file.h"
#include "host_log_send.h"
#include <stdio.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

/* Called at screen open, so an attached keyboard changes the next description. */
int host_menu_controller(void) {
    int count=0,connected=0;
    SDL_JoystickID *ids=SDL_GetGamepads(&count);
    for(int index=0;index<count;index++)if(!SDL_IsJoystickVirtual(ids[index]))connected=1;
    SDL_free(ids);
    return connected;
}

int host_menu_keyboard(void) {
#if HALO_NATIVE_MAC || TARGET_OS_MACCATALYST
    return 1;
#elif !TARGET_OS_TV && !TARGET_OS_VISION
    Class keyboard_class=NSClassFromString(@"GCKeyboard");
    return keyboard_class && ((id(*)(id,SEL))objc_msgSend)(keyboard_class,NSSelectorFromString(@"coalescedKeyboard"))!=nil;
#else
    return 0;
#endif
}

static char data_root[1024],save_root[1024];
static FILE *log_file;
/* ios-runtime.log: host_log_file.c keeps it to 8 MB and the session before it as ios-runtime.previous.log */
#define LOG_FILE_LIMIT (8L<<20)
void host_logf(int priority,const char *format,...) {
    (void)priority;va_list ap;va_start(ap,format);
    char text[4096];vsnprintf(text,sizeof(text),format,ap);va_end(ap);
    fprintf(stderr,"halo-ios: %s\n",text);
    host_log_file_line(text);
}
void host_log(int priority,const char *text) { host_logf(priority,"%s",text); }
#if HALO_RENDER_CAPTURE
/* host_render_replay.c */
int host_render_replay_requested(void);
#if HALO_RENDER_CAPTURE
#include <sys/sysctl.h>
#ifndef HALO_SOURCE_COMMIT
#define HALO_SOURCE_COMMIT ""
#endif
void host_render_identity(char *text,size_t size){
    char model[64]="",os[64]="";
    size_t length=sizeof(model);
    sysctlbyname("hw.model",model,&length,NULL,0);
    length=sizeof(os);
    sysctlbyname("kern.osversion",os,&length,NULL,0);
    /* (the system's default device: the backend's own on every device with one GPU; on a Mac with several the
    backend may have chosen another) */
    id<MTLDevice> device=MTLCreateSystemDefaultDevice();
    NSString *build=[NSBundle mainBundle].infoDictionary[@"CFBundleVersion"]?:@"";
    snprintf(text,size,"model=%s\nos=%s\ngpu=%s\nbuild=%s\ncommit=%s\n",model,os,device.name.UTF8String?:"",build.UTF8String,
        HALO_SOURCE_COMMIT);
}
#endif
void host_render_replay(void) __attribute__((noreturn));
#endif
/* host_memory_pressure.m */
void host_memory_pressure_start(void);
void host_fatal(const char *format,...) {
    /* a caller marks private text (HOST_LOG_PRIVATE) for the log; the player's message box shows it without the marks */
    va_list ap,shown;char text[1024],plain[1024];
    va_start(ap,format);va_copy(shown,ap);
    vsnprintf(text,sizeof(text),format,ap);va_end(ap);
    host_logf(HOST_LOG_ERROR,"FATAL: %s",text);
    host_log_plain_format(format,plain,sizeof(plain));
    vsnprintf(text,sizeof(text),plain,shown);va_end(shown);
    if(!getenv("HALO_RUNNER")) {
        const char *message=text;
        /* The message box is UIKit or AppKit UI, so a fatal on the game thread hops to main. */
        if(host_game_thread_enabled() && !host_on_main_thread()) {
#if TARGET_OS_VISION
            /* (no further frame follows: the open Compositor frame is ended before the wait for the message box) */
            host_theater_frame_end_if_owner();
#endif
            host_main_sync(^{ SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR,"VISR",message,NULL); });
        }
        else SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR,"VISR",message,NULL);
    }
    exit(1);
}
/* host_abort, the guest runtime's own fatal errors, is host_crash.c's */
/* the exit is under way: its waits can run the main run loop, and with it another block that means to leave */
static atomic_int exit_begun;
/* leaves from a block on the main queue or a notification, unless the app is leaving already */
static void exit_once(int code) {
    if (!atomic_load(&exit_begun)) host_exit(code);
}
void host_exit(int code) {
#if HALO_NATIVE_MAC || TARGET_OS_TV || TARGET_OS_VISION || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
    if (!host_on_main_thread() && host_game_thread_enabled()) {
#if TARGET_OS_VISION
        host_theater_frame_end_if_owner();  /* an open Compositor frame is ended before the game parks */
#endif
        host_main_async(^{ exit_once(code); });
        /* Leave guest state parked while main finishes shutdown callbacks. */
        for (;;) pause();
    }
#endif
    atomic_store(&exit_begun,1);
    host_logf(HOST_LOG_INFO,"game exit %d",code);
    /* each wait below gets at most its own limit and what the ones before it left of HOST_LEAVING_SECONDS */
    uint64_t began = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    double (^left)(double) = ^(double most) {
        double rest = HOST_LEAVING_SECONDS - (double)(clock_gettime_nsec_np(CLOCK_MONOTONIC) - began) / 1e9;
        return rest < 0 ? 0 : rest < most ? rest : most;
    };
    /* SMOOTH VIEW's presenter stops first, and says whether the run ended cleanly (its launch marker) */
    host_turn_warp_leaving();
    host_spatial_rumble_hold(1);
    /* a checkpoint being written to the saved game finishes first: the game has stopped, so this wait holds nothing up */
    host_save_writer_wait(left(HOST_SAVE_WRITER_LEAVING_SECONDS));
#if TARGET_OS_TV
    host_defaults_backup_leaving(left(HOST_LEAVING_SECONDS));
#endif
    /* a save made just before the app is left still goes up (nothing without HALO_CLOUD_SAVES) */
    host_cloud_saves_leaving(left(3));
    host_shader_upload_suspend();
    host_perf_reports_finish(code != 0);
    exit(code);
}

/* What the system counts against the app, every ten seconds: tvOS ends an app
   well under the device's memory (2 GB on an Apple TV HD), and the log is the
   only place to see how close a level comes. Always on tvOS; elsewhere when
   HALO_MEMORY_LOG is set in the app's environment or the data folder has a
   file named memory-log (as tools make stderr.log). */
static void memory_log_start(void) {
    static dispatch_source_t timer;
    host_logf(HOST_LOG_INFO,"memory: the device has %llu MB",NSProcessInfo.processInfo.physicalMemory>>20);
    timer=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_global_queue(QOS_CLASS_UTILITY,0));
    dispatch_source_set_timer(timer,dispatch_time(DISPATCH_TIME_NOW,0),10*NSEC_PER_SEC,NSEC_PER_SEC);
    dispatch_source_set_event_handler(timer,^{
        task_vm_info_data_t info;mach_msg_type_number_t count=TASK_VM_INFO_COUNT;
        if(task_info(mach_task_self(),TASK_VM_INFO,(task_info_t)&info,&count)!=KERN_SUCCESS)return;
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
        host_logf(HOST_LOG_INFO,"memory: footprint %llu MB, peak %llu MB",
            (unsigned long long)info.phys_footprint>>20,(unsigned long long)info.ledger_phys_footprint_peak>>20);
#else
        host_logf(HOST_LOG_INFO,"memory: footprint %llu MB, peak %llu MB, %llu MB left before the system's limit",
            (unsigned long long)info.phys_footprint>>20,(unsigned long long)info.ledger_phys_footprint_peak>>20,
            (unsigned long long)os_proc_available_memory()>>20);
#endif
    });
    dispatch_resume(timer);
}
int host_errno(void) {return host_linux_errno(errno);}
void host_debug_thread_started(void) {}
void host_debug_thread_exited(void) {}
void host_debug_start_sampler(const char *setting) {(void)setting;}

#if TARGET_OS_MACCATALYST
/* AppKit hands a Mac app its Apple Events (among them GetURL: a halo:// link
   opened while the app runs) only when NSApplication looks at its event queue,
   and nothing here ever does: the game, SDL and the import screen pump the run
   loop with CFRunLoopRunInMode, so such a link was never opened. Looking with an empty mask dispatches the waiting Apple Events and
   takes nothing else off the queue. (A link the app is launched with comes
   another way, through the scene's connection options.) */
static void apple_events_timer(CFRunLoopTimerRef timer,void *info) {
    (void)timer;(void)info;
    static id application,distant_past;
    if(!application){
        application=((id(*)(id,SEL))objc_msgSend)((id)NSClassFromString(@"NSApplication"),sel_registerName("sharedApplication"));
        distant_past=NSDate.distantPast;
    }
    if(application)((id(*)(id,SEL,unsigned long long,id,id,BOOL))objc_msgSend)(application,
        sel_registerName("nextEventMatchingMask:untilDate:inMode:dequeue:"),0,distant_past,NSDefaultRunLoopMode,NO);
}
static void install_apple_events_timer(void) {
    CFRunLoopTimerRef timer=CFRunLoopTimerCreate(NULL,CFAbsoluteTimeGetCurrent()+0.25,0.25,0,0,apple_events_timer,NULL);
    CFRunLoopAddTimer(CFRunLoopGetMain(),timer,kCFRunLoopCommonModes);
    CFRelease(timer);
}
#endif

/* each launch variable the game gets or is refused, by name only (a value may be a path) */
static void launch_variable_note(const char *entry,int passed) {
    const char *equals=strchr(entry,'=');
    host_logf(HOST_LOG_INFO,"launch environment: %s %.*s",passed?"passed on":"refused (the host's own)",(int)(equals?equals-entry:0),entry);
}
static uint32_t copy_string(const char *text) {
    char *p=host_low_map(strlen(text)+1,PROT_READ|PROT_WRITE);
    if(!p)host_crash("out of guest memory");strcpy(p,text);return guest_pointer(p);
}
/* SDL's scene delegate (SDL_uikitappdelegate.m) calls main for every window
scene that connects: a second one (visionOS can connect or restore another
window scene of the app) fires its start timer whenever the running guest
pumps the run loop (SDL_PollEvent), and would start a second guest inside the
first, nested on the main thread, until the system kills the hung app. Only
the first call runs the game. A later one returns at once, and its
postFinishLaunch then turns SDL's iOS event pump off (SDL_SetiOSEventPump),
which is global. When the game runs on main, host_extra_scene_poll turns the
pump back on so UIKit events, lifecycle notifications and main-queue blocks
still run. With debug.game_thread, main has returned into UIKit's normal run
loop; the nested SDL pump stays off. Both paths close the extra scene. */
#if !HALO_NATIVE_MAC
/* Sequentially consistent requests from main; the game thread claims 1 -> 2
   before recovery and clears only 2 -> 0, preserving a newer main() call. */
static _Atomic int extra_scene_pending;

/* the scene holding the game's window, or nil before it exists */
static UIWindowScene *game_window_scene(void) {
    SDL_Window *game_window=host_sdl_window();
    UIWindow *window=game_window ? (__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(game_window),
        SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER,NULL) : nil;
    return window.windowScene;
}

/* whether a disconnecting scene is the game's: yes before the game's window
exists, when any of SDL's window scenes could be it (as before) */
static BOOL scene_is_the_games(UIScene *scene) {
    UIWindowScene *game_scene=game_window_scene();
    if(game_scene)return scene==game_scene;
    return [scene isKindOfClass:UIWindowScene.class] &&
        [NSStringFromClass([(NSObject *)scene.delegate class]) isEqualToString:@"SDLUIKitSceneDelegate"];
}

int host_scene_is_games(void *scene) {
    return scene_is_the_games((__bridge UIScene *)scene);
}

/* the state now of the scene the game is seen in: its window's; before the
window has one, the best of the scenes that could be it; and with the window
put away for VR, the immersive space's. No other scene of the app counts
(host_lifecycle_state.h). Main thread */
int host_game_scene_state(void) {
    enum host_lifecycle_scene best=HOST_LIFECYCLE_SCENE_UNKNOWN;
#if TARGET_OS_VISION
    extern int host_theater_window_parked(void);
    BOOL parked=host_theater_window_parked();
#else
    BOOL parked=NO;
#endif
    for(UIScene *scene in UIApplication.sharedApplication.connectedScenes){
        if(parked?!scene_is_space(scene):!scene_is_the_games(scene))continue;
        enum host_lifecycle_scene state=
            scene.activationState==UISceneActivationStateForegroundActive?HOST_LIFECYCLE_SCENE_ACTIVE:
            scene.activationState==UISceneActivationStateForegroundInactive?HOST_LIFECYCLE_SCENE_INACTIVE:
            scene.activationState==UISceneActivationStateBackground?HOST_LIFECYCLE_SCENE_BACKGROUND:
            HOST_LIFECYCLE_SCENE_UNKNOWN;
        if(state>best)best=state;
    }
    return best;
}

/* closes SDL's window scenes other than the one holding the game's window
(SDL's plain UIWindow, from the SDL window's properties); NO until that
window exists, since before then the game's scene could be any of them */
static BOOL close_extra_window_scenes(void) {
    __block BOOL closed;
    host_main_sync(^{
#if !TARGET_OS_TV
        UIWindowScene *game_scene=game_window_scene();
        if(!game_scene){closed=NO;return;}
        for(UIScene *scene in UIApplication.sharedApplication.connectedScenes){
            /* SDL's window scenes only, never theater mode's immersive space */
            if(scene==game_scene || ![scene isKindOfClass:UIWindowScene.class] ||
                ![NSStringFromClass([(NSObject *)scene.delegate class]) isEqualToString:@"SDLUIKitSceneDelegate"])continue;
            host_logf(HOST_LOG_INFO,"closing an extra window scene (%s)",scene.session.role.UTF8String);
            [UIApplication.sharedApplication requestSceneSessionDestruction:scene.session options:nil
                errorHandler:^(NSError *error){host_logf(HOST_LOG_WARN,"the extra window scene didn't close: " HOST_LOG_FAILURE,
                    HOST_LOG_FAILURE_OF(error));}];
        }
#endif
        closed=YES;
    });
    return closed;
}

/* the game's event poll (host_sdl.c), outside any SDL call, runs on main or
the game thread: after a later main call, recover the working directory and
close the extra scene once the game's window exists */
/* polls left to watch the game's window after an extra scene closed */
static _Atomic int extra_scene_watch;
/* at most one watch block is queued for main: the game thread polls far faster than main runs it */
static _Atomic int extra_scene_hop_queued;

/* theater mode (host_theater.m): the game's window was put away or came
back in a new scene, and SDL's delegate for the old scene told the app it
went to the background: watch for the minimized window as above */
void host_extra_scene_restore_watch(void) {
    extra_scene_watch=600;
}

void host_extra_scene_poll(void) {
    /* SDL's delegate for the closed scene tells the whole app it went to the
       background (SDL_uikitappdelegate.m: SDL_OnApplicationDidEnterBackground),
       which minimizes the game's window though its own scene stays active, and
       no restore follows: restore it */
    if(extra_scene_watch>0&&!atomic_exchange(&extra_scene_hop_queued,1))host_main_poll_hop(^{
        atomic_store(&extra_scene_hop_queued,0);
        SDL_Window *window=host_sdl_window();
        extra_scene_watch--;
        if(window&&(SDL_GetWindowFlags(window)&SDL_WINDOW_MINIMIZED)){
            /* SDL's UIKit driver has no RestoreWindow (SDL_RestoreWindow does
               nothing there); its foreground notifications give the window
               back its focus and send it RESTORED, which clears the flag and
               enters fullscreen again */
            host_main_sync(^{
                SDL_OnApplicationWillEnterForeground();
                SDL_OnApplicationDidEnterForeground();
            });
            if(SDL_GetWindowFlags(window)&SDL_WINDOW_MINIMIZED)
                host_logf(HOST_LOG_WARN,"the game's window is still minimized after the extra scene's close");
            else
                host_logf(HOST_LOG_INFO,"the game's window is restored after the extra scene's close minimized it");
            extra_scene_watch=0;
        }
    });
    if(!extra_scene_pending)return;
    int threaded=host_game_thread_enabled()&&!host_on_main_thread();
    int pending=extra_scene_pending;
    if(threaded){
        pending=1;
        if(!atomic_compare_exchange_strong(&extra_scene_pending,&pending,2)&&!pending)return;
    }
    if(pending==1){
        char directory[1024];
        if(!threaded)host_main_sync(^{ SDL_SetiOSEventPump(true); });
        host_logf(HOST_LOG_INFO,threaded ? "UIKit's main run loop stays active after the extra window scene's start" :
            "the event pump is back on after the extra window scene's start");
        /* SDL's scene delegate also changed the working directory to the app's
           resources for the new scene; the host's relative paths (config.toml,
           host_config.c) are the data folder's */
        if(getcwd(directory,sizeof(directory))&&strcmp(directory,data_root)){
            if(chdir(data_root)==0)
                host_logf(HOST_LOG_INFO,"the working directory is the data folder again (the extra scene set %s)",directory);
            else
                host_logf(HOST_LOG_WARN,"the working directory can't go back to the data folder (errno %d); it's %s",
                    errno,directory);
        }
        /* a block on the main queue runs only when the main run loop does */
        dispatch_async(dispatch_get_main_queue(),^{host_logf(HOST_LOG_INFO,"the main queue runs again");});
        if(!threaded)extra_scene_pending=2;
    }
    if(close_extra_window_scenes()){
        if(threaded){
            int expected=2;
            atomic_compare_exchange_strong(&extra_scene_pending,&expected,0);
        }else extra_scene_pending=0;
        extra_scene_watch=600;
    }
}

/* debug.test_extra_scene (the simulator): asks for a second window scene of
the app once the game runs, to drive the path above */
void host_extra_scene_test(void) {
#if !TARGET_OS_TV
    host_logf(HOST_LOG_INFO,"debug.test_extra_scene: asking for a second window scene");
    [UIApplication.sharedApplication requestSceneSessionActivation:nil userActivity:nil options:nil
        errorHandler:^(NSError *error){host_logf(HOST_LOG_WARN,"debug.test_extra_scene: " HOST_LOG_FAILURE,
            HOST_LOG_FAILURE_OF(error));}];
#endif
}

#endif /* UIKit scene recovery */

#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC || TARGET_OS_VISION
/* Main asks the game to quit the way Command-Q does: the game's quit event, which the game acts on at its next
   frame, leaving through host_exit on its own thread (which ends a Compositor frame it holds open); and if nothing
   has taken it in two seconds (an import screen, a modal window, a game held in the background), host_exit. */
static void quit_request(void) {
    SDL_Event event={.type=SDL_EVENT_QUIT};
    SDL_PushEvent(&event);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(2*NSEC_PER_SEC)),dispatch_get_main_queue(),^{exit_once(0);});
}
#endif
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
/* A quit signal (host_quit_signals.c) ends the Mac app the way Command-Q does. */
static void quit_signal(int number) {
    host_logf(HOST_LOG_INFO,"quit: signal %d",number);
    quit_request();
}
#endif

#if HALO_NATIVE_MAC || TARGET_OS_TV || TARGET_OS_VISION || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
struct game_thread_start {
    uintptr_t entry;
    uint32_t boot;
    uintptr_t arena;
    void *stack;
};

static void *game_thread_main(void *context) {
    @autoreleasepool {
        struct game_thread_start start = *(struct game_thread_start *)context;
        free(context);
        if (pthread_setname_np("game") ||
            host_thread_interactive())
            host_crash("could not configure game thread");
        if (host_crash_thread_install()) host_crash("could not install game crash stack");
#if TARGET_OS_VISION
        /* (the one line a headset or simulator run reads to know which way it ran) */
        host_logf(HOST_LOG_INFO,"game thread: the game loop runs on its own thread");
#endif
        host_present_stall_install();
        host_guest_on_stack(start.entry, start.boot, start.arena, start.stack);
        host_exit(0);
    }
    return NULL;
}

#if HALO_NATIVE_MAC
static void game_thread_run(uintptr_t entry, uint32_t boot, uintptr_t arena, void *stack)
    __attribute__((noreturn));
#endif
static void game_thread_run(uintptr_t entry, uint32_t boot, uintptr_t arena, void *stack) {
    struct game_thread_start *start = malloc(sizeof(*start));
    if (!start) host_crash("could not allocate game thread startup");
    *start = (struct game_thread_start){ entry, boot, arena, stack };
    pthread_attr_t attributes;
    pthread_t thread;
    if (pthread_attr_init(&attributes)) host_crash("could not initialize game thread attributes");
    size_t stack_size = pthread_get_stacksize_np(pthread_self());
    if (stack_size < PTHREAD_STACK_MIN) stack_size = PTHREAD_STACK_MIN;
    int error = pthread_attr_setstacksize(&attributes, stack_size);
    if (!error) error = pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    if (!error) error = pthread_create(&thread, &attributes, game_thread_main, start);
    pthread_attr_destroy(&attributes);
    if (error) { free(start); host_crash("could not start game thread"); }
#if HALO_NATIVE_MAC
    double pump_rate = 240.0;
#else
    /* UIKit runs normally after SDL_main returns. SDL's delegate disables its
       nested UIKit pump then; SDL_PumpEvents still updates controllers and the
       window cache. Bound wakeups to the startup display rate, at most 120 Hz. */
    double pump_rate = host_startup_get()->maximum_frames_per_second;
    if (!(pump_rate > 0.0)) pump_rate = 60.0;
    if (pump_rate > 120.0) pump_rate = 120.0;
#endif
    /* SDL's Cocoa pump dispatches AppKit events. A timer also wakes an idle
       run loop so controllers update while the game waits on a frame. */
    CFRunLoopTimerRef timer = CFRunLoopTimerCreateWithHandler(kCFAllocatorDefault,
        CFAbsoluteTimeGetCurrent(), 1.0 / pump_rate, 0, 0, ^(CFRunLoopTimerRef fired) {
            (void)fired;
            @autoreleasepool { host_event_pump(); }
        });
    if (!timer) host_crash("could not create game event timer");
    CFRunLoopAddTimer(CFRunLoopGetMain(), timer, kCFRunLoopCommonModes);
    CFRelease(timer);
#if HALO_NATIVE_MAC
    for (;;) {
        @autoreleasepool { CFRunLoopRunInMode(kCFRunLoopDefaultMode, 1.0e10, false); }
    }
#endif
}
#endif /* supported game thread startup */

int main(int argc,char **argv) {
    (void)argc;(void)argv;
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
    if(!host_quit_signals_install(dispatch_get_main_queue(),quit_signal))host_logf(HOST_LOG_WARN,"quit: the quit signals are not watched");
#endif
    #if !HALO_NATIVE_MAC
    static int entered;
    if(entered++){
        host_logf(HOST_LOG_WARN,"another window scene connected and asked to start the game while it runs (start %d); ignored",entered);
        extra_scene_pending=1;
        return 0;
    }
    #endif
    @autoreleasepool {
#if HALO_NATIVE_MAC
        host_macos_install();
#endif
        /* Shadow measurements need resume events even when report uploads are off. */
#if HALO_NATIVE_MAC
        NSString *resume_notification=NSApplicationDidBecomeActiveNotification;
#else
        NSString *resume_notification=UIApplicationDidBecomeActiveNotification;
#endif
        [NSNotificationCenter.defaultCenter addObserverForName:resume_notification object:nil queue:nil usingBlock:^(NSNotification *note){(void)note;host_perf_hooks_dynamic_resume();}];
        host_external_install();
        host_startup_capture();
#if TARGET_OS_TV
        /* tvOS apps may only write to Caches (purgeable). */
        NSString *documents=[@(host_startup_get()->caches_root) stringByAppendingPathComponent:@"Halo"];
        [NSFileManager.defaultManager createDirectoryAtPath:documents withIntermediateDirectories:YES attributes:nil error:nil];
#elif HALO_NATIVE_MAC
        NSString *documents=@(host_macos_data_root());
#elif TARGET_OS_MACCATALYST
        /* Not sandboxed, so NSDocumentDirectory would be the user's own ~/Documents:
           HALO_DATA_ROOT (a runner's data folder), else Application Support/<bundle ID>. */
        NSString *documents=NSProcessInfo.processInfo.environment[@"HALO_DATA_ROOT"];
        if(!documents.length)documents=[@(host_startup_get()->application_support_root)
            stringByAppendingPathComponent:NSBundle.mainBundle.bundleIdentifier];
        [NSFileManager.defaultManager createDirectoryAtPath:documents withIntermediateDirectories:YES attributes:nil error:nil];
#else
        NSString *documents=@(host_startup_get()->documents_root);
#endif
#if HALO_NATIVE_MAC
        if (strlen(documents.fileSystemRepresentation) + sizeof("/save") >= sizeof(data_root))
            host_fatal("The game data folder path is too long");
#endif
        snprintf(data_root,sizeof(data_root),"%s",documents.fileSystemRepresentation);
        snprintf(save_root,sizeof(save_root),"%s/save",data_root);mkdir(save_root,0755);
        /* a benchmark suite's saves and profile are scratch, so a run leaves the player's untouched */
        if(getenv("HALO_BENCHMARK_SUITE")&&*getenv("HALO_BENCHMARK_SUITE")){
            char run[1100];
            snprintf(run,sizeof(run),"%s/benchmark",data_root);mkdir(run,0755);
            snprintf(run,sizeof(run),"%s/benchmark/run",data_root);mkdir(run,0755);
            snprintf(save_root,sizeof(save_root),"%s/benchmark/run/save",data_root);mkdir(save_root,0755);
        }
        chdir(data_root);
        log_file=host_log_file_open(LOG_FILE_LIMIT);setvbuf(stderr,NULL,_IONBF,0);
        /* fatal errors as native crashes (host_crash.h): before the benchmark's crash marker and the memory
           watch install theirs, so each of those passes on to it what is not its own */
        host_crash_install(log_file?fileno(log_file):-1);
#if TARGET_OS_TV
        /* the files the system removed with Caches come back before anything reads or writes them */
        host_defaults_backup_restore(data_root);
#endif
        {
            /* the language of the app's own screens, which the game reads for itself (halo_player_text.h) */
            char language[16];
            host_config_string("debug.language","",language,sizeof(language));
            player_text_use_language(language,NULL,0);
        }
        /* internet play's MQTT brokers (network.brokers_file, p2p_signal.c): the app's
           list, written beside config.toml at each start, as upstream's Android app does */
        {
            NSString *brokers=[NSBundle.mainBundle pathForResource:@"brokers" ofType:@"txt"];
            NSData *list=brokers?[NSData dataWithContentsOfFile:brokers]:nil;
            if(!list||![list writeToFile:@"brokers.txt" atomically:YES])
                host_logf(HOST_LOG_ERROR,"cannot write brokers.txt from the app bundle");
        }
        /* the stock maps' menu-picture framings (photo_framing_lookup): a copy of the app's file at each
           start, so an update's framings replace the last; the player's own framings/ fragments still win */
        {
            NSString *framings=[NSBundle.mainBundle pathForResource:@"map-framings" ofType:@"json"];
            NSData *data=framings?[NSData dataWithContentsOfFile:framings]:nil;
            if(!data||![data writeToFile:@"map-framings.json" atomically:YES])
                host_logf(HOST_LOG_ERROR,"cannot write map-framings.json from the app bundle");
        }
        /* Tools (tools/mac_run.py) create stderr.log to keep the guest's own log, platform_log
           and debug.gpu_stats among it, which otherwise only a debugger's console shows; so does
           opening a join link (host_join_link.c). Past 4 MB it starts anew. */
        if(access("stderr.log",F_OK)==0){struct stat st;int big=stat("stderr.log",&st)==0&&st.st_size>(4L<<20);
            int fd=open("stderr.log",O_WRONLY|O_APPEND|(big?O_TRUNC:0));if(fd>=0){dup2(fd,2);close(fd);}}
        host_logf(HOST_LOG_INFO,"Halo iOS native guest starting");
        /* names the exact game image a result folder came from (tools/mac_run.py compare-inputs) */
        host_logf(HOST_LOG_INFO,"guest image sha256 %s",HALO_GUEST_SHA256);
        host_logf(HOST_LOG_INFO,"guest build %s",HALO_GUEST_BUILD);
#if TARGET_OS_TV
        memory_log_start();
#else
        if(getenv("HALO_MEMORY_LOG")||access("memory-log",F_OK)==0)memory_log_start();
#endif
        host_memory_pressure_start();
        host_shader_upload_start(HALO_GUEST_SHA256);
        host_perf_reports_start(HALO_GUEST_SHA256);
        /* halo://join links (host_join_link.c): before the import screen can spin the run loop,
           which is when SDL's scene delegate passes on the link the app was launched with */
        host_join_link_install(data_root);
#if TARGET_OS_MACCATALYST
        install_apple_events_timer();
#endif
#if TARGET_OS_VISION
        /* host_theater.m */
        extern int host_theater_window_parked(void);
        /* Closing the window is how a visionOS app is left, and an app reopened
           into a new scene would have no game window: quit (the game saves at
           checkpoints). Registered before the import setup screen, whose wait
           loop is when a player is most likely to close the window; delivered
           while that loop or the guest pumps the run loop. */
        [NSNotificationCenter.defaultCenter addObserverForName:UISceneDidDisconnectNotification object:nil queue:nil
            usingBlock:^(NSNotification *notification){
                /* an extra window scene closing (close_extra_window_scenes), or
                theater mode's space, isn't the game's window closing */
                /* nor is the game's window put away while VR is open (host_theater.m) */
                if(host_theater_window_parked() && !scene_is_space(notification.object)){
                    host_logf(HOST_LOG_INFO,"the game's window scene closed while VR is open; the window is kept");
                    return;
                }
                if(!scene_is_the_games(notification.object)){
                    host_logf(HOST_LOG_INFO,"a scene that isn't the game's window disconnected");
                    return;
                }
                /* with the game thread the app is not torn down here, under a Compositor frame that thread may
                   hold open: the game is asked to quit, as on the Mac */
                if(host_game_thread_enabled()){
                    host_logf(HOST_LOG_INFO,"quit: the game's window scene closed");
                    quit_request();
                    return;
                }
                exit_once(0);}];
#endif
#if !HALO_NATIVE_MAC
        host_main_sync(^{ UIApplication.sharedApplication.idleTimerDisabled=YES; });
#endif
        /* iCloud saves (nothing without HALO_CLOUD_SAVES): begun before the import screen, whose
           time on a new or purged device is also the time the saves take to come back */
        /* the saved game's writer, before either the game or the sync of saves can look at a slot */
        host_save_writer_start(save_root);
        host_cloud_saves_start(data_root,save_root);
#if TARGET_OS_TV
        host_defaults_backup_start();
#endif
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
        /* a runner's run (tools/mac_run.py sets HALO_RUNNER) must not slow down when its window is covered
           or minimized: App Nap would throttle its timers and drawable presentation */
        static id runner_activity;
        if(getenv("HALO_RUNNER")){
            runner_activity=[NSProcessInfo.processInfo beginActivityWithOptions:NSActivityUserInitiated|NSActivityLatencyCritical
                reason:@"a test run"];
            host_logf(HOST_LOG_INFO,"runner: App Nap held off");
        }
#endif
#if HALO_NATIVE_MAC
        /* while the Mac app is in front, the display stays awake and App Nap stays off: a game controller's
           input doesn't reset macOS's idle timer. Released when the app is deactivated, hidden or a window is
           minimized, so a backgrounded game can nap as usual. One activity at a time (the runner's and the
           import's are separate). */
        {
            static id awake_activity;
            static void (^awake_update)(void);
            awake_update=^{
                BOOL want=NSApp.isActive && !NSApp.isHidden;
                for(NSWindow *window in NSApp.windows)if(window.isMiniaturized)want=NO;
                if(want && !awake_activity){
                    awake_activity=[NSProcessInfo.processInfo beginActivityWithOptions:
                        NSActivityUserInitiated|NSActivityIdleDisplaySleepDisabled reason:@"VISR is in front"];
                    host_logf(HOST_LOG_INFO,"keep-awake: display sleep and App Nap held off");
                }else if(!want && awake_activity){
                    [NSProcessInfo.processInfo endActivity:awake_activity];
                    awake_activity=nil;
                    host_logf(HOST_LOG_INFO,"keep-awake: released");
                }};
            for(NSNotificationName name in @[NSApplicationDidBecomeActiveNotification,NSApplicationDidResignActiveNotification,
                NSApplicationDidHideNotification,NSApplicationDidUnhideNotification,
                NSWindowDidMiniaturizeNotification,NSWindowDidDeminiaturizeNotification])
                [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(NSNotification *notification){awake_update();}];
            dispatch_async(dispatch_get_main_queue(),^{awake_update();});
        }
#endif
        /* the arena is the step a device can refuse (visionOS: see port/ios/README.md); reserved before main
           (host_loader.c) and adopted here, before the import screen, so a refusal shows at once, not after a
           multi-GB import */
#if HALO_RENDER_CAPTURE
        if(!host_render_replay_requested())
#endif
#if TARGET_OS_TV
        /* (no Files app on an Apple TV; and a message box would hold a test run open) */
        if(host_load_image(NULL,0))host_fatal(host_arena?"Could not map the signed game image.":
            "This Apple TV cannot give the game the 2.2 GB of address space it needs.");
#elif HALO_NATIVE_MAC || TARGET_OS_MACCATALYST
        if(host_load_image(NULL,0))host_fatal("%s See ios-runtime.log in %s.",
            host_arena ? "Could not map the signed game image." : "Could not reserve the game's memory arena (about 2.2 GB of address space).", data_root);
#else
        if(host_load_image(NULL,0))host_fatal(host_arena?"Could not map the signed game image. See ios-runtime.log in Files.":
            "Could not reserve the game's memory arena (about 2.2 GB of address space). See ios-runtime.log in Files.");
#endif
#ifdef HALO_TESTER_BUILD
        /* the launch menu below makes the data packs' launch selection: nothing before it may begin a launch of its own */
        if(!getenv("HALO_BENCHMARK_SUITE")&&!getenv("HALO_RUNNER"))host_data_updates_menu_expected();
#endif
#if HALO_RENDER_CAPTURE
        /* a capture replayed with no game (host_render_replay.c): no game data, no game image */
        if(!host_render_replay_requested())
#endif
        host_ios_prepare_assets(data_root);
        host_astc_store_init(data_root);
        /* the device benchmark: debug.benchmark_suite's value through the launch's environment, or in a tester
           build the choice made on its first screen */
        const char *benchmark_suite=getenv("HALO_BENCHMARK_SUITE");
#ifdef HALO_TESTER_BUILD
        if(host_map_pictures_import_stage()){
            /* The import window must reach the guest without a second launch dialog. Freeze the same data-pack
               selection as Play; initializeMenu commits it once its asynchronous setup finishes. */
            if(!benchmark_suite&&!getenv("HALO_RUNNER")){
                host_data_updates_menu_start();
                host_data_updates_menu_finish();
            }
        }
        else if(!benchmark_suite&&!getenv("HALO_RUNNER"))benchmark_suite=host_benchmark_menu();
#endif
        /* the texture work started above and reads the host's settings only, so a suite chosen on the launch screen
           is passed to it here (host_texture_measured_run) */
        if(benchmark_suite&&*benchmark_suite)host_texture_measured_run_began();
#if !TARGET_OS_TV && !HALO_NATIVE_MAC
        /* the Settings app's texture pane: acted on now and at every return to the foreground */
        host_texture_settings_observe(data_root);
#endif
        /* the device benchmark's crash marker goes under the memory watch's handlers, which pass on what is not theirs */
        host_benchmark_install();
        host_install_signal_handlers();
        SDL_SetHint(SDL_HINT_ORIENTATIONS,"LandscapeLeft LandscapeRight");
        SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS,"0");
        /* Keep the Siri Remote out of the player ports; Halo needs a real controller. */
        SDL_SetHint(SDL_HINT_TV_REMOTE_AS_JOYSTICK,"0");
#if !HALO_NATIVE_MAC
        if(!SDL_Init(SDL_INIT_VIDEO|SDL_INIT_AUDIO|SDL_INIT_GAMEPAD))host_fatal("SDL initialization: %s",SDL_GetError());
#endif
        host_ios_touch_initialize();
        const SDL_DisplayMode *mode=SDL_GetDesktopDisplayMode(SDL_GetPrimaryDisplay());
        int width=640,pixel_width=640,pixel_height=480;
        if(mode && mode->w && mode->h){
            int longer=mode->w>mode->h?mode->w:mode->h,shorter=mode->w>mode->h?mode->h:mode->w;
            float density=mode->pixel_density>0?mode->pixel_density:1;
            width=(480*longer/shorter)&~1;
            pixel_width=(int)(longer*density+0.5f);pixel_height=(int)(shorter*density+0.5f);
        }
        /* The runner's pinned display (HALO_HOST_DISPLAY=1366x1024@2, what the iPad runner's SDL
           reports): the guest's display and drawable size, whatever the window's (host_sdl.c). */
        const char *pin_text=getenv("HALO_HOST_DISPLAY");
        struct host_display_pin pin;
        int pinned=host_display_pin_parse(pin_text,&pin);
        if(pinned<0)host_fatal("HALO_HOST_DISPLAY=%s is not WIDTHxHEIGHT@SCALE (the runner pins 1366x1024@2)",pin_text);
        if(pinned){
            width=pin.screen_width;pixel_width=pin.pixel_width;pixel_height=pin.pixel_height;
            host_sdl_pin_window_pixels(pixel_width,pixel_height);
            host_logf(HOST_LOG_INFO,"display pinned to %s: %dx%d pixels, width %d",pin_text,pixel_width,pixel_height,width);
        }
        /* The built-in output cap (host_output_cap.h): the game draws into a drawable at most that many lines tall
           and the system scales it to the panel, whose mode is left alone. On an Apple TV a tvOS profile's
           display.output_height sets it, so the profile resolves here, before the guest is told its display; on an
           iPhone or iPad only debug.output_height (HALO_OUTPUT_HEIGHT) does, for measuring. Either of those
           overrides the profile. Metal only: the OpenGL ES view keeps the screen's own size. Every other device
           resolves the profile below, as before. */
        const char *profile_values=NULL;
#if TARGET_OS_TV || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
#if TARGET_OS_TV
        profile_values=host_device_profile_install(data_root);
#endif
        if(!pinned){
            char cap_text[32]="",override_text[32]="",renderer[16]="";
#if TARGET_OS_TV
            struct host_profile profile;
            host_device_profile_copy(&profile);
            host_profile_value(&profile,"display.output_height",cap_text,sizeof(cap_text));
#endif
            const char *launch_cap=getenv("HALO_OUTPUT_HEIGHT");
            if(launch_cap&&*launch_cap)snprintf(override_text,sizeof(override_text),"%s",launch_cap);
            else host_config_string("debug.output_height","",override_text,sizeof(override_text));
            int overridden=host_output_cap_height(override_text,NULL)>0;
            int cap=host_output_cap_height(override_text,cap_text);
            const char *launch_renderer=getenv("HALO_RENDERER");
            if(launch_renderer&&*launch_renderer)snprintf(renderer,sizeof(renderer),"%s",launch_renderer);
            else host_config_string("display.renderer","metal",renderer,sizeof(renderer));
            if(HALO_METAL_ONLY||host_map_pictures_import_stage())snprintf(renderer,sizeof(renderer),"metal");
            int capped_width,capped_height;
            host_sdl_output_native(pixel_width,pixel_height,strcmp(renderer,"metal")?0:cap);
            if(cap&&strcmp(renderer,"metal"))
                host_logf(HOST_LOG_INFO,"output: the %d-line cap is for Metal; %s keeps %dx%d",cap,renderer,pixel_width,pixel_height);
            else if(host_output_cap_apply(pixel_width,pixel_height,cap,&capped_width,&capped_height)){
                host_logf(HOST_LOG_INFO,"output: %dx%d capped to %dx%d (%s)",pixel_width,pixel_height,capped_width,capped_height,
                    overridden?"debug.output_height":"display.output_height");
                pixel_width=capped_width;pixel_height=capped_height;
                host_sdl_cap_output(pixel_width,pixel_height);
            }
            else if(cap)
                host_logf(HOST_LOG_INFO,"output: the %d-line cap leaves %dx%d as it is",cap,pixel_width,pixel_height);
        }
#endif
#if HALO_RENDER_CAPTURE
        if(host_render_replay_requested())host_render_replay();
#endif
        /* what the guest is told, under either runner (tools/mac_run.py compare-inputs) */
        host_logf(HOST_LOG_INFO,"guest display: width %d, pixels %dx%d",width,pixel_width,pixel_height);
        char env_width[64],env_pixel_width[64],env_pixel_height[64];
        snprintf(env_width,sizeof(env_width),"HALO_DISPLAY_WIDTH=%d",width);
        snprintf(env_pixel_width,sizeof(env_pixel_width),"HALO_DISPLAY_PIXEL_WIDTH=%d",pixel_width);
        snprintf(env_pixel_height,sizeof(env_pixel_height),"HALO_DISPLAY_PIXEL_HEIGHT=%d",pixel_height);
        const char *env[256];size_t env_count=0;
        /* (host_guest_environment_entry: text goes to the game whole, whatever its length) */
        env[env_count++]=host_guest_environment_entry("HALO_DATA_ROOT",data_root);
        env[env_count++]=host_guest_environment_entry("HALO_SAVE_ROOT",save_root);env[env_count++]=env_width;
        env[env_count++]=env_pixel_width;env[env_count++]=env_pixel_height;
        /* This device's profile (profiles/, host_profile.h): its values go to the game as one variable, which
           port_config.c lays under config.toml. Not as the settings' own HALO_ variables, which win over the
           file: a profile never outranks what the player chose. */
        env[env_count++]=host_guest_environment_entry("HALO_DEVICE_PROFILE_VALUES",
            profile_values?profile_values:host_device_profile_install(data_root));
#if !TARGET_OS_TV && !HALO_NATIVE_MAC
        host_ios_orientation_configure();
#endif
        /* the build, for what the game writes beside a recording (input_replay.c), and the folder its automatic
           takes go to */
        env[env_count++]=host_guest_environment_entry("HALO_APP_BUILD",
            [[NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleVersion"] description].UTF8String);
#if HALO_PERF_REPORTS
        /* The menus' SEND LOG row (platform="send_log"): the same CloudKit container as the reports */
        env[env_count++]="HALO_HOST_SEND_LOG=1";
        (void)host_log_send_available();   /* (arms HALO_SEND_LOG_AUTO in development builds) */
#else
        env[env_count++]=host_log_send_available()?"HALO_HOST_SEND_LOG=1":"HALO_HOST_SEND_LOG=0";
#endif
#if HALO_CLOUD_SAVES
        /* The shared guest only offers cloud controls when this host can sync saves. */
        env[env_count++]="HALO_HOST_CLOUD_SAVES=1";
#else
        env[env_count++]="HALO_HOST_CLOUD_SAVES=0";
#endif
        /* The menus' rows for the Apple TV's remote (platform="tvos") and for a keyboard (platform="keyboard",
           port/linux/src/menu_platform.h): the Mac always has one, an iPad or iPhone one attached now. */
#if TARGET_OS_TV
        env[env_count++]="HALO_HOST_TVOS=1";
#else
        env[env_count++]="HALO_HOST_TVOS=0";
#endif
#if TARGET_OS_VISION
        env[env_count++]="HALO_HOST_VISIONOS=1";
#else
        env[env_count++]="HALO_HOST_VISIONOS=0";
#endif
        /* an iPhone, and its points' pixels: the menus' taller touch targets (input.ui_touch_target,
           port/linux/src/ui_redraw.c) */
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !HALO_NATIVE_MAC
        static char env_phone[48];
        if(host_startup_get()->phone)
        {
            snprintf(env_phone,sizeof(env_phone),"HALO_HOST_PHONE_SCALE=%.2f",host_startup_get()->screen_scale);
            env[env_count++]=env_phone;
        }
#endif
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
        env[env_count++]="HALO_HOST_KEYBOARD=1";
#elif TARGET_OS_IOS
        {
            Class keyboard_class=NSClassFromString(@"GCKeyboard");
            id keyboard=keyboard_class?((id(*)(id,SEL))objc_msgSend)(keyboard_class,NSSelectorFromString(@"coalescedKeyboard")):nil;
            env[env_count++]=keyboard?"HALO_HOST_KEYBOARD=1":"HALO_HOST_KEYBOARD=0";
        }
#else
        env[env_count++]="HALO_HOST_KEYBOARD=0";
#endif
        mkdir("recordings",0755);
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
        /* the Mac app can end itself, so its menus keep Quit (menu_files.c's platform="quit"); on an iPhone, an
           iPad, an Apple TV and a Vision Pro the system closes the app and the menus have none */
        env[env_count++]="HALO_APP_CAN_QUIT=1";
        /* The Mac app alone honors display.frame_rate, so its menus alone show
           the Frame Rate row (platform="mac_app", port/linux/src/menu_platform.h),
           with the display's own highest rate among its choices
           (port/linux/game/menu_tags.c). */
        static char env_max_fps[48];
#if HALO_NATIVE_MAC
        snprintf(env_max_fps,sizeof(env_max_fps),"HALO_DISPLAY_MAX_FPS=%.0f",host_startup_get()->maximum_frames_per_second);
#else
        snprintf(env_max_fps,sizeof(env_max_fps),"HALO_DISPLAY_MAX_FPS=%ld",(long)host_startup_get()->maximum_frames_per_second);
#endif
        env[env_count++]="HALO_HOST_MAC=1";env[env_count++]=env_max_fps;
#endif
#if TARGET_OS_VISION
        /* The aspect is pinned to 16:9, since a visionOS window's size is only a request and the game takes its aspect
           from the first drawable it sees. */
        env[env_count++]="HALO_SCREEN_WIDTH=852";
#endif
        /* Choose the guest renderer before its environment snapshot and window creation. Import uses Metal's private
           offscreen target even in a both-backend development build; the saved renderer setting stays unchanged. */
        const char *launch_renderer=getenv("HALO_RENDERER");
        const char *guest_renderer=host_map_pictures_import_stage()?"metal":
            host_renderer_guest_value(TARGET_OS_VISION,TARGET_OS_TV,launch_renderer);
        if(guest_renderer){
            env[env_count++]=host_guest_environment_entry("HALO_RENDERER",guest_renderer);
#if HALO_METAL_ONLY
            host_logf(HOST_LOG_INFO,"renderer: Metal-only build forces Metal for the game window and GPU backend");
#elif TARGET_OS_TV
            host_logf(HOST_LOG_INFO,"tvOS: HALO_RENDERER=%s from the launch's environment",guest_renderer);
#endif
        }
#if TARGET_OS_TV || TARGET_OS_VISION
        char env_render[64];
        /* A build made with tools/ios_build.py --render-height N draws at N whatever the device's profile says
           (0, the default: the profile's display.render_height and display.render_scale). */
        int render_height=[[NSBundle.mainBundle objectForInfoDictionaryKey:@"HaloRenderHeight"] intValue];
#if TARGET_OS_TV
        /* (the Apple TV HD's 540 is its profile's: profiles/apple-tv-hd.toml) */
        /* a launch's own HALO_RENDER_HEIGHT, to measure another height without a rebuild */
        if(getenv("HALO_RENDER_HEIGHT")&&atoi(getenv("HALO_RENDER_HEIGHT"))>0)render_height=atoi(getenv("HALO_RENDER_HEIGHT"));
#endif
        if(render_height>0){snprintf(env_render,sizeof(env_render),"HALO_RENDER_HEIGHT=%d",render_height);env[env_count++]=env_render;}
#endif
        if(benchmark_suite&&*benchmark_suite)
            env[env_count++]=host_guest_environment_entry("HALO_BENCHMARK_SUITE",benchmark_suite);
#if HALO_NATIVE_MAC && defined(HALO_DEVELOPMENT_HOOKS)
        /* photo mode (development builds): the guest gets only named variables, so HALO_PHOTO_MODE from the launch must be passed on */
        const char *photo_mode=getenv("HALO_PHOTO_MODE");
        if(photo_mode&&*photo_mode)env[env_count++]=host_guest_environment_entry("HALO_PHOTO_MODE",photo_mode);
        /* debug.map_pictures_render likewise: HALO_MAP_PICTURES_RENDER from the launch is passed on */
        const char *map_pictures=getenv("HALO_MAP_PICTURES_RENDER");
        if(map_pictures&&*map_pictures)env[env_count++]=host_guest_environment_entry("HALO_MAP_PICTURES_RENDER",map_pictures);
#endif
        /* Every other HALO_ variable of the launch's environment (devicectl's --environment-variables, Xcode's scheme)
           is passed on: a setting's variable wins over config.toml for that launch, as on the Mac runner, and a
           benchmark suite takes every setting this way. Names the host owns are refused (host_guest_environment.c). */
        {
            extern char **environ;
            struct host_guest_environment_result passed;
            env_count=host_guest_environment_pass_on(env,env_count,sizeof(env)/sizeof(env[0])-2,environ,&passed,launch_variable_note);
            if(passed.passed||passed.refused||passed.dropped)
                host_logf(passed.dropped?HOST_LOG_WARN:HOST_LOG_INFO,"launch environment: %zu HALO_ variables passed on to the game, %zu refused (the host's own), %zu dropped (no room)",
                    passed.passed,passed.refused,passed.dropped);
        }
        env[env_count++]="TZ=UTC0";env[env_count++]=NULL;
        uint32_t *environment=host_low_map(sizeof(uint32_t)*env_count,PROT_READ|PROT_WRITE);
        for(size_t i=0;i<env_count-1;i++)environment[i]=copy_string(env[i]);environment[env_count-1]=0;
        uint32_t *arguments=host_low_map(8,PROT_READ|PROT_WRITE);arguments[0]=copy_string("halo");arguments[1]=0;
        struct halo_guest_boot *boot=host_low_map(sizeof(*boot),PROT_READ|PROT_WRITE);
        *boot=(struct halo_guest_boot){1,guest_pointer(arguments),guest_pointer(environment),0x4000};
        size_t stack_size=16*1024*1024;
        void *stack=host_low_map(stack_size+0x4000,PROT_READ|PROT_WRITE);
        if(!stack)host_crash("could not allocate game stack");mprotect(stack,0x4000,PROT_NONE);
        /* (machines of different network versions cannot play together: the log of each says which it is) */
        host_logf(HOST_LOG_INFO,"network version %d",HALO_PORT_NETWORK_VERSION);
        /* the saves are compared with iCloud's before the game reads them, and not replaced after */
        host_cloud_saves_before_game();
        host_logf(HOST_LOG_INFO,"entering guest at %08x, data %s",host_image.header->start,data_root);
        host_shader_upload_prepare();
#if HALO_NATIVE_MAC || TARGET_OS_TV || TARGET_OS_VISION || (TARGET_OS_IOS && !TARGET_OS_MACCATALYST)
        if (host_game_thread_enabled()) {
            game_thread_run((uintptr_t)host_pointer(host_image.header->start),guest_pointer(boot),host_arena,(char *)stack+stack_size+0x4000);
            /* SDLUIKitDelegate/SDLUIKitSceneDelegate support setup-only main:
               returning resumes UIApplicationMain without quitting SDL. */
            return 0;
        }
#endif
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION
        /* the game runs on the main thread when the game thread is off; game_thread_main installs it otherwise */
        host_present_stall_install();
#endif
        host_guest_on_stack((uintptr_t)host_pointer(host_image.header->start),guest_pointer(boot),host_arena,(char *)stack+stack_size+0x4000);
    }
    return 0;
}
