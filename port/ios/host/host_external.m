#import <UIKit/UIKit.h>
#import <QuartzCore/CAMetalLayer.h>
#import <AVFAudio/AVFAudio.h>
#import <objc/runtime.h>
#include <SDL3/SDL.h>
#include <TargetConditionals.h>
#include <stdatomic.h>
#include <pthread.h>
#include <math.h>
#include "ios_host.h"
#include "host_auto_pause.h"
#include "host_turn_warp.h"
#include "host_external.h"
#include "host_report_text.h"
#include "host_main_thread.h"
#include "host_game_thread.h"
#include "host_external_mode.h"
#include "host_external_session.h"
#include "host_external_splash.h"
#include "host_hinge.h"
#include "host_panel.h"
#include "host_topology_model.h"
#include "host_posture_layout.h"
#include "host_duo_dual.h"
#include "host_menu_pointer.h"
#include "host_output_cap.h"
#include "host_geometry.h"
#include "renderer_build.h"
#include "host_audio_route.h"
#include "host_audio_stall.h"
#include "host_audio_session.h"
#include "host_config.h"
#include "host_profile.h"
#include "host_player_text.h"
#include "host_development_env.h"

/* declared before the posture code (iPhone only) that calls it */
static void snapshot_output(int external,int width,int height,const char *reason);
#if !TARGET_OS_IOS || TARGET_OS_MACCATALYST
int host_external_audio_interrupted(void) { return 0; }   /* (only iPhone and iPad follow interruptions, below) */
#endif
#if !TARGET_OS_VISION
static struct host_external_snapshot snapshot;
static pthread_mutex_t snapshot_lock = PTHREAD_MUTEX_INITIALIZER;
static UIWindow *phone_window;
static int metal_enabled, companion_on;
static _Atomic int audio_changed;
static char mode_list[512];
static int forced_width, forced_height, forced_index;

static CFTimeInterval last_touch;
static UIScreen *output_screen;
static int output_width, output_height;
static void *phone_layer;
static int output_failures;
static _Atomic unsigned long long published_size;
static void publish_size(void);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
static void publish_place(void);
#endif
static void safe_insets_refresh(void);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
@interface VISRPosturePicture : UIView
@end
@implementation VISRPosturePicture
+ (Class)layerClass { return CAMetalLayer.class; }
@end
static VISRPosturePicture *posture_picture;
static int posture_output;
static struct host_posture_layout picture_layout;

/* Called between frames, through the same drain/switch path as an output
   change. SDL's root view stays full size for hinge geometry and input. */
static void posture_picture_commit(void) {
    struct host_posture_layout next;
    host_posture_layout_snapshot(&next);
    BOOL laptop=host_posture_picture_folded(&next,companion_on,metal_enabled);
    UIView *root=phone_window.rootViewController.view;
    if(companion_on) {posture_output=0;publish_size();posture_picture.hidden=YES;return;}
    if(!root || (!laptop && !posture_output))return;
    int width=0,height=0;
    SDL_GetWindowSizeInPixels(host_sdl_window(),&width,&height);
    if(laptop) {
        width=(int)lround(width*next.upper_half.width/root.bounds.size.width);
        height=(int)lround(height*next.upper_half.height/root.bounds.size.height);
        if(!posture_picture) {
            posture_picture=[[VISRPosturePicture alloc]init];
            posture_picture.userInteractionEnabled=NO;
            posture_picture.backgroundColor=UIColor.blackColor;
            root.backgroundColor=phone_window.backgroundColor=UIColor.blackColor;
            posture_picture.hidden=YES;
            [root insertSubview:posture_picture atIndex:0];
        }
        struct host_posture_rect r=next.upper_half;
        posture_picture.frame=CGRectMake(r.x,r.y,r.width,r.height);
    }
    host_output_cap_apply(width,height,host_sdl_output_cap_requested(),&width,&height);
    if(width<=0 || height<=0)return;
    CAMetalLayer *target=laptop?(CAMetalLayer *)posture_picture.layer:(__bridge CAMetalLayer *)phone_layer;
    if(laptop!=posture_output || (laptop &&
        (width!=output_width || height!=output_height))) {
        if(!host_gpu_output((__bridge void *)target,NULL,width,height))return;
        output_width=width;output_height=height;
        posture_output=laptop;
        publish_size();
        /* a posture change resizes the output: the generation moves, so a benchmark run that spans it is marked */
        snapshot_output(snapshot.external,output_width,output_height,"posture");
    }
    picture_layout=next;publish_place();
    posture_picture.hidden=!laptop;
}
/* The game-thread form: UIKit state is read and written on main, and the
   renderer switch runs on the game thread between frames like any output change. */
static void posture_picture_commit_threaded(void) {
    __block CAMetalLayer *target=nil;
    __block int width=0,height=0,laptop=0;
    __block struct host_posture_layout next;
    host_main_sync(^{
        host_posture_layout_snapshot(&next);
        laptop=host_posture_picture_folded(&next,companion_on,metal_enabled);
        UIView *root=phone_window.rootViewController.view;
        if(companion_on) {posture_output=0;publish_size();posture_picture.hidden=YES;return;}
        if(!root || (!laptop && !posture_output))return;
        SDL_GetWindowSizeInPixels(host_sdl_window(),&width,&height);
        if(laptop) {
            width=(int)lround(width*next.upper_half.width/root.bounds.size.width);
            height=(int)lround(height*next.upper_half.height/root.bounds.size.height);
            if(!posture_picture) {
                posture_picture=[[VISRPosturePicture alloc]init];
                posture_picture.userInteractionEnabled=NO;
                posture_picture.backgroundColor=UIColor.blackColor;
                root.backgroundColor=phone_window.backgroundColor=UIColor.blackColor;
                posture_picture.hidden=YES;
                [root insertSubview:posture_picture atIndex:0];
            }
            struct host_posture_rect r=next.upper_half;
            posture_picture.frame=CGRectMake(r.x,r.y,r.width,r.height);
        }
        host_output_cap_apply(width,height,host_sdl_output_cap_requested(),&width,&height);
        if(width<=0 || height<=0)return;
        if(laptop!=posture_output || (laptop && (width!=output_width || height!=output_height))) {
            target=laptop?(CAMetalLayer *)posture_picture.layer:(__bridge CAMetalLayer *)phone_layer;
        } else {
            picture_layout=next;publish_place();
            posture_picture.hidden=!laptop;
            safe_insets_refresh();
        }
    });
    if(!target)return;
    int accepted=host_gpu_output((__bridge void *)target,NULL,width,height);
    host_main_sync(^{
        if(!accepted)return;
        output_width=width;output_height=height;
        posture_output=laptop;
        publish_size();
        snapshot_output(snapshot.external,output_width,output_height,"posture");
        picture_layout=next;publish_place();
        posture_picture.hidden=!laptop;
        safe_insets_refresh();
    });
}
#endif
/* where a folded phone's picture is, as committed: any thread's answer (host_external_picture_place) */
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
static pthread_mutex_t place_lock=PTHREAD_MUTEX_INITIALIZER;
static struct host_picture_place place;
static int place_set;
static void publish_place(void) {
    struct host_posture_rect r=picture_layout.upper_half;
    pthread_mutex_lock(&place_lock);
    place_set=posture_output && picture_layout.laptop && !companion_on;
    place=(struct host_picture_place){(float)r.x,(float)r.y,(float)r.width,(float)r.height,
        (float)output_width,(float)output_height};
    pthread_mutex_unlock(&place_lock);
}
#endif
static void publish_size(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    int shown=companion_on||posture_output;
#else
    int shown=companion_on;
#endif
    atomic_store(&published_size,shown?((unsigned long long)(unsigned)output_width<<32)|(unsigned)output_height:0);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    publish_place();
#endif
}

#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
static UIScreen *candidate_screen;   /* the screen of the external scene offered to VISR */
#endif
/* Whether a screen is an external display rather than one of this device's panels (host_external_screen_is_external:
   the iPhone Duo's cover and inner displays are both built in, whichever of them UIScreen.mainScreen names).
   The Mac app's window on a second monitor is a window, not an external output. */
static int screen_is_external(UIScreen *screen) {
#if TARGET_OS_MACCATALYST
    (void)screen;return 0;
#elif TARGET_OS_IOS
    if(!screen)return 0;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    struct host_external_screen_signals signals={
        .main_screen=screen==UIScreen.mainScreen,
        .external_scene=screen==candidate_screen,
        .mirroring=screen.mirroredScreen!=nil,
        .phone=UIDevice.currentDevice.userInterfaceIdiom==UIUserInterfaceIdiomPhone,
        .mac=NSProcessInfo.processInfo.iOSAppOnMac,
    };
#pragma clang diagnostic pop
    return host_external_screen_is_external(&signals);
#else
    return screen && screen!=UIScreen.mainScreen;
#endif
}
/* A switch the renderer cannot take yet (before it starts) stays pending and is logged once. */
static int output_switch(void *layer,UIScreen *screen,int width,int height) {
    /* the Metal backend's output change restarts pacing through host_external_screen before
       returning, so publish the destination for that call and roll back on refusal. */
    UIScreen *previous_screen=output_screen;
    output_screen=screen;
    if(host_gpu_output(layer,(__bridge void *)screen,width,height)) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
        posture_output=0;
        posture_picture.hidden=YES;
#endif
        output_failures=0;publish_size();return 1;
    }
    output_screen=previous_screen;
    if(++output_failures==1)
        host_logf(HOST_LOG_WARN,"external display: the renderer cannot take the %dx%d output yet",width,height);
    return 0;
}
#if TARGET_OS_MACCATALYST
/* Runner-only synthetic output shapes; the actual app window stays put. */
static unsigned long test_output_frame;
#endif

#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
static UIWindow *external_window;
static UIWindowScene *waiting_scene;
static struct host_external_splash splash_state;
static NSArray<UIScreenMode *> *offered;
static struct host_external_mode candidates[64];
static int candidate_count, preferred_index, requested_index = -1;
static struct host_external_session session_state;
static int drawable_cap;
static CFTimeInterval deadline, accessory_available_since;
static int mode_refusals;
static CGSize mode_accepted;
static int mode_reissued;
static int first_low=-1, accepting_low;
static id accessory_registration;
/* when the scene accessory was first seen offered with the game off the display (host_external_offer_track) */
static double accessory_offer_since;
static int accessory_available_logged=-1;
static struct host_external_refresh accessory_refresh;
static struct host_audio_route audio_route;
static _Atomic int audio_recover;
/* the route changed since audio_open_poll last looked */
static _Atomic int audio_open_changed;
/* a system interruption (a call, Siri, an alarm) is under way: the system has stopped the sound on purpose, so the
   stall check and debug.audio_reopen_test leave it alone until it ends. 0 for none, else that interruption's own
   number, so letting one go never lets go of another that began meanwhile. Its end clears it; when no end comes,
   audio_hold_poll does (host_audio_hold_ask has the rule, and why becoming active alone does not). */
