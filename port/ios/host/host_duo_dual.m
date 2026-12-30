#include "host_duo_dual.h"
#include "host_external.h"   /* host_external_safe_insets */
#include <TargetConditionals.h>
#include <pthread.h>
#include <string.h>
#include <math.h>
#include <stdio.h>
#include "host_posture_layout.h"
#import <QuartzCore/QuartzCore.h>
#include "host_panel.h"
#include <stdatomic.h>
#include <stdlib.h>

_Atomic bool host_duo_dual_on;
static struct host_duo_dual_snapshot snapshot = {.reason = "not decided yet"};
static pthread_mutex_t snapshot_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned presenting_generation;
static int presenting, presenting_cover;
static struct halo_view_display presenting_displays[2];

/* The guest's, once a frame while the setting is on. */
static _Atomic unsigned local_players;
void host_duo_dual_local_players(uint32_t count)
{
    atomic_store_explicit(&local_players, count, memory_order_relaxed);
}

/* The guest's latest player views, set from the game thread; the presenter takes one copy of them a present, so it never
reads a half-written set. */
static pthread_mutex_t views_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned view_count;
static float views[8];
void host_duo_dual_viewports(uint32_t count, const float *rects)
{
    pthread_mutex_lock(&views_lock);
    view_count = count == 2 && rects ? 2 : 0;
    if (view_count) memcpy(views, rects, sizeof views);
    pthread_mutex_unlock(&views_lock);
}
unsigned host_duo_dual_viewports_take(float out[8])
{
    pthread_mutex_lock(&views_lock);
    unsigned count = view_count;
    memcpy(out, views, sizeof views);
    pthread_mutex_unlock(&views_lock);
    return count;
}

static _Atomic double first_shown;   /* (CACurrentMediaTime of the first frame in the layout; 0 before it) */
static _Atomic bool able, question, notice, notice_shown, closed;
bool host_duo_dual_able(void) { return atomic_load(&able); }
bool host_duo_dual_closed(void) { return atomic_load_explicit(&closed, memory_order_relaxed); }
static _Atomic unsigned answer;   /* enum host_duo_answer */
bool host_duo_dual_question(void) { return atomic_load(&question); }
void host_duo_dual_answer(uint32_t yes)
{
    atomic_store(&question, false);
    atomic_store(&answer, yes ? HOST_DUO_YES : HOST_DUO_NOT_NOW);
}
bool host_duo_dual_notice_take(void)
{
    bool due = atomic_exchange(&notice, false);
    if (due) atomic_store(&notice_shown, true);   /* (kept by the next poll) */
    return due;
}

int host_sdl_menu_height_points(void);

/* The height of the game's own screen's picture in points (the inner view's display): the laptop picture's, else the window's. */
static double upright_points(void)
{
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION
    struct host_posture_layout layout;
    host_posture_layout_snapshot(&layout);
    if (layout.laptop && layout.upper_half.height > 0) return layout.upper_half.height;
#endif
    return host_sdl_menu_height_points();
}

void host_duo_dual_presenting(const struct host_duo_dual_snapshot *state, double upright_aspect, const double pixels_high[2], int cover)
{
    pthread_mutex_lock(&snapshot_lock);
    presenting_cover = cover;
    presenting = state != NULL;
    if (state) {
        double never = 0;
        atomic_compare_exchange_strong(&first_shown, &never, CACurrentMediaTime());
        presenting_generation = state->generation;
        /* (pixels_high: the cover's, then the game's own screen's) */
        presenting_displays[HALO_VIEW_COVER] = (struct halo_view_display){.aspect = (float)(state->cover_width / state->cover_height),
            .height_points = (float)state->cover_points, .height_pixels = (float)pixels_high[0]};
        memcpy(presenting_displays[HALO_VIEW_COVER].insets, state->cover_insets, sizeof(state->cover_insets));
        presenting_displays[HALO_VIEW_INNER] = (struct halo_view_display){.aspect = (float)upright_aspect,
            .height_points = (float)(state->simulate ? state->cover_points : upright_points()),
            .height_pixels = (float)pixels_high[1]};
        /* (the simulated layout's upright half is a part of the game's own screen) */
        if (!state->simulate) host_external_safe_insets(presenting_displays[HALO_VIEW_INNER].insets);
    }
    pthread_mutex_unlock(&snapshot_lock);
}

