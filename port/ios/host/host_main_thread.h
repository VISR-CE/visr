/* host_main_sync from another thread is safe only because the main thread never
   blocks waiting on the game thread. Main posts to the game thread only through
   atomics, queues or semaphores the game thread drains. The same rule applies to
   host_main_sync_f. */
#pragma once
#include <dispatch/dispatch.h>
#include <stdint.h>

int host_on_main_thread(void);
#ifdef __BLOCKS__
void host_main_async(dispatch_block_t block);
void host_main_sync(dispatch_block_t block);
#endif
void host_main_async_f(void *context, void (*fn)(void *));
void host_main_sync_f(void *context, void (*fn)(void *));

/* Code that must never wait on main, such as a controller read (host_sdl.c's gamepad entry points),
   runs between host_main_wait_forbid and host_main_wait_allow (they nest). A host_main_sync or
   host_main_sync_f made in between from another thread is still made, and counted:
   host_main_forbidden_waits gives the count, for a log line and the probes. It sees only waits
   made through these two: not a dispatch_sync of its own, nor one inside SDL, nor a lock main
   holds (a pad read takes SDL's joystick lock, which main's SDL_PumpEvents also takes). */
void host_main_wait_forbid(void);
void host_main_wait_allow(void);
unsigned long host_main_forbidden_waits(void);

/* The zones, each counted on its own: a controller read (the three above), and a Compositor frame held open
   (visionOS, host_theater.m: a wait there puts UIKit's time into the frame's latency). A wait made inside both
   counts in both. With HALO_ABORT_ON_FRAME_HOP in the environment a wait under an open frame aborts where it is
   made (tools/visionos_sim_smoke.sh). */
enum host_main_wait_zone { HOST_MAIN_WAIT_PAD_READ, HOST_MAIN_WAIT_OPEN_FRAME, HOST_MAIN_WAIT_ZONES };
void host_main_wait_forbid_in(enum host_main_wait_zone zone);
void host_main_wait_allow_in(enum host_main_wait_zone zone);
unsigned long host_main_forbidden_waits_in(enum host_main_wait_zone zone);

/* the time a thread spent blocked in host_main_sync and host_main_sync_f calls made off the main thread (calls made on
main run inline and do not count) */
struct host_main_sync_waits {
    uint64_t count;
    uint64_t nanoseconds;
    uint64_t longest_nanoseconds;
};
/* the calling thread's waits since its last take, and starts it again from zero */
void host_main_sync_take(struct host_main_sync_waits *waits);

/* Hops the event poll makes. On visionOS the poll runs inside the Compositor's open frame (head-tracked stereo
   opens it at the game's frame begin), so nothing there waits for main: the hop is queued, or runs at once when the
   poll is on the main thread. Elsewhere the poll is between frames and the hop is waited for, as before. A hop
   whose result the poll needs before it goes on stays host_main_sync. */
#include <TargetConditionals.h>
#if TARGET_OS_VISION
#define host_main_poll_hop host_main_async
#define host_main_poll_hop_f host_main_async_f
#else
#define host_main_poll_hop host_main_sync
#define host_main_poll_hop_f host_main_sync_f
#endif
