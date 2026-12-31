/* UIKit controls feed a standard SDL gamepad. The first hardware controller
   shares player one with touch; additional hardware controllers keep their ports. */
#import <UIKit/UIKit.h>
#import <GameController/GameController.h>
#include <SDL3/SDL.h>
#include "ios_host.h"
#include "host_main_thread.h"
#import "host_orientation.h"
#include <math.h>
#include "host_touch_replay.h"
#include "host_pad_latch.h"
#include "host_touch_latch.h"
#include "host_auto_pause.h"
#include "host_touch_controller.h"
#include "host_gamepad_merge.h"
#include "host_turn_warp.h"
#include "host_posture_layout.h"
#include "host_menu_pointer.h"
#include "host_audio_output.h"
#include "host_config.h"
#include "host_player_text.h"
#include "host_development_env.h"

static struct host_touch_replay_gate replay_gate;
static void touch_replay_ui_update(void);
/* whether an attached overlay is out, so controller input knows to put it away (host_touch_controller.h) */
static atomic_int controls_showing, controller_hide_pending;

/* a menu is up (the guest's VISR_MENU_ACTIVE hint, host_menu_pointer.m): the touch controls keep only what a menu uses */
static atomic_int menu_up;
/* a map is running with nothing over it (the guest's VISR_TOUCH_GAMEPLAY hint, host_sdl.c): until the guest says so, from
app launch on, the controls stay hidden and take no touches */
static atomic_int gameplay_active;
static BOOL touch_overlay_off(void) { return atomic_load(&menu_up)!=0||atomic_load(&gameplay_active)==0; }
int host_ios_touch_blocked(void) { return host_touch_replay_blocked(&replay_gate); }
/* a press of Start the host makes (host_ios_touch_pause; 1 if it pressed, 0 under a replay) */
static struct host_touch_latch pause_latch;
static struct host_touch_latch button_latches[SDL_GAMEPAD_BUTTON_COUNT];
static struct host_touch_latch trigger_latches[2];
int host_ios_app_on_mac(void)
{
    if(@available(iOS 14.0,*)) return NSProcessInfo.processInfo.isiOSAppOnMac?1:0;
    return 0;
}
int host_ios_touch_pause(void) {
    if (host_touch_replay_blocked(&replay_gate)) return 0;
    host_touch_latch_press(&pause_latch);
    return 1;
}
static SDL_Joystick *touch_joystick;
/* the touch controls' pad and the hardware controller it merges (host_gamepad_merge.h) */
static struct host_gamepad_merge merge;
static atomic_int glyph_touch_active = 1;

static void button_state(int button, BOOL down) {
    if(down)atomic_store(&glyph_touch_active,1);
    if(host_touch_replay_blocked(&replay_gate))down=NO;
    if(down && button>=0 && button<SDL_GAMEPAD_BUTTON_COUNT)
        host_touch_latch_press(&button_latches[button]);
    if(touch_joystick) SDL_SetJoystickVirtualButton(touch_joystick,button,down);
}
static void axis_state(int axis, float value) {
    if((axis<SDL_GAMEPAD_AXIS_LEFT_TRIGGER && fabsf(value)>.27f) ||
        (axis>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER && value>0))atomic_store(&glyph_touch_active,1);
    if(host_touch_replay_blocked(&replay_gate))value=axis>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER?-1:0;
    if(value>0 && axis>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER && axis<=SDL_GAMEPAD_AXIS_RIGHT_TRIGGER)
        host_touch_latch_press(&trigger_latches[axis-SDL_GAMEPAD_AXIS_LEFT_TRIGGER]);
    if(touch_joystick) SDL_SetJoystickVirtualAxis(touch_joystick,axis,(Sint16)(fmaxf(-1,fminf(1,value))*32767));
    /* the turn warp samples the look stick between the game's reads: it needs this one too (up positive there) */
    if(axis==SDL_GAMEPAD_AXIS_RIGHTX)host_turn_warp_touch_look(0,value);
    if(axis==SDL_GAMEPAD_AXIS_RIGHTY)host_turn_warp_touch_look(1,-value);
}
void host_ios_touch_initialize(void) {
    SDL_VirtualJoystickDesc desc;
    SDL_INIT_INTERFACE(&desc);
    desc.type=SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.naxes=SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons=SDL_GAMEPAD_BUTTON_COUNT;
    desc.axis_mask=(1u<<SDL_GAMEPAD_AXIS_COUNT)-1;
    desc.button_mask=(1u<<SDL_GAMEPAD_BUTTON_COUNT)-1;
    desc.name="Halo Touch Controls";
    merge.virtual_id=SDL_AttachVirtualJoystick(&desc);
    touch_joystick=SDL_OpenJoystick(merge.virtual_id);
    if(!touch_joystick)host_fatal_text(host_player_text_filled(_text_fatal_touch_controls,
        PLAYER_TEXT_STRING("error", SDL_GetError())).UTF8String, "Could not initialize touch controls: %s",SDL_GetError());
    axis_state(SDL_GAMEPAD_AXIS_LEFT_TRIGGER,-1);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER,-1);
}
int host_ios_gamepads(uint32_t *out,int capacity) {
    SDL_JoystickID primary,previous;
    int used=host_gamepad_merge_enumerate(&merge,out,capacity,NULL,&primary,&previous);
    if(previous!=primary)atomic_store(&glyph_touch_active,primary?0:1);
    return used;
}
static SDL_Gamepad *primary_pad(void) { return host_gamepad_merge_primary(&merge); }
SDL_Gamepad *host_ios_gamepad_physical(SDL_Gamepad *pad) {
    return host_gamepad_merge_is_virtual(&merge,pad) ? (!atomic_load(&glyph_touch_active)?primary_pad():NULL) : pad;
}
uint32_t host_ios_gamepad_id(SDL_Gamepad *pad) { return host_gamepad_merge_hardware_id(&merge,pad); }
int host_ios_gamepad_type(SDL_Gamepad *pad) {
    /* Keep the shared touch/hardware controller in the first recognized port. */
    return host_gamepad_merge_is_virtual(&merge,pad)?SDL_GAMEPAD_TYPE_XBOX360:SDL_GetGamepadType(pad);
}
/* The guest publishes this hint while any in-game menu (the campaign's pause
   screen, a network game's pause menu, the scores) is up. The guest ignores
   the player's movement, look and buttons then (input_abstraction_update), so
   the sticks and D-pad reach only the menu; fire and grenade (the triggers)
   and the buttons the menus do not read are kept off the pad here too. */