bool host_duo_dual_view_displays(struct halo_view_display *out)
{
    pthread_mutex_lock(&snapshot_lock);
    bool active = presenting && snapshot.enabled && snapshot.want_layout &&
        snapshot.generation == presenting_generation &&
        isfinite(presenting_displays[0].aspect) && presenting_displays[0].aspect > 0 &&
        isfinite(presenting_displays[1].aspect) && presenting_displays[1].aspect > 0;
    if (active && out) memcpy(out, presenting_displays, sizeof(presenting_displays));
    pthread_mutex_unlock(&snapshot_lock);
    return active;
}

/* what covers part of the cover, and of the game's own screen (holes_set) */
static float holes[2][HALO_VIEW_HOLES][4];
static int hole_counts[2];

int host_duo_dual_holes(float *out)
{
    pthread_mutex_lock(&snapshot_lock);
    int screen = atomic_load_explicit(&closed, memory_order_relaxed), count = presenting_cover || screen ? hole_counts[screen] : 0;
    memcpy(out, holes[screen], sizeof(holes[screen]));
    pthread_mutex_unlock(&snapshot_lock);
    return count;
}

bool host_duo_dual_cover_insets(float *out)
{
    pthread_mutex_lock(&snapshot_lock);
    bool shown = presenting_cover != 0;
    if (shown) memcpy(out, snapshot.cover_insets, sizeof(snapshot.cover_insets));
    pthread_mutex_unlock(&snapshot_lock);
    return shown;
}

#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV && !TARGET_OS_VISION
#import <UIKit/UIKit.h>
#import <QuartzCore/CAMetalLayer.h>
#include "host.h"
#include "host_config.h"
#include "host_posture.h"
#include "host_turn_warp.h"

#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270100 && __has_include(<UIKit/UISceneAccessory.h>)
#define HOST_DUO_CAMERA_ACCESSORY 1
#import <AVFoundation/AVFoundation.h>
#import <Metal/Metal.h>
#else
#define HOST_DUO_CAMERA_ACCESSORY 0
#endif

static __weak UIView *root_view;
static __weak UIWindowScene *game_scene;
static NSArray *observers;
static CAMetalLayer *cover_layer;
static double cover_width, cover_height, cover_points;
static __weak UIView *cover_view;
static int folds, strained, app_active, scene_active;
static unsigned posture_generation;
static double next_poll;
static const char *last_reason;
static int last_want = -1, last_hinge_closed;

static float cover_insets[4];

/* A display's camera hole: the active regions of the view the system says something covers, as fractions of it. One that
   covers a whole side is a band, the safe area's, and not a hole. HALO_DEBUG_COVER_HOLE ("x0,y0,x1,y1") stands in for
   the cover's where there is no cover scene (debug.duo_dual_simulate). */
static void holes_set(UIView *view, int screen)
{
    float next[HALO_VIEW_HOLES][4] = {{0}};
    int count = 0;
#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270100
    CGSize size = view.bounds.size;
    if (@available(iOS 27.1, *))
        if (view.window && size.width > 0 && size.height > 0)
            for (UIViewReservedRegion *region in [view reservedRegionsOfKind:UIViewReservedRegionKind.occlusionRegionKind]) {
                CGRect frame = CGRectIntersection(region.frame, view.bounds);
                if (!region.isActive || CGRectIsEmpty(frame) || count == HALO_VIEW_HOLES) continue;
                next[count][0] = (float)(CGRectGetMinX(frame) / size.width);
                next[count][1] = (float)(CGRectGetMinY(frame) / size.height);
                next[count][2] = (float)(CGRectGetMaxX(frame) / size.width);
                next[count][3] = (float)(CGRectGetMaxY(frame) / size.height);
                count++;
            }
#endif
    /* (the lens, not the block the system reports around it) */
    count = host_duo_dual_innermost(next, count);
#ifdef HALO_DEVELOPMENT_HOOKS
    float value[4];
    const char *forced = getenv("HALO_DEBUG_COVER_HOLE");
    if (forced && sscanf(forced, "%f,%f,%f,%f", &value[0], &value[1], &value[2], &value[3]) == 4) {
        memcpy(next[0], value, sizeof(value));
        count = 1;
    }
#endif
    pthread_mutex_lock(&snapshot_lock);
    int changed = count != hole_counts[screen] || memcmp(next, holes[screen], sizeof(next)) != 0;
    memcpy(holes[screen], next, sizeof(next));
    hole_counts[screen] = count;
    pthread_mutex_unlock(&snapshot_lock);
    for (int i = 0; changed && i < count; i++)
        host_logf(HOST_LOG_INFO, "duo dual: %s hole %d of %d: %.4f,%.4f to %.4f,%.4f", screen ? "screen" : "cover", i + 1,
            count, next[i][0], next[i][1], next[i][2], next[i][3]);
}