static _Atomic int audio_interrupted;
int host_external_audio_interrupted(void) { return atomic_load(&audio_interrupted)!=0; }
static UILabel *playing_label;
static IMP original_configuration[2];
static Class configuration_class[2];

@interface VISRExternalView : UIView
@end
@implementation VISRExternalView
+ (Class)layerClass { return CAMetalLayer.class; }
@end
/* The scene's root view is plain black; the Metal view inside it is the largest aspect-correct rectangle of the
   screen the drawable fits, so a picture rendered below the screen's size is scaled up by the layer to fill it
   (bars only where the shapes differ), whatever size the system gives the scene. */
static VISRExternalView *external_metal_view;
static CGSize external_drawable;
static int external_fit_pending;
static int external_fit_fenced;
static void external_fit(UIView *root);
static void external_log_geometry(const char *when) {
    UIView *root=external_window.rootViewController.view;
    UIScreen *screen=candidate_screen;
    host_logf(HOST_LOG_INFO,"external display: %s: scene %.0fx%.0f pt, screen scale %.2f (native %.2f, %.0fx%.0f px), picture %.0fx%.0f pt at %.0f,%.0f for a %.0fx%.0f drawable",
        when,root.bounds.size.width,root.bounds.size.height,screen.scale,screen.nativeScale,
        screen.nativeBounds.size.width,screen.nativeBounds.size.height,
        external_metal_view.frame.size.width,external_metal_view.frame.size.height,
        external_metal_view.frame.origin.x,external_metal_view.frame.origin.y,
        external_drawable.width,external_drawable.height);
}
/* What is actually on screen, read back from UIKit, not what VISR asked for: the window's visibility and scene, the
   scene's activation state, whether the system still mirrors the main screen onto this one, and whether the Metal
   view is in that window. */
static CFTimeInterval verify_at;
static int verify_left;
static void external_log_verified(const char *when) {
    UIWindow *window=external_window;
    UIWindowScene *scene=window.windowScene;
    const char *state=!scene?"none":scene.activationState==UISceneActivationStateForegroundActive?"foreground-active":
        scene.activationState==UISceneActivationStateForegroundInactive?"foreground-inactive":
        scene.activationState==UISceneActivationStateBackground?"background":"unattached";
    id mirrored=[UIScreen.mainScreen valueForKey:@"mirroredScreen"];
    host_logf(HOST_LOG_INFO,"external display: verified %s: window %s (hidden %d, key %d, level %.0f), scene screen is the connected display %d, scene %s, metal view in the window %d (hidden %d, alpha %.2f), the main screen is mirrored to a screen %d, %lu screens",
        when,window?"present":"missing",window.hidden,window.keyWindow,window.windowLevel,
        scene.screen==candidate_screen,state,external_metal_view.window==window,external_metal_view.hidden,
        external_metal_view.alpha,mirrored!=nil,(unsigned long)UIScreen.screens.count);
}
@interface VISRExternalRoot : UIView
@end
@implementation VISRExternalRoot
- (void)layoutSubviews { [super layoutSubviews];external_fit(self); }
@end
static void external_fit(UIView *root) {
    if(!external_metal_view || external_metal_view.superview!=root)return;
    double rect[4];
    if(!host_external_fit(root.bounds.size.width,root.bounds.size.height,(int)external_drawable.width,
        (int)external_drawable.height,rect))return;
    CGRect frame=CGRectMake(rect[0],rect[1],rect[2],rect[3]);
    CAMetalLayer *layer=(CAMetalLayer *)external_metal_view.layer;
    if(host_game_thread_enabled() && !external_fit_fenced) {
        if(!CGRectEqualToRect(external_metal_view.frame,frame) || !CGSizeEqualToSize(layer.drawableSize,external_drawable))
            external_fit_pending=1;
        return;
    }
    BOOL gravity_off=![layer.contentsGravity isEqualToString:kCAGravityResize];
    BOOL frame_off=!CGRectEqualToRect(external_metal_view.frame,frame);
    if(!gravity_off && !frame_off && CGSizeEqualToSize(layer.drawableSize,external_drawable))return;
    /* (the SMOOTH VIEW presenter is paused around every layer write, the frame too: a size UIKit changes with
       the frame goes back to the renderer's here) */
    host_turn_warp_pause();
    if(gravity_off)layer.contentsGravity=kCAGravityResize;
    if(frame_off)external_metal_view.frame=frame;
    if(!CGSizeEqualToSize(layer.drawableSize,external_drawable))layer.drawableSize=external_drawable;
    host_turn_warp_resume();
}
@interface VISRExternalSceneDelegate : NSObject <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end

static NSString *audio_route_text(void) {
    NSMutableArray<NSString *> *ports=[NSMutableArray array];
    for(AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs)
        [ports addObject:[NSString stringWithFormat:@"%@:" HOST_LOG_PRIVATE_OPEN "%@:%@" HOST_LOG_PRIVATE_CLOSE,port.portType,port.UID,port.portName]];
    return [ports componentsJoinedByString:@", "];
}
/* an output that carries a display or a car as well as sound: a route change to or from one reopens the sound
   device (host_audio_route.h) */
static int audio_route_external(void) {
    for (AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs)
        if ([port.portType isEqualToString:AVAudioSessionPortHDMI] ||
            [port.portType isEqualToString:AVAudioSessionPortAirPlay] ||
            [port.portType isEqualToString:AVAudioSessionPortUSBAudio] ||
            [port.portType isEqualToString:AVAudioSessionPortDisplayPort] ||
            [port.portType isEqualToString:AVAudioSessionPortCarAudio]) return 1;
    return 0;
}
/* an output that carries video as well as sound (HDMI, AirPlay): a display the system may hand a scene */
static int audio_route_has_video(void) {
    for (AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs)
        if ([port.portType isEqualToString:AVAudioSessionPortHDMI] ||
            [port.portType isEqualToString:AVAudioSessionPortAirPlay]) return 1;
    return 0;
}
static NSString *connected_port_name(void) {
    for (AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs)
        if ([port.portType isEqualToString:AVAudioSessionPortHDMI] ||
            [port.portType isEqualToString:AVAudioSessionPortAirPlay]) return port.portName;
    return nil;
}
/* the name for logs and for telling one display from another: never shown, so never translated */
static NSString *port_name(void) {
    return connected_port_name() ?: @"External display";
}
static NSString *playing_on(void) {
    NSString *name = connected_port_name();
    return name ? host_player_text_filled(_text_external_playing_on, PLAYER_TEXT_STRING("display", name.UTF8String)) :
        host_player_text(_text_external_playing_on_external);
}
/* what the snapshot, and so a report, says in place of port_name: the kind of port, never the name a person gave it */
static const char *port_kind(void) {
    for (AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs) {
        if ([port.portType isEqualToString:AVAudioSessionPortHDMI]) return host_report_display_kind("HDMI");
        if ([port.portType isEqualToString:AVAudioSessionPortAirPlay]) return host_report_display_kind("AirPlay");
    }
    return host_report_display_kind("other");
}
static UISceneConfiguration *external_configuration(void) {
    UISceneConfiguration *config = [UISceneConfiguration configurationWithName:@"VISRExternalDisplay"
        sessionRole:UIWindowSceneSessionRoleExternalDisplayNonInteractive];
    config.delegateClass = VISRExternalSceneDelegate.class;
    return config;
}
static UISceneConfiguration *configuration(id self, SEL selector, UIApplication *app,
    UISceneSession *session, UISceneConnectionOptions *options) {
    if ([session.role isEqualToString:UIWindowSceneSessionRoleExternalDisplayNonInteractive])
        return external_configuration();
    for (int i=0;i<2;i++)
        if (original_configuration[i] && [self isKindOfClass:configuration_class[i]])
            return ((UISceneConfiguration *(*)(id,SEL,UIApplication *,UISceneSession *,UISceneConnectionOptions *))
                original_configuration[i])(self,selector,app,session,options);
    return nil;
}
/* Before UIApplicationMain can offer the legacy external role to SDL. */
__attribute__((constructor)) static void install_configuration(void) {
    if(@available(iOS 27.0,*))return;
    SEL selector=@selector(application:configurationForConnectingSceneSession:options:);
    const char *names[]={"SDLUIKitSceneDelegate","SDLUIKitDelegate"};
    for(int i=0;i<2;i++) {
        configuration_class[i]=objc_getClass(names[i]);
        Method method=class_getInstanceMethod(configuration_class[i],selector);
        /* a class that inherits the method from the other would hand back our own replacement as SDL's */
        if(method && method_getImplementation(method)!=(IMP)configuration)
            original_configuration[i]=method_setImplementation(method,(IMP)configuration);
    }
}
static void begin_modes(void) {
    if (!candidate_screen) return;
    offered=candidate_screen.availableModes;
    candidate_count=(int)MIN(offered.count,64);
    preferred_index=-1;
    for(int i=0;i<candidate_count;i++) {
        UIScreenMode *mode=offered[i];
        candidates[i]=(struct host_external_mode){(int)mode.size.width,(int)mode.size.height,mode.pixelAspectRatio,0};
        host_logf(HOST_LOG_INFO,"external display: offered %dx%d, pixel aspect %.4f",
            candidates[i].width,candidates[i].height,candidates[i].pixel_aspect);
    }
    /* (by size, not by object: preferredMode need not be the same object as its availableModes entry, and a miss sent
       the choice to the largest mode, asking a 1080p TV for 4K first) */
    UIScreenMode *preferred=candidate_screen.preferredMode;
    preferred_index=host_external_mode_preferred(candidates,(size_t)candidate_count,(int)preferred.size.width,
        (int)preferred.size.height,preferred.pixelAspectRatio);
    first_low=-1;accepting_low=0;mode_accepted=CGSizeZero;mode_refusals=0;
    requested_index=-1;
    host_external_session_connect(&session_state,(uintptr_t)(__bridge void *)external_window.windowScene);
    pthread_mutex_lock(&snapshot_lock);
    snapshot.generation++;
    snapshot.mode_count=candidate_count;
    snprintf(snapshot.name,sizeof(snapshot.name),"%s",port_kind());
    for(int i=0;i<candidate_count;i++) {
        snapshot.modes[i].width=candidates[i].width;snapshot.modes[i].height=candidates[i].height;
    }
    pthread_mutex_unlock(&snapshot_lock);
    /* (UIScreenMode carries no refresh rate: the screen's rate is the current mode's, the preferred one's when the
       display connected in it) */
    host_logf(HOST_LOG_INFO,"external display: connected, " HOST_LOG_PRIVATE ", %d modes, preferred %.0fx%.0f, current %.0fx%.0f at %ld Hz%s",
        port_name().UTF8String,candidate_count,candidate_screen.preferredMode.size.width,
        candidate_screen.preferredMode.size.height,candidate_screen.currentMode.size.width,candidate_screen.currentMode.size.height,
        (long)candidate_screen.maximumFramesPerSecond,
        candidate_screen.currentMode==candidate_screen.preferredMode?" (the preferred mode)":"");
}
/* The launch menu's artwork (icon over the VISR wordmark on the menu background), scaled to the display. */
static UIWindow *splash_window(UIWindowScene *scene) {
    UIWindow *window=[[UIWindow alloc]initWithWindowScene:scene];
    UIViewController *controller=[UIViewController new];
    UIView *view=[[UIView alloc]initWithFrame:scene.coordinateSpace.bounds];
    CGFloat unit=MAX(1.0,MIN(view.bounds.size.width,view.bounds.size.height)/400.0);
    view.backgroundColor=[UIColor colorWithRed:0x08/255.0 green:0x12/255.0 blue:0x16/255.0 alpha:1];
    UIImageView *icon=[[UIImageView alloc]initWithImage:[UIImage imageNamed:@"VISRIcon"]];
    icon.contentMode=UIViewContentModeScaleAspectFit;icon.clipsToBounds=YES;
    icon.layer.cornerCurve=kCACornerCurveContinuous;icon.layer.cornerRadius=104*unit*0.2237;
    UILabel *title=[UILabel new];
    UIFont *font=[UIFont fontWithName:@"Orbitron-Regular" size:36*unit]?:[UIFont systemFontOfSize:36*unit];
    title.attributedText=[[NSAttributedString alloc]initWithString:@"VISR" attributes:@{
        NSFontAttributeName:font,NSKernAttributeName:@(2.16*unit),
        NSForegroundColorAttributeName:[UIColor colorWithRed:0xe8/255.0 green:0xf6/255.0 blue:0xfa/255.0 alpha:1]}];
    UIStackView *stack=[[UIStackView alloc]initWithArrangedSubviews:@[icon,title]];
    stack.axis=UILayoutConstraintAxisVertical;stack.alignment=UIStackViewAlignmentCenter;stack.spacing=16*unit;
    stack.translatesAutoresizingMaskIntoConstraints=NO;
    [view addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.centerXAnchor constraintEqualToAnchor:view.centerXAnchor],
        [stack.centerYAnchor constraintEqualToAnchor:view.centerYAnchor],
        [icon.widthAnchor constraintEqualToConstant:104*unit],[icon.heightAnchor constraintEqualToConstant:104*unit]]];
    controller.view=view;window.rootViewController=controller;window.hidden=NO;
    return window;
}
static int renderer_is_metal(void) {
    if(HALO_METAL_ONLY)return 1;
    char renderer[16]="";
    const char *launch=getenv("HALO_RENDERER");
    if(launch&&*launch)snprintf(renderer,sizeof(renderer),"%s",launch);
    else host_config_string("display.renderer","metal",renderer,sizeof(renderer));
    return !strcmp(renderer,"metal");
}
@implementation VISRExternalSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    (void)session;(void)options;
    if(![scene isKindOfClass:UIWindowScene.class])return;
    if(!phone_window) {
        waiting_scene=(UIWindowScene *)scene;
        if(host_external_splash_connect(&splash_state,(uintptr_t)(__bridge void *)scene)) {
            self.window=splash_window(waiting_scene);
            host_logf(HOST_LOG_INFO,"external display: showing the splash until the game starts");
        }
        return;
    }
    /* the splash window gives way to the game's */
    if(self.window && external_window!=self.window) { self.window.hidden=YES;self.window=nil; }
    if(!metal_enabled) {
        host_logf(HOST_LOG_INFO,"external display: renderer is OpenGL ES; the system mirrors this device");return;
    }
    UIWindowScene *window_scene=(UIWindowScene *)scene;
    if(self.window && external_window==self.window)return;
    self.window=[[UIWindow alloc]initWithWindowScene:window_scene];
    UIViewController *controller=[UIViewController new];
    controller.view=[[VISRExternalRoot alloc]initWithFrame:window_scene.coordinateSpace.bounds];
    controller.view.backgroundColor=UIColor.blackColor;
    external_metal_view=[[VISRExternalView alloc]initWithFrame:controller.view.bounds];
    external_metal_view.backgroundColor=UIColor.blackColor;
    [controller.view addSubview:external_metal_view];
    self.window.rootViewController=controller;self.window.hidden=NO;
    external_window=self.window;candidate_screen=window_scene.screen;
    candidate_screen.overscanCompensation=UIScreenOverscanCompensationNone;
    begin_modes();
}
- (void)sceneDidDisconnect:(UIScene *)scene {
    if(waiting_scene==scene)waiting_scene=nil;
    host_external_splash_disconnect(&splash_state,(uintptr_t)(__bridge void *)scene);
    if(host_external_session_disconnect(&session_state,(uintptr_t)(__bridge void *)scene)) {
        candidate_screen=nil;requested_index=-1;
        pthread_mutex_lock(&snapshot_lock);snapshot.generation++;pthread_mutex_unlock(&snapshot_lock);
    }
    if(external_window==self.window)external_metal_view=nil;
    self.window=nil;(void)scene;
}
@end
#endif