static int touch_menu_up(void) { return SDL_GetHintBoolean("VISR_PAUSE_MENU",0); }
/* What the menus read from the pad: accept, back, the D-pad and Start. */
static int touch_menu_button(int button) {
    return button==SDL_GAMEPAD_BUTTON_SOUTH || button==SDL_GAMEPAD_BUTTON_EAST ||
        button==SDL_GAMEPAD_BUTTON_START || button==SDL_GAMEPAD_BUTTON_DPAD_UP ||
        button==SDL_GAMEPAD_BUTTON_DPAD_DOWN || button==SDL_GAMEPAD_BUTTON_DPAD_LEFT ||
        button==SDL_GAMEPAD_BUTTON_DPAD_RIGHT;
}
int host_ios_gamepad_axis(SDL_Gamepad *pad,int axis) {
    if(!host_gamepad_merge_is_virtual(&merge,pad))return host_pad_axis(pad,axis);
    int value=SDL_GetGamepadAxis(pad,axis);
    if(host_gamepad_merge_is_virtual(&merge,pad) && !host_touch_replay_blocked(&replay_gate) && !touch_menu_up() &&
        axis>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER && axis<=SDL_GAMEPAD_AXIS_RIGHT_TRIGGER &&
        host_touch_latch_read(&trigger_latches[axis-SDL_GAMEPAD_AXIS_LEFT_TRIGGER]))
        value=32767;
    if(host_gamepad_merge_is_virtual(&merge,pad) && (host_touch_replay_blocked(&replay_gate) ||
        (axis>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER && touch_menu_up())))
        value=0;
    SDL_Gamepad *physical=host_gamepad_merge_is_virtual(&merge,pad)?primary_pad():NULL;
    if(physical) {
        int other=host_pad_axis(physical,axis);
        if(abs(other)>9000)atomic_store(&glyph_touch_active,0);
        value=(int)host_axis_merge(value,other);
    }
    return value;
}
int host_ios_gamepad_button(SDL_Gamepad *pad,int button) {
    if(!host_gamepad_merge_is_virtual(&merge,pad))return host_pad_button(pad,button);
    SDL_Gamepad *physical=host_gamepad_merge_is_virtual(&merge,pad)?primary_pad():NULL;
    int physical_down=physical && host_pad_button(physical,button);
    if(physical_down)atomic_store(&glyph_touch_active,0);
    /* the press may be the host's own (host_auto_pause.h): read with what Start would do now, the guest's word */
    int halo_external_pause_allowed(void);
    if(button==SDL_GAMEPAD_BUTTON_START && host_gamepad_merge_is_virtual(&merge,pad) && !host_touch_replay_blocked(&replay_gate) &&
        host_auto_pause_read(&pause_latch,halo_external_pause_allowed()))
        return 1;
    return (!(host_gamepad_merge_is_virtual(&merge,pad) && (host_touch_replay_blocked(&replay_gate) ||
                (touch_menu_up() && !touch_menu_button(button)))) &&
            ((host_gamepad_merge_is_virtual(&merge,pad) && button>=0 && button<SDL_GAMEPAD_BUTTON_COUNT &&
              host_touch_latch_read(&button_latches[button])) || SDL_GetGamepadButton(pad,button))) ||
        physical_down;
}
void host_ios_touch_frame(void) {
    /* (a pause asked for under a sheet, as when the external display goes away, still counts after it) */
    host_touch_latch_frame(&pause_latch);
    /* The game's input waits under a share sheet or the audio output panel;
       a tap made there must not reach the game when it closes. */
    if(host_window_up() || host_audio_output_up()) {
        for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++)atomic_store(&button_latches[i].state,0);
        for(int i=0;i<2;i++)atomic_store(&trigger_latches[i].state,0);
        return;
    }
    /* Under a pause menu, presses the menu does not read are dropped too, so
       fire or reload tapped there does not act when the menu closes. */
    int menu=touch_menu_up();
    for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++) {
        if(menu && !touch_menu_button(i))atomic_store(&button_latches[i].state,0);
        else host_touch_latch_frame(&button_latches[i]);
    }
    for(int i=0;i<2;i++) {
        if(menu)atomic_store(&trigger_latches[i].state,0);
        else host_touch_latch_frame(&trigger_latches[i]);
    }
}
/* Lets go of everything the player's fingers hold. The host's own press of Start is not a touch and stays: the app
   resigning asks for both this and that press (host_lifecycle.m) in one turn of the run loop, in either order. */