/* The cover scene's safe area (its camera hole), as fractions of the display. HALO_DEBUG_COVER_SAFE_INSETS
   ("left,right,top,bottom") stands in for it where there is no cover scene (debug.duo_dual_simulate). */
static void cover_insets_set(UIView *view)
{
    float next[4] = {0};
    holes_set(view, 0);
    CGSize size = view.bounds.size;
    if (view && size.width > 0 && size.height > 0) {
        UIEdgeInsets inset = view.safeAreaInsets;
        next[0] = (float)(inset.left / size.width); next[1] = (float)(inset.right / size.width);
        next[2] = (float)(inset.top / size.height); next[3] = (float)(inset.bottom / size.height);
    }
#ifdef HALO_DEVELOPMENT_HOOKS
    const char *forced = getenv("HALO_DEBUG_COVER_SAFE_INSETS");
    float value[4];
    if (forced && sscanf(forced, "%f,%f,%f,%f", &value[0], &value[1], &value[2], &value[3]) == 4)
        memcpy(next, value, sizeof(next));
#endif
    pthread_mutex_lock(&snapshot_lock);
    int changed = memcmp(cover_insets, next, sizeof(next)) != 0;
    memcpy(cover_insets, next, sizeof(next));
    memcpy(snapshot.cover_insets, next, sizeof(next));
    pthread_mutex_unlock(&snapshot_lock);
    if (changed)
        host_logf(HOST_LOG_INFO, "duo dual: cover safe area: left %.4f right %.4f top %.4f bottom %.4f t=%.3f",
            next[0], next[1], next[2], next[3], CACurrentMediaTime());
}

static void cover_set(CAMetalLayer *layer, double width, double height)
{
    pthread_mutex_lock(&snapshot_lock);
    if (cover_layer != layer) ++snapshot.generation;
    cover_layer = layer;
    cover_width = width;
    cover_height = height;
    if (!layer) {
        snapshot.want_layout = 0;
        snapshot.reason = "cover disconnected";
    }
    snapshot.cover_width = width;
    snapshot.cover_height = height;
    pthread_mutex_unlock(&snapshot_lock);
    next_poll = 0;
}

#if !HOST_DUO_CAMERA_ACCESSORY
static enum host_duo_permission camera_permission(void) { return HOST_DUO_PERMISSION_RESTRICTED; }
#endif

#if HOST_DUO_CAMERA_ACCESSORY
static __weak UIViewController *registered_controller;
static UISceneAccessoryRegistration *registration API_AVAILABLE(ios(27.1));
static int registration_attempted;

static enum host_duo_permission camera_permission(void)
{
    switch ([AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeVideo]) {
    case AVAuthorizationStatusAuthorized: return HOST_DUO_PERMISSION_GRANTED;
    case AVAuthorizationStatusNotDetermined: return HOST_DUO_PERMISSION_UNASKED;
    case AVAuthorizationStatusDenied: return HOST_DUO_PERMISSION_REFUSED;
    case AVAuthorizationStatusRestricted: break;
    }
    return HOST_DUO_PERMISSION_RESTRICTED;
}

@interface VISRDuoCapture : NSObject <AVCaptureVideoDataOutputSampleBufferDelegate>
@property(nonatomic,strong) dispatch_queue_t queue;
/* Only the serial capture queue accesses the session. */
@property(nonatomic,strong) AVCaptureSession *session;
@property(atomic) BOOL wanted;
@property(nonatomic) BOOL permission_pending;
/* Accessed only on the serial capture queue. */
@property(nonatomic) struct host_duo_capture state;
@property(atomic) BOOL exists;   /* a session, for the main thread */
- (void)act;
- (void)requestPermission;
- (void)setSessionWanted:(BOOL)wanted;
@end
static VISRDuoCapture *capture;

