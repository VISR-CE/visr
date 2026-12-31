/* AppKit adapters for the native host. SDL retains its Cocoa delegate and window. */
#import "host_text.h"
#include "host_startup.h"
#include "host_pad_latch.h"
#include "host_gamepad_merge.h"
#import <AppKit/AppKit.h>
#import <QuartzCore/QuartzCore.h>
#include <SDL3/SDL.h>
#include <SDL3/SDL_metal.h>
#include "host_macos.h"
#include "../linux/src/photo_overlay.h"
#include "ios_host.h"
#include "host_auto_pause.h"
#include "host_external.h"
#include "host_duo_dual.h"
#include "host_config.h"
#include "host_topology_model.h"
#include "host_external_session.h"
#include "host_benchmark.h"
#include "host_shader_upload.h"
#include "host_frame_counter_stats.h"
#include "host_main_thread.h"
#include "host_turn_warp.h"
#include "host_modal_wait.h"
#include "host_game_thread.h"
#include "host_asleep_clock.h"
#include "../ios/host/host_player_text.h"
#include <stdatomic.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

void host_macos_menu_add(NSMenu *bar);
static atomic_int modal_depth;
static _Atomic double cached_refresh_rate = 60.0;
static void require_main(void) {
    if (!NSThread.isMainThread) host_crash("Native AppKit window access requires the main thread");
}
static NSWindow *game_window(void) {
    require_main();
    SDL_Window *window = host_sdl_window();
    return window ? (__bridge NSWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),
        SDL_PROP_WINDOW_COCOA_WINDOW_POINTER, NULL) : nil;
}

NSWindow *host_macos_game_window(void)
{
	return game_window();
}
const char *host_macos_data_root(void) {
    static char root[4096];
    NSString *path = NSProcessInfo.processInfo.environment[@"HALO_DATA_ROOT"];
    if (!path.length) {
        const char *support = host_startup_get()->application_support_root;
        NSString *base = support[0] ? @(support) : NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory,
            NSUserDomainMask, YES).firstObject;
        path = [base stringByAppendingPathComponent:NSBundle.mainBundle.bundleIdentifier];
    }
    NSError *error = nil;
    if (![path isAbsolutePath] || ![NSFileManager.defaultManager createDirectoryAtPath:path
        withIntermediateDirectories:YES attributes:nil error:&error])
        host_fatal("Could not create the native app's data folder: " HOST_LOG_PRIVATE,
            error.localizedDescription.UTF8String ?: "expected an absolute path");
    if (!path.fileSystemRepresentation || strlen(path.fileSystemRepresentation) >= sizeof(root))
        host_fatal("The native app's data folder path is too long");
    snprintf(root, sizeof(root), "%s", path.fileSystemRepresentation);
    return root;
}
@interface VISRMacActions : NSObject
- (void)about:(id)sender;
- (void)quit:(id)sender;
@end
@implementation VISRMacActions
- (void)about:(id)sender {
    (void)sender;
    /* The standard panel: the app's icon, name, version and build from Info.plist, with the website as credits. */
    NSMutableParagraphStyle *centered = [NSMutableParagraphStyle new];
    centered.alignment = NSTextAlignmentCenter;
    NSAttributedString *credits = [[NSAttributedString alloc] initWithString:@"visr.gg" attributes:@{
        NSLinkAttributeName: [NSURL URLWithString:@"https://visr.gg/"],
        NSFontAttributeName: [NSFont systemFontOfSize:NSFont.smallSystemFontSize],
        NSParagraphStyleAttributeName: centered,
    }];
    [NSApp orderFrontStandardAboutPanelWithOptions:@{ NSAboutPanelOptionCredits: credits }];
    [NSApp activateIgnoringOtherApps:YES];
}
- (void)quit:(id)sender {
    (void)sender;
    SDL_Event event = { .type = SDL_EVENT_QUIT };
    SDL_PushEvent(&event);
}
@end
void host_macos_install(void) {
    host_main_sync(^{
        require_main();
        /* SDL must create its Cocoa application/delegate before an open panel creates NSApp. */
        SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS,"0");
        if (!SDL_Init(SDL_INIT_VIDEO|SDL_INIT_AUDIO|SDL_INIT_GAMEPAD))
            host_fatal("SDL initialization: %s",SDL_GetError());
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    });
}
/* the game's Metal view and its window, for metal_view_resized */
static __weak NSView *metal_view;
static SDL_WindowID metal_window;
/* What SDL's own view does at a resize (updateDrawableSize in SDL_cocoametalview.m), with SMOOTH VIEW's presenter kept
   out of the layer. A watch and not the event loop: during a live resize the main thread is inside AppKit's loop. */
