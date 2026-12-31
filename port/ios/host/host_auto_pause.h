/* The pause the host asks for when the player is taken away from a game: the
   app stops being the active one (Control Center, the app switcher, a call,
   the lock button), or the display the game was on goes away. The host can
   only press Start (host_ios_touch_pause), and a second Start closes the pause
   menu again, so every such request goes through here and at most one is
   granted until the game has answered it.

   The game says each frame whether a Start press would open the pause menu
   (halo_external_pause_allowed, by way of host_external_commit). A request is
   granted only if the last frame said so. Once one is granted, no other is
   until a frame says no (the menu is up, or play ended) or the game has drawn
   HOST_AUTO_PAUSE_SETTLE_FRAMES frames without taking the press. A game held
   in the background draws no frames, so nothing that happens there presses
   Start twice.

   No UIKit here: port/ios/tests/auto_pause_probe.c runs it. The frame comes
   from the game's thread and a request from any thread. */
#ifndef HOST_AUTO_PAUSE_H
#define HOST_AUTO_PAUSE_H
#include <stdatomic.h>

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
    atomic_store(&pause->allowed, allow_pause != 0);
}

/* 1 when the caller is to press Start */
static inline int host_auto_pause_request(struct host_auto_pause *pause)
{
    if (atomic_load(&pause->settle) > 0)
        return 0;
    if (!atomic_exchange(&pause->allowed, 0))
        return 0;
    atomic_store(&pause->settle, HOST_AUTO_PAUSE_SETTLE_FRAMES);
    return 1;
}
#endif
