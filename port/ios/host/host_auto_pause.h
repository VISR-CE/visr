/* The pause the host asks for when the player is taken away from a game: the
   app stops being the active one (Control Center, the app switcher, a call,
   the lock button), or the display the game was on goes away. The host can
   only press Start (host_ios_touch_pause), and a second Start closes the pause
   menu again, so every such request goes through here and at most one is
   granted until the game has answered it.

   The game says each frame what a Start press would do
   (halo_external_pause_allowed, by way of host_external_commit): nothing the
   host wants (0: a menu, loading, a cutscene, a game already paused), open the
   pause menu over a game that goes on (HOST_AUTO_PAUSE_MENU: a network
   session), or open it and stop the game (HOST_AUTO_PAUSE_STOPS). Each caller
   names the least it wants: a display that went away needs the menu, since the
   picture is gone either way; the app losing its place wants a game that
   really stops, and leaves a network game alone, where the menu would only
   leave the player standing in a game that runs on.

   A request is granted only if the last frame said that much. Once one is
   granted, no other is until a frame says 0 (the menu is up, or play ended) or
   the game has drawn HOST_AUTO_PAUSE_SETTLE_FRAMES frames without taking the
   press. A game held in the background draws no frames, so nothing that
   happens there presses Start twice.

   No UIKit here: port/ios/tests/auto_pause_probe.c runs it. The frame comes
   from the game's thread and a request from any thread. */
#ifndef HOST_AUTO_PAUSE_H
#define HOST_AUTO_PAUSE_H
#include <stdatomic.h>

/* what a Start press would do, as the game reports it each frame */
#define HOST_AUTO_PAUSE_MENU 1  /* open the pause menu; the game goes on under it */
#define HOST_AUTO_PAUSE_STOPS 2 /* open the pause menu and stop the game */

/* frames a granted press has to be taken in before another may be granted */
#define HOST_AUTO_PAUSE_SETTLE_FRAMES 30

struct host_auto_pause {
    atomic_int allowed; /* the last frame's answer */
    atomic_int settle;  /* frames left for the granted press to be taken */
};

static inline void host_auto_pause_frame(struct host_auto_pause *pause, int allow_pause)
{
    int settle = atomic_load(&pause->settle);
    if (settle > 0) {
        atomic_store(&pause->settle, allow_pause ? settle - 1 : 0);
        atomic_store(&pause->allowed, 0);
        return;
    }
    atomic_store(&pause->allowed, allow_pause > 0 ? allow_pause : 0);
}

/* 1 when the caller is to press Start; at_least is the least a press has to do */
static inline int host_auto_pause_request(struct host_auto_pause *pause, int at_least)
{
    int allowed;

    if (atomic_load(&pause->settle) > 0)
        return 0;
    allowed = atomic_load(&pause->allowed);
    do {
        if (allowed <= 0 || allowed < at_least)
            return 0;
    } while (!atomic_compare_exchange_weak(&pause->allowed, &allowed, 0));
    atomic_store(&pause->settle, HOST_AUTO_PAUSE_SETTLE_FRAMES);
    return 1;
}

/* The one gate of the app and the Start it presses (host_auto_pause.c), on every platform.

   host_lifecycle_pause_frame: (the game's thread, each frame) what a Start press would do.
   host_lifecycle_pause_request: (any thread) presses Start once for a game in play where that
   does at_least as much; 1 if it pressed. The press is the platform's (host_ios_touch_pause):
   the touch pad's on iPhone and iPad, host_auto_pause_press everywhere else.

   host_auto_pause_press holds Start for player one until one whole input frame of the game has
   read it (host_auto_pause_start, the game's thread, from XInputGetState); host_auto_pause_input_frame
   ends that frame. Nothing but the read clears a press: not a touch reset, and not frames the
   game doesn't draw, so a press made with the headset off is still there when it is worn again.
   A replay owns the input (host_auto_pause_replay): under one, a press is refused and returns 0. */
void host_lifecycle_pause_frame(int allow_pause);
int host_lifecycle_pause_request(int at_least);
int host_auto_pause_press(void);
void host_auto_pause_replay(int active);
int host_auto_pause_start(void);
void host_auto_pause_input_frame(void);

/* The Mac, where a game that isn't the active app may still be in view. */
enum host_auto_pause_mac_event {
    HOST_AUTO_PAUSE_MAC_INACTIVE, /* another app is the active one */
    HOST_AUTO_PAUSE_MAC_UNSEEN,   /* hidden, minimized, covered, on another Space, or the display is off */
};

/* 1 if the event is to pause a local game. A game nobody can see always is. One that only stopped
   being the active app is left running when a controller could still play it: window_visible, a
   controller connected (pads), and background_input, which is whether the app takes controller
   input while it isn't active (SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS; off today, so every
   such game pauses). */
static inline int host_auto_pause_mac_wanted(enum host_auto_pause_mac_event event, int window_visible, int pads,
    int background_input)
{
    if (event != HOST_AUTO_PAUSE_MAC_INACTIVE || !window_visible)
        return 1;
    return !(pads > 0 && background_input);
}
#endif