static bool SDLCALL metal_view_resized(void *context, SDL_Event *event) {
    (void)context;
    if (event->type != SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED || event->window.windowID != metal_window) return true;
    require_main();
    NSView *view = metal_view;
    CAMetalLayer *layer = (CAMetalLayer *)view.layer;
    NSSize size = view.bounds.size, pixels = size;
    if (!layer || size.width <= 0.0 || size.height <= 0.0) return true;
    if (SDL_GetWindowFlags(SDL_GetWindowFromID(metal_window)) & SDL_WINDOW_HIGH_PIXEL_DENSITY)
        pixels = [view convertSizeToBacking:size];
    CGFloat scale = pixels.height / size.height;
    CGSize drawable = NSSizeToCGSize(pixels);
    if (layer.contentsScale == scale && CGSizeEqualToSize(layer.drawableSize, drawable)) return true;
    host_turn_warp_pause();
    layer.contentsScale = scale;
    layer.drawableSize = drawable;
    host_turn_warp_resume();
    return true;
}
void host_macos_metal_view_ready(void *sdl_window, void *view) {
    require_main();
    static bool watching;
    metal_view = (__bridge NSView *)view;
    metal_window = SDL_GetWindowID(sdl_window);
    if (!watching) watching = SDL_AddEventWatch(metal_view_resized, NULL);
    if (!watching) host_logf(HOST_LOG_ERROR, "The Metal layer will not follow the window's size: %s", SDL_GetError());
}
/* The player was taken away from the game (main thread): a local game pauses, once (host_auto_pause.h).
   Another app in front leaves a game in view running only if a controller could still play it. */
