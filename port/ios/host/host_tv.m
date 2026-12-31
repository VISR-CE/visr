/* tvOS and visionOS stand-ins for the iOS touch controls and orientation lock.
   Apple TV has no touch screen: the Siri Remote stands in for the touch pad.
   On visionOS a game controller plays, the Mac's or a paired keyboard's
   arrows, Return and Escape work the menus as the remote's do, and a note asks
   for a controller while the player has no way to play (host_play_inputs.h). Each platform's importer is its
   own file: host_tv_import.m on tvOS, host_import.m on visionOS. */
#import <UIKit/UIKit.h>
#include <SDL3/SDL.h>
#include "ios_host.h"
#include "host_main_thread.h"
#include "host_game_thread.h"
#include "host_play_inputs.h"
#include <stdatomic.h>
#include "host_config.h"
#include "host_gamepad_merge.h"
#include "host_pad_latch.h"
#include "host_touch_latch.h"
#include "host_auto_pause.h"
#include "host_player_text.h"
#include "halo_text_field.h"
#include <stdlib.h>

/* The Siri Remote isn't a joystick (host_main.m), so SDL delivers its presses
   and swipes as keys. They drive a virtual "Halo Remote" gamepad that, like the
   iOS touch pad, owns player one (its buttons are only ever read through
   remote_read) and merges in the first hardware controller:
   either can work the menus, and Back backs out (B). The remote's keys are
   consumed here: the game's keyboard mapping (xinput_sdl.c) would otherwise
   also read Back, which SDL reports as Escape, as Start. */
/* the host's own Start for player one: the shared press (host_auto_pause.h), read by XInputGetState */
int host_ios_touch_pause(void) { return host_auto_pause_press(); }
/* (no touch controls to show or hide; host_sdl.c forwards VISR_TOUCH_GAMEPLAY on every platform) */
void host_ios_touch_gameplay_changed(int gameplay) { (void)gameplay; }
#if TARGET_OS_VISION
/* the menus' pointer (host_menu_pointer.m on the window, host_menu_gaze.h in the room): a replay holds it */
static int replay_holds_pointer;
void host_touch_replay_active(int active) { replay_holds_pointer=active!=0; host_auto_pause_replay(active); host_menu_pointer_block(active); }
int host_ios_touch_blocked(void) { return replay_holds_pointer; }
/* (no touch controls to shrink) */
void host_ios_touch_menu_changed(int menus) { (void)menus; }
#else
void host_touch_replay_active(int active) { host_auto_pause_replay(active); }
#endif
static SDL_Joystick *remote_joystick;
#if TARGET_OS_VISION
/* "Connect a game controller", shown while the player has nothing to play with (host_play_inputs.h, asked in
   host_ios_gamepads); main only. note_hidden is the last enumeration's answer (-1: none yet), for the note made
   after it. */
static UILabel *controller_note;
static atomic_int note_hidden=-1;
#endif
/* the remote's pad and the hardware controller it merges (host_gamepad_merge.h) */
static struct host_gamepad_merge merge;
#if TARGET_OS_TV
/* True while tvOS's text dialog is up, and after it until every button of the hardware
   controller is let go: the game reads no controller then (below). Main decides it (the dialog
   is UIKit's) on each poll's host_tv_text_prompt_tick, from the poll with the game on main or
   from the main run loop's event pump with the game thread on, and publishes it here. Pad reads
   and the event filter below only load it, on any thread, and never wait on main: SDL runs a
   filter on the thread that pushes the event, holding the event-watch lock, so it must not call
   SDL joystick functions either (hardware_held does, and the game thread holds the joystick
   lock when an update pushes an event: the two locks would be taken in opposite orders). */
static bool text_input_blocked_cached(void);
#else
#define text_input_blocked_cached() false
#endif
/* Remote presses latch until the game reads them, for the rest of that input frame
   (host_touch_latch.h): a swipe's key down and up arrive together, and a slow frame could
   otherwise miss a short press. The event filter writes them on the thread that pushes the
   key (main) and pad reads see them on whichever thread reads, so they are atomics. */
static _Atomic bool remote_down[SDL_GAMEPAD_BUTTON_COUNT];
static struct host_touch_latch remote_latched[SDL_GAMEPAD_BUTTON_COUNT];

