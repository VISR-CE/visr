/* The visionOS game thread's cross-thread pieces, off the headset: the renderer latch (a reopen race and a
   frame held open), the loop thread's quit answer (a frame is ended before the game leaves) and the
   in-frame hop check. Built with the address and thread sanitizers. */
#include "host_main_thread.h"
#include "host_renderer_latch.h"
#include "host_loop_quit.h"
#include <CoreFoundation/CoreFoundation.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>

static void latch_cases(void)
{
	static host_renderer_latch latch;
	int a, b;

	/* nothing pending */
	assert(host_renderer_latch_take(&latch, 0) == NULL);
	/* class: a frame held open keeps the renderer pending, and it is taken at the boundary */
	assert(host_renderer_latch_publish(&latch, &a) == NULL);
	assert(host_renderer_latch_take(&latch, 1) == NULL);
	assert(host_renderer_latch_take(&latch, 0) == &a);
	assert(host_renderer_latch_take(&latch, 0) == NULL);
	/* the reopen race: a second renderer arrives before the first was taken; the loop adopts only
	   the newest and the stale one comes back to be released once */
	assert(host_renderer_latch_publish(&latch, &a) == NULL);
	assert(host_renderer_latch_publish(&latch, &b) == &a);
	assert(host_renderer_latch_take(&latch, 0) == &b);
	assert(host_renderer_latch_take(&latch, 0) == NULL);
}

static host_renderer_latch stress_latch;
static int stress_slots[2000];
static _Atomic int stress_done;

static void *stress_main(void *unused)
{
	(void)unused;
	for (int index = 0; index < 2000; index++)
	{
		void *old = host_renderer_latch_publish(&stress_latch, &stress_slots[index]);

		if (old)
			__atomic_fetch_add((int *)old, 1, __ATOMIC_RELAXED); /* released */
	}
	atomic_store(&stress_done, 1);
	return NULL;
}

static void latch_stress(void)
{
	pthread_t thread;
	int taken = 0;

	pthread_create(&thread, NULL, stress_main, NULL);
	while (!atomic_load(&stress_done) || stress_latch)
	{
		void *got = host_renderer_latch_take(&stress_latch, 0);

		if (got)
		{
			__atomic_fetch_add((int *)got, 10, __ATOMIC_RELAXED); /* adopted */
			taken++;
		}
	}
	pthread_join(thread, NULL);
	/* every published renderer was adopted or released, exactly once */
	for (int index = 0; index < 2000; index++)
		assert(stress_slots[index] == 1 || stress_slots[index] == 10);
	assert(taken > 0);
}

static int order[4], order_count;
static void end_frame(void) { order[order_count++] = 1; }
static void leave(int code) { assert(code == 0); order[order_count++] = 2; }

static void quit_cases(void)
{
	_Atomic int requested = 0;

	assert(!host_loop_quit_poll(&requested, end_frame, leave) && order_count == 0);
	atomic_store(&requested, 1);
	/* quit with a frame open: the frame is ended, then the game leaves, in that order */
	assert(host_loop_quit_poll(&requested, end_frame, leave));
	assert(order_count == 2 && order[0] == 1 && order[1] == 2);
}

static _Atomic int hop_done;

static void *hop_thread(void *unused)
{
	(void)unused;
	__block int ran = 0;

	/* outside a frame a blocking hop is allowed, and not counted */
	host_main_sync(^{ ran++; });
	assert(ran == 1 && host_main_frame_hops() == 0);
	host_main_frame_open(1);
	/* class: a blocking hop under an open frame is counted; an async hop is not */
	host_main_async(^{ });
	assert(host_main_frame_hops() == 0);
	host_main_sync(^{ ran++; });
	assert(ran == 2 && host_main_frame_hops() == 1);
	host_main_frame_open(0);
	host_main_sync(^{ ran++; });
	assert(host_main_frame_hops() == 1);
	atomic_store(&hop_done, 1);
	return NULL;
}

int main(void)
{
	pthread_t thread;

	latch_cases();
	latch_stress();
	quit_cases();
	/* the main thread serves the hops, as UIKit's run loop does */
	pthread_create(&thread, NULL, hop_thread, NULL);
	while (!atomic_load(&hop_done))
		CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, true);
	pthread_join(thread, NULL);
	puts("PASS: renderer latch, quit with a frame open, in-frame hop count");
	return 0;
}