static void pause_for(enum host_auto_pause_mac_event event) {
    NSWindow *window = game_window();
    int visible = window && !window.miniaturized && !NSApp.hidden &&
        (window.occlusionState & NSWindowOcclusionStateVisible) != 0;
    int pads = 0;
    SDL_free(SDL_GetGamepads(&pads));
    if (host_auto_pause_mac_wanted(event, visible, pads,
            SDL_GetHintBoolean(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, false)))
        host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS);
}
static void pause_observers_install(void) {
    static NSMutableArray *observers;
    if (observers) return;
    observers = [NSMutableArray array];
    NSNotificationCenter *app = NSNotificationCenter.defaultCenter, *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    void (^watch)(NSNotificationCenter *, NSNotificationName, enum host_auto_pause_mac_event) =
        ^(NSNotificationCenter *center, NSNotificationName name, enum host_auto_pause_mac_event event) {
            [observers addObject:[center addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
                usingBlock:^(NSNotification *note) {
                    /* a window's own news counts only for the game's window, and occlusion only once it is out of view */
                    if ([note.object isKindOfClass:NSWindow.class]) {
                        NSWindow *window = note.object;
                        if (window != game_window()) return;
                        if ([note.name isEqualToString:NSWindowDidChangeOcclusionStateNotification] &&
                            (window.occlusionState & NSWindowOcclusionStateVisible) != 0) return;
                    }
                    pause_for(event);
                }]];
        };
    watch(app, NSApplicationDidResignActiveNotification, HOST_AUTO_PAUSE_MAC_INACTIVE);
    watch(app, NSApplicationDidHideNotification, HOST_AUTO_PAUSE_MAC_UNSEEN);
    watch(app, NSWindowDidMiniaturizeNotification, HOST_AUTO_PAUSE_MAC_UNSEEN);
    watch(app, NSWindowDidChangeOcclusionStateNotification, HOST_AUTO_PAUSE_MAC_UNSEEN);
    watch(workspace, NSWorkspaceScreensDidSleepNotification, HOST_AUTO_PAUSE_MAC_UNSEEN);
    watch(workspace, NSWorkspaceWillSleepNotification, HOST_AUTO_PAUSE_MAC_UNSEEN);
}
void host_macos_window_ready(void *sdl_window) {
    host_main_sync(^{
        require_main();
        (void)sdl_window;
        host_macos_refresh_rate();
        pause_observers_install();
        static id screen_observer, rate_observer;
        if (!screen_observer) {
            NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
            screen_observer = [center addObserverForName:NSWindowDidChangeScreenNotification
                object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
                    (void)note; host_macos_refresh_rate();
                }];
            rate_observer = [center addObserverForName:NSApplicationDidChangeScreenParametersNotification
                object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
                    (void)note; host_macos_refresh_rate();
                }];
        }
        static VISRMacActions *actions;
        if (actions) return;
        actions = [VISRMacActions new];
        NSMenu *bar = [NSMenu new];
        NSMenuItem *application = [NSMenuItem new];
        [bar addItem:application];
        NSMenu *menu = [[NSMenu alloc] initWithTitle:@"VISR"];
        NSMenuItem *about = [[NSMenuItem alloc] initWithTitle:host_player_text(_text_mac_about) action:@selector(about:) keyEquivalent:@""];
        about.target = actions;
        [menu addItem:about];
        [menu addItem:NSMenuItem.separatorItem];
        NSMenuItem *quit = [[NSMenuItem alloc] initWithTitle:host_player_text(_text_mac_quit) action:@selector(quit:) keyEquivalent:@"q"];
        quit.target = actions;
        [menu addItem:quit];
        application.submenu = menu;
        host_macos_menu_add(bar);
        NSApp.mainMenu = bar;
        [NSApp activateIgnoringOtherApps:YES];
    });
}
double host_macos_refresh_rate(void) {
    if (!NSThread.isMainThread) return atomic_load(&cached_refresh_rate);
    SDL_Window *window = host_sdl_window();
    SDL_DisplayID display = window ? SDL_GetDisplayForWindow(window) : SDL_GetPrimaryDisplay();
    const SDL_DisplayMode *mode = SDL_GetCurrentDisplayMode(display);
    NSScreen *screen = game_window().screen ?: NSScreen.mainScreen;
    double rate = mode && mode->refresh_rate > 0 ? mode->refresh_rate : screen.maximumFramesPerSecond;
    if (rate < 60.0) rate = 60.0;
    atomic_store(&cached_refresh_rate,rate);
    return rate;
}
static void display_pixel_size(CGDirectDisplayID display, int *width, int *height) {
    CGDisplayModeRef mode = display ? CGDisplayCopyDisplayMode(display) : NULL;
    /* CGDisplayPixelsWide/High can return logical dimensions on Retina displays. */
    *width = mode ? (int)CGDisplayModeGetPixelWidth(mode) : 0;
    *height = mode ? (int)CGDisplayModeGetPixelHeight(mode) : 0;
    if (mode) CGDisplayModeRelease(mode);
}
void host_macos_screen_size(int *width, int *height) {
    host_main_sync(^{
        require_main();
        NSScreen *screen = game_window().screen ?: NSScreen.mainScreen;
        CGDirectDisplayID display = [screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue];
        display_pixel_size(display, width, height);
    });
}
CADisplayLink *host_macos_display_link(id target, SEL selector) {
    __block CADisplayLink *link;
    host_main_sync(^{
        require_main();
        NSWindow *window = game_window();
        if (!window) host_fatal("The native display clock has no SDL window");
        /* NSWindow's display link follows the window across screens. It does not take over its delegate. */
        link = [window displayLinkWithTarget:target selector:selector];
    });
    return link;
}
int host_alert(const char *title, const char *message, const char *first, const char *second) {
    /* off main without the game thread, decline as before */
    if (!host_on_main_thread() && !host_game_thread_enabled()) return -1;
    if (!host_on_main_thread()) {
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        __block int answer;
        host_main_async(^{
            answer = host_alert(title, message, first, second);
            dispatch_semaphore_signal(done);
        });
        dispatch_semaphore_wait(done, DISPATCH_TIME_FOREVER);
        return answer;
    }
    NSAlert *alert = [NSAlert new];
    alert.messageText = host_text(title ?: "VISR"); alert.informativeText = host_text(message);
    [alert addButtonWithTitle:host_text(first ?: player_text(_text_common_ok))];
    if (second) [alert addButtonWithTitle:host_text(second)];
    modal_depth++;
    NSModalResponse result = [alert runModal];
    modal_depth--;
    return result == NSAlertFirstButtonReturn ? 0 : 1;
}
int host_window_up(void) { return modal_depth != 0; }
int posix_show_invite(const char *link, const char *code) { (void)link; (void)code; return 0; }
void posix_update_invite(const char *link, const char *code) { (void)link; (void)code; }
void posix_invite_menu_ready(void) {}
/* The link goes to the pasteboard and nothing else happens here: the caller is the game's thread with a lobby that
   other players are in, and a modal alert held it (and so the hosted game) until OK was pressed. The menus say that
   the link was copied, with the game's own notice (menu_functions.c). */