static int remote_button(SDL_Scancode key) {
    switch(key) {
    case SDL_SCANCODE_UP:return SDL_GAMEPAD_BUTTON_DPAD_UP;
    case SDL_SCANCODE_DOWN:return SDL_GAMEPAD_BUTTON_DPAD_DOWN;
    case SDL_SCANCODE_LEFT:return SDL_GAMEPAD_BUTTON_DPAD_LEFT;
    case SDL_SCANCODE_RIGHT:return SDL_GAMEPAD_BUTTON_DPAD_RIGHT;
    case SDL_SCANCODE_RETURN:return SDL_GAMEPAD_BUTTON_SOUTH;
    case SDL_SCANCODE_ESCAPE:return SDL_GAMEPAD_BUTTON_EAST;
    case SDL_SCANCODE_PAUSE:return SDL_GAMEPAD_BUTTON_START;
    default:return -1;
    }
}
static bool SDLCALL remote_event(void *userdata,SDL_Event *event) {
    (void)userdata;
#if TARGET_OS_VISION
    /* Which events look and pinch makes: UIKit documents an indirect touch
       (SDL finger events, which the game ignores); a paired trackpad is an
       indirect pointer (mouse events). Logged once each, to find out. */
    static bool finger_seen,mouse_seen;
    if(event->type==SDL_EVENT_FINGER_DOWN && !finger_seen){finger_seen=true;host_logf(HOST_LOG_INFO,"first finger event (look and pinch?)");}
    if(event->type==SDL_EVENT_MOUSE_BUTTON_DOWN && !mouse_seen){mouse_seen=true;host_logf(HOST_LOG_INFO,"first mouse button event (pointer)");}
#endif
    if(event->type!=SDL_EVENT_KEY_DOWN && event->type!=SDL_EVENT_KEY_UP)return true;
    int button=remote_button(event->key.scancode);
    if(button<0)return true;
    if(text_input_blocked_cached())return false;
    if(!event->key.repeat) {
        atomic_store(&remote_down[button],event->key.down);
        if(event->key.down)host_touch_latch_press(&remote_latched[button]);
    }
    return false;
}
static bool remote_read(int button) {
    if(button<0 || button>=SDL_GAMEPAD_BUTTON_COUNT)return false;
    bool latched=host_touch_latch_read(&remote_latched[button]);
    return atomic_load(&remote_down[button]) || latched;
}

void host_ios_touch_initialize(void) {
    SDL_VirtualJoystickDesc desc;
    SDL_INIT_INTERFACE(&desc);
    desc.type=SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.naxes=SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons=SDL_GAMEPAD_BUTTON_COUNT;
    desc.axis_mask=(1u<<SDL_GAMEPAD_AXIS_COUNT)-1;
    desc.button_mask=(1u<<SDL_GAMEPAD_BUTTON_COUNT)-1;
    desc.name="Halo Remote";
    merge.virtual_id=SDL_AttachVirtualJoystick(&desc);
    remote_joystick=SDL_OpenJoystick(merge.virtual_id);
    if(!remote_joystick)host_fatal_text(host_player_text_filled(_text_fatal_remote_controls,
        PLAYER_TEXT_STRING("error", SDL_GetError())).UTF8String, "Could not initialize remote controls: %s",SDL_GetError());
    SDL_SetJoystickVirtualAxis(remote_joystick,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,-32768);
    SDL_SetJoystickVirtualAxis(remote_joystick,SDL_GAMEPAD_AXIS_RIGHT_TRIGGER,-32768);
    SDL_SetEventFilter(remote_event,NULL);
}
void host_ios_touch_reset(void) {
    for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++){atomic_store(&remote_down[i],false);atomic_store(&remote_latched[i].state,0);}
    host_pad_latch_reset();
}
void host_ios_touch_frame(void) {
    for(int i=0;i<SDL_GAMEPAD_BUTTON_COUNT;i++)host_touch_latch_frame(&remote_latched[i]);
}