void host_external_install(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    static int installed;
    if(installed++)return;
    [NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionRouteChangeNotification object:nil queue:nil
        usingBlock:^(NSNotification *note){
            (void)note;atomic_store(&audio_open_changed,1);atomic_store(&audio_changed,1);
        }];
    /* a mode change (the display's own, or the one VISR asked for) resizes the scene: place the picture again */
    [NSNotificationCenter.defaultCenter addObserverForName:UIScreenModeDidChangeNotification object:nil queue:NSOperationQueue.mainQueue
        usingBlock:^(NSNotification *note){
            if(note.object!=candidate_screen || !external_window)return;
            UIView *root=external_window.rootViewController.view;
            [root setNeedsLayout];[root layoutIfNeeded];
            if(external_drawable.width>0)external_log_geometry("the display changed its mode");
        }];
    [NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionInterruptionNotification object:nil queue:nil
        usingBlock:^(NSNotification *note){
            NSUInteger type=[note.userInfo[AVAudioSessionInterruptionTypeKey] unsignedIntegerValue];
            if(type!=AVAudioSessionInterruptionTypeBegan && type!=AVAudioSessionInterruptionTypeEnded)return;
            int disconnected=0;
            if(@available(iOS 17.0,*)) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
                /* (the key is deprecated in iOS 27 for the deactivation context, which iOS 17 to 26 do not have) */
                disconnected=[note.userInfo[AVAudioSessionInterruptionReasonKey] unsignedIntegerValue]==
                    AVAudioSessionInterruptionReasonRouteDisconnected;
#pragma clang diagnostic pop
            }
            static _Atomic int interruptions;
            int interrupted=atomic_load(&audio_interrupted),recover=0;
            host_audio_interruption(type==AVAudioSessionInterruptionTypeBegan,disconnected,&interrupted,&recover);
            /* (a disconnect during a call leaves the call's own hold; any other beginning is a new one) */
            if(interrupted && !disconnected)interrupted=atomic_fetch_add(&interruptions,1)+1;
            atomic_store(&audio_interrupted,interrupted);
            if(recover){atomic_store(&audio_recover,1);atomic_store(&audio_open_changed,1);atomic_store(&audio_changed,1);}
        }];
    [NSNotificationCenter.defaultCenter addObserverForName:AVAudioSessionMediaServicesWereResetNotification object:nil queue:nil
        usingBlock:^(NSNotification *note){
            (void)note;atomic_store(&audio_recover,1);atomic_store(&audio_open_changed,1);atomic_store(&audio_changed,1);
        }];
#endif
}
void host_external_menu_splash(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    uintptr_t scene=host_external_splash_menu(&splash_state,renderer_is_metal());
    if(scene && waiting_scene) {
        VISRExternalSceneDelegate *delegate=(VISRExternalSceneDelegate *)waiting_scene.delegate;
        if([delegate isKindOfClass:VISRExternalSceneDelegate.class] && !delegate.window) {
            delegate.window=splash_window(waiting_scene);
            host_external_splash_shown(&splash_state,scene);
        }
    }
#endif
}
void host_external_attach(void *window_pointer,int metal) {
    host_main_sync(^{
        SDL_Window *window=window_pointer;
        metal_enabled=metal;
        phone_window=(__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),
            SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER,NULL);
        host_hinge_attach((__bridge void *)phone_window.rootViewController.view);
        host_posture_attach((__bridge void *)phone_window.rootViewController.view);
        /* display.two_screens: the cover scene and its camera session (Metal only) */
        if(metal)host_duo_dual_attach((__bridge void *)phone_window.rootViewController.view);
        else host_duo_dual_detach();
        phone_layer=host_sdl_metal_layer();
        output_screen=phone_window.windowScene.screen;
        SDL_GetWindowSizeInPixels(window,&output_width,&output_height);
        snapshot_output(screen_is_external(output_screen),output_width,output_height,"preferred");
        last_touch=CACurrentMediaTime();
        host_external_install();
        atomic_store(&audio_changed,1);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        host_audio_route_update(&audio_route,audio_route_text().UTF8String,AVAudioSession.sharedInstance.sampleRate,
            (int)AVAudioSession.sharedInstance.outputNumberOfChannels,audio_route_external(),0);
#endif
        const char *forced=getenv("HALO_EXTERNAL_MODE");
        char config[512];
        host_config_string("debug.external_mode","",config,sizeof(config));
        host_external_force(forced&&*forced?forced:config);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        host_external_splash_attach(&splash_state);
        if(waiting_scene) {
            UIWindowScene *scene=waiting_scene;waiting_scene=nil;
            [(VISRExternalSceneDelegate *)scene.delegate scene:scene willConnectToSession:scene.session options:nil];
        }
        if(!metal)host_logf(HOST_LOG_INFO,"external display: renderer is OpenGL ES; the system mirrors this device");
        /* UISceneAccessory is in the iOS 27 SDK; an app built with an earlier SDK (the CI's) mirrors on iOS 27 */
#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000
        if (@available(iOS 27.0,*)) {
            if(metal && !accessory_registration)
                accessory_registration=[phone_window.rootViewController registerSceneAccessory:
                    [UISceneAccessory externalNonInteractiveSceneAccessoryWithConfiguration:external_configuration()]];
            accessory_available_logged=-1;
        }
#endif
#endif
    });
}
static void snapshot_output(int external,int width,int height,const char *reason) {
    pthread_mutex_lock(&snapshot_lock);
    snapshot.external=external;snapshot.width=width;snapshot.height=height;
    snapshot.refresh_hertz=(int)output_screen.maximumFramesPerSecond;
    snapshot.generation++;
    snprintf(snapshot.reason,sizeof(snapshot.reason),"%s",reason);
    if(!external){snapshot.name[0]=0;snapshot.mode_count=0;}
    pthread_mutex_unlock(&snapshot_lock);
}
void host_external_snapshot(struct host_external_snapshot *out) {
    if(!host_game_thread_enabled()) {
        pthread_mutex_lock(&snapshot_lock);*out=snapshot;pthread_mutex_unlock(&snapshot_lock);
    }
    host_main_sync(^{
        if(host_game_thread_enabled()) {
            pthread_mutex_lock(&snapshot_lock);*out=snapshot;pthread_mutex_unlock(&snapshot_lock);
        }
        if(!companion_on && phone_window) {
            SDL_GetWindowSizeInPixels(host_sdl_window(),&out->width,&out->height);
            out->refresh_hertz=(int)phone_window.windowScene.screen.maximumFramesPerSecond;
            snprintf(out->reason,sizeof(out->reason),"preferred");
        }
    });
}
/* The device's own screen as the report describes it: the screen of the app's window scene (the panel the app is
   on), which on the iPhone Duo is not always UIScreen.mainScreen. valid is 0 where there is no such window. */
