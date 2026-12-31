/* The pause for a player taken away from a game: the app's one gate and the Start it presses
   (host_auto_pause.h). No UIKit or AppKit here; port/ios/tests/auto_pause_start_probe.c runs it. */
#include "host_auto_pause.h"
#include "host_touch_latch.h"

/* the platform's Start for player one (ios_host.h) */
int host_ios_touch_pause(void);

static struct host_auto_pause auto_pause;
static struct host_touch_latch start_latch;
static atomic_int replay;

void host_lifecycle_pause_frame(int allow_pause)
{
    host_auto_pause_frame(&auto_pause, allow_pause);
}

int host_lifecycle_pause_request(int at_least)
{
    if (!host_auto_pause_request(&auto_pause, at_least))
        return 0;
    return host_ios_touch_pause();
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