void host_ios_touch_reset(void) {
    for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++)atomic_store(&button_latches[i].state,0);
    for(int i=0;i<2;i++)atomic_store(&trigger_latches[i].state,0);
    for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++)button_state(i,NO);
    for(int i=0;i<SDL_GAMEPAD_AXIS_COUNT;i++)axis_state(i,i>=SDL_GAMEPAD_AXIS_LEFT_TRIGGER?-1:0);
    host_pad_latch_reset();
}
/* a replay owns the pad: nothing pressed before it, the host's Start included, reaches it */
static void touch_replay_reset(void) {
    host_ios_touch_reset();
    atomic_store(&pause_latch.state,0);
}

void host_touch_replay_active(int active) {
    host_menu_pointer_block(active);
    if(host_touch_replay_set(&replay_gate,active,touch_replay_reset))
        dispatch_async(dispatch_get_main_queue(),^{ touch_replay_ui_update(); });
}

@interface HaloButton : UIButton
@property(nonatomic) int gameButton;
@property(nonatomic) int gameAxis;
@end
/* HALO_TOUCH_LATENCY=1: how long UIKit took to hand each press and lift to the controls (the touch's own timestamp against now),
   and the longest stall of the main run loop every 5 s, so touch lag can be told apart from slow frames. */
static int touch_latency_enabled(void) {static int on=-1;if(on<0)on=host_development_getenv("HALO_TOUCH_LATENCY")!=NULL;return on;}
static void touch_latency_log(const char *what,UITouch *touch) {
    if(!touch_latency_enabled())return;
    host_logf(HOST_LOG_INFO,"touch latency: %s delivered %.1f ms after the touch",what,(NSProcessInfo.processInfo.systemUptime-touch.timestamp)*1000);
}
static void touch_latency_watch(void) {
    static dispatch_once_t once;
    dispatch_once(&once,^{
        if(!touch_latency_enabled())return;
        __block double last=0,worst=0,since=0;
        CFRunLoopObserverRef observer=CFRunLoopObserverCreateWithHandler(NULL,kCFRunLoopBeforeSources|kCFRunLoopAfterWaiting,true,0,^(CFRunLoopObserverRef o,CFRunLoopActivity a){
            (void)o;double now=NSProcessInfo.processInfo.systemUptime;
            if(a==kCFRunLoopBeforeSources&&last>0)worst=MAX(worst,now-last);   /* (a pass of the sources and timers, handler time included) */
            if(a==kCFRunLoopAfterWaiting)last=now;
            if(now-since>=5){host_logf(HOST_LOG_INFO,"touch latency: longest main run loop pass in 5 s %.1f ms",worst*1000);worst=0;since=now;}
        });
        CFRunLoopAddObserver(CFRunLoopGetMain(),observer,kCFRunLoopCommonModes);
    });
}
@implementation HaloButton
- (void)sendDown:(BOOL)down {
    if(host_touch_replay_blocked(&replay_gate))down=NO;
    self.highlighted=down;
    if(self.gameAxis>=0)axis_state(self.gameAxis,down?1:-1);
    else button_state(self.gameButton,down);
}
- (BOOL)beginTrackingWithTouch:(UITouch *)touch withEvent:(UIEvent *)event {
    touch_latency_log("press",touch);[super beginTrackingWithTouch:touch withEvent:event];[self sendDown:YES];return YES;
}
- (void)endTrackingWithTouch:(UITouch *)touch withEvent:(UIEvent *)event {
    touch_latency_log("lift",touch);[super endTrackingWithTouch:touch withEvent:event];[self sendDown:NO];
}
- (void)cancelTrackingWithEvent:(UIEvent *)event {
    [super cancelTrackingWithEvent:event];[self sendDown:NO];
}
- (BOOL)accessibilityActivate {
    [self sendDown:YES];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,150*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self sendDown:NO];});
    return YES;
}
@end