void host_external_device_screen(struct host_device_screen *out) {
    memset(out,0,sizeof(*out));
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    host_main_sync(^{
        UIScreen *screen=phone_window.windowScene.screen;
        /* (an iPad's window dragged to a monitor under Stage Manager is not this device's own screen) */
        if(!screen || screen_is_external(screen))return;
        struct host_hinge_snapshot hinge;
        host_hinge_snapshot(&hinge);
        out->valid=1;
        out->width=screen.nativeBounds.size.width;
        out->height=screen.nativeBounds.size.height;
        out->maximum_frames=(long)screen.maximumFramesPerSecond;
        snprintf(out->panel,sizeof(out->panel),"%s",host_panel_name(host_panel_from_hinge(&hinge)));
    });
#endif
}
int host_external_active(void) {
    if(!host_game_thread_enabled())return snapshot.external;
    pthread_mutex_lock(&snapshot_lock);int active=snapshot.external;pthread_mutex_unlock(&snapshot_lock);
    return active;
}
static void host_external_displays_main(struct host_external_displays *out) {
    memset(out,0,sizeof(*out));
    out->accessory_available=-1;
    struct host_external_display_signals signals={.game_external=snapshot.external};
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    /* ("Designed for iPad" on a Mac: the Mac's monitors are not external displays of this app) */
    signals.ios_app_on_mac=NSProcessInfo.processInfo.iOSAppOnMac;
    if(!signals.ios_app_on_mac) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        /* (UIScreen.screens still lists a mirroring display, with the device's screen as its mirroredScreen) */
        for(UIScreen *screen in UIScreen.screens) {
            if(!screen_is_external(screen))continue;   /* (this device's own panels, as the iPhone Duo's two) */
            out->other_screens++;
            if(screen.mirroredScreen)out->mirroring_screens++;
        }
#pragma clang diagnostic pop
        for(AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs) {
            if([port.portType isEqualToString:AVAudioSessionPortHDMI]){snprintf(out->video_route,sizeof(out->video_route),"hdmi");break;}
            if([port.portType isEqualToString:AVAudioSessionPortAirPlay])snprintf(out->video_route,sizeof(out->video_route),"airplay");
        }
#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000
        if(@available(iOS 27.0,*)) {
            UISceneAccessoryRegistration *registration=accessory_registration;
            if(registration) {
                out->accessory_available=registration.available?1:0;
                /* (the clock host_external_poll keeps; read here for the current offer only) */
                if(registration.available && !snapshot.external && !candidate_screen && accessory_offer_since>0)
                    signals.accessory_offered_seconds=CACurrentMediaTime()-accessory_offer_since;
            }
        }
#endif
    }
#endif
    signals.other_screens=out->other_screens;signals.mirroring_screens=out->mirroring_screens;
    signals.hdmi_route=!strcmp(out->video_route,"hdmi");
    out->use=host_external_display_use(&signals);
}
static void * host_external_phone_layer_main(void) { return companion_on?phone_layer:NULL; }
static void * host_external_screen_main(void) { return (__bridge void *)(output_screen?:UIScreen.mainScreen); }
/* The window scene the renderer presents in: the external display's while the game is on it, else the game
   window's (which Stage Manager may have moved to another screen). Its display link runs on that display's clock;
   UIScreen's own display link is deprecated in iOS 27 and is not tied to the scene's display. nil before the game
   window exists. */
static void * host_external_scene_main(void) {
    UIWindowScene *scene=nil;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(external_window && candidate_screen && output_screen==candidate_screen)scene=external_window.windowScene;
#endif
    if(!scene && phone_window && output_screen==phone_window.windowScene.screen)scene=phone_window.windowScene;
    return (__bridge void *)scene;
}
int host_external_size(int *width,int *height) {
#if TARGET_OS_MACCATALYST
    const char *test=host_development_getenv("HALO_TEST_OUTPUT_SIZES");
    if(test && *test) {
        int count=0,w=0,h=0;
        if(!host_external_mode_parse(test,0,&w,&h,&count))host_fatal("Invalid HALO_TEST_OUTPUT_SIZES");
        int index=(int)(test_output_frame/90);
        if(index>=count)index=count-1;
        if(!host_external_mode_parse(test,index,&w,&h,&count) || w<=0 || h<=0)
            host_fatal("HALO_TEST_OUTPUT_SIZES needs explicit sizes");
        *width=w;*height=h;return 1;
    }
#endif
    if(host_game_thread_enabled() && !host_on_main_thread()) {
        unsigned long long size=atomic_load(&published_size);
        if(!size)return 0;
        *width=(int)(size>>32);*height=(int)(unsigned)size;return 1;
    }
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    if(posture_output && !companion_on) {*width=output_width;*height=output_height;return 1;}
#endif
    if(!companion_on)return 0;
    *width=output_width;*height=output_height;return 1;
}

/* A list is retained for live chords and suite iteration. Repeating it does
   not reset the player's current selection. An empty list restores policy. */
static int host_external_force_main(const char *mode) {
    if(!mode)mode="";
    if(strlen(mode)>=sizeof(mode_list))return 0;
    int width=0,height=0,count=0;
    if(!host_external_mode_parse(mode,0,&width,&height,&count))return 0;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(candidate_screen) {
        if(width && host_external_mode_choose(candidates,(size_t)candidate_count,preferred_index,0,
            width,height)<0)return 0;
    }
#endif
    if(!strcmp(mode,mode_list))return 1;
    snprintf(mode_list,sizeof(mode_list),"%s",mode);forced_index=0;
    forced_width=width;forced_height=height;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(candidate_screen){session_state.negotiating=1;requested_index=-1;}
#endif
    return 1;
}
static int host_external_cycle_main(int direction) {
    if(!mode_list[0])return 0;
    int width=0,height=0,count=0;
    if(!host_external_mode_parse(mode_list,0,&width,&height,&count))return 0;
    int next=(forced_index+(direction<0?-1:1)+count)%count;
    if(!host_external_mode_parse(mode_list,next,&width,&height,&count))return 0;
    forced_index=next;forced_width=width;forced_height=height;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(candidate_screen){session_state.negotiating=1;requested_index=-1;}
#endif
    return 1;
}
static void host_external_mode_label_main(char *text,size_t size) {
    if(forced_width)snprintf(text,size,"%dx%d",forced_width,forced_height);
    else snprintf(text,size,"preferred");
}
static int host_external_ready_main(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    return snapshot.external && !session_state.negotiating && !session_state.pending &&
        (!forced_width || (snapshot.width==forced_width && snapshot.height==forced_height));
#else
    return 0;
#endif
}

#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
static CGSize mode_before;
static void mode_accept(void) {
    host_external_session_accept(&session_state);
    mode_accepted=candidate_screen.currentMode.size;
    int width=0,height=0;
    host_external_mode_drawable((int)mode_accepted.width,(int)mode_accepted.height,drawable_cap,&width,&height);
    const char *reason=forced_width?"forced":
        width<(int)mode_accepted.width || height<(int)mode_accepted.height?"capped":
        requested_index==preferred_index?"preferred":"capped";
    pthread_mutex_lock(&snapshot_lock);
    snprintf(snapshot.reason,sizeof(snapshot.reason),"%s",reason);
    pthread_mutex_unlock(&snapshot_lock);
    host_logf(HOST_LOG_INFO,"external display: physical %.0fx%.0f at %ld Hz, drawable %dx%d [%s]%s",
        mode_accepted.width,mode_accepted.height,(long)candidate_screen.maximumFramesPerSecond,
        width,height,reason,forced_width?" OUTPUT FORCED BY debug.external_mode":"");
}
@interface VISRCompanionTouch : UIGestureRecognizer
@end
@implementation VISRCompanionTouch
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)touches;(void)event;last_touch=CACurrentMediaTime();self.state=UIGestureRecognizerStateFailed;
}
@end
static void label_layout(void) {
    if(!playing_label || !snapshot.external)return;
    CGRect bounds=phone_window.rootViewController.view.bounds;
    double ratio=output_height>0?(double)output_width/output_height:16.0/9.0;
    double width=MIN(bounds.size.width,bounds.size.height*ratio);
    double margin=(bounds.size.width-width)/2;
    UIEdgeInsets safe=phone_window.safeAreaInsets;
    double left=MAX(0,margin-safe.left),right=MAX(0,margin-safe.right);
    double top=(bounds.size.height-width/ratio)/2;
    playing_label.hidden=NO;
    if(MAX(left,right)>=48) {
        BOOL on_right=right>=left;
        playing_label.frame=CGRectMake(on_right?bounds.size.width-margin+4:safe.left+4,safe.top+8,
            MAX(left,right)-8,56);
    } else if(top-safe.top>=24) {
        playing_label.frame=CGRectMake(safe.left+8,safe.top,bounds.size.width-safe.left-safe.right-16,24);
    } else playing_label.hidden=YES;
    playing_label.alpha=host_external_companion_dim();
}
#endif
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
/* Sound back on the route the system has now (the player's own pick in the output menu is one), after a route
   change, an interruption's end, a media services reset or a stall: the session made active again (the system
   deactivates it in an interruption, and SDL activates it only when its first device opens), then every stream
   and the device under them closed and opened again on that route. All of it, and `done` after it, runs off the main
   thread (host_sdl_audio_reopen): the game waits for this poll every frame. With sound off no device is open and the
   session belongs to other apps, so it stays as it is. */