int posix_share_link(const char *link) {
    if (!link) return 0;
    __block BOOL copied;
    host_main_sync(^{
        require_main();
        [NSPasteboard.generalPasteboard clearContents];
        copied = [NSPasteboard.generalPasteboard setString:@(link) forType:NSPasteboardTypeString];
    });
    return copied ? 1 : 0;
}
void host_ios_touch_initialize(void) {}
void host_ios_touch_attach(SDL_Window *window) { host_macos_window_ready(window); }
void host_ios_touch_reset(void) { host_pad_latch_reset(); }
void host_touch_replay_active(int active) { host_auto_pause_replay(active); host_menu_pointer_block(active); }
/* the host's own Start for player one: the shared press (host_auto_pause.h), read by XInputGetState */
int host_ios_touch_pause(void) { return host_auto_pause_press(); }
/* (no touch controls on the Mac; host_sdl.c forwards VISR_TOUCH_GAMEPLAY on every platform) */
void host_ios_touch_gameplay_changed(int gameplay) { (void)gameplay; }
/* (no virtual pad: every controller has a port of its own) */
int host_ios_gamepads(uint32_t *out, int capacity) {
    static struct host_gamepad_merge merge;
    if (capacity <= 0 || !out) return 0;
    return host_gamepad_merge_enumerate(&merge, out, capacity, NULL, NULL, NULL);
}
SDL_Gamepad *host_ios_gamepad_physical(SDL_Gamepad *pad) { return pad; }
uint32_t host_ios_gamepad_id(SDL_Gamepad *pad) { return SDL_GetGamepadID(pad); }
int host_ios_gamepad_type(SDL_Gamepad *pad) { return SDL_GetGamepadType(pad); }
int host_ios_gamepad_axis(SDL_Gamepad *pad, int axis) { return host_pad_axis(pad, axis); }
int host_ios_gamepad_button(SDL_Gamepad *pad, int button) { return host_pad_button(pad, button); }
void host_lifecycle_install(void) {}
int host_lifecycle_in_background(void) { return 0; }
int host_lifecycle_held_on_screen(void) { return 0; }
void host_lifecycle_hold(void (*before_waiting)(void)) { (void)before_waiting; }
/* Native Mac play keeps running outside the foreground, so there is no stay in the background to subtract from the
   game's clock as the devices do. It still stops while the Mac sleeps, and that time is subtracted instead. */