@interface HaloStick : UIControl
@property(nonatomic) int firstAxis;
@property(nonatomic) CGPoint position;
@property(nonatomic,copy) NSString *caption;
@end
@implementation HaloStick
- (void)updateTouch:(UITouch *)touch {
    if(host_touch_replay_blocked(&replay_gate)){[self reset];return;}
    CGPoint p=[touch locationInView:self];CGFloat radius=self.bounds.size.width*.34;
    CGFloat x=(p.x-self.bounds.size.width/2)/radius,y=(p.y-self.bounds.size.height/2)/radius;
    CGFloat length=hypot(x,y);if(length>1){x/=length;y/=length;}
    self.position=CGPointMake(x,y);axis_state(self.firstAxis,x);axis_state(self.firstAxis+1,y);
    [self setNeedsDisplay];
}
- (BOOL)beginTrackingWithTouch:(UITouch *)touch withEvent:(UIEvent *)event {[self updateTouch:touch];return YES;}
- (BOOL)continueTrackingWithTouch:(UITouch *)touch withEvent:(UIEvent *)event {[self updateTouch:touch];return YES;}
- (void)reset {self.position=CGPointZero;axis_state(self.firstAxis,0);axis_state(self.firstAxis+1,0);[self setNeedsDisplay];}
- (void)endTrackingWithTouch:(UITouch *)touch withEvent:(UIEvent *)event {[self reset];}
- (void)cancelTrackingWithEvent:(UIEvent *)event {[self reset];}
- (void)drawRect:(CGRect)rect {
    CGRect circle=CGRectInset(self.bounds,2,2);
    [[UIColor colorWithWhite:0 alpha:.2]setFill];UIBezierPath *path=[UIBezierPath bezierPathWithOvalInRect:circle];[path fill];
    [[UIColor colorWithWhite:1 alpha:.5]setStroke];path.lineWidth=1.5;[path stroke];
    CGFloat size=self.bounds.size.width,r=size*.34;
    CGRect knob=CGRectMake(size/2+self.position.x*r-21,size/2+self.position.y*r-21,42,42);
    [[UIColor colorWithWhite:1 alpha:.25]setFill];[[UIBezierPath bezierPathWithOvalInRect:knob]fill];
    NSDictionary *attrs=@{NSFontAttributeName:[UIFont systemFontOfSize:10 weight:UIFontWeightSemibold],NSForegroundColorAttributeName:[UIColor colorWithWhite:1 alpha:.8]};
    CGSize text=[self.caption sizeWithAttributes:attrs];
    [self.caption drawAtPoint:CGPointMake((size-text.width)/2,size-20) withAttributes:attrs];
}
@end