static int audio_activate(const char *why) {
    @autoreleasepool {
        NSError *error=nil;
        if(![AVAudioSession.sharedInstance setActive:YES error:&error])
            host_logf(HOST_LOG_WARN,"audio route: cannot make the audio session active (%s): " HOST_LOG_FAILURE,
                why,HOST_LOG_FAILURE_OF(error));
        host_logf(HOST_LOG_INFO,"audio route: reopening the sound device (%s), output %s",why,
            audio_route_text().UTF8String);
    }
    return 1;
}
static int audio_reopen(const char *why, void (*done)(void)) {
    return host_sdl_audio_reopen(why,audio_activate,done);
}
/* What the system gives the game on the route it has now. */
static void audio_route_log(void) {
    @autoreleasepool {
        AVAudioSession *audio=AVAudioSession.sharedInstance;
        host_logf(HOST_LOG_INFO,"audio route: category=%s mode=%s output=%s rate=%.0f Hz latency=%.3f s",
            audio.category.UTF8String,audio.mode.UTF8String,audio_route_text().UTF8String,
            audio.sampleRate,audio.outputLatency);
        char granted[256];
        host_audio_session_describe(granted,sizeof(granted));
        host_logf(HOST_LOG_INFO,"audio route: timing: %s",granted);
    }
}
/* An interruption whose end never came: let go of its hold once the sound runs again or the system gives the audio
   session back. The session keeps its category and options (with the game's music off it mixes with the player's
   own), so asking never stops another app's sound; a refusal is the call still going on, and leaves the streams as
   they are. The asking takes the system a while either way, so it runs off the main thread too. */
static atomic_int audio_hold_asked; /* the interruption the asking is about */
static int audio_activate_held(const char *why) {
    @autoreleasepool {
        NSError *error=nil;
        int token=atomic_load(&audio_hold_asked);
        if(![AVAudioSession.sharedInstance setActive:YES error:&error]) {
            host_logf(HOST_LOG_INFO, "audio route: no end of the interruption yet, and the system keeps the sound: " HOST_LOG_FAILURE,
                HOST_LOG_FAILURE_OF(error));
            return 0;
        }
        /* (its end came meanwhile, or another one began: the poll reopens for those) */
        if(!atomic_compare_exchange_strong(&audio_interrupted,&token,0))return 0;
        host_logf(HOST_LOG_INFO,"audio route: the interruption is over though the system never said so (it gives the "
            "sound back); reopening the sound device (%s), output %s",why,audio_route_text().UTF8String);
    }
    return 1;
}
/* what audio_open_poll knows of a sound device that would not open */
static struct host_audio_open audio_opening;
/* 1 when the rest of the poll waits for the next frame: a reopen has just been queued, or the streams are in use. */
static int audio_hold_poll(unsigned long long now) {
    static struct host_audio_hold hold;
    static unsigned long long polled;
    int token=atomic_load(&audio_interrupted);
    if(token && now-polled<250*SDL_NS_PER_MS)return 0;
    /* (asked before the turn is used: an answer that did not come must not cost an ask) */
    int open=token?host_sdl_audio_any_open():0, stalled=token?host_sdl_audio_stalled(now):0;
    if(open<0 || stalled<0)return 1;
    polled=now;
    AVAudioSession *session=AVAudioSession.sharedInstance;
    if(!host_audio_hold_ask(&hold,now,token,
        token && UIApplication.sharedApplication.applicationState==UIApplicationStateActive,
        token && session.secondaryAudioShouldBeSilencedHint))return 0;
    /* (no stream to bring back: the sound is off, or its device was refused. The session is left to other apps; the
       waiting is over all the same, and the next open finds out whether the system agrees) */
    if(!open) {
        if(!atomic_compare_exchange_strong(&audio_interrupted,&token,0))return 0;
        host_audio_open_hold_over(&audio_opening);
        host_logf(HOST_LOG_INFO,"audio route: the interruption's end never came; the sound device may be opened again");
        return 0;
    }
    if(stalled) {
        atomic_store(&audio_hold_asked,token);
        host_sdl_audio_reopen("an interruption ended without notice",audio_activate_held,NULL);
        return 1;
    }
    if(!atomic_compare_exchange_strong(&audio_interrupted,&token,0))return 0;
    host_logf(HOST_LOG_INFO,"audio route: the interruption is over though the system never said so (the sound is running)");
    return 0;
}
/* A sound device that would not open, whichever thread asked: says when the game may try again. */
static void audio_open_poll(unsigned long long now,int interrupted) {
    static unsigned long long polled;
    if(now-polled<250*SDL_NS_PER_MS)return;
    polled=now;
    int refused=host_sdl_audio_open_refused();
    if(host_audio_open_due(&audio_opening,now,refused,interrupted,
        refused && UIApplication.sharedApplication.applicationState==UIApplicationStateActive,
        refused && AVAudioSession.sharedInstance.secondaryAudioShouldBeSilencedHint,
        atomic_exchange(&audio_open_changed,0),host_sdl_audio_returns()))
        host_sdl_audio_open_chance();
}
/* A stream that should be playing (not paused by the game or the background) whose device has stopped asking for sound:
   no callback for 1.5 s, whatever the game's sound was. A silent game still gets its callbacks, so quiet moments never
   count, and a system interruption never does while it holds (host_audio_stall.h). Runs on the main thread every frame,
   so it never waits for the reopen job, which can hold the streams for seconds: nothing here runs during a reopen, it
   ends at the first reopen it asks for, and a question the streams are too busy to answer is asked again next frame. */
static void audio_poll(void) {
    static unsigned long long stall_checked, test_reopened;
    static struct host_audio_stall stall;
    static int was_interrupted;
    static double test_every=-1.0;
    static int cycle_log=-1;
    static unsigned long long cycle_logged=0;
    if(host_sdl_audio_reopening())return;
    unsigned long long now=SDL_GetTicksNS();
    if(audio_hold_poll(now))return;
    int interrupted=atomic_load(&audio_interrupted);
    /* (an interruption over: the 1.5 s starts now, not inside it) */
    if(was_interrupted && !interrupted)host_sdl_audio_touch();
    if(interrupted && !was_interrupted)host_logf(HOST_LOG_INFO,"audio route: a system interruption began; the sound waits for its end");
    was_interrupted=interrupted;
    audio_open_poll(now,interrupted!=0);
    /* (debug.audio_reopen_test: the reopen a route change makes, on a timer, for a device that cannot be replugged) */
    if(test_every<0.0)test_every=host_config_real("debug.audio_reopen_test",0.0);
    if(test_every>0.0 && !interrupted) {
        if(!test_reopened)test_reopened=now;
        else if(now-test_reopened>=(unsigned long long)(test_every*1e9)) {
            test_reopened=now;
            audio_reopen("debug.audio_reopen_test",NULL);
            return;
        }
    }
    /* (debug.audio_cycle: the sound streams and threads the app holds, every 2 s, beside the cycle's own log lines) */
    if(cycle_log<0) {
        const char *env=getenv("HALO_AUDIO_CYCLE");
        cycle_log=(env && atoi(env)>0) || host_config_real("debug.audio_cycle",0.0)>0.0;
    }
    if(cycle_log && now-cycle_logged>=2*SDL_NS_PER_SECOND) {
        int streams=host_sdl_audio_open_count();
        if(streams>=0) {
            cycle_logged=now;
            host_logf(HOST_LOG_INFO,"audio cycle host: streams %d, threads %d",streams,host_thread_count());
        }
    }
    if(now-stall_checked>=250*SDL_NS_PER_MS) {
        int stalled=interrupted?0:host_sdl_audio_stalled(now);
        /* (not known: taken as "not stalled" it would end the wait between two tries) */
        if(stalled<0)return;
        stall_checked=now;
        if(host_audio_stall_due(&stall,now,interrupted,stalled))
            audio_reopen("the sound device stopped asking for sound for 1.5 s",NULL);
    }
}
#endif
/* The built-in display's safe-area insets as fractions of the window (left, right, top, bottom), for the HUD's frame:
   the camera hole and status pill of the iPhone Duo's outer display, the Dynamic Island, the home indicator. Refreshed on
   the main thread; the game thread reads a copy. Zero while the game is on an external display. */