unsigned long long host_lifecycle_background_milliseconds(void) {
    static struct host_asleep_clock asleep;
    /* Read in this order: a thread stopped between the two readings makes the difference smaller, which is dropped,
       where the other order would add the stop to the time asleep for good. */
    unsigned long long continuous = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    unsigned long long awake = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    return host_asleep_clock_milliseconds(&asleep, continuous, awake);
}
void host_external_install(void) {}
void host_external_attach(void *window, int metal) { (void)metal; host_macos_window_ready(window); }
void host_external_poll(void) {
    /* SDL pumps AppKit on this thread; refresh the worker cache even without a mode notification. */
    host_macos_refresh_rate();
}
/* (no second display; the frame still tells the pause gate what Start would do) */
void host_external_commit(int allow_pause) { host_lifecycle_pause_frame(allow_pause); }
int host_external_active(void) { return 0; }
int host_external_audio_interrupted(void) { return 0; }   /* (macOS does not interrupt an app's sound) */
void host_duo_dual_viewports(uint32_t count, const float *rects) { (void)count; (void)rects; }
void host_duo_dual_local_players(uint32_t count) { (void)count; }
/* (debug.duo_dual_simulate shows the question here too, to check the campaign maps' share of the menus; the Mac has no
second display, so an answer only closes it) */
static bool duo_simulated(const char *permission) {
    char value[16];

    host_config_string("debug.duo_dual_simulate", "false", value, sizeof(value));
    if (strcmp(value, "true") || !permission) return !strcmp(value, "true");
    host_config_string("debug.duo_dual_simulate_permission", "granted", value, sizeof(value));
    return !strcmp(value, permission);
}
bool host_duo_dual_able(void) { return duo_simulated(NULL); }
static _Atomic bool duo_answered;
bool host_duo_dual_question(void) { return !atomic_load(&duo_answered) && duo_simulated("unasked"); }
void host_duo_dual_answer(uint32_t yes) { (void)yes; atomic_store(&duo_answered, true); }
bool host_duo_dual_closed(void) { return false; }
bool host_duo_dual_notice_take(void) { return false; }
bool host_duo_dual_cover_insets(float *out) { (void)out; return false; }
int host_duo_dual_holes(float *out) { (void)out; return 0; }
bool host_duo_dual_view_displays(struct halo_view_display *out) {
    (void)out;
    return false;
}
int host_external_size(int *width, int *height) { (void)width; (void)height; return 0; }
int host_external_picture_place(struct host_picture_place *out) { (void)out; return 0; }
void host_external_safe_insets(float *insets) { insets[0] = insets[1] = insets[2] = insets[3] = 0.0f; }
void *host_external_phone_layer(void) { return NULL; }
void *host_external_screen(void) {
    __block void *screen;
    host_main_sync(^{ screen = (__bridge void *)game_window().screen; });
    return screen;
}
double host_external_companion_dim(void) { return 0; }
void host_external_snapshot(struct host_external_snapshot *out) {
    host_main_sync(^{
        require_main();
        memset(out, 0, sizeof(*out));
        SDL_Window *window = host_sdl_window();
        if (window) SDL_GetWindowSizeInPixels(window, &out->width, &out->height);
        out->refresh_hertz = (int)host_macos_refresh_rate();
        snprintf(out->name, sizeof(out->name), "Mac game window");
        snprintf(out->reason, sizeof(out->reason), "native");
    });
}
/* (the Mac game window is a window: no external display and nothing to mirror) */
void host_external_device_screen(struct host_device_screen *out) { memset(out, 0, sizeof(*out)); }
void host_external_topology_now(struct host_topology *out) {
    struct host_topology_facts facts;
    memset(&facts, 0, sizeof(facts));
    host_topology_derive(&facts, NULL, out);
}
void host_external_displays(struct host_external_displays *out) {
    memset(out, 0, sizeof(*out));
    out->accessory_available = -1;
    out->use = HOST_EXTERNAL_DISPLAY_NONE;
}
int host_external_cycle(int direction) { (void)direction; return 0; }
int host_external_force(const char *mode) { return !mode || !*mode || !strcmp(mode, "preferred"); }
int host_external_ready(void) { return 1; }
void host_external_mode_label(char *text, size_t size) { snprintf(text, size, "Mac game window"); }
void host_extra_scene_poll(void) {}
void host_extra_scene_test(void) {}
int host_scene_is_games(void *scene) { (void)scene; return 1; }
/* Native reports remain in the data folder; do not open a local HTTP server or another app. */
/* Native Mac uses the same progress snapshot as the UIKit tester screen. */
static NSView *benchmark_progress_view;
static NSTextField *benchmark_progress_label;
static NSTimer *benchmark_progress_timer;
static void benchmark_progress_refresh(void) {
    struct host_benchmark_progress progress;
    host_benchmark_progress(&progress);
    benchmark_progress_view.hidden = !host_benchmark_progress_visible(&progress);
    if (benchmark_progress_view.hidden) return;
    char detail[512];
    host_benchmark_progress_detail(&progress, detail, sizeof(detail));
    benchmark_progress_label.stringValue = [NSString stringWithFormat:@"%@\n\n%@\n\n%@",
        host_text(progress.title[0] ? progress.title : player_text(_text_benchmark_getting_ready)), host_text(detail),
        host_player_text(_text_benchmark_keep_open)];
}
void host_benchmark_overlay_presented(int presented) {
    void (^update)(void) = ^{ benchmark_progress_view.hidden = presented != 0; benchmark_progress_refresh(); };
    host_main_sync(update);
}
void host_benchmark_overlay_show(int visible) {
    if (!host_on_main_thread()) {
        host_main_async(^{ host_benchmark_overlay_show(visible); });
        return;
    }
    if (!visible) {
        [benchmark_progress_timer invalidate]; benchmark_progress_timer = nil;
        [benchmark_progress_view removeFromSuperview]; benchmark_progress_view = nil;
        benchmark_progress_label = nil;
        return;
    }
    if (benchmark_progress_view) return;
    NSView *parent = game_window().contentView;
    if (!parent) return;
    benchmark_progress_view = [[NSView alloc] initWithFrame:parent.bounds];
    benchmark_progress_view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    benchmark_progress_view.wantsLayer = YES;
    benchmark_progress_view.layer.backgroundColor = NSColor.blackColor.CGColor;
    benchmark_progress_label = [NSTextField wrappingLabelWithString:@""];
    benchmark_progress_label.textColor = NSColor.whiteColor;
    benchmark_progress_label.font = [NSFont systemFontOfSize:20];
    benchmark_progress_label.alignment = NSTextAlignmentCenter;
    benchmark_progress_label.translatesAutoresizingMaskIntoConstraints = NO;
    [benchmark_progress_view addSubview:benchmark_progress_label];
    [NSLayoutConstraint activateConstraints:@[
        [benchmark_progress_label.centerYAnchor constraintEqualToAnchor:benchmark_progress_view.centerYAnchor],
        [benchmark_progress_label.leadingAnchor constraintEqualToAnchor:benchmark_progress_view.leadingAnchor constant:24],
        [benchmark_progress_label.trailingAnchor constraintEqualToAnchor:benchmark_progress_view.trailingAnchor constant:-24]]];
    [parent addSubview:benchmark_progress_view];
    benchmark_progress_refresh();
    benchmark_progress_timer = [NSTimer scheduledTimerWithTimeInterval:0.25 repeats:YES block:^(NSTimer *timer) {
        (void)timer; benchmark_progress_refresh();
    }];
}
void host_benchmark_page(const char *path, const char *summary, const char *code, int minutes) {
    (void)code; (void)minutes;
    host_logf(HOST_LOG_INFO, "benchmark report: " HOST_LOG_PRIVATE, path);
    host_alert(player_text(_text_mac_benchmark_complete), summary, player_text(_text_common_ok), NULL);
}