@interface HaloControls : UIView
@property(nonatomic,strong) HaloStick *moveStick;
@property(nonatomic,strong) HaloStick *lookStick;
@property(nonatomic,strong) NSMutableArray<HaloButton *> *buttons;
@property(nonatomic,strong) UIButton *toggle;
@property(nonatomic,strong) UIButton *fovButton;
@property(nonatomic) BOOL laptop;
@property(nonatomic) unsigned postureGeneration;
@property(nonatomic,strong) UIView *postureBackdrop;
@property(nonatomic,strong) GCController *leavingController;
@property(nonatomic,strong) UIButton *posturePause;
/* the player's own Hide controls choice, and the overlay stepping aside for a hardware controller */
@property(nonatomic) BOOL manuallyHidden;
@property(nonatomic) BOOL controllerHidden;
@end
@implementation HaloControls
- (HaloButton *)addButton:(NSString *)title label:(NSString *)label button:(int)button axis:(int)axis {
    HaloButton *b=[HaloButton buttonWithType:UIButtonTypeCustom];b.gameButton=button;b.gameAxis=axis;
    [b setTitle:title forState:UIControlStateNormal];b.titleLabel.font=[UIFont systemFontOfSize:14 weight:UIFontWeightSemibold];
    b.backgroundColor=[UIColor colorWithWhite:0 alpha:.28];b.layer.borderColor=[UIColor colorWithWhite:1 alpha:.5].CGColor;b.layer.borderWidth=1;
    b.accessibilityLabel=label;b.exclusiveTouch=NO;[self addSubview:b];[self.buttons addObject:b];return b;
}
- (instancetype)initWithFrame:(CGRect)frame {
    if(!(self=[super initWithFrame:frame]))return nil;
    self.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    self.multipleTouchEnabled=YES;self.buttons=[NSMutableArray array];
    self.moveStick=[[HaloStick alloc]init];self.moveStick.firstAxis=SDL_GAMEPAD_AXIS_LEFTX;self.moveStick.caption=host_player_text(_text_touch_move);
    self.lookStick=[[HaloStick alloc]init];self.lookStick.firstAxis=SDL_GAMEPAD_AXIS_RIGHTX;self.lookStick.caption=host_player_text(_text_touch_look);
    for(HaloStick *s in @[self.moveStick,self.lookStick]){s.backgroundColor=UIColor.clearColor;s.isAccessibilityElement=YES;s.accessibilityLabel=s.caption;[self addSubview:s];}
    [self addButton:@"A" label:host_player_text(_text_touch_a) button:SDL_GAMEPAD_BUTTON_SOUTH axis:-1];
    [self addButton:@"B" label:host_player_text(_text_touch_b) button:SDL_GAMEPAD_BUTTON_EAST axis:-1];
    [self addButton:@"X" label:host_player_text(_text_touch_x) button:SDL_GAMEPAD_BUTTON_WEST axis:-1];
    [self addButton:@"Y" label:host_player_text(_text_touch_y) button:SDL_GAMEPAD_BUTTON_NORTH axis:-1];
    [self addButton:host_player_text(_text_touch_fire_button) label:host_player_text(_text_touch_fire) button:0 axis:SDL_GAMEPAD_AXIS_RIGHT_TRIGGER];
    [self addButton:host_player_text(_text_touch_grenade_button) label:host_player_text(_text_touch_grenade) button:0 axis:SDL_GAMEPAD_AXIS_LEFT_TRIGGER];
    [self addButton:@"↑" label:host_player_text(_text_touch_menu_up) button:SDL_GAMEPAD_BUTTON_DPAD_UP axis:-1];
    [self addButton:@"↓" label:host_player_text(_text_touch_menu_down) button:SDL_GAMEPAD_BUTTON_DPAD_DOWN axis:-1];
    [self addButton:@"←" label:host_player_text(_text_touch_menu_left) button:SDL_GAMEPAD_BUTTON_DPAD_LEFT axis:-1];
    [self addButton:@"→" label:host_player_text(_text_touch_menu_right) button:SDL_GAMEPAD_BUTTON_DPAD_RIGHT axis:-1];
    [self addButton:host_player_text(_text_touch_pause_button) label:host_player_text(_text_touch_pause) button:SDL_GAMEPAD_BUTTON_START axis:-1];
    [self addButton:host_player_text(_text_touch_crouch_button) label:host_player_text(_text_touch_crouch) button:SDL_GAMEPAD_BUTTON_LEFT_STICK axis:-1];
    [self addButton:host_player_text(_text_touch_zoom_button) label:host_player_text(_text_touch_zoom) button:SDL_GAMEPAD_BUTTON_RIGHT_STICK axis:-1];
    [self addButton:host_player_text(_text_touch_light_button) label:host_player_text(_text_touch_light) button:SDL_GAMEPAD_BUTTON_LEFT_SHOULDER axis:-1];
    [self addButton:host_player_text(_text_touch_swap_button) label:host_player_text(_text_touch_swap) button:SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER axis:-1];
    self.toggle=[UIButton buttonWithType:UIButtonTypeSystem];[self.toggle setTitle:host_player_text(_text_touch_hide_controls) forState:UIControlStateNormal];
    [self.toggle setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];self.toggle.titleLabel.font=[UIFont systemFontOfSize:12];
    self.toggle.backgroundColor=[UIColor colorWithWhite:0 alpha:.3];self.toggle.layer.cornerRadius=12;
    [self.toggle addTarget:self action:@selector(toggleControls) forControlEvents:UIControlEventTouchUpInside];[self addSubview:self.toggle];
    [self makeFovButton];
    [[NSNotificationCenter defaultCenter]addObserver:self selector:@selector(reset) name:UIApplicationWillResignActiveNotification object:nil];
    /* The overlay hides while a game controller is connected, and returns when the last one
       disconnects or on a touch of the screen, and goes again when the controller is used
       (controller_input_watch). (Approach from CoreCE PR #1 (CC0).) */
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(controllersChanged) name:GCControllerDidConnectNotification object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(controllerDisconnected:) name:GCControllerDidDisconnectNotification object:nil];
    [self controllersChanged];
    return self;
}
- (void)controllersChanged {
    self.controllerHidden=GCController.controllers.count>0;[self applyVisibility];
}
- (void)controllerDisconnected:(NSNotification *)note {
    /* a disconnecting controller may still be listed while its notification is delivered */
    NSUInteger others=0;for(GCController *c in GCController.controllers)if(c!=note.object)others++;
    self.leavingController=note.object;self.controllerHidden=others>0;[self applyVisibility];self.leavingController=nil;
}
- (void)applyVisibility {
    [self reset];
    BOOL hidden=self.laptop||self.manuallyHidden||self.controllerHidden;
    /* menus take touch themselves (host_menu_pointer.m): no controls, and no offer to show them */
    BOOL menu=touch_overlay_off();
    self.moveStick.hidden=self.lookStick.hidden=hidden||menu;
    for(HaloButton *button in self.buttons)button.hidden=hidden||menu;
    self.toggle.hidden=self.laptop||self.controllerHidden||menu;
    [self updatePosturePause];
    atomic_store(&controls_showing,!self.laptop&&!self.controllerHidden);
    [self.toggle setTitle:self.manuallyHidden?host_player_text(_text_touch_show_controls):host_player_text(_text_touch_hide_controls) forState:UIControlStateNormal];
    [self updateFovButton];
    /* the guest pumps the run loop without letting it wait: commit now, not at the next touch */
    [CATransaction flush];
}
/* debug.portrait_fov_button: a "FOV" button that presses the Back + L1 chord (the guest's portrait field of view
   cycle), for touch-only devices. Always drawn when enabled (menus, every posture). */