void host_ios_touch_attach(SDL_Window *window) {
    host_main_sync(^{
        UIWindow *native=(__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER,NULL);
        /* Same launch-window retirement as the iOS host (host_touch.m). */
        for(UIWindow *candidate in native.windowScene.windows) {
            if(candidate!=native && [NSStringFromClass(candidate.rootViewController.class) hasPrefix:@"SDLLaunch"])
                candidate.hidden=YES;
        }
        [native makeKeyAndVisible];
#if TARGET_OS_VISION
        controller_note=[UILabel new];
        controller_note.text=host_player_text(_text_touch_connect_controller);
        controller_note.font=[UIFont preferredFontForTextStyle:UIFontTextStyleTitle2];
        controller_note.textColor=UIColor.whiteColor;
        controller_note.hidden=atomic_load(&note_hidden)==1;
        controller_note.backgroundColor=[UIColor colorWithWhite:0 alpha:0.6];
        controller_note.textAlignment=NSTextAlignmentCenter;
        controller_note.layer.cornerRadius=12;controller_note.clipsToBounds=YES;
        controller_note.translatesAutoresizingMaskIntoConstraints=NO;
        UIView *root=native.rootViewController.view;
        [root addSubview:controller_note];
        /* a look and pinch on the window's menus, as a tap on the iPhone's */
        host_menu_pointer_attach((__bridge void *)root);
        [controller_note.centerXAnchor constraintEqualToAnchor:root.centerXAnchor].active=YES;
        [controller_note.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-40].active=YES;
        /* 520 points, or the window's width less a margin if the window is narrower */
        NSLayoutConstraint *preferred=[controller_note.widthAnchor constraintEqualToConstant:520];
        preferred.priority=UILayoutPriorityDefaultHigh;preferred.active=YES;
        [controller_note.widthAnchor constraintLessThanOrEqualToAnchor:root.widthAnchor constant:-32].active=YES;
        [controller_note.heightAnchor constraintEqualToConstant:64].active=YES;
        host_logf(HOST_LOG_INFO,"visionOS window attached, %.0fx%.0f",native.bounds.size.width,native.bounds.size.height);
#else
        host_logf(HOST_LOG_INFO,"tvOS window attached, %.0fx%.0f",native.bounds.size.width,native.bounds.size.height);
#endif
    });
}

/* Port assignment and merging are host_touch.m's, with the remote in place of touch; a Sense
   controller that aims (host_spatial) takes no port. */
static int aim_owned(uint32_t id) { return host_sdl_controller_aim_owns(id); }
int host_ios_gamepads(uint32_t *out,int capacity) {
    SDL_JoystickID primary;
    int used=host_gamepad_merge_enumerate(&merge,out,capacity,aim_owned,&primary,NULL);
#if TARGET_OS_VISION
    /* (UIKit's, so on main; only when it changes, so an enumeration off main does not queue work) */
    int hidden=host_play_inputs_can_play(host_play_inputs(primary!=0,host_spatial_owns_sense_controllers()));
    if(atomic_exchange(&note_hidden,hidden)!=hidden)
        host_main_async(^{ controller_note.hidden=atomic_load(&note_hidden)!=0; });
#endif
    return used;
}
SDL_Gamepad *host_ios_gamepad_physical(SDL_Gamepad *pad) {
    return host_gamepad_merge_is_virtual(&merge,pad) ? host_gamepad_merge_primary(&merge) : pad;
}
uint32_t host_ios_gamepad_id(SDL_Gamepad *pad) { return host_gamepad_merge_hardware_id(&merge,pad); }
int host_ios_gamepad_type(SDL_Gamepad *pad) {
    if(!host_gamepad_merge_is_virtual(&merge,pad))return SDL_GetGamepadType(pad);
    SDL_Gamepad *physical=host_gamepad_merge_primary(&merge);
    return physical?SDL_GetGamepadType(physical):SDL_GAMEPAD_TYPE_XBOX360;
}
int host_ios_gamepad_axis(SDL_Gamepad *pad,int axis) {
    if(text_input_blocked_cached())return 0;
    if(!host_gamepad_merge_is_virtual(&merge,pad))return host_pad_axis(pad,axis);
    int value=SDL_GetGamepadAxis(pad,axis);
    SDL_Gamepad *physical=host_gamepad_merge_primary(&merge);
    if(physical) {
        value=(int)host_axis_merge(value,host_pad_axis(physical,axis));
    }
    return value;
}
int host_ios_gamepad_button(SDL_Gamepad *pad,int button) {
    if(text_input_blocked_cached())return 0;
    if(!host_gamepad_merge_is_virtual(&merge,pad))return host_pad_button(pad,button);
    SDL_Gamepad *physical=host_gamepad_merge_primary(&merge);
    return remote_read(button) || (physical && host_pad_button(physical,button));
}

#if TARGET_OS_TV
/* ---------- a menu's text field (host_sdl.c's host_sdl_text_input): tvOS's
   own dialog, a text field over its full-screen keyboard (SDL's hidden text
   field brings none up on an Apple TV). Done gives the text whole, Cancel
   nothing (host_tv_text_result); a field put away by the game dismisses it.
   Dialog state stays on main even when the game polls from its pthread. */