/* The shared bounded statistics keep asynchronous GPU samples on their producer thread. */
static struct host_frame_counter_stats counter;
static NSLock *counter_lock;
static NSTextField *counter_label;
static atomic_int counter_enabled;
static int counter_fixed;
static double counter_first, counter_next;
static NSString *counter_renderer;
void host_frame_counter_stop(void) {
    host_main_sync(^{
        require_main();
        counter_enabled = 0;
        [counter_label removeFromSuperview]; counter_label = nil;
    });
}
void host_frame_counter_start(int fixed, int metal) {
    host_main_sync(^{
        require_main();
        host_frame_counter_stop();
        if (!counter_lock) counter_lock = [NSLock new];
        [counter_lock lock]; host_frame_counter_stats_reset(&counter); [counter_lock unlock];
        counter_fixed = fixed; counter_renderer = metal ? @"Metal" : @"GL";
        counter_first = CACurrentMediaTime(); counter_next = counter_first; counter_enabled = 1;
    });
}
void host_frame_counter_sample(double interval, double cpu, double gpu) {
    if (!atomic_load(&counter_enabled)) return;
    [counter_lock lock];
    host_frame_counter_stats_sample(&counter, interval, cpu, gpu);
    [counter_lock unlock];
}
void host_frame_counter_show(unsigned long frame) {
    host_main_sync(^{
        require_main();
        if (!counter_enabled) return;
        double now = CACurrentMediaTime();
        if (now < counter_next) return;
        counter_next = now + 0.25;
        [counter_lock lock];
        struct host_frame_counter_summary value = host_frame_counter_stats_read(&counter);
        host_frame_counter_stats_reset(&counter); [counter_lock unlock];
        NSView *view = game_window().contentView;
        if (!view) return;
        if (!counter_label) {
            counter_label = [NSTextField labelWithString:@""];
            counter_label.font = [NSFont monospacedDigitSystemFontOfSize:12 weight:NSFontWeightSemibold];
            counter_label.textColor = NSColor.whiteColor; counter_label.backgroundColor = NSColor.blackColor;
            counter_label.drawsBackground = YES; counter_label.frame = NSMakeRect(8, 8, 440, 64);
            [view addSubview:counter_label];
        }
        char clock[160]; host_frame_counter_clock(clock, sizeof(clock), counter_fixed, frame, now - counter_first);
        NSString *cpu=value.cpu_ms>=0 ? [NSString stringWithFormat:@"%.2f ms",value.cpu_ms] : @"n/a";
        NSString *gpu=value.gpu_ms>=0 ? [NSString stringWithFormat:@"%.2f ms",value.gpu_ms] : @"n/a";
        counter_label.stringValue = [NSString stringWithFormat:@"%@ | %s\n%.1f FPS | frame avg %.2f / max %.2f ms\nCPU %@ / GPU %@ (async)",
            counter_renderer, clock, value.fps, value.average_ms, value.worst_ms, cpu, gpu];
    });
}

/* Peek without consuming quit, window, or controller events needed by the guest. */
static int benchmark_notice_stopped(void) {
    int stopped = 0;
    /* AppKit delivers input, but the guest must still receive every SDL event. */
    int count = SDL_PeepEvents(NULL, 0, SDL_PEEKEVENT, SDL_EVENT_FIRST, SDL_EVENT_LAST);
    SDL_Event *events = count > 0 ? SDL_malloc((size_t)count * sizeof(*events)) : NULL;
    if (events) {
        count = SDL_PeepEvents(events, count, SDL_PEEKEVENT, SDL_EVENT_FIRST, SDL_EVENT_LAST);
        for (int i = 0; i < count; i++) {
            SDL_Event *event = &events[i];
            if (event->type == SDL_EVENT_QUIT || event->type == SDL_EVENT_WINDOW_CLOSE_REQUESTED ||
                (event->type == SDL_EVENT_KEY_DOWN && event->key.key == SDLK_ESCAPE) ||
                (event->type == SDL_EVENT_GAMEPAD_BUTTON_DOWN && event->gbutton.button == SDL_GAMEPAD_BUTTON_BACK))
                stopped = 1;
        }
        SDL_free(events);
    }
    return stopped || host_benchmark_finish_requested();
}