- (void)makeFovButton {
    if(!host_config_boolean("debug.portrait_fov_button",0))return;
    self.fovButton=[UIButton buttonWithType:UIButtonTypeCustom];
    [self.fovButton setTitle:host_player_text(_text_touch_fov) forState:UIControlStateNormal];
    [self.fovButton setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];
    self.fovButton.titleLabel.font=[UIFont boldSystemFontOfSize:13];
    self.fovButton.backgroundColor=[UIColor colorWithWhite:0 alpha:.45];self.fovButton.layer.cornerRadius=15;
    [self.fovButton addTarget:self action:@selector(fovPressed) forControlEvents:UIControlEventTouchUpInside];
    [self addSubview:self.fovButton];
}
- (void)updateFovButton {
    if(!self.fovButton)return;
    /* a debug aid: drawn and hit-testable in every menu and posture, whatever the overlay's own visibility */
    self.fovButton.hidden=NO;[self bringSubviewToFront:self.fovButton];
}
- (void)fovPressed {
    if(host_touch_replay_blocked(&replay_gate))return;
    fprintf(stderr,"halo-ios: portrait FOV button tapped\n");
    button_state(SDL_GAMEPAD_BUTTON_BACK,YES);button_state(SDL_GAMEPAD_BUTTON_LEFT_SHOULDER,YES);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(0.12*NSEC_PER_SEC)),dispatch_get_main_queue(),^{
        button_state(SDL_GAMEPAD_BUTTON_BACK,NO);button_state(SDL_GAMEPAD_BUTTON_LEFT_SHOULDER,NO);});
}
/* A hardware controller in use puts the overlay away again after a touch brought it back,
   and covers a controller connected before its notification could reach us. */
