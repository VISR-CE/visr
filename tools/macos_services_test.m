/* Actual native service entry points, with SDL event/window boundaries instrumented.
   This Foundation probe creates neither NSApplication nor an NSWindow. */
#import <Foundation/Foundation.h>
#include <assert.h>
#include "../port/macos/host_macos_event.h"
#include "../port/ios/host/host_benchmark.h"
#import <AppKit/AppKit.h>
static int mode_copies, mode_releases;
static CGDisplayModeRef probe_copy_mode(CGDirectDisplayID display) {
    mode_copies++;
    return display == 1 ? (CGDisplayModeRef)(uintptr_t)1 : NULL;
}
static size_t probe_pixel_width(CGDisplayModeRef mode) { assert(mode); return 3024; }
static size_t probe_pixel_height(CGDisplayModeRef mode) { assert(mode); return 1964; }
static size_t probe_logical_size(CGDirectDisplayID display) { (void)display; return 1512; }
static void probe_release_mode(CGDisplayModeRef mode) { assert(mode); mode_releases++; }
#define CGDisplayCopyDisplayMode probe_copy_mode
#define CGDisplayModeGetPixelWidth probe_pixel_width
#define CGDisplayModeGetPixelHeight probe_pixel_height
#define CGDisplayModeRelease probe_release_mode
#define CGDisplayPixelsWide probe_logical_size
#define CGDisplayPixelsHigh probe_logical_size
/* Substitute only the native dialog boundary; the real service marshals and returns the answer. */
static NSModalResponse alert_response = NSAlertFirstButtonReturn;
static int alert_runs;
@interface ProbeAlert : NSObject
@property(nonatomic, copy) NSString *messageText, *informativeText;
- (void)addButtonWithTitle:(NSString *)title;
- (NSModalResponse)runModal;
@end
@implementation ProbeAlert
- (void)addButtonWithTitle:(NSString *)title { assert(NSThread.isMainThread && title.length); }
- (NSModalResponse)runModal { assert(NSThread.isMainThread); alert_runs++; return alert_response; }
@end
#define NSAlert ProbeAlert
#include "../port/macos/host_macos_services.m"
#undef NSAlert

void host_macos_menu_add(NSMenu *bar) { (void)bar; }
static int game_thread_on = 1;
int host_game_thread_enabled(void) { return game_thread_on; }
static int finish_requested;
int host_benchmark_finish_requested(void) { return finish_requested; }
void host_benchmark_progress(struct host_benchmark_progress *progress) { memset(progress, 0, sizeof(*progress)); }

