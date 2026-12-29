/* Whether the game holds as if in the background (host_lifecycle.m), decided
   from what UIKit reports now, not from a matched pair of notifications: a
   notification can name another scene object than the one the game's window is
   in, arrive while that window has no scene, or not arrive at all, and a hold
   that only one notification ends then lasts forever.

   Two errors to avoid: holding while the player sees the game (a freeze), and
   drawing while the game's scene is in the background (the system ends the
   app for GPU work there). So a hold ends only on positive evidence that the
   game's own scene is in the foreground, never on an unknown state, and that
   evidence is looked for again as long as the hold lasts. Without a hold
   nothing looks again on its own: a background that no notification about the
   game's scene told of starts a hold only if another event comes while the
   scene's state already says background.

   On Vision Pro the scenes say nothing about the headset being off: with the
   window put away for VR, only the Compositor's layer tells, which pauses when
   nobody sees it. A layer that stays paused holds the game, and only a layer
   that runs again (or is gone, which the held thread has to clean up after)
   ends that hold, whatever the scenes say.

   Main thread only. No UIKit here: port/ios/tests/game_thread_lifecycle_probe.c
   runs every sequence. */
#ifndef HOST_LIFECYCLE_STATE_H
#define HOST_LIFECYCLE_STATE_H

/* the state of the scene the game is seen in, best last */
enum host_lifecycle_scene {
    HOST_LIFECYCLE_SCENE_UNKNOWN,   /* no scene, or one not attached yet: evidence of nothing */
    HOST_LIFECYCLE_SCENE_BACKGROUND,
    HOST_LIFECYCLE_SCENE_INACTIVE,
    HOST_LIFECYCLE_SCENE_ACTIVE
};

enum host_lifecycle_event {
    HOST_LIFECYCLE_RECHECK,           /* a timer, or a notification about any other scene or the app */
    HOST_LIFECYCLE_GAME_BACKGROUND,   /* the game's scene did enter the background */
    HOST_LIFECYCLE_GAME_FOREGROUND    /* the game's scene will enter the foreground */
};

enum host_lifecycle_step { HOST_LIFECYCLE_STAY, HOST_LIFECYCLE_HOLD, HOST_LIFECYCLE_WAKE };

/* Vision Pro: what the immersive space's layer says of the player seeing the game */
enum host_lifecycle_layer {
    HOST_LIFECYCLE_LAYER_NONE,     /* nothing: no layer, the window not put away, or a game that can't pause */
    HOST_LIFECYCLE_LAYER_PAUSED,   /* open and not shown: the headset is off */
    HOST_LIFECYCLE_LAYER_LIVE      /* it runs, or it closed: the game's thread has work to do */
};

/* what UIKit says at the time of an event */
struct host_lifecycle_view {
    enum host_lifecycle_scene scene;
    int window_parked;       /* Vision Pro: the window is put away and scene is the immersive space's */
    int app_active;          /* some scene of the app is active, whichever it is */
    unsigned long long now;  /* monotonic milliseconds */
    enum host_lifecycle_layer layer;
};

/* A notification can come before the scene's own state says the same: for
   this long after one, a state that contradicts it is not believed. */
#define HOST_LIFECYCLE_SETTLE_MS 500ULL
/* how much later than that the one look after a foreground notification comes, so that it is believed */
#define HOST_LIFECYCLE_SETTLE_MARGIN_MS 50ULL
/* how often a hold looks again */
#define HOST_LIFECYCLE_RECHECK_MS 500ULL
/* how often a paused layer is looked at, in the hold and before it: the player puts the headset on and waits */
#define HOST_LIFECYCLE_LAYER_RECHECK_MS 100ULL
/* a hold with the app active for this long is reported */
#define HOST_LIFECYCLE_REPORT_MS 2000ULL

struct host_lifecycle_state {
    int held;
    unsigned long long noticed;        /* when the last notification about the game's scene came; 0 for none */
    unsigned long long paused_since;   /* since when the layer has been paused; 0 for not */
    unsigned long long paused_seen;    /* the last look that found it so: nobody looks while it runs */
    unsigned long long active_since;   /* since when the app has been active during this hold; 0 for not */
};

static inline enum host_lifecycle_step host_lifecycle_decide(struct host_lifecycle_state *state,
    enum host_lifecycle_event event, const struct host_lifecycle_view *view)
{
    int foreground = view->scene == HOST_LIFECYCLE_SCENE_INACTIVE || view->scene == HOST_LIFECYCLE_SCENE_ACTIVE;
    int paused = view->layer == HOST_LIFECYCLE_LAYER_PAUSED;
    enum host_lifecycle_step step = HOST_LIFECYCLE_STAY;

    if (!paused) state->paused_since = 0;
    else if (!state->paused_since || view->now - state->paused_seen >= HOST_LIFECYCLE_SETTLE_MS) state->paused_since = view->now;
    if (paused) state->paused_seen = view->now;
    if (event == HOST_LIFECYCLE_GAME_BACKGROUND) {
        /* (the put-away window's scene closing: the game plays on in the immersive space) */
        if (!view->window_parked) {
            state->noticed = view->now;
            step = HOST_LIFECYCLE_HOLD;
        }
    } else if (event == HOST_LIFECYCLE_GAME_FOREGROUND) {
        state->noticed = view->now;
        if (state->held && !paused) step = HOST_LIFECYCLE_WAKE;
    } else if (paused) {
        /* (a pause shorter than the settling time is a layer that opens, or one the system took for a moment) */
        if (!state->held && view->now - state->paused_since >= HOST_LIFECYCLE_SETTLE_MS) step = HOST_LIFECYCLE_HOLD;
    } else if (state->held && view->layer == HOST_LIFECYCLE_LAYER_LIVE) {
        step = HOST_LIFECYCLE_WAKE;
    } else if (!state->noticed || view->now - state->noticed >= HOST_LIFECYCLE_SETTLE_MS) {
        if (state->held && foreground)
            step = HOST_LIFECYCLE_WAKE;
        else if (!state->held && view->scene == HOST_LIFECYCLE_SCENE_BACKGROUND && !view->window_parked)
            step = HOST_LIFECYCLE_HOLD;
    }
    if (step != HOST_LIFECYCLE_STAY) state->held = step == HOST_LIFECYCLE_HOLD;
    if (!state->held || paused || !view->app_active || event == HOST_LIFECYCLE_GAME_BACKGROUND) state->active_since = 0;
    else if (!state->active_since) state->active_since = view->now;
    return step;
}

/* whether the hold goes on though the app is active: the player probably sees a frozen game */
static inline int host_lifecycle_hold_suspect(const struct host_lifecycle_state *state, unsigned long long now)
{
    return state->held && state->active_since && now - state->active_since >= HOST_LIFECYCLE_REPORT_MS;
}
#endif
