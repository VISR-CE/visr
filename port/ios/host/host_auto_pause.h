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
#endif