- (void)controllerUsed {
    if(self.controllerHidden)return;
    self.controllerHidden=YES;[self applyVisibility];
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    if(host_development_getenv("HALO_TOUCH_DEBUG")){CGPoint p=[touches.anyObject locationInView:self];fprintf(stderr,"halo-ios: host_touch began %.1f,%.1f menu_up=%d hidden=%d\n",p.x,p.y,(int)atomic_load(&menu_up),(int)self.controllerHidden);}
    if(self.laptop)return;
    /* a tap on a menu is the menu's (host_menu_pointer.m); it does not bring the controls back */
    if(touch_overlay_off())return;
    if(self.controllerHidden){self.controllerHidden=NO;self.manuallyHidden=NO;[self applyVisibility];return;}
    [super touchesBegan:touches withEvent:event];
}
- (void)reset {
    host_ios_touch_reset();[self.moveStick cancelTrackingWithEvent:nil];[self.lookStick cancelTrackingWithEvent:nil];
    for(HaloButton *button in self.buttons)[button cancelTrackingWithEvent:nil];
    [self.toggle cancelTrackingWithEvent:nil];
    [self.posturePause cancelTrackingWithEvent:nil];
}
/* Keep the temporary flat-half appearance in one place for screenshot review. */
- (void)stylePostureBackdrop {
    self.postureBackdrop.backgroundColor=UIColor.blackColor;   /* (the panel is OLED: the flat half is off) */
    [self.posturePause setTitle:@"Ⅱ" forState:UIControlStateNormal];
    [self.posturePause setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];
    self.posturePause.titleLabel.font=[UIFont systemFontOfSize:22];
    self.posturePause.accessibilityLabel=host_player_text(_text_touch_pause_label);
}
/* A controller's own Menu button pauses: the flat half's button is for a player without one. */
- (void)updatePosturePause {
    BOOL pauses=NO;
    for(GCController *c in GCController.controllers)
        if(c!=self.leavingController && c.extendedGamepad)pauses=YES;   /* (an extended gamepad has a Menu button; a remote or a steering wheel's profile may not) */
    self.posturePause.hidden=!host_touch_posture_pause_shown(self.laptop,pauses,
        self.posturePause.bounds.size.width,self.posturePause.bounds.size.height);
}
- (void)posturePausePressed { (void)host_ios_touch_pause(); }
- (void)updatePosture {
    struct host_posture_layout layout;
    host_posture_layout_snapshot(&layout);
    if((self.laptop || layout.laptop) &&
        (self.postureGeneration!=layout.generation || self.laptop!=layout.laptop)) {
        host_menu_pointer_set_blocked(host_menu_pointer_shared(),host_touch_replay_blocked(&replay_gate));
        host_menu_pointer_clear(host_menu_pointer_shared());
        self.laptop=layout.laptop;
        [self applyVisibility];
    }
    self.postureGeneration=layout.generation;
    if(self.laptop && !self.postureBackdrop) {
        self.postureBackdrop=[[UIView alloc]init];
        self.postureBackdrop.userInteractionEnabled=NO;
        [self addSubview:self.postureBackdrop];
        self.posturePause=[UIButton buttonWithType:UIButtonTypeCustom];
        [self.posturePause addTarget:self action:@selector(posturePausePressed) forControlEvents:UIControlEventTouchUpInside];
        [self addSubview:self.posturePause];
        [self stylePostureBackdrop];
    }
    self.postureBackdrop.hidden=!self.laptop;
    struct host_posture_rect r=layout.backdrop, b=layout.pause_button;
    self.postureBackdrop.frame=CGRectMake(r.x,r.y,r.width,r.height);
    self.posturePause.frame=CGRectMake(b.x,b.y,b.width,b.height);
    [self updatePosturePause];
    self.posturePause.enabled=!host_touch_replay_blocked(&replay_gate);
    self.hidden=host_touch_replay_blocked(&replay_gate) && !self.laptop;
    self.userInteractionEnabled=self.laptop || !host_touch_replay_blocked(&replay_gate);
}
- (void)toggleControls {
    if(host_touch_replay_blocked(&replay_gate))return;
    self.manuallyHidden=!self.manuallyHidden;[self applyVisibility];
}
- (void)layoutSubviews {
    [super layoutSubviews];CGRect r=UIEdgeInsetsInsetRect(self.bounds,self.safeAreaInsets);
    CGFloat left=r.origin.x+16,right=CGRectGetMaxX(r)-16,bottom=CGRectGetMaxY(r)-12,top=r.origin.y+10;
    CGFloat stick=MIN(136,r.size.height*.32),s=44,gap=4;
    self.moveStick.frame=CGRectMake(left,bottom-stick,stick,stick);
    self.lookStick.frame=CGRectMake(right-3*s-20-stick,bottom-stick,stick,stick);
    // Four face buttons in the traditional diamond.
    CGPoint face[4]={{right-2*s-gap,bottom-s},{right-s,bottom-2*s-gap},{right-3*s-2*gap,bottom-2*s-gap},{right-2*s-gap,bottom-3*s-2*gap}};
    for(int i=0;i<4;i++)self.buttons[i].frame=CGRectMake(face[i].x,face[i].y,s,s);
    self.buttons[4].frame=CGRectMake(right-84,top+55,84,48);
    self.buttons[5].frame=CGRectMake(left,top+55,90,48);
    CGFloat d=34,dx=left+stick+12,dy=bottom-3*d;
    self.buttons[6].frame=CGRectMake(dx+d,dy,d,d);
    self.buttons[7].frame=CGRectMake(dx+d,dy+2*d,d,d);
    self.buttons[8].frame=CGRectMake(dx,dy+d,d,d);
    self.buttons[9].frame=CGRectMake(dx+2*d,dy+d,d,d);
    self.buttons[10].frame=CGRectMake(CGRectGetMidX(r)-38,top,76,34);
    self.buttons[11].frame=CGRectMake(left,bottom-stick-42,74,34);
    self.buttons[12].frame=CGRectMake(right-3*s-20-stick,bottom-stick-42,74,34);
    self.buttons[13].frame=CGRectMake(right-180,top+55,80,36);
    self.buttons[14].frame=CGRectMake(left+104,top+55,80,36);
    for(UIButton *b in self.buttons){b.layer.cornerRadius=MIN(b.bounds.size.width,b.bounds.size.height)/2;b.titleLabel.adjustsFontSizeToFitWidth=YES;}
    self.toggle.frame=CGRectMake(right-108,top,108,32);
    /* bottom center: clear of the sticks, the face buttons, the arrows and the pause and toggle corners */
    self.fovButton.frame=CGRectMake(CGRectGetMidX(r)-30,bottom-30,60,30);
}
- (BOOL)pointInside:(CGPoint)point withEvent:(UIEvent *)event {
    if(host_development_getenv("HALO_TOUCH_DEBUG"))fprintf(stderr,"halo-ios: host_touch hittest %.1f,%.1f\n",point.x,point.y);
    if(self.laptop)return YES; /* Swallow picture, fold and flat-half touches. */
    if(host_touch_replay_blocked(&replay_gate) || touch_overlay_off())return NO;
    if(self.controllerHidden)return YES;   /* a touch brings the overlay back (touchesBegan:) */
    for(UIView *view in self.subviews)if(!view.hidden && [view pointInside:[self convertPoint:point toView:view] withEvent:event])return YES;
    return NO;
}
@end