static UIAlertController *text_prompt;
static int text_prompt_state;
static char text_prompt_result[512];
/* the dialog as UIKit has it, until it is gone (text_prompt is nil from the
   moment Done or Cancel is chosen, while the dialog still animates away) */
static __weak UIAlertController *text_prompt_shown;
static bool text_prompt_gate, text_prompt_hint_set, text_prompt_hint_had, text_prompt_held;
static char text_prompt_hint_saved[16];

static bool text_prompt_seen;

/* A dialog the system removed with no handler run (a scene going away, the
   app resigning) leaves text_prompt set with nothing on screen: once it has
   been seen presented and no longer is, it counts as cancelled, so the frame
   thread is not held out of its workgroup for good. */
static void text_prompt_reap(void) {
    if(!text_prompt)return;
    if(text_prompt.presentingViewController || text_prompt.beingPresented){text_prompt_seen=true;return;}
    if(!text_prompt_seen)return;
    text_prompt_seen=false;
    text_prompt_state=2;
    text_prompt=nil;
}

static bool text_prompt_up(void) {
    text_prompt_reap();
    return text_prompt || text_prompt_shown.presentingViewController || text_prompt_shown.beingPresented;
}

/* Any button or stick of a hardware controller held down */
static bool hardware_held(void) {
    int count=0;SDL_JoystickID *ids=SDL_GetGamepads(&count);
    bool held=false;
    for(int i=0;i<count && !held;i++) {
        SDL_Gamepad *pad=SDL_GetGamepadFromID(ids[i]);
        if(!pad || ids[i]==merge.virtual_id)continue;
        for(int b=0;b<SDL_GAMEPAD_BUTTON_COUNT && !held;b++)held=SDL_GetGamepadButton(pad,(SDL_GamepadButton)b);
        for(int a=0;a<SDL_GAMEPAD_AXIS_COUNT && !held;a++)held=abs(SDL_GetGamepadAxis(pad,(SDL_GamepadAxis)a))>12000;
    }
    SDL_free(ids);
    return held;
}

/* SDL's tvOS view controller is a GCEventViewController, whose
   controllerUserInteractionEnabled stays NO unless SDL_HINT_APPLE_TV_CONTROLLER_UI_EVENTS
   is "1" (SDL's hint callback sets it, also when the hint changes later). With
   it off a controller's input never reaches UIKit's focus engine, so the
   dialog could not be reached while the game went on reading the same
   controller. So: the hint is "1" for as long as the dialog is up, and the
   game reads no controller then, nor while the button that closed the dialog
   is still held. */
static void text_prompt_hint(bool on) {
    if(on==text_prompt_hint_set)return;
    if(on) {
        const char *old=SDL_GetHint(SDL_HINT_APPLE_TV_CONTROLLER_UI_EVENTS);
        text_prompt_hint_had=old!=NULL;
        SDL_strlcpy(text_prompt_hint_saved,old?old:"",sizeof(text_prompt_hint_saved));
        SDL_SetHint(SDL_HINT_APPLE_TV_CONTROLLER_UI_EVENTS,"1");
    } else {
        SDL_SetHint(SDL_HINT_APPLE_TV_CONTROLLER_UI_EVENTS,text_prompt_hint_had?text_prompt_hint_saved:NULL);
    }
    text_prompt_hint_set=on;
}

static _Atomic bool text_input_blocked_flag;
static bool text_input_blocked_cached(void) {
    return atomic_load_explicit(&text_input_blocked_flag,memory_order_acquire);
}
static bool text_input_blocked_now(void) {
    if(text_prompt_up()) {
        text_prompt_gate=true;
        return true;
    }
    if(text_prompt_hint_set)text_prompt_hint(false);
    /* (the dialog has gone, its animations too: frames join the frame workgroup again) */
    if(text_prompt_held){text_prompt_held=false;gpu_metal_frame_deadline_hold(0);}
    if(!text_prompt_gate)return false;
    if(hardware_held())return true;
    text_prompt_gate=false;
    host_ios_touch_reset();
    return false;
}
/* each poll on main (host_sdl.c's text_input_update with the game on main, host_event_pump's
   timer with the game thread on): the controller goes back to the game as soon as the dialog is
   gone, however it went. Off main it does nothing; the game thread never waits on main for it. */