@implementation VISRDuoCapture
- (instancetype)init
{
    if ((self = [super init])) self.queue = dispatch_queue_create("visr.duo.capture", DISPATCH_QUEUE_SERIAL);
    return self;
}
- (BOOL)configure
{
    if (@available(iOS 27.1, *)) {
        AVCaptureDevice *device = [AVCaptureDevice defaultDeviceWithDeviceType:
            AVCaptureDeviceTypeBuiltInOuterUltraWideCamera mediaType:AVMediaTypeVideo
            position:AVCaptureDevicePositionUnspecified];
        if (!device) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: Outer Ultra Wide camera unavailable");
            return NO;
        }
        NSError *error = nil;
        AVCaptureDeviceInput *input = [AVCaptureDeviceInput deviceInputWithDevice:device error:&error];
        if (!input) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: camera input: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
            return NO;
        }
        AVCaptureSession *session = [AVCaptureSession new];
        /* The session must not change the game's playback audio session. */
        session.usesApplicationAudioSession = NO;
        AVCaptureVideoDataOutput *output = [AVCaptureVideoDataOutput new];
        output.alwaysDiscardsLateVideoFrames = YES;
        [output setSampleBufferDelegate:self queue:self.queue];
        if (![session canAddInput:input]) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: cannot add camera input");
            return NO;
        }
        [session addInput:input];
        if (![session canAddOutput:output] || ![session canSetSessionPreset:AVCaptureSessionPresetInputPriority]) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: cannot add discarding output or select input-priority preset");
            return NO;
        }
        [session addOutput:output];
        session.sessionPreset = AVCaptureSessionPresetInputPriority;
        AVCaptureDeviceFormat *smallest = nil;
        AVFrameRateRange *slowest = nil;
        int64_t area = INT64_MAX;
        for (AVCaptureDeviceFormat *format in device.formats) {
            CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(format.formatDescription);
            int64_t candidate = (int64_t)size.width * size.height;
            for (AVFrameRateRange *range in format.videoSupportedFrameRateRanges) {
                if (candidate > 0 && range.minFrameRate > 0 &&
                    (candidate < area || (candidate == area && range.minFrameRate < slowest.minFrameRate))) {
                    smallest = format; slowest = range; area = candidate;
                }
            }
        }
        if (!smallest) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: no eligible camera format");
            return NO;
        }
        if (![device lockForConfiguration:&error]) {
            host_logf(HOST_LOG_ERROR, "duo dual: error: lowest camera format: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
            return NO;
        }
        device.activeFormat = smallest;
        device.activeVideoMinFrameDuration = slowest.maxFrameDuration;
        device.activeVideoMaxFrameDuration = slowest.maxFrameDuration;
        [device unlockForConfiguration];
        CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(smallest.formatDescription);
        host_logf(HOST_LOG_INFO, "duo dual: camera format %dx%d at %.3f fps", size.width, size.height, slowest.minFrameRate);
        self.session = session;
        self.exists = YES;
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(runtimeError:)
            name:AVCaptureSessionRuntimeErrorNotification object:session];
        for (NSNotificationName name in @[AVCaptureSessionWasInterruptedNotification,
            AVCaptureSessionInterruptionEndedNotification])
            [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(interrupted:) name:name object:session];
        return YES;
    }
    return NO;
}
- (void)runtimeError:(NSNotification *)note
{
    NSError *error = note.userInfo[AVCaptureSessionErrorKey];
    host_logf(HOST_LOG_ERROR, "duo dual: error: capture runtime: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
    dispatch_async(self.queue, ^{
        if (note.object != self.session) return;
        struct host_duo_capture state = self.state;
        host_duo_capture_failed(&state, CACurrentMediaTime());
        self.state = state;
        [self giveUp];
        [self act];
    });
}
- (void)interrupted:(NSNotification *)note
{
    BOOL ended = [note.name isEqualToString:AVCaptureSessionInterruptionEndedNotification];
    host_logf(HOST_LOG_INFO, "duo dual: capture interruption %s reason=%ld t=%.3f", ended ? "ended" : "began",
        ended ? 0L : (long)[note.userInfo[AVCaptureSessionInterruptionReasonKey] integerValue], CACurrentMediaTime());
    dispatch_async(self.queue, ^{
        if (note.object != self.session) return;
        /* The cover disconnects by itself and the ordinary split takes over. */
        struct host_duo_capture state = self.state;
        host_duo_capture_interruption(&state, ended);
        self.state = state;
        [self act];
    });
    dispatch_async(dispatch_get_main_queue(), ^{ next_poll = 0; host_duo_dual_poll(); });
}
- (void)requestPermission
{
    if (self.permission_pending) return;
    self.permission_pending = YES;
    host_logf(HOST_LOG_INFO, "duo dual: asking for camera permission t=%.3f", CACurrentMediaTime());
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL granted) {
        dispatch_async(dispatch_get_main_queue(), ^{
            self.permission_pending = NO;
            host_logf(HOST_LOG_INFO, "duo dual: camera permission %s t=%.3f", granted ? "granted" : "refused",
                CACurrentMediaTime());
            /* Re-read players, posture, activity and attachment after the permission sheet. */
            next_poll = 0;
            host_duo_dual_poll();
        });
    }];
}
- (void)setSessionWanted:(BOOL)wanted
{
    BOOL was_wanted = self.wanted;
    self.wanted = wanted;
    if (!wanted && !was_wanted && !self.exists) return;
    dispatch_async(self.queue, ^{ [self act]; });
}
- (void)giveUp
{
    AVCaptureSession *session = self.session;
    if (!session) return;
    [NSNotificationCenter.defaultCenter removeObserver:self name:nil object:session];
    [session stopRunning];
    self.session = nil;
    self.exists = NO;
    host_logf(HOST_LOG_INFO, "duo dual: session stop t=%.3f", CACurrentMediaTime());
}
- (void)act
{
    /* (wanted may change while startRunning is in progress: asked again after each action) */
    for (;;) {
        struct host_duo_capture state = self.state;
        enum host_duo_capture_action action = host_duo_capture_step(&state, self.wanted, self.session != nil,
            self.session.running, CACurrentMediaTime());
        self.state = state;
        if (action == HOST_DUO_CAPTURE_NOTHING) return;
        if (action == HOST_DUO_CAPTURE_GIVE_UP) { [self giveUp]; continue; }
        if (!self.session && ![self configure]) continue;
        [self.session startRunning];
        host_logf(self.session.running ? HOST_LOG_INFO : HOST_LOG_ERROR,
            "duo dual: session start running=%d attempt=%u t=%.3f", self.session.running, state.attempts,
            CACurrentMediaTime());
    }
}
- (void)captureOutput:(AVCaptureOutput *)output didOutputSampleBuffer:(CMSampleBufferRef)sample
    fromConnection:(AVCaptureConnection *)connection
{
    /* The camera is on only so that the system keeps the cover's scene: no frame is looked at, kept, saved or sent, and
       nothing else is attached to the session. It runs only while two players use two displays (host_duo_dual_decide). */
    (void)output; (void)sample; (void)connection;
}
- (void)dealloc { [NSNotificationCenter.defaultCenter removeObserver:self]; }
@end