static int window_reads, pushes;
static Uint32 last_event;
static SDL_Event pending[4];
static int pending_count;
int SDL_PeepEvents(SDL_Event *events, int count, SDL_EventAction action, Uint32 first, Uint32 last) {
    assert(action == SDL_PEEKEVENT && first == SDL_EVENT_FIRST && last == SDL_EVENT_LAST);
    if (!events) return pending_count;
    int copied = count < pending_count ? count : pending_count;
    memcpy(events, pending, (size_t)copied * sizeof(*events));
    return copied;
}
void host_fatal(const char *format, ...) {
    (void)format;
    @throw [NSException exceptionWithName:@"MainThreadRequired" reason:@"expected thread guard" userInfo:nil];
}
/* the main-thread guard is a bug, so it crashes (host_crash.c); here it throws like host_fatal */
void host_crash(const char *format, ...) {
    (void)format;
    @throw [NSException exceptionWithName:@"MainThreadRequired" reason:@"expected thread guard" userInfo:nil];
}
void host_logf(int priority,const char *format,...) { (void)priority;(void)format; }
SDL_Window *host_sdl_window(void) { assert(NSThread.isMainThread);window_reads++; return NULL; }
SDL_PropertiesID SDL_GetWindowProperties(SDL_Window *window) { (void)window;window_reads++;return 0; }
void *SDL_GetPointerProperty(SDL_PropertiesID props,const char *name,void *fallback) {
    (void)props;(void)name;window_reads++;return fallback;
}
bool SDL_PushEvent(SDL_Event *event) { pushes++;last_event=event->type;return true; }
bool SDL_Init(SDL_InitFlags flags) { (void)flags;assert(NSThread.isMainThread);return true; }
bool SDL_SetHint(const char *name,const char *value) { (void)name;(void)value;return true; }
const char *SDL_GetError(void) { return "test"; }
SDL_DisplayID SDL_GetDisplayForWindow(SDL_Window *window) { (void)window;window_reads++;return 0; }
SDL_DisplayID SDL_GetPrimaryDisplay(void) { window_reads++;return 0; }
const SDL_DisplayMode *SDL_GetCurrentDisplayMode(SDL_DisplayID display) { (void)display;window_reads++;return NULL; }
bool SDL_GetWindowSizeInPixels(SDL_Window *window,int *width,int *height) {
    (void)window;window_reads++;*width=*height=0;return false;
}
static void run_worker(void (^action)(void)) {
    dispatch_semaphore_t finished=dispatch_semaphore_create(0);
    NSThread *thread=[[NSThread alloc]initWithBlock:^{
        @autoreleasepool { action(); }
        dispatch_semaphore_signal(finished);
    }];
    [thread start];
    /* Main must service synchronous UI requests while the worker runs. */
    double end = CFAbsoluteTimeGetCurrent() + 5.0;
    while (dispatch_semaphore_wait(finished, DISPATCH_TIME_NOW) != 0) {
        assert(CFAbsoluteTimeGetCurrent() < end);
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.001, true);
    }
}
static void expect_main_guard(void (^action)(void)) {
    __block BOOL guarded=NO;
    run_worker(^{
        @try { action(); }
        @catch(NSException *error) { guarded=[error.name isEqualToString:@"MainThreadRequired"]; }
    });
    assert(guarded);
}
static int gate, gated_writes, watch_adds;
void host_turn_warp_pause(void) { gate++; }
void host_turn_warp_resume(void) { assert(gate-- > 0); }
bool SDL_AddEventWatch(SDL_EventFilter filter, void *context) {
    assert(filter == metal_view_resized && !context);watch_adds++;return true;
}
SDL_WindowID SDL_GetWindowID(SDL_Window *window) { assert(window);return 7; }
SDL_Window *SDL_GetWindowFromID(SDL_WindowID identifier) { assert(identifier == 7);return (SDL_Window *)1; }
static SDL_WindowFlags window_flags = SDL_WINDOW_HIGH_PIXEL_DENSITY;
SDL_WindowFlags SDL_GetWindowFlags(SDL_Window *window) { assert(window);return window_flags; }
@interface GatedLayer : CAMetalLayer
@end
static int watch_writes;
@implementation GatedLayer
- (void)setDrawableSize:(CGSize)size { if (watch_writes) { assert(gate > 0);gated_writes++; } [super setDrawableSize:size]; }
- (void)setContentsScale:(CGFloat)scale { if (watch_writes) { assert(gate > 0);gated_writes++; } [super setContentsScale:scale]; }
@end
/* a view on a 2x display, without a window */
@interface RetinaView : NSView
@end
@implementation RetinaView
- (NSSize)convertSizeToBacking:(NSSize)size { return NSMakeSize(size.width * 2, size.height * 2); }
@end
static void resize_contract(void) {
    RetinaView *view = [[RetinaView alloc] initWithFrame:NSMakeRect(0, 0, 640, 480)];
    GatedLayer *layer = [GatedLayer layer];
    view.layer = layer;
    view.wantsLayer = YES;
    host_macos_metal_view_ready((void *)1, (__bridge void *)view);
    host_macos_metal_view_ready((void *)1, (__bridge void *)view);
    assert(watch_adds == 1);
    SDL_Event event = {.window = {.type = SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED, .windowID = 7}};
    watch_writes = 1;
    [view setFrameSize:NSMakeSize(1512, 945)];
    gated_writes = 0;
    metal_view_resized(NULL, &event);
    assert(!gate && gated_writes == 2);
    assert(layer.contentsScale == 2 && CGSizeEqualToSize(layer.drawableSize, CGSizeMake(3024, 1890)));
    metal_view_resized(NULL, &event);
    assert(gated_writes == 2);
    /* another window's resize and an empty view leave the layer alone */
    [view setFrameSize:NSMakeSize(800, 600)];
    event.window.windowID = 8;
    metal_view_resized(NULL, &event);
    event.window.windowID = 7;
    [view setFrameSize:NSZeroSize];
    metal_view_resized(NULL, &event);
    assert(gated_writes == 2);
    window_flags = 0;
    [view setFrameSize:NSMakeSize(800, 600)];
    metal_view_resized(NULL, &event);
    assert(!gate && layer.contentsScale == 1 && CGSizeEqualToSize(layer.drawableSize, CGSizeMake(800, 600)));
    watch_writes = 0;
}
int main(void) {
    @autoreleasepool {
        int width = -1, height = -1;
        display_pixel_size(1, &width, &height);
        assert(width == 3024 && height == 1964);
        assert(mode_copies == 1 && mode_releases == 1);
        display_pixel_size(2, &width, &height);
        assert(width == 0 && height == 0);
        assert(mode_copies == 2 && mode_releases == 1);
        display_pixel_size(0, &width, &height);
        assert(width == 0 && height == 0 && mode_copies == 2);
        expect_main_guard(^{(void)game_window();});
        /* Before anything reads the display on main, a worker sees the cached default rate. */
        int reads_before_worker = window_reads;
        run_worker(^{
            assert(host_macos_refresh_rate()==60.0);
            assert(host_alert("test","test","OK",NULL)==0);
        });
        assert(window_reads==reads_before_worker && alert_runs == 1 && modal_depth == 0);
        alert_response = NSAlertSecondButtonReturn;
        run_worker(^{ assert(host_alert("test", "test", "OK", "Cancel") == 1); });
        assert(alert_runs == 2 && modal_depth == 0);
        /* With the game thread off, an off-main alert is a caller bug and is declined. */
        game_thread_on = 0;
        run_worker(^{ assert(host_alert("test", "test", "OK", "Cancel") == -1); });
        assert(alert_runs == 2);
        game_thread_on = 1;
        run_worker(^{
            int w = -1, h = -1;
            host_macos_screen_size(&w, &h);
            assert(w >= 0 && h >= 0);
            host_macos_install();
            assert(host_external_screen() == NULL);
            struct host_external_snapshot out;
            host_external_snapshot(&out);
            assert(out.width == 0 && out.height == 0 && out.refresh_hertz >= 60);
            assert(strcmp(out.name, "Mac game window") == 0);
            host_frame_counter_start(0, 1);
            host_frame_counter_sample(0.016, 0.002, 0.003);
            host_frame_counter_show(1);
            host_frame_counter_stop();
            assert(!counter_enabled && counter_label == nil);
        });
        assert(host_lifecycle_background_milliseconds()==0);
        assert([[VISRMacActions new] respondsToSelector:@selector(about:)]);
        [[VISRMacActions new]quit:nil];
        assert(pushes==1 && last_event==SDL_EVENT_QUIT);
        SDL_Event event={.type=SDL_EVENT_WINDOW_CLOSE_REQUESTED};
        host_macos_normalize_event(&event);assert(event.type==SDL_EVENT_QUIT);
        event.type=SDL_EVENT_KEY_DOWN;event.key.scancode=SDL_SCANCODE_A;
        host_macos_normalize_event(&event);
        assert(event.type==SDL_EVENT_KEY_DOWN && event.key.scancode==SDL_SCANCODE_A);
        host_benchmark_overlay_show(0);
        run_worker(^{host_benchmark_overlay_show(1);});
        pending[0].type = SDL_EVENT_GAMEPAD_ADDED;
        pending_count = 1;
        assert(!benchmark_notice_stopped() && pending_count == 1);
        const Uint32 stops[] = {SDL_EVENT_QUIT, SDL_EVENT_WINDOW_CLOSE_REQUESTED, SDL_EVENT_KEY_DOWN,
            SDL_EVENT_GAMEPAD_BUTTON_DOWN};
        for (int i = 0; i < 4; i++) {
            pending[1] = (SDL_Event){.type = stops[i]};
            pending[1].key.key = SDLK_ESCAPE;
            if (stops[i] == SDL_EVENT_GAMEPAD_BUTTON_DOWN) pending[1].gbutton.button = SDL_GAMEPAD_BUTTON_BACK;
            pending_count = 2;
            assert(benchmark_notice_stopped() && pending_count == 2);
            assert(pending[0].type == SDL_EVENT_GAMEPAD_ADDED && pending[1].type == stops[i]);
        }
        pending_count = 0;
        finish_requested = 1;
        assert(benchmark_notice_stopped());
        resize_contract();
        assert(NSApp==nil);
        puts("Native service physical pixels, main-thread marshaling, cached worker rate, and normal quit contracts passed");
    }
    return 0;
}
