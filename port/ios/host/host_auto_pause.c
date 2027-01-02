/* The pause for a player taken away from a game: the app's one gate and the Start it presses
   (host_auto_pause.h). No UIKit or AppKit here; port/ios/tests/auto_pause_start_probe.c runs it. */
#include "host_auto_pause.h"
#include "host_touch_latch.h"

/* the platform's Start for player one (ios_host.h) */
int host_ios_touch_pause(void);

static struct host_auto_pause auto_pause;
static struct host_touch_latch start_latch;
static atomic_int replay;
static atomic_int start_does; /* what Start would do now: the game's thread writes it, any thread reads it */

/* the gate granted a pause: the one place the host presses Start */
static int granted_press(int granted)
{
    if (!granted)
        return 0;
    if (host_ios_touch_pause())
        return 1;
    atomic_store(&auto_pause.granted, 0); /* not pressed (a replay owns the input): nothing waits to be read */
    return 0;
}

void host_lifecycle_pause_frame(int allow_pause)
{
    /* the request of a player who is still away, granted by this frame */
    granted_press(host_auto_pause_frame(&auto_pause, allow_pause));
}

int host_lifecycle_pause_request(int at_least)
{
    return granted_press(host_auto_pause_request(&auto_pause, at_least));
}

int host_lifecycle_pause_away(int who)
{
    return granted_press(host_auto_pause_away(&auto_pause, who, HOST_AUTO_PAUSE_STOPS));
}

void host_lifecycle_pause_back(int who)
{
    host_auto_pause_back(&auto_pause, who);
}

/* The absence was nobody leaving, and nobody else is away: the Start it was granted is taken back while the game has
   not read it, and the gate is open again. The latch goes first: a press the game reads now is the game's. */
static void granted_press_drop(void)
{
    int pending = host_touch_pending;

    if (atomic_load(&auto_pause.away) || !atomic_load(&auto_pause.granted))
        return;
    if (!atomic_compare_exchange_strong(&start_latch.state, &pending, 0))
        return;
    atomic_store(&auto_pause.granted, 0);
    atomic_store(&auto_pause.settle, 0);
}

int host_lifecycle_scene_inactive(int put_away)
{
    if (put_away) {
        /* nobody left: whichever of the two came first, the putting away or the scene's news of it */
        host_lifecycle_pause_back(HOST_AUTO_PAUSE_AWAY_APP);
        granted_press_drop();
        return 0;
    }
    return host_lifecycle_pause_away(HOST_AUTO_PAUSE_AWAY_APP);
}

void host_auto_pause_replay(int active)
{
    atomic_store(&replay, active != 0);
}

int host_auto_pause_press(void)
{
    if (atomic_load(&replay))
        return 0;
    host_touch_latch_press(&start_latch);
    return 1;
}

void host_auto_pause_start_does(int allow_pause)
{
    atomic_store(&start_does, allow_pause);
}

int host_auto_pause_read(struct host_touch_latch *latch)
{
    /* first read of a press: the game may have moved on since the gate granted it */
    if (atomic_load(&latch->state) == host_touch_pending && !host_auto_pause_stands(&auto_pause, atomic_load(&start_does))) {
        atomic_store(&latch->state, 0);
        return 0;
    }
    return host_touch_latch_read(latch);
}

int host_auto_pause_start(void)
{
    return host_auto_pause_read(&start_latch);
}

void host_auto_pause_input_frame(void)
{
    host_touch_latch_frame(&start_latch);
}