@interface VISRDuoCoverView : UIView
@end
@implementation VISRDuoCoverView
+ (Class)layerClass { return CAMetalLayer.class; }
@end

API_AVAILABLE(ios(27.1))
@interface VISRDuoCoverController : UIViewController
@property(nonatomic,weak) UIWindowScene *cover_scene;
@property(nonatomic) BOOL connected;
@end
@implementation VISRDuoCoverController
- (void)loadView
{
    self.view = [VISRDuoCoverView new];
    CAMetalLayer *layer = (CAMetalLayer *)self.view.layer;
    host_turn_warp_pause();
    layer.device = MTLCreateSystemDefaultDevice();
    layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
    layer.framebufferOnly = YES;
    layer.allowsNextDrawableTimeout = YES;
    host_turn_warp_resume();
}
- (UIInterfaceOrientationMask)supportedInterfaceOrientations { return UIInterfaceOrientationMaskLandscape; }
- (UIInterfaceOrientation)preferredInterfaceOrientationForPresentation { return UIInterfaceOrientationLandscapeLeft; }
- (void)viewDidLayoutSubviews
{
    [super viewDidLayoutSubviews];
    if (!self.connected) return;
    CAMetalLayer *layer = (CAMetalLayer *)self.view.layer;
    /* every layer write waits its turn with the turn warp's presenter, the cover's too (layer_format_set) */
    host_turn_warp_pause();
    layer.contentsScale = self.cover_scene.screen.scale;
    layer.drawableSize = CGSizeMake(self.view.bounds.size.width * layer.contentsScale,
        self.view.bounds.size.height * layer.contentsScale);
    host_turn_warp_resume();
    cover_points = self.view.bounds.size.height;
    cover_insets_set(self.view);
    cover_set(layer, layer.drawableSize.width, layer.drawableSize.height);
    host_duo_dual_poll();
}
- (void)viewSafeAreaInsetsDidChange
{
    [super viewSafeAreaInsetsDidChange];
    if (self.connected) cover_insets_set(self.view);
}
@end