int host_benchmark_notice(const char *heading, const char *detail, double seconds, int (*until)(void)) {
    __block NSPanel *panel;
    __block double end;
    __block int stopped = 0;
    host_main_sync(^{
        panel=[[NSPanel alloc]initWithContentRect:NSMakeRect(0,0,520,160)
            styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
        panel.title=@(heading ?: "VISR");
        NSTextField *text=[NSTextField wrappingLabelWithString:@(detail ?: "")];
        text.frame=NSMakeRect(20,20,480,120);[panel.contentView addSubview:text];
        [panel center];[panel makeKeyAndOrderFront:nil];
        end=CACurrentMediaTime()+seconds;
    });
    if (!host_on_main_thread()) {
        host_modal_wait(0.01, ^bool {
            if (CACurrentMediaTime() >= end || (until && until())) return true;
            SDL_PumpEvents();
            stopped = benchmark_notice_stopped();
            return stopped != 0;
        });
    } else {
        while(CACurrentMediaTime()<end && !(until && until())) {
            @autoreleasepool {
                SDL_PumpEvents();
                stopped = benchmark_notice_stopped();
                if(stopped)break;
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
            }
        }
    }
    host_main_sync(^{ [panel orderOut:nil]; });
    return stopped || host_benchmark_finish_requested();
}

#if defined(HALO_DEVELOPMENT_HOOKS)
/* The landmark reticle: how long it flashes red after G records a landmark, and its size in points (a cross with
   arms from RETICLE_GAP to RETICLE_ARM out of the center; the flash adds a ring of RETICLE_RING radius). */
static const CFTimeInterval LANDMARK_FLASH_SECONDS = 0.3, PHOTO_NOTICE_SECONDS = 4;
static const CGFloat RETICLE_ARM = 10, RETICLE_GAP = 3, RETICLE_RING = 14, RETICLE_OUTLINE_WIDTH = 3;

/* A sibling of the Metal drawable: guides never enter camera captures or render targets. */
@interface VISRPhotoGuides : NSView
@property(nonatomic) struct photo_overlay_state state;
@property(nonatomic) CFTimeInterval flashUntil;
@property(nonatomic) CFTimeInterval noticeUntil;
@end
@implementation VISRPhotoGuides
- (NSView *)hitTest:(NSPoint)point { (void)point; return nil; }
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)dirty {
    (void)dirty;
    struct photo_overlay_state state = self.state;
    NSString *text = [NSString stringWithFormat:@"Photo mode | FOV %.2f rad (%.1f°) | speed %d (%.4g×) | roll %+.1f°%@",
        state.fov, state.fov * 180.0 / M_PI, state.speed, pow(2.0, state.speed), state.roll_degrees,
        state.landmarks ? [NSString stringWithFormat:@" | G landmarks %d", state.landmarks] : @""];
    [text drawAtPoint:NSMakePoint(12, 12) withAttributes:@{
        NSFontAttributeName: [NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular],
        NSForegroundColorAttributeName: NSColor.whiteColor,
        NSBackgroundColorAttributeName: [NSColor.blackColor colorWithAlphaComponent:0.8]
    }];
    [self drawNotice];
    [self drawLandmarkReticle];
    if (!state.guides) return;
    CGFloat width = MIN(self.bounds.size.width, self.bounds.size.height * 2.0);
    CGFloat height = width / 2.0;
    NSRect master = NSMakeRect((self.bounds.size.width-width)/2, (self.bounds.size.height-height)/2, width, height);
    NSRect safe = NSMakeRect(NSMidX(master)-height*1.23/2, master.origin.y, height*1.23, height);
    /* D assumes a square tile centered on focus, clamped to the master frame. */
    CGFloat x = MIN(MAX(state.focus_x * width - height/2, 0), width-height);
    NSRect tile = NSMakeRect(master.origin.x+x, master.origin.y, height, height);
    NSRect frames[] = {master, safe, tile};
    NSColor *colors[] = {NSColor.whiteColor, NSColor.systemYellowColor, NSColor.systemCyanColor};
    for (int i=0; i<3; i++) {
        [colors[i] setStroke];
        NSBezierPath *path = [NSBezierPath bezierPathWithRect:NSInsetRect(frames[i], 1, 1)];
        path.lineWidth = 1;
        if (i == 2) { CGFloat dash[] = {5, 4}; [path setLineDash:dash count:2 phase:0]; }
        [path stroke];
    }
}
- (void)drawNotice {
    static NSString *const messages[] = {
        [PHOTO_NOTICE_OUTSIDE_MAP] = @"Not saved: the camera is outside the map",
        [PHOTO_NOTICE_BACKUP_FAILED] = @"Not saved: the current framing could not be backed up",
        [PHOTO_NOTICE_FRAMING_IGNORED] = @"A framing was damaged or outside the map and was skipped (see the log)",
    };
    int code = self.state.notice & 0xff;
    if (CACurrentMediaTime() >= self.noticeUntil || code <= 0 || code >= (int)(sizeof(messages) / sizeof(messages[0])) || !messages[code]) return;
    NSDictionary *attributes = @{
        NSFontAttributeName: [NSFont monospacedSystemFontOfSize:16 weight:NSFontWeightSemibold],
        NSForegroundColorAttributeName: NSColor.whiteColor,
        NSBackgroundColorAttributeName: [NSColor.systemRedColor colorWithAlphaComponent:0.85]
    };
    NSSize size = [messages[code] sizeWithAttributes:attributes];
    [messages[code] drawAtPoint:NSMakePoint(round((self.bounds.size.width - size.width) / 2), 40) withAttributes:attributes];
}
/* The camera center, where G casts its landmark ray. The game view is centered in the window (the letterbox
   bars are symmetric), so the window center is the ray origin's projection. Black under white reads on any
   scene. */