void host_tv_text_prompt_tick(void) {
    if(!host_on_main_thread())return;
    atomic_store_explicit(&text_input_blocked_flag,text_input_blocked_now(),memory_order_release);
}

/* Done: the dialog's text, whole, for host_tv_text_result */
static void text_prompt_done(NSString *typed) {
    SDL_strlcpy(text_prompt_result,typed.UTF8String?:"",sizeof(text_prompt_result));
    text_prompt_state=1;
    text_prompt=nil;
}

/* the dialog put away with the full-screen keyboard presented over it
   (which outlasts the dialog when only the dialog is dismissed): everything
   its presenter presents goes */
static void text_prompt_dismiss(UIAlertController *alert) {
    UIViewController *presenter=alert.presentingViewController;
    [alert.textFields.firstObject resignFirstResponder];
    if(presenter)[presenter dismissViewControllerAnimated:YES completion:nil];
    else [alert dismissViewControllerAnimated:YES completion:nil];
}

/* Menu (a remote's, or B on a controller, which UIKit turns into Menu while
   controllerUserInteractionEnabled is on) is taken here, so it is never left
   unhandled: a Menu press nothing handles goes to the system, which leaves the
   app for the Home Screen. It puts away the keyboard if one is up, otherwise
   the dialog, as Cancel does. */
@interface HaloTextPromptMenu : NSObject
+ (void)menu:(UITapGestureRecognizer *)recognizer;
@end
@implementation HaloTextPromptMenu
+ (void)menu:(UITapGestureRecognizer *)recognizer {
    (void)recognizer;
    UIAlertController *alert=text_prompt;
    if(!alert)return;
    if(alert.presentedViewController) {
        host_logf(HOST_LOG_INFO,"keyboard: Menu or B over the text dialog: the keyboard goes");
        [alert dismissViewControllerAnimated:YES completion:nil];
        return;
    }
    host_logf(HOST_LOG_INFO,"keyboard: Menu or B over the text dialog: cancelled");
    text_prompt_state=2;
    text_prompt=nil;
    text_prompt_dismiss(alert);
}
@end

/* what asks the app to end while the dialog is up, logged to find out */
static bool SDLCALL text_prompt_watch(void *userdata,SDL_Event *event) {
    (void)userdata;
    /* watchers run on the thread that pushes the event, and the game thread pushes gamepad events
       (host_controller_refresh): test the type before touching dialog state, which stays on main */
    if((event->type==SDL_EVENT_QUIT || event->type==SDL_EVENT_TERMINATING ||
        event->type==SDL_EVENT_WINDOW_CLOSE_REQUESTED || event->type==SDL_EVENT_WILL_ENTER_BACKGROUND) &&
        text_prompt_up())
        host_logf(HOST_LOG_INFO,"keyboard: SDL event %d while the text dialog is up",(int)event->type);
    return true;
}

/* the keyboard's own done: the dialog's Done too, so one press finishes */
@interface HaloTextPromptTarget : NSObject
@end
@implementation HaloTextPromptTarget
- (void)keyboardDone:(UITextField *)field {
    UIAlertController *alert=text_prompt;
    if(!alert || alert.textFields.firstObject!=field)return;
    text_prompt_done(field.text?:@"");
    text_prompt_dismiss(alert);
}
@end