API_AVAILABLE(ios(27.1))
@interface VISRDuoCoverSceneDelegate : NSObject <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
- (void)shutdown;
@end
@implementation VISRDuoCoverSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options
{
    (void)options;
    if (![scene isKindOfClass:UIWindowScene.class] ||
        ![session.role isEqualToString:UIWindowSceneSessionRoleCameraCaptureAccessory] || !root_view) return;
    UIWindowScene *cover = (UIWindowScene *)scene;
    VISRDuoCoverController *controller = [VISRDuoCoverController new];
    controller.cover_scene = cover;
    controller.connected = YES;
    self.window = [[UIWindow alloc] initWithWindowScene:cover];
    self.window.rootViewController = controller;
    self.window.hidden = NO;
    cover_view = controller.view;
    [controller.view layoutIfNeeded];
    host_logf(HOST_LOG_INFO, "duo dual: scene connect bounds=%s scale=%.2f player=1 t=%.3f",
        NSStringFromCGRect(cover.effectiveGeometry.coordinateSpace.bounds).UTF8String, cover.screen.scale,
        CACurrentMediaTime());
}
- (void)sceneDidDisconnect:(UIScene *)scene
{
    UIWindowScene *cover = (UIWindowScene *)scene;
    host_logf(HOST_LOG_INFO, "duo dual: scene disconnect bounds=%s scale=%.2f t=%.3f",
        NSStringFromCGRect(cover.effectiveGeometry.coordinateSpace.bounds).UTF8String, cover.screen.scale,
        CACurrentMediaTime());
    [self shutdown];
}
- (void)shutdown
{
    VISRDuoCoverController *controller = (VISRDuoCoverController *)self.window.rootViewController;
    controller.connected = NO;
    if (controller.view.layer == cover_layer) { cover_set(nil, 0, 0); cover_insets_set(nil); }
    self.window.hidden = YES;
    self.window = nil;
    host_duo_dual_poll();
}
@end
#endif

void host_duo_dual_detach(void)
{
#if HOST_DUO_CAMERA_ACCESSORY
    if (@available(iOS 27.1, *)) {
        [capture setSessionWanted:NO];
        if (registration) [registered_controller unregisterSceneAccessory:registration];
        registration = nil;
        registration_attempted = 0;
        registered_controller = nil;
    }
#endif
    for (id observer in observers) [NSNotificationCenter.defaultCenter removeObserver:observer];
    observers = nil;
    root_view = nil;
    game_scene = nil;
    app_active = scene_active = 0;
    cover_set(nil, 0, 0);
#if HOST_DUO_CAMERA_ACCESSORY
    if (@available(iOS 27.1, *)) {
        /* A scene may outlive its registration until UIKit sends disconnect. */
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
            if ([scene.delegate isKindOfClass:VISRDuoCoverSceneDelegate.class])
                [(VISRDuoCoverSceneDelegate *)scene.delegate shutdown];
        }
    }
#endif
    pthread_mutex_lock(&snapshot_lock);
    unsigned generation = snapshot.generation;
    presenting = presenting_cover = 0;
    snapshot = (struct host_duo_dual_snapshot){.generation = generation, .reason = "detached"};
    pthread_mutex_unlock(&snapshot_lock);
    next_poll = 0;
    last_reason = NULL;
    last_want = -1;
}

void host_duo_dual_attach(void *view_pointer)
{
    UIView *view = (__bridge UIView *)view_pointer;
    if (view && view == root_view) return;
    host_duo_dual_detach();
    root_view = view;
    if (!view) return;
    game_scene = view.window.windowScene;
    app_active = UIApplication.sharedApplication.applicationState != UIApplicationStateBackground;
    scene_active = game_scene.activationState == UISceneActivationStateForegroundActive ||
            game_scene.activationState == UISceneActivationStateForegroundInactive;
    NSMutableArray *tokens = [NSMutableArray array];
    for (NSNotificationName name in @[UIApplicationDidEnterBackgroundNotification,
        UIApplicationWillEnterForegroundNotification, UISceneDidDisconnectNotification,
        UISceneDidEnterBackgroundNotification, UISceneWillEnterForegroundNotification]) {
        [tokens addObject:[NSNotificationCenter.defaultCenter addObserverForName:name object:nil
            queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
                if ([note.name isEqualToString:UISceneDidDisconnectNotification]) {
                    if (note.object == game_scene) host_duo_dual_detach();
                    return;
                }
                if ([note.name isEqualToString:UISceneDidEnterBackgroundNotification] ||
                    [note.name isEqualToString:UISceneWillEnterForegroundNotification]) {
                    if (note.object != game_scene) return;
                    scene_active = [note.name isEqualToString:UISceneWillEnterForegroundNotification];
                } else {
                    app_active = [note.name isEqualToString:UIApplicationWillEnterForegroundNotification];
                }
                next_poll = 0;
                host_duo_dual_poll();
            }]];
    }
    /* (these poll at once, so the camera stops as the app leaves the screen even if no further frame polls. Resigning
       active does not stop it: a system alert or an orientation change would turn the cover off and on) */
    observers = tokens;
    cover_insets_set(nil);
    host_logf(HOST_LOG_INFO, "duo dual: attach folds=%d inner_player=%d cover_player=%d t=%.3f", folds, HALO_VIEW_INNER + 1, HALO_VIEW_COVER + 1, CACurrentMediaTime());
    host_duo_dual_poll();
}