static float safe_insets[4];
static pthread_mutex_t safe_insets_lock=PTHREAD_MUTEX_INITIALIZER;
static void safe_insets_refresh(void) {
    float next[4]={0,0,0,0};
    if(!companion_on && phone_window) {
        UIEdgeInsets inset=phone_window.safeAreaInsets;
        CGSize size=phone_window.bounds.size;
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
        if(posture_output && picture_layout.laptop) {
            struct host_posture_rect r=picture_layout.upper_half;
            inset.left=MAX(0,inset.left-r.x);
            inset.right=MAX(0,inset.right-(size.width-r.x-r.width));
            inset.top=MAX(0,inset.top-r.y);
            inset.bottom=MAX(0,inset.bottom-(size.height-r.y-r.height));
            size=CGSizeMake(r.width,r.height);
        }
#endif
        if(size.width>0 && size.height>0) {
            next[0]=(float)(inset.left/size.width);next[1]=(float)(inset.right/size.width);
            next[2]=(float)(inset.top/size.height);next[3]=(float)(inset.bottom/size.height);
        }
    }
#ifdef HALO_DEVELOPMENT_HOOKS
    /* development builds only: HALO_DEBUG_SAFE_INSETS="left,right,top,bottom" (fractions of the window) stands in for a
       display's cutout on a simulator or the Mac runner, which have none (the iPhone Duo's outer display in landscape
       is about "0.1239,0,0,0.073") */
    const char *forced=getenv("HALO_DEBUG_SAFE_INSETS");
    float forced_insets[4];
    if(forced && sscanf(forced,"%f,%f,%f,%f",&forced_insets[0],&forced_insets[1],&forced_insets[2],&forced_insets[3])==4)
        memcpy(next,forced_insets,sizeof(next));
    /* development builds only: HALO_DEBUG_MIRROR_SAFE_INSETS swaps left and right to stand in for the opposite
       landscape orientation on a simulator that cannot rotate */
    if(getenv("HALO_DEBUG_MIRROR_SAFE_INSETS")){float t=next[0];next[0]=next[1];next[1]=t;}
#endif
    pthread_mutex_lock(&safe_insets_lock);
    BOOL changed=memcmp(next,safe_insets,sizeof(next))!=0;
    memcpy(safe_insets,next,sizeof(next));
    pthread_mutex_unlock(&safe_insets_lock);
    if(changed)host_logf(HOST_LOG_INFO,"safe area: left %.4f right %.4f top %.4f bottom %.4f of the window",next[0],next[1],next[2],next[3]);
}
void host_external_safe_insets(float *insets) {
    pthread_mutex_lock(&safe_insets_lock);
    memcpy(insets,safe_insets,sizeof(safe_insets));
    pthread_mutex_unlock(&safe_insets_lock);
}
/* what the system reports about displays, copied into plain data (host_topology.h). Main thread. */
static void topology_facts_collect(struct host_topology_facts *out) {
    memset(out,0,sizeof(*out));
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    struct host_topology_facts facts;
    memset(&facts,0,sizeof(facts));
    facts.now=CACurrentMediaTime();
    UIUserInterfaceIdiom idiom=UIDevice.currentDevice.userInterfaceIdiom;
    facts.idiom=idiom==UIUserInterfaceIdiomPhone?HOST_FACTS_IDIOM_PHONE:idiom==UIUserInterfaceIdiomPad?HOST_FACTS_IDIOM_PAD:
        HOST_FACTS_IDIOM_OTHER;
    facts.ios_app_on_mac=NSProcessInfo.processInfo.iOSAppOnMac;
    facts.metal=metal_enabled;
    UIScreen *app_screen=phone_window.windowScene.screen;
    facts.app_scene.present=app_screen!=nil;
    facts.app_scene.screen=(unsigned)(((uintptr_t)(__bridge void *)app_screen)>>4);
    facts.app_scene.main_screen=(unsigned)(((uintptr_t)(__bridge void *)UIScreen.mainScreen)>>4);
    facts.app_scene.main_is_app=app_screen==UIScreen.mainScreen;
    UIWindowScene *external_scene=external_window.windowScene;
    if(candidate_screen || external_scene) {
        facts.external_scene.present=1;
        facts.external_scene.negotiating=session_state.negotiating;
        facts.external_scene.screen=(unsigned)(((uintptr_t)(__bridge void *)candidate_screen)>>4);
        facts.external_scene.scene=(unsigned)(((uintptr_t)(__bridge void *)external_scene)>>4);
        facts.external_scene.width=(int)candidate_screen.currentMode.size.width;
        facts.external_scene.height=(int)candidate_screen.currentMode.size.height;
        facts.external_scene.hertz=(int)candidate_screen.maximumFramesPerSecond;
    }
#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000
    if(@available(iOS 27.0,*)) {
        UISceneAccessoryRegistration *registration=accessory_registration;
        facts.accessory.registered=registration!=nil;
        facts.accessory.available=registration.available?1:0;
        facts.accessory.offered_since=accessory_offer_since>0?accessory_offer_since:0;
    }
#endif
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    for(UIScreen *screen in UIScreen.screens)
        host_topology_facts_add_screen(&facts,(unsigned)(((uintptr_t)(__bridge void *)screen)>>4),
            screen.mirroredScreen!=nil,(int)screen.nativeBounds.size.width,(int)screen.nativeBounds.size.height,
            (int)screen.maximumFramesPerSecond);
#pragma clang diagnostic pop
    struct host_hinge_snapshot hinge;
    host_hinge_snapshot(&hinge);
    facts.hinge_available=hinge.available;
    facts.hinge_status=hinge.status;
    struct host_posture_snapshot posture;
    host_posture_snapshot(&posture);
    facts.posture=posture.posture;
    for(AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs) {
        int kind=host_route_port_kind(port.portType.UTF8String);
        host_topology_facts_add_output(&facts,kind);
        if(!facts.display_port_name[0] && (kind==HOST_ROUTE_HDMI || kind==HOST_ROUTE_DISPLAYPORT || kind==HOST_ROUTE_AIRPLAY))
            snprintf(facts.display_port_name,sizeof(facts.display_port_name),"%s",port.portName.UTF8String?:"");
    }
    *out=facts;
#endif
}
/* Today's deciders against the model, one question each (host_topology_shadow_check): the answers are compared in
   the poll, once they have held for a second, and a disagreement is logged. */
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
static unsigned topology_screen_id(UIScreen *screen) { return (unsigned)(((uintptr_t)(__bridge void *)screen)>>4); }
static int topology_hash(const char *text) { unsigned h=5381;for(;text && *text;text++)h=h*33+(unsigned char)*text;return (int)(h&0x7fffffff); }
static void topology_shadow_compare(const struct host_topology *model,double now) {
    static struct host_topology_shadow shadow;
    struct host_external_displays displays;
    host_external_displays_main(&displays);
    const struct { const char *name; int legacy, model; } questions[]={
        {"external context",snapshot.external,model->external_context},
        {"mirrored",displays.use==HOST_EXTERNAL_DISPLAY_MIRRORED,model->mirrored},
        {"other screens",displays.other_screens,model->other_screens},
        {"mirroring screens",displays.mirroring_screens,model->mirroring_screens},
        {"game screen",(int)(topology_screen_id(output_screen)&0x7fffffff),
            model->game>=0?(int)(model->displays[model->game].screen&0x7fffffff):0},
        {"external display name",snapshot.external?topology_hash(port_name().UTF8String):0,
            snapshot.external && model->external_context?topology_hash(model->name):0},
    };
    for(int i=0;i<(int)(sizeof(questions)/sizeof(questions[0]));i++)
        if(host_topology_shadow_check(&shadow,i,now,questions[i].legacy,questions[i].model))
            host_logf(HOST_LOG_WARN,"topology mismatch: %s legacy=%d model=%d",questions[i].name,questions[i].legacy,
                questions[i].model);
}
#endif
/* debug.topology_facts: the facts written when a field changes, the topology derived from them (a line when it
   changes) and compared with today's deciders. Read on main in the poll; with the setting off the poll does nothing. */
static void topology_facts_poll(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    static int enabled=-1;
    static struct host_topology_observer observer;
    static struct host_topology topology;
    static int have_topology,dropped_logged;
    if(enabled<0) {
        enabled=host_config_boolean("debug.topology_facts",0);
    }
    if(!enabled)return;
    struct host_topology_facts facts;
    topology_facts_collect(&facts);
    if(facts.screens_dropped && !dropped_logged) {
        dropped_logged=1;
        host_logf(HOST_LOG_INFO,"topology facts: %d screens beyond the first %d are not listed",facts.screens_dropped,
            HOST_FACTS_SCREENS);
    }
    if(host_topology_observe(&observer,&facts)) {
        char line[768];
        host_topology_facts_format(&facts,line,sizeof(line));
        host_logf(HOST_LOG_INFO,"%s",line);
    }
    struct host_topology next;
    host_topology_derive(&facts,have_topology?&topology:NULL,&next);
    if(!have_topology || next.generation!=topology.generation) {
        char line[320];
        host_topology_format(&next,line,sizeof(line));
        host_logf(HOST_LOG_INFO,"%s",line);
    }
    topology=next;have_topology=1;
    topology_shadow_compare(&topology,facts.now);
#endif
}
/* The topology as the facts read now give it, for the benchmark report's block (main thread work, any caller). */
void host_external_topology_now(struct host_topology *out) {
    host_main_sync(^{
        struct host_topology_facts facts;
        topology_facts_collect(&facts);
        host_topology_derive(&facts,NULL,out);
    });
}
/* The next poll from the game thread waits for main: the first one, and one whose work would change the size of
   the layer the game draws to (host_geometry_poll). */
static atomic_int poll_waits=1;
static void host_external_poll_main(int between_frames) {
    host_hinge_poll();
#if TARGET_OS_IOS && !TARGET_OS_TV
    if(host_geometry_poll(between_frames))atomic_store(&poll_waits,1);
#else
    (void)between_frames;
#endif
    host_posture_poll();
    host_duo_dual_poll();   /* (reads the posture just polled) */
    topology_facts_poll();
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    host_ios_touch_posture_changed();
#endif
    safe_insets_refresh();
    /* (a change during a reopen waits for its end: the reopen itself changes the route's rate. One during a system
       interruption waits for that: nothing opens the sound device while one holds it) */
    if(!host_sdl_audio_reopening() && !host_external_audio_interrupted() && atomic_exchange(&audio_changed,0)) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        AVAudioSession *audio=AVAudioSession.sharedInstance;
        int recover=atomic_exchange(&audio_recover,0);
        if(host_audio_route_update(&audio_route,audio_route_text().UTF8String,audio.sampleRate,
            (int)audio.outputNumberOfChannels,audio_route_external(),recover)) {
            if(!audio_reopen(recover?"the system's audio came back":"the route changed to or from an external output, or its format changed",
                    audio_route_log)) {
                /* (not queued: asked again next frame) */
                atomic_store(&audio_recover,1);
                atomic_store(&audio_changed,1);
            }
        } else audio_route_log();
        if(candidate_screen) {
            pthread_mutex_lock(&snapshot_lock);
            snprintf(snapshot.name,sizeof(snapshot.name),"%s",port_kind());
            pthread_mutex_unlock(&snapshot_lock);
            playing_label.text=playing_on();
        }
#endif
    }
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    audio_poll();
#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000
    if(@available(iOS 27.0,*)) {
        UISceneAccessoryRegistration *registration=accessory_registration;
        /* (offered with no scene of ours on the display: a scene that connected is VISR's even while its mode is
           still being chosen, which can take several seconds) */
        host_external_offer_track(&accessory_offer_since,registration && registration.available && !snapshot.external &&
            !candidate_screen,CACurrentMediaTime());
        if(registration && accessory_available_logged!=(int)registration.available) {
            accessory_available_logged=registration.available;
            host_logf(HOST_LOG_INFO,"external display: scene accessory %s (%lu screens, route %s)",
                registration.available?"available":"not available",(unsigned long)UIScreen.screens.count,audio_route_text().UTF8String);
        }
        /* a display plugged in while the game runs can be left mirrored with the registration never available:
           register it again (at most twice) so the system offers the scene */
        if(registration && metal_enabled) {
            int seen=audio_route_has_video();
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
            for(UIScreen *screen in UIScreen.screens)if(screen_is_external(screen))seen=1;
#pragma clang diagnostic pop
            if(host_external_refresh_due(&accessory_refresh,seen,registration.available,candidate_screen!=nil,
                CACurrentMediaTime())) {
                host_logf(HOST_LOG_INFO,"external display: a display is connected but the scene accessory is not available; registering it again");
                [phone_window.rootViewController unregisterSceneAccessory:registration];
                accessory_registration=[phone_window.rootViewController registerSceneAccessory:
                    [UISceneAccessory externalNonInteractiveSceneAccessoryWithConfiguration:external_configuration()]];
                accessory_available_logged=-1;accessory_available_since=0;
                registration=accessory_registration;
            }
        }
        if(registration.available && !candidate_screen) {
            if(!accessory_available_since)accessory_available_since=CACurrentMediaTime();
            else if(accessory_available_since>0 && CACurrentMediaTime()-accessory_available_since>3) {
                host_logf(HOST_LOG_WARN,"external display: scene did not connect within three seconds of available");
                accessory_available_since=-1;
            }
        } else accessory_available_since=0;
    }