int host_tv_text_prompt(int on, const char *title, const char *text, int kind) {
    if(host_game_thread_enabled() && !host_on_main_thread()) {
        __block int result;
        host_main_sync(^{ result=host_tv_text_prompt(on,title,text,kind); });
        return result;
    }

    if(!on){
        if(text_prompt)text_prompt_dismiss(text_prompt);
        text_prompt=nil;
        return 1;
    }
    if(text_prompt)return 1;
    SDL_Window *window=host_sdl_window();
    UIWindow *native=window?(__bridge UIWindow *)SDL_GetPointerProperty(SDL_GetWindowProperties(window),
        SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER,NULL):nil;
    UIViewController *presenter=native.rootViewController;
    /* (a dialog still going away, a field ended and begun again at once: a
    presentation over it would be dropped, so this is asked again on the
    next poll) */
    if(!presenter || presenter.presentedViewController)return 0;
    text_prompt_state=0;
    text_prompt_seen=false;
    UIAlertController *alert=[UIAlertController alertControllerWithTitle:@(title&&*title?title:player_text(_text_text_prompt_text))
        message:nil preferredStyle:UIAlertControllerStyleAlert];
    NSString *initial=@(text?text:"");
    BOOL secure=kind==HALO_TEXT_FIELD_PASSWORD;
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field){
        field.text=initial;
        field.secureTextEntry=secure;
        field.keyboardType=UIKeyboardTypeASCIICapable;
        field.autocorrectionType=UITextAutocorrectionTypeNo;
        field.autocapitalizationType=secure?UITextAutocapitalizationTypeNone:UITextAutocapitalizationTypeAllCharacters;
        static HaloTextPromptTarget *target;
        if(!target)target=[HaloTextPromptTarget new];
        [field addTarget:target action:@selector(keyboardDone:) forControlEvents:UIControlEventEditingDidEndOnExit];
    }];
    __weak UIAlertController *weak=alert;
    UIAlertAction *done=[UIAlertAction actionWithTitle:host_player_text(_text_common_done) style:UIAlertActionStyleDefault handler:^(UIAlertAction *action){
        (void)action;
        text_prompt_done(weak.textFields.firstObject.text?:@"");
    }];
    [alert addAction:done];
    [alert addAction:[UIAlertAction actionWithTitle:host_player_text(_text_common_cancel) style:UIAlertActionStyleCancel handler:^(UIAlertAction *action){
        (void)action;
        text_prompt_state=2;
        text_prompt=nil;
    }]];
    alert.preferredAction=done;
    UITapGestureRecognizer *menu=[[UITapGestureRecognizer alloc] initWithTarget:HaloTextPromptMenu.class action:@selector(menu:)];
    menu.allowedPressTypes=@[@(UIPressTypeMenu)];
    [alert.view addGestureRecognizer:menu];
    static bool watching;
    if(!watching){watching=true;SDL_AddEventWatch(text_prompt_watch,NULL);}
    text_prompt=alert;
    text_prompt_shown=alert;
    text_prompt_gate=true;
    atomic_store_explicit(&text_input_blocked_flag,true,memory_order_release);
    text_prompt_hint(true);
    host_ios_touch_reset();
    /* (the game draws on under the dialog, and its event pump runs the
    dialog's animations: UIKit raises "Failed to create work interval" when
    they begin on a thread in the frame workgroup, so the thread is out of it
    until the dialog has gone) */
    text_prompt_held=true;
    gpu_metal_frame_deadline_hold(1);
    /* (the field is chosen with the remote, which brings tvOS's full-screen
    keyboard up; a keyboard brought up from here instead stayed on screen
    after the dialog went, in the simulator) */
    [presenter presentViewController:alert animated:YES completion:^{
        /* the keyboard comes straight up, and a hardware keyboard types into the field */
        UIAlertController *shown=weak;
        if(shown && shown==text_prompt)[shown.textFields.firstObject becomeFirstResponder];
    }];
    /* (UIKit drops a presentation it cannot make now, saying nothing: then
    the dialog has no presenter, and this is asked again on the next poll) */
    if(!alert.presentingViewController){
        static int refusals;
        if(!refusals++)host_logf(HOST_LOG_INFO,"keyboard: tvOS's text dialog could not be shown yet; asking again");
        text_prompt=nil;
        text_prompt_hint(false);
        text_prompt_held=false;
        gpu_metal_frame_deadline_hold(0);
        return 0;
    }
    host_logf(HOST_LOG_INFO,"keyboard: tvOS's text dialog up for a text field");
    /* debug.test_text_answer: answered for the simulator, whose keyboard
    cannot type into it */
    char answer[256];
    host_config_string("debug.test_text_answer","",answer,sizeof(answer));
    if(*answer){
        NSString *typed=@(answer);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,3*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            UIAlertController *shown=weak;
            if(!shown || shown!=text_prompt)return;
            shown.textFields.firstObject.text=typed;
            host_logf(HOST_LOG_INFO,"keyboard: debug.test_text_answer typed into the dialog, and Done");
            text_prompt_done(typed);
            text_prompt_dismiss(shown);
        });
    }
    return 1;
}

int host_tv_text_result(char *buffer, uint32_t size) {
    if(host_game_thread_enabled() && !host_on_main_thread()) {
        __block int result;
        host_main_sync(^{ result=host_tv_text_result(buffer,size); });
        return result;
    }

    int state=text_prompt_state;
    if(state==1 && buffer && size)SDL_strlcpy(buffer,text_prompt_result,size);
    text_prompt_state=0;
    return state;
}
#endif