void host_duo_dual_poll(void)
{
    if (!NSThread.isMainThread) return;
    if (!root_view) return;
    if (game_scene != root_view.window.windowScene) {
        game_scene = root_view.window.windowScene;
        scene_active = game_scene.activationState == UISceneActivationStateForegroundActive ||
            game_scene.activationState == UISceneActivationStateForegroundInactive;
    }
    /* The fold is main's posture classifier (host_posture.m), polled just before this. */
    struct host_posture_snapshot posture;
    host_posture_snapshot(&posture);
    double now = CACurrentMediaTime();
    struct host_hinge_snapshot hinge;
    host_hinge_snapshot(&hinge);
    int hinge_closed = host_panel_from_hinge(&hinge) == HOST_PANEL_COVER;
    if (now < next_poll && posture.generation == posture_generation && hinge_closed == last_hinge_closed) return;
    last_hinge_closed = hinge_closed;
    posture_generation = posture.generation;
    next_poll = now + 0.5;
    char value[16];
    host_config_string("display.two_screens", "off", value, sizeof(value));
    enum host_duo_mode mode = host_duo_dual_mode(value);
    int setting_on = mode != HOST_DUO_OFF;
    atomic_store_explicit(&host_duo_dual_on, setting_on, memory_order_relaxed);
    /* a hinge that has answered once, and an accessory the system took, are the capability */
    folds |= hinge.available;
    /* off: one more pass takes down what the setting had up, then nothing below runs until it is on again */
    static int up;
    if (!setting_on && !up) return;
    up = setting_on;
    host_config_string("debug.duo_dual_simulate", "false", value, sizeof(value));
    int simulate = setting_on && !strcmp(value, "true");
    int active = app_active && scene_active && root_view.window != nil;
    host_config_string("debug.duo_cover_half", "bottom", value, sizeof(value));
    int cover_upright = host_duo_dual_cover_upright((int)game_scene.effectiveGeometry.interfaceOrientation,
        !strcmp(value, "top"));
    atomic_store(&able, host_duo_dual_device(mode, folds, simulate));
    NSUserDefaults *kept = NSUserDefaults.standardUserDefaults;
    NSProcessInfo *process = NSProcessInfo.processInfo;
    strained = host_duo_dual_strained(strained, process.lowPowerModeEnabled, (int)process.thermalState);
    int has_cover = 0;
#if HOST_DUO_CAMERA_ACCESSORY
    if (@available(iOS 27.1, *)) has_cover = folds && registration != nil;
#endif
    struct host_duo_dual_input input = {
        mode, has_cover, active, posture.posture, cover_upright,
        atomic_load_explicit(&local_players, memory_order_relaxed),
        setting_on ? camera_permission() : HOST_DUO_PERMISSION_RESTRICTED,
        (enum host_duo_answer)atomic_load(&answer), host_external_active(), strained, hinge_closed};
    if (simulate) {
        host_config_string("debug.duo_dual_simulate_permission", "granted", value, sizeof(value));
        input = host_duo_dual_simulated(input, value);
        host_config_string("debug.duo_dual_simulate_closed", "false", value, sizeof(value));
        double first = atomic_load_explicit(&first_shown, memory_order_relaxed), shown = first > 0 ? now - first : -1;
        input.closed = host_duo_dual_simulated_now(value, shown);
        /* (lying flat: the whole inner screen, the ordinary split) */
        host_config_string("debug.duo_dual_simulate_flat", "false", value, sizeof(value));
        if (host_duo_dual_simulated_now(value, shown)) input.posture = HOST_POSTURE_FLAT;
    }
    struct host_duo_dual_decision decision = host_duo_dual_decide(input);
    int asking = decision.ask_question, refused = decision.notice;
#if HOST_DUO_CAMERA_ACCESSORY
    if (@available(iOS 27.1, *)) {
        if (setting_on && folds && !simulate && !registration_attempted && root_view.window.rootViewController) {
            registration_attempted = 1;
            UISceneConfiguration *config = [[UISceneConfiguration alloc] initWithName:@"VISRDuoCover"];
            config.delegateClass = VISRDuoCoverSceneDelegate.class;
            registered_controller = root_view.window.rootViewController;
            registration = [registered_controller registerSceneAccessory:
                [UISceneAccessory cameraCaptureSceneAccessoryWithConfiguration:config]];
            registration.enabled = YES;
            if (!registration) host_logf(HOST_LOG_ERROR, "duo dual: error: accessory registration failed");
            next_poll = 0;   /* decide again with it */
        }
        if (registration) registration.enabled = setting_on && !simulate;
        if ((decision.want_camera_session || decision.ask_permission) && !simulate && !capture) capture = [VISRDuoCapture new];
        if (decision.ask_permission && !simulate) [capture requestPermission];
        [capture setSessionWanted:decision.want_camera_session && !simulate];
    } else if (setting_on && !simulate) {
        decision = (struct host_duo_dual_decision){.closed = decision.closed, .reason = "camera accessory unavailable"};
        asking = refused = 0;
    }
#else
    if (setting_on && !simulate) {
        decision = (struct host_duo_dual_decision){.closed = decision.closed, .reason = "camera accessory unavailable"};
        asking = refused = 0;
    }
#endif
    atomic_store(&question, asking);
    static struct host_duo_notice refusal;
    if (host_duo_notice_step(&refusal, refused, [kept boolForKey:@"VISRDuoRefusedNotice"], simulate,
        atomic_exchange(&notice_shown, false))) [kept setBool:YES forKey:@"VISRDuoRefusedNotice"];
    atomic_store(&notice, refusal.due);
    if (decision.closed) holes_set(root_view, 1);
    atomic_store_explicit(&closed, decision.closed, memory_order_relaxed);
    int want_camera = decision.want_camera_session && !simulate;
    if (last_want != want_camera || !last_reason || strcmp(last_reason, decision.reason)) {
        last_want = want_camera;
        last_reason = decision.reason;
        host_logf(HOST_LOG_INFO, "duo dual: policy session=%d reason=%s t=%.3f", want_camera, last_reason,
            now);
    }
    struct host_duo_dual_snapshot next = {0};
    next.enabled = setting_on;
    next.simulate = simulate;
    next.reason = decision.reason;
    pthread_mutex_lock(&snapshot_lock);
    next.generation = snapshot.generation;
    unsigned simulated_width = 0, simulated_height = 0;
    char extra;
    if (simulate) {
        /* (the cover's points, also the setting's default: port_config.c) */
        static const char simulated_cover[] = "678x466";
        host_config_string("debug.duo_dual_simulate_cover", simulated_cover, value, sizeof(value));
        if (sscanf(value, "%ux%u%c", &simulated_width, &simulated_height, &extra) != 2 || !simulated_width ||
            !simulated_height || simulated_width > 4096 || simulated_height > 4096)
            sscanf(simulated_cover, "%ux%u", &simulated_width, &simulated_height);
    }
    next.cover_width = simulate ? simulated_width : cover_width;
    next.cover_height = simulate ? simulated_height : cover_height;
    next.cover_points = simulate ? simulated_height : cover_points;
    memcpy(next.cover_insets, cover_insets, sizeof(next.cover_insets));
    next.want_layout = decision.want_camera_session && (simulate || cover_layer != nil);
    if (decision.want_camera_session && !next.want_layout) next.reason = "cover disconnected";
    snapshot = next;
    pthread_mutex_unlock(&snapshot_lock);
}
#else
void host_duo_dual_attach(void *root_view) { (void)root_view; }
void host_duo_dual_detach(void) {}
void host_duo_dual_poll(void) {}
#endif

void host_duo_dual_snapshot(struct host_duo_dual_snapshot *out)
{
    if (!out) return;
    pthread_mutex_lock(&snapshot_lock);
    *out = snapshot;
    pthread_mutex_unlock(&snapshot_lock);
}

void *host_duo_dual_cover_acquire(unsigned *generation)
{
    void *layer = NULL;
    pthread_mutex_lock(&snapshot_lock);
    if (generation) *generation = snapshot.generation;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV && !TARGET_OS_VISION
    if (cover_layer) layer = (void *)CFRetain((__bridge CFTypeRef)cover_layer);
#endif
    pthread_mutex_unlock(&snapshot_lock);
    return layer;
}
