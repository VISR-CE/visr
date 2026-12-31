/* The pause for a player taken away from a game: the app's one gate and the Start it presses
   (host_auto_pause.h). No UIKit or AppKit here; port/ios/tests/auto_pause_start_probe.c runs it. */
#include "host_auto_pause.h"
#include "host_touch_latch.h"

/* the platform's Start for player one (ios_host.h) */
int host_ios_touch_pause(void);

static struct host_auto_pause auto_pause;
static struct host_touch_latch start_latch;
static atomic_int replay;

/* the gate granted a pause: the one place the host presses Start */
static int granted_press(int granted)
{
    return granted ? host_ios_touch_pause() : 0;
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

int host_lifecycle_pause_away(int who, int at_least)
{
    return granted_press(host_auto_pause_away(&auto_pause, who, at_least));
}

void host_lifecycle_pause_back(int who)
{
    host_auto_pause_back(&auto_pause, who);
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

int host_auto_pause_start(void)
{
    return host_touch_latch_read(&start_latch);
}

void host_auto_pause_input_frame(void)
{
    host_touch_latch_frame(&start_latch);
}
