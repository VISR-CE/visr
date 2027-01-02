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

   A request that is refused is not forgotten while the player stays away. The
   caller says who is away (host_auto_pause_away) and when they are back
   (host_auto_pause_back); in between, the first frame that says enough grants
   the request (a load or a cutscene that ended behind another window), and
   one grant is all an absence gets: the player who closes the menu from the
   couch is not paused again. Each cause of being away has its own bit, so one
   coming back does not speak for another, and a player who is back is never
   paused by a request made while they were gone.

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
    atomic_int away;    /* HOST_AUTO_PAUSE_AWAY_ bits: why the player is not at the game; 0 when they are */
    atomic_int want;    /* the least the pause of this absence has to do */
    atomic_int asked;   /* this absence has had its press, or one is being asked for */
    atomic_int granted; /* what the press not yet read was granted to do; 0 once it has been read */
};

/* why the player is away */
#define HOST_AUTO_PAUSE_AWAY_APP 1   /* the app or its scene is not the active one, or is out of view */
#define HOST_AUTO_PAUSE_AWAY_LAYER 2 /* Vision Pro: the headset is off, or the system took the room */

static inline int host_auto_pause_ask(struct host_auto_pause *pause);

/* 1 if this frame granted the request of a player who is still away: the caller presses Start */
static inline int host_auto_pause_frame(struct host_auto_pause *pause, int allow_pause)
{
    int settle = atomic_load(&pause->settle);
    if (settle > 0) {
        atomic_store(&pause->settle, allow_pause ? settle - 1 : 0);
        atomic_store(&pause->allowed, 0);
        return 0;
    }
    atomic_store(&pause->allowed, allow_pause > 0 ? allow_pause : 0);
    return host_auto_pause_ask(pause);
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
    atomic_store(&pause->granted, at_least);
    return 1;
}

/* (the game's thread) The granted press is about to be read, and Start would now do allow_pause. 0 when that is
   less than the press was granted for: the caller drops the press, and a player who is still away is asked again
   by the first frame that allows it. A press nobody granted (the player's own) always stands. */
static inline int host_auto_pause_stands(struct host_auto_pause *pause, int allow_pause)
{
    int granted = atomic_exchange(&pause->granted, 0);

    if (granted <= 0 || allow_pause >= granted)
        return 1;
    atomic_store(&pause->settle, 0);
    atomic_store(&pause->asked, 0);
    return 0;
}

/* the one press of an absence: asked for when the player leaves and on every frame until it is granted */
static inline int host_auto_pause_ask(struct host_auto_pause *pause)
{
    int none = 0;
    if (!atomic_load(&pause->away) || !atomic_compare_exchange_strong(&pause->asked, &none, 1))
        return 0;
    if (host_auto_pause_request(pause, atomic_load(&pause->want)))
        return 1;
    atomic_store(&pause->asked, 0); /* refused: a later frame asks again */
    return 0;
}

/* (any thread) The player is away for the reason who, and a game where a press does at_least
   as much is to pause. 1 when the caller is to press Start now; refused, it is asked again by
   host_auto_pause_frame until host_auto_pause_back. More news of one absence changes nothing. */
static inline int host_auto_pause_away(struct host_auto_pause *pause, int who, int at_least)
{
    if (!atomic_fetch_or(&pause->away, who))
        atomic_store(&pause->want, at_least);
    else if (atomic_load(&pause->want) > at_least)
        atomic_store(&pause->want, at_least);
    return host_auto_pause_ask(pause);
}

/* (any thread) The player is back from who. With nobody away, nothing is asked any more and
   the next absence gets its own press; a press already granted stays, the pause of having left. */
static inline void host_auto_pause_back(struct host_auto_pause *pause, int who)
{
    if (atomic_fetch_and(&pause->away, ~who) & ~who)
        return;
    atomic_store(&pause->asked, 0);
}

/* The one gate of the app and the Start it presses (host_auto_pause.c), on every platform.

   host_lifecycle_pause_frame: (the game's thread, each frame) what a Start press would do.
   host_lifecycle_pause_request: (any thread) presses Start once for a game in play where that
   does at_least as much; 1 if it pressed. For news with no way back (a display that went away).
   host_lifecycle_pause_away, host_lifecycle_pause_back: (any thread) the player left for the
   reason who (a HOST_AUTO_PAUSE_AWAY_ bit), or came back from it. Away always asks for a press that
   stops the game (HOST_AUTO_PAUSE_STOPS), so it never opens a menu in network play; away is 1 if it pressed now,
   and a refused one is pressed by the frame that first allows it. The press is the platform's (host_ios_touch_pause):
   the touch pad's on iPhone and iPad, host_auto_pause_press everywhere else.
   host_lifecycle_scene_inactive: (any thread) the scene of the game's window is no longer the active one,
   the absence HOST_AUTO_PAUSE_AWAY_APP; 1 if it pressed now. put_away: the app took the window out of its scene
   itself (Vision Pro's VR, whose space the layer speaks for), which is nobody leaving: it presses nothing and
   takes back an absence the scene told first, with the press it was granted if the game has not read it. Called by the scene's observer and by the putting away, so
   either order ends the same.

   host_auto_pause_press holds Start for player one until one whole input frame of the game has
   read it (host_auto_pause_start, the game's thread, from XInputGetState); host_auto_pause_input_frame
   ends that frame. The game tells the host what Start would do now before it reads any pad
   (host_auto_pause_start_does, each input update): a granted press that would no longer do what it was
   granted for is dropped at the read, unread. host_auto_pause_read is that
   read for any latch a granted press may be in: the touch pad's reads its own through it (host_touch.m), where
   the player's own press, which nothing granted, always stands. Nothing else clears a
   press but the putting away above: not a touch reset, and not frames the game doesn't draw, so a press made with the headset off is
   still there when it is worn again.
   A replay owns the input (host_auto_pause_replay): under one, a press is refused and returns 0. */
void host_lifecycle_pause_frame(int allow_pause);
int host_lifecycle_pause_request(int at_least);
int host_lifecycle_pause_away(int who);
void host_lifecycle_pause_back(int who);
int host_lifecycle_scene_inactive(int put_away);
int host_auto_pause_press(void);
void host_auto_pause_replay(int active);
struct host_touch_latch;
void host_auto_pause_start_does(int allow_pause);
int host_auto_pause_read(struct host_touch_latch *latch);
int host_auto_pause_start(void);
void host_auto_pause_input_frame(void);

/* The Mac, where a game that isn't the active app may still be in view. The window's occlusion state says
   whether any of it shows: covered, on another Space or behind a locked screen all clear this bit. */
#define HOST_AUTO_PAUSE_MAC_SEEN 2ul /* NSWindowOcclusionStateVisible; host_macos_pause.m asserts it */

/* 1 if the player is away from a Mac game in this state. A game nobody can see always is: the app hidden, the
   window in the Dock or out of view, or the screens or the Mac asleep. One that only stopped being the active app
   is not while a controller could still play it: a controller connected (pads) and background_input, which is
   whether the app takes controller input while it isn't active (SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS; off
   today, so every such game pauses). */
static inline int host_auto_pause_mac_away(int active, int hidden, int miniaturized, unsigned long occlusion,
    int asleep, int pads, int background_input)
{
    if (hidden || miniaturized || asleep || !(occlusion & HOST_AUTO_PAUSE_MAC_SEEN))
        return 1;
    if (active)
        return 0;
    return !(pads > 0 && background_input);
}
#endif
