/* The Mac's news that the player was taken away from the game, or is back (host_macos_pause.m). */
#ifndef HOST_MACOS_PAUSE_H
#define HOST_MACOS_PAUSE_H

/* what the app and the game's window say now; the reader fills it on the main thread */
struct host_macos_pause_state {
    void *window;            /* the game's window; NULL before there is one */
    int active;              /* this app is in front */
    int hidden;              /* the app is hidden */
    int miniaturized;        /* the window is in the Dock */
    unsigned long occlusion; /* the window's occlusion state */
    int pads;                /* game controllers connected */
    int background_input;    /* controllers still reach the game with another app in front */
};
typedef void (*host_macos_pause_reader)(struct host_macos_pause_state *state);

/* Watch the app, the windows and the workspace, and tell the gate (host_auto_pause.h) on each change whether
   the player is away. Main thread; a second call does nothing. */
void host_macos_pause_watch(host_macos_pause_reader reader);

#endif