#endif
    label_layout();
    if(verify_left>0 && companion_on && CACurrentMediaTime()>=verify_at) {
        external_log_verified(verify_left==2?"2 s after the move":"6 s after the move");
        verify_at=CACurrentMediaTime()+4;verify_left--;
    }
    /* The display can change its own mode (a slow monitor finishing a switch, a receiver re-syncing): follow it.
       VISR never asks for another mode in answer, so a late change cannot start a chain of requests. */
    if(candidate_screen && !session_state.negotiating && mode_accepted.width>0 &&
        !CGSizeEqualToSize(candidate_screen.currentMode.size,mode_accepted)) {
        host_logf(HOST_LOG_INFO,"external display: the display changed itself to %.0fx%.0f; keeping it",
            candidate_screen.currentMode.size.width,candidate_screen.currentMode.size.height);
        mode_accept();
    }
    if(!candidate_screen || !session_state.negotiating)return;
    if(requested_index<0) {
        char cap_text[80];
        struct host_profile profile;
        host_device_profile_copy(&profile);
        int cap=host_profile_external_value(&profile,"display.output_height",cap_text,sizeof(cap_text))?
            atoi(cap_text):1080;
        drawable_cap=forced_width?0:cap;
        /* The display stays in its own preferred (native) mode: the profile's output height bounds the drawable
           only (host_external_mode_drawable), and the layer scales the picture to the screen (host_external_fit). */
        int chosen=host_external_mode_choose(candidates,(size_t)candidate_count,preferred_index,0,forced_width,forced_height);
        if(chosen<0) {
            if(!forced_width && first_low>=0 && !accepting_low) {chosen=first_low;accepting_low=1;}
            else if(forced_width) {
                host_logf(HOST_LOG_WARN,"external display: forced mode %dx%d refused; choosing by the profile instead",
                    forced_width,forced_height);
                forced_width=forced_height=0;return;
            } else {
                host_logf(HOST_LOG_WARN,"external display: no usable mode");
                CGSize current=candidate_screen.currentMode.size;
                if(current.width>0 && current.height>0 &&
                    fabs(candidate_screen.currentMode.pixelAspectRatio-1.0)<=0.001) {
                    host_logf(HOST_LOG_WARN,"external display: using current physical mode with bounded drawable");
                    mode_accept();
                } else {
                    /* Return to local rendering if a previously active output becomes unusable. */
                    candidate_screen=nil;
                    host_external_session_disconnect(&session_state,session_state.owner);
                }
                return;
            }
        }
        requested_index=chosen;mode_reissued=0;
        mode_before=candidate_screen.currentMode.size;
        if(CGSizeEqualToSize(mode_before,offered[chosen].size))deadline=0;
        else {candidate_screen.currentMode=offered[chosen];deadline=CACurrentMediaTime()+1;return;}
    }
    CGSize current=candidate_screen.currentMode.size;
    if(CGSizeEqualToSize(current,offered[requested_index].size)) {
        if(candidate_screen.maximumFramesPerSecond<60 && !forced_width && !accepting_low && requested_index!=preferred_index) {
            host_logf(HOST_LOG_WARN,"external display: mode %.0fx%.0f below 60 Hz (%ld)",current.width,current.height,
                (long)candidate_screen.maximumFramesPerSecond);
            if(first_low<0)first_low=requested_index;
            candidates[requested_index].refused=1;requested_index=-1;return;
        }
        if(candidate_screen.maximumFramesPerSecond<60)
            host_logf(HOST_LOG_WARN,"external display: keeping %.0fx%.0f at %ld Hz, below 60 Hz%s",current.width,
                current.height,(long)candidate_screen.maximumFramesPerSecond,
                requested_index==preferred_index?" (the display's preferred mode)":"");
        mode_accept();return;
    }
    /* wait the whole second: the system may move the display to another mode of its own first */
    if(deadline && CACurrentMediaTime()<deadline)return;
    if(deadline && !mode_reissued && !CGSizeEqualToSize(current,mode_before)) {
        mode_reissued=1;mode_before=current;
        candidate_screen.currentMode=offered[requested_index];deadline=CACurrentMediaTime()+1;return;
    }
    host_logf(HOST_LOG_WARN,"external display: refused %dx%d; current %.0fx%.0f",candidates[requested_index].width,
        candidates[requested_index].height,current.width,current.height);
    candidates[requested_index].refused=1;requested_index=-1;
    /* A display that ignores mode changes (an EDID-fixed monitor) refuses every candidate, a second each: after two
       refusals with the display still in the mode it connected in, keep that mode with a bounded drawable. */
    if(++mode_refusals>=2 && !forced_width && !CGSizeEqualToSize(current,CGSizeZero) &&
        fabs(candidate_screen.currentMode.pixelAspectRatio-1.0)<=0.001) {
        host_logf(HOST_LOG_INFO,"external display: %d modes refused; keeping the display's own %.0fx%.0f",mode_refusals,
            current.width,current.height);
        mode_accept();
    }
#endif
}
/* The worker retains the destination across the GPU drain. Main never drains
   frame_slots or calls renderer code while the worker waits for it. A scene
   change during the drain leaves a new pending transaction for the next frame. */
static void external_commit_threaded_output(int allow_pause) {
    __block CAMetalLayer *destination=nil;
    __block UIScreen *screen=nil;
    __block UIScreen *previous=nil;
    __block int width=0,height=0,companion=0,was_external=0,moved=0;
    __block unsigned generation=0;
    struct { char reason[32]; } plan_storage;
    char *reason=plan_storage.reason;
    host_main_sync(^{
        previous=output_screen;
        was_external=snapshot.external;
        generation=snapshot.generation;
        snprintf(reason,32,"preferred");
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        if(session_state.pending || (companion_on && external_fit_pending && !session_state.negotiating)) {
            if(candidate_screen && !session_state.negotiating && external_metal_view) {
                if(!host_external_mode_drawable((int)candidate_screen.currentMode.size.width,
                    (int)candidate_screen.currentMode.size.height,drawable_cap,&width,&height))return;
                destination=(CAMetalLayer *)external_metal_view.layer;
                screen=candidate_screen;companion=1;
                snprintf(reason,32,"%s",snapshot.reason[0]?snapshot.reason:"preferred");
            } else if(companion_on) {
                destination=(__bridge CAMetalLayer *)phone_layer;
                screen=phone_window.windowScene.screen;
                SDL_GetWindowSizeInPixels(host_sdl_window(),&width,&height);
            } else {
                host_external_session_complete(&session_state);
                external_window.hidden=YES;
                if(!candidate_screen){external_window=nil;offered=nil;first_low=-1;accepting_low=0;}
                snapshot_output(screen_is_external(output_screen),output_width,output_height,"preferred");
            }
        }
#endif
        if(!destination && metal_enabled && !companion_on && phone_window &&
            output_screen!=phone_window.windowScene.screen) {
            destination=(__bridge CAMetalLayer *)phone_layer;
            screen=phone_window.windowScene.screen;
            SDL_GetWindowSizeInPixels(host_sdl_window(),&width,&height);
            moved=1;
        }
        if(destination)output_screen=screen; /* pacing_start reads this destination on main */
    });
    if(!destination)return;
    int accepted=host_gpu_output((__bridge void *)destination,(__bridge void *)screen,width,height);
    host_main_sync(^{
        if(!accepted){output_screen=previous;return;}
        output_failures=0;output_screen=screen;output_width=width;output_height=height;companion_on=companion;
        publish_size();
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        int scene_current=generation==snapshot.generation;
        if(scene_current) {
            host_external_session_complete(&session_state);
            if(companion) {
                external_window.hidden=NO;
                if(!playing_label) {
                    playing_label=[UILabel new];playing_label.textColor=UIColor.lightGrayColor;
                    playing_label.font=[UIFont systemFontOfSize:11];playing_label.numberOfLines=2;
                    playing_label.textAlignment=NSTextAlignmentCenter;playing_label.userInteractionEnabled=NO;
                    [phone_window.rootViewController.view addSubview:playing_label];
                    VISRCompanionTouch *touch=[VISRCompanionTouch new];touch.cancelsTouchesInView=NO;
                    [phone_window addGestureRecognizer:touch];
                }
                playing_label.text=playing_on();
                playing_label.hidden=NO;last_touch=CACurrentMediaTime();
                verify_at=CACurrentMediaTime()+2;verify_left=2;
            } else {
                external_window.hidden=YES;playing_label.hidden=YES;
                if(!candidate_screen){external_window=nil;offered=nil;first_low=-1;accepting_low=0;}
                if(was_external && allow_pause)host_lifecycle_pause_request(HOST_AUTO_PAUSE_MENU);
            }
        } else session_state.pending=1;
#else
        (void)generation;(void)was_external;(void)allow_pause;
#endif
        snapshot_output(screen_is_external(screen),width,height,reason);
        /* (the main-thread form below logs the same move; the game thread's own had said nothing) */
        if(moved)host_logf(HOST_LOG_INFO,"external display: window moved to %dx%d at %ld Hz",width,height,
            (long)screen.maximumFramesPerSecond);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
        if(companion && scene_current) {
            pthread_mutex_lock(&snapshot_lock);
            snapshot.mode_count=candidate_count;
            snprintf(snapshot.name,sizeof(snapshot.name),"%s",port_kind());
            for(int i=0;i<candidate_count;i++) {
                snapshot.modes[i].width=candidates[i].width;snapshot.modes[i].height=candidates[i].height;
            }
            pthread_mutex_unlock(&snapshot_lock);
            external_log_geometry("the renderer was moved to the display");
            external_log_verified("at the move");
        }
        label_layout();
#endif
    });
}

/* Called by gpu_metal.m's output change on main, after the worker has drained every slot.
   A stale destination from a disconnected scene is retained by the renderer but
   must not resize the replacement scene's view. */
void host_external_output_resize(void *target,int width,int height) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(target!=(__bridge void *)external_metal_view.layer)return;
    external_drawable=CGSizeMake(width,height);
    external_fit_fenced=1;
    external_fit(external_window.rootViewController.view);
    external_fit_fenced=0;external_fit_pending=0;
#else
    (void)target;(void)width;(void)height;
#endif
}
/* 1 when the threaded commits below have something to do: the conditions each of them reads on main. */
static int external_commit_due_main(void) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(session_state.pending || (companion_on && external_fit_pending && !session_state.negotiating))return 1;
#endif
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    struct host_posture_layout next;
    host_posture_layout_snapshot(&next);
    if(posture_output || host_posture_picture_folded(&next,companion_on,metal_enabled))return 1;
#endif
    return metal_enabled && !companion_on && phone_window && output_screen!=phone_window.windowScene.screen;
}
/* Every frame asks, and a steady frame does not wait for main: the question is queued there, one at a time, and a
   later frame's commit waits only when the answer was yes. The first frame's always does. */