- (void)drawLandmarkReticle {
    BOOL flash = CACurrentMediaTime() < self.flashUntil;
    NSPoint c = NSMakePoint(round(NSMidX(self.bounds)) + 0.5, round(NSMidY(self.bounds)) + 0.5);
    NSBezierPath *cross = [NSBezierPath bezierPath];
    [cross moveToPoint:NSMakePoint(c.x - RETICLE_ARM, c.y)]; [cross lineToPoint:NSMakePoint(c.x - RETICLE_GAP, c.y)];
    [cross moveToPoint:NSMakePoint(c.x + RETICLE_GAP, c.y)]; [cross lineToPoint:NSMakePoint(c.x + RETICLE_ARM, c.y)];
    [cross moveToPoint:NSMakePoint(c.x, c.y - RETICLE_ARM)]; [cross lineToPoint:NSMakePoint(c.x, c.y - RETICLE_GAP)];
    [cross moveToPoint:NSMakePoint(c.x, c.y + RETICLE_GAP)]; [cross lineToPoint:NSMakePoint(c.x, c.y + RETICLE_ARM)];
    cross.lineCapStyle = NSLineCapStyleButt;
    NSColor *outline = [NSColor.blackColor colorWithAlphaComponent:0.9], *mark = flash ? NSColor.systemRedColor : NSColor.whiteColor;
    [outline setStroke]; cross.lineWidth = RETICLE_OUTLINE_WIDTH; [cross stroke];
    [mark setStroke]; cross.lineWidth = 1; [cross stroke];
    if (!flash) return;
    NSBezierPath *ring = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(c.x - RETICLE_RING, c.y - RETICLE_RING,
        2 * RETICLE_RING, 2 * RETICLE_RING)];
    [outline setStroke]; ring.lineWidth = RETICLE_OUTLINE_WIDTH; [ring stroke];
    [mark setStroke]; ring.lineWidth = 1; [ring stroke];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(LANDMARK_FLASH_SECONDS * NSEC_PER_SEC)),
        dispatch_get_main_queue(), ^{ self.needsDisplay = YES; });
}
@end

void host_macos_photo_overlay(const struct photo_overlay_state *state) {
    static VISRPhotoGuides *overlay;
    static struct photo_overlay_state previous;
    static BOOL shown;
    struct photo_overlay_state next = *state;
    if (shown && !memcmp(&next, &previous, sizeof(next))) return;
    previous = next; shown = YES;
    dispatch_async(dispatch_get_main_queue(), ^{
        NSView *parent = game_window().contentView;
        if (next.fov <= 0) { overlay.hidden = YES; return; }
        if (!overlay) {
            overlay = [[VISRPhotoGuides alloc] initWithFrame:parent.bounds];
            overlay.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
            overlay.wantsLayer = YES;
            [parent addSubview:overlay positioned:NSWindowAbove relativeTo:nil];
        }
        if (next.landmarks && next.landmarks != overlay.state.landmarks)
            overlay.flashUntil = CACurrentMediaTime() + LANDMARK_FLASH_SECONDS;
        if (next.notice && next.notice != overlay.state.notice) {
            overlay.noticeUntil = CACurrentMediaTime() + PHOTO_NOTICE_SECONDS;
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(PHOTO_NOTICE_SECONDS * NSEC_PER_SEC)),
                dispatch_get_main_queue(), ^{ overlay.needsDisplay = YES; });
        }
        overlay.state = next;
        overlay.hidden = NO; overlay.needsDisplay = YES;
    });
}
#endif

/* The AppKit app has no orientation handling or drawable geometry probe: these
   iOS-only host hooks (host/host_orientation.m, host/host_geometry_probe.m) are
   referenced from shared host code, so the native Mac build gets no-op versions. */
int host_ios_portrait_allowed(void) { return 0; }
void host_geometry_probe_note_drawable(int width, int height) { (void)width; (void)height; }