static NSHashTable<HaloControls *> *attached_controls;
void host_ios_touch_posture_changed(void) {
    for(HaloControls *controls in attached_controls)[controls updatePosture];
}
void host_ios_touch_menu_changed(int menus) {
    if(atomic_exchange(&menu_up,menus!=0)==(menus!=0))return;
    for(HaloControls *controls in attached_controls)[controls applyVisibility];
}
void host_ios_touch_gameplay_changed(int gameplay) {
    if(atomic_exchange(&gameplay_active,gameplay!=0)==(gameplay!=0))return;
    for(HaloControls *controls in attached_controls)[controls applyVisibility];
}
static void touch_replay_ui_update(void) {
    BOOL blocked=host_touch_replay_blocked(&replay_gate);
    for(HaloControls *controls in attached_controls) {
        [controls reset];
        controls.hidden=blocked && !controls.laptop;
        controls.userInteractionEnabled=controls.laptop || !blocked;
        controls.posturePause.enabled=!blocked;
    }
}

static bool SDLCALL controller_input_watch(void *userdata,SDL_Event *event) {
    (void)userdata;
    enum host_touch_controller_input input=HOST_TOUCH_CONTROLLER_OTHER;uint32_t device=0;int value=0;
    if(event->type==SDL_EVENT_GAMEPAD_BUTTON_DOWN){input=HOST_TOUCH_CONTROLLER_BUTTON_DOWN;device=event->gbutton.which;}
    else if(event->type==SDL_EVENT_GAMEPAD_AXIS_MOTION){input=HOST_TOUCH_CONTROLLER_AXIS;device=event->gaxis.which;value=event->gaxis.value;}
    else return true;
    if(!atomic_load(&controls_showing) || !host_touch_controller_hides(input,device,merge.virtual_id,value))return true;
    if(atomic_exchange(&controller_hide_pending,1))return true;
    dispatch_async(dispatch_get_main_queue(),^{
        atomic_store(&controller_hide_pending,0);
        for(HaloControls *controls in attached_controls)[controls controllerUsed];
    });
    return true;
}

void host_ios_touch_attach(SDL_Window *window) {
    host_main_sync(^{
        UIWindow *native=(__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER,NULL);
        /* Retire SDL's temporary launch window before entering the non-returning
           game loop. Its fade animation can otherwise keep accessibility/input
           attached to the launch controller on recent scene-based iOS versions. */
        for(UIWindow *candidate in native.windowScene.windows) {
            if(candidate!=native && [NSStringFromClass(candidate.rootViewController.class) hasPrefix:@"SDLLaunch"])
                candidate.hidden=YES;
        }
        [native makeKeyAndVisible];
        host_ios_require_landscape(native);
        /* Keep the shared controller bridge active while Mac input uses no touch overlay. */
        if(NSProcessInfo.processInfo.isMacCatalystApp || NSProcessInfo.processInfo.isiOSAppOnMac)return;
        touch_latency_watch();
        UIView *root=native.rootViewController.view;
        HaloControls *controls=[[HaloControls alloc]initWithFrame:root.bounds];
        controls.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
        [root addSubview:controls];
        if(!attached_controls)attached_controls=[NSHashTable weakObjectsHashTable];
        [attached_controls addObject:controls];
        static bool watching;
        if(!watching){watching=true;SDL_AddEventWatch(controller_input_watch,NULL);}
        touch_replay_ui_update();
        host_menu_pointer_attach((__bridge void *)root);
        host_logf(HOST_LOG_INFO,"touch controls attached, %.0fx%.0f",root.bounds.size.width,root.bounds.size.height);
    });
}