static int external_commit_due(void) {
    static atomic_int due=1,queued;
    if(atomic_exchange(&due,0))return 1;
    if(!atomic_exchange(&queued,1))
        host_main_async(^{ atomic_store(&queued,0);if(external_commit_due_main())atomic_store(&due,1); });
    return 0;
}
static void external_commit_threaded(int allow_pause) {
    /* (asked every frame: the commit waits for the encode queue, so it is made only when a cap is pending) */
    if(!host_gpu_output_cap_settled())host_gpu_output_cap_commit();
#if TARGET_OS_MACCATALYST
    host_main_sync(^{ test_output_frame++; });
#endif
    if(!external_commit_due())return;
    external_commit_threaded_output(allow_pause);
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    posture_picture_commit_threaded();
#endif
}
void host_external_commit(int allow_pause) {
    host_lifecycle_pause_frame(allow_pause);
    if(host_game_thread_enabled()){external_commit_threaded(allow_pause);return;}
    (void)allow_pause;
    /* (a benchmark display variant's built-in output cap, before the frame's first draw) */
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    BOOL cap_pending=!host_gpu_output_cap_settled();
#endif
    /* (asked every frame: the commit waits for the encode queue, so it is made only when a cap is pending) */
    if(!host_gpu_output_cap_settled())host_gpu_output_cap_commit();
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    if(cap_pending && host_gpu_output_cap_settled()) {
        posture_output=0;
        publish_size();
        posture_picture.hidden=YES;
    }
#endif
#if TARGET_OS_MACCATALYST
    test_output_frame++;
#endif
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST
    if(session_state.pending) {
        host_external_session_complete(&session_state);
        int was_external=snapshot.external;
        if(candidate_screen && !session_state.negotiating && external_window) {
            int width=0,height=0;
            if(!host_external_mode_drawable((int)candidate_screen.currentMode.size.width,
                (int)candidate_screen.currentMode.size.height,drawable_cap,&width,&height)) {
                session_state.pending=1;return;
            }
            external_drawable=CGSizeMake(width,height);
            __block CAMetalLayer *destination_layer;
            host_main_sync(^{ destination_layer=(CAMetalLayer *)external_metal_view.layer; });
            if(!output_switch((__bridge void *)destination_layer,candidate_screen,width,height)) {
                session_state.pending=1;return;
            }
            output_screen=candidate_screen;output_width=width;output_height=height;
            char reason[32];snprintf(reason,sizeof(reason),"%s",snapshot.reason[0]?snapshot.reason:"preferred");
            companion_on=1;
            host_main_sync(^{ external_window.hidden=NO; });
            snapshot_output(1,output_width,output_height,reason);
            pthread_mutex_lock(&snapshot_lock);
            snapshot.mode_count=candidate_count;
            snprintf(snapshot.name,sizeof(snapshot.name),"%s",port_kind());
            for(int i=0;i<candidate_count;i++) {
                snapshot.modes[i].width=candidates[i].width;snapshot.modes[i].height=candidates[i].height;
            }
            pthread_mutex_unlock(&snapshot_lock);
            host_main_sync(^{
                if(!playing_label) {
                    playing_label=[UILabel new];playing_label.text=host_player_text(_text_external_playing_on_display);
                    playing_label.textColor=UIColor.lightGrayColor;playing_label.font=[UIFont systemFontOfSize:11];
                    playing_label.numberOfLines=2;playing_label.textAlignment=NSTextAlignmentCenter;
                    playing_label.userInteractionEnabled=NO;
                    [phone_window.rootViewController.view addSubview:playing_label];
                    VISRCompanionTouch *touch=[VISRCompanionTouch new];touch.cancelsTouchesInView=NO;
                    [phone_window addGestureRecognizer:touch];
                }
                playing_label.text=playing_on();
                playing_label.hidden=NO;last_touch=CACurrentMediaTime();label_layout();
                external_fit(external_window.rootViewController.view);
                external_log_geometry("the renderer was moved to the display");
                external_log_verified("at the move");
            });
            verify_at=CACurrentMediaTime()+2;verify_left=2;
            host_logf(HOST_LOG_INFO,"external display: the renderer presents to the display's layer (drawable %dx%d); the verified lines say what is on screen",output_width,output_height);
        } else if(!companion_on) {
            /* the display went away before the game moved to it: the renderer never left this device */
            host_main_sync(^{ external_window.hidden=YES; });
            if(!candidate_screen) {external_window=nil;offered=nil;first_low=-1;accepting_low=0;}
            snapshot_output(screen_is_external(output_screen),output_width,output_height,"preferred");
            if(!candidate_screen)host_logf(HOST_LOG_INFO,"external display: disconnected before the game moved to it");
        } else {
            int width=0,height=0;
            __block UIScreen *local_screen;
            __block int local_width,local_height;
            host_main_sync(^{
                local_screen=phone_window.windowScene.screen;
                SDL_GetWindowSizeInPixels(host_sdl_window(),&local_width,&local_height);
            });
            width=local_width;height=local_height;
            if(!output_switch(phone_layer,local_screen,width,height)) {
                session_state.pending=1;return;    /* retry before the next frame */
            }
            output_screen=local_screen;output_width=width;output_height=height;
            companion_on=0;
            snapshot_output(screen_is_external(output_screen),output_width,output_height,"preferred");
            host_main_sync(^{ external_window.hidden=YES; });
            if(!candidate_screen) {external_window=nil;offered=nil;first_low=-1;accepting_low=0;}
            host_main_sync(^{ playing_label.hidden=YES; });
            int paused=was_external && allow_pause && host_lifecycle_pause_request(HOST_AUTO_PAUSE_MENU);
            host_logf(HOST_LOG_INFO,"external display: disconnected; the game is back on this device%s",
                paused?", paused":"");
        }
    }
#endif
    /* Stage Manager moves the SDL window, rather than offering a companion scene. */
    if(metal_enabled && !companion_on && phone_window && output_screen!=phone_window.windowScene.screen) {
        UIScreen *previous_screen=output_screen;
        output_screen=phone_window.windowScene.screen;
        host_sdl_window_pixels(host_sdl_window(),&output_width,&output_height);
        if(!output_switch(phone_layer,output_screen,output_width,output_height)) {
            output_screen=previous_screen;return;
        }
        snapshot_output(screen_is_external(output_screen),output_width,output_height,"preferred");
        host_logf(HOST_LOG_INFO,"external display: window moved to %dx%d at %ld Hz",output_width,output_height,
            (long)output_screen.maximumFramesPerSecond);
    }
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    posture_picture_commit();
    safe_insets_refresh();
#endif
}
static double host_external_companion_dim_main(void) {
    int count=0;SDL_JoystickID *ids=SDL_GetGamepads(&count);int hardware=0;
    for(int i=0;i<count;i++) {
        const char *name=SDL_GetGamepadNameForID(ids[i]);
        if(name && strcmp(name,"Halo Touch Controls")) {hardware=1;break;}
    }
    SDL_free(ids);
    return hardware && CACurrentMediaTime()-last_touch>=10 ? 0.3 : 1.0;
}

/* Scene callbacks and these adapters share main-thread ownership. No state lock
   is held while the game waits for the main executor. */
/* The poll comes just before the controller read, so the game thread does not wait for it: it is queued on main, one
   at a time (a slow main skips polls, it never collects them). It waits only when poll_waits asks. */
void host_external_poll(void) {
    static atomic_int queued;
    if(!host_game_thread_enabled() || host_on_main_thread()){host_external_poll_main(1);return;}
    if(atomic_exchange(&poll_waits,0)){host_main_sync(^{ host_external_poll_main(1); });return;}
    if(atomic_exchange(&queued,1))return;
    host_main_async(^{ atomic_store(&queued,0);host_external_poll_main(0); });
}
void host_external_displays(struct host_external_displays *out) {
    if(!host_game_thread_enabled() || host_on_main_thread()){host_external_displays_main(out);return;}
    host_main_sync(^{ host_external_displays_main(out); });
}
int host_external_force(const char *mode) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_force_main(mode);}
    __block int result=0;
    host_main_sync(^{ result=host_external_force_main(mode); });
    return result;
}
int host_external_cycle(int direction) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_cycle_main(direction);}
    __block int result=0;
    host_main_sync(^{ result=host_external_cycle_main(direction); });
    return result;
}
int host_external_ready(void) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_ready_main();}
    __block int result=0;
    host_main_sync(^{ result=host_external_ready_main(); });
    return result;
}
void host_external_mode_label(char *text,size_t size) {
    if(!host_game_thread_enabled() || host_on_main_thread()){host_external_mode_label_main(text,size);return;}
    host_main_sync(^{ host_external_mode_label_main(text,size); });
}
double host_external_companion_dim(void) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_companion_dim_main();}
    __block double result=1.0;
    host_main_sync(^{ result=host_external_companion_dim_main(); });
    return result;
}
void * host_external_screen(void) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_screen_main();}
    __block void * result=NULL;
    host_main_sync(^{ result=host_external_screen_main(); });
    return result;
}
void * host_external_scene(void) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_scene_main();}
    __block void * result=NULL;
    host_main_sync(^{ result=host_external_scene_main(); });
    return result;
}
void * host_external_phone_layer(void) {
    if(!host_game_thread_enabled() || host_on_main_thread()){return host_external_phone_layer_main();}
    __block void * result=NULL;
    host_main_sync(^{ result=host_external_phone_layer_main(); });
    return result;
}

int host_external_picture_place(struct host_picture_place *out) {
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_TV
    pthread_mutex_lock(&place_lock);
    *out=place;
    int set=place_set;
    pthread_mutex_unlock(&place_lock);
    return set;
#else
    (void)out;return 0;
#endif
}

#else
int host_external_picture_place(struct host_picture_place *out) { (void)out;return 0; }
void host_external_output_resize(void *target,int width,int height) {(void)target;(void)width;(void)height;}
void host_external_install(void) {}
void host_external_topology_now(struct host_topology *out) {
    struct host_topology_facts facts;
    memset(&facts,0,sizeof(facts));
    host_topology_derive(&facts,NULL,out);
}
void host_external_menu_splash(void) {}
void host_external_attach(void *window,int metal) { (void)window;(void)metal; }
void host_external_poll(void) {}
/* (no second display; the frame still tells the pause gate what Start would do) */
void host_external_commit(int allow_pause) { host_lifecycle_pause_frame(allow_pause); }
int host_external_active(void) { return 0; }
void host_external_device_screen(struct host_device_screen *out) { memset(out,0,sizeof(*out)); }
void host_external_displays(struct host_external_displays *out) {
    memset(out,0,sizeof(*out));out->accessory_available=-1;out->use=HOST_EXTERNAL_DISPLAY_NONE;
}
int host_external_size(int *width,int *height) { (void)width;(void)height;return 0; }
void host_external_safe_insets(float *insets) { memset(insets,0,4*sizeof(float)); }
void *host_external_phone_layer(void) { return NULL; }
void *host_external_screen(void) { return NULL; }
void *host_external_scene(void) { return NULL; }
double host_external_companion_dim(void) { return 1.0; }
void host_external_snapshot(struct host_external_snapshot *out) {
    memset(out,0,sizeof(*out));
    SDL_Window *window=host_sdl_window();
    if(window)host_sdl_window_pixels(window,&out->width,&out->height);
    out->refresh_hertz=90;
    snprintf(out->reason,sizeof(out->reason),"preferred");
}
int host_external_cycle(int direction) { (void)direction;return 0; }
int host_external_force(const char *mode) { (void)mode;return 0; }
int host_external_ready(void) { return 0; }
void host_external_mode_label(char *text,size_t size) { if(size)text[0]=0; }
#endif
