/* The visionOS game thread's cross-thread pieces, off the headset: the renderer latch (a reopen race and a
   frame held open) and the open frame as a no-wait zone of its own (host_main_thread.h). Built with the address
   and thread sanitizers. */
#include "host_main_thread.h"
#include "host_renderer_latch.h"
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

static _Atomic int hop_done;

static void *hop_thread(void *unused)
{
	(void)unused;
	__block int ran = 0;

	/* outside a frame a blocking hop is allowed, and not counted */
	host_main_sync(^{ ran++; });
	assert(ran == 1 && host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) == 0);
	host_main_wait_forbid_in(HOST_MAIN_WAIT_OPEN_FRAME);
	/* class: a blocking hop under an open frame is counted; an async hop is not */
	host_main_async(^{ });
	assert(host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) == 0);
	host_main_sync(^{ ran++; });
	assert(ran == 2 && host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) == 1);
	/* and only in its own zone: a controller read's count (which stops a development build) does not see it */
	assert(host_main_forbidden_waits() == 0);
	/* a controller read inside the frame: a wait there counts in both */
	host_main_wait_forbid();
	host_main_sync(^{ ran++; });
	host_main_wait_allow();
	assert(host_main_forbidden_waits() == 1 && host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) == 2);
	host_main_wait_allow_in(HOST_MAIN_WAIT_OPEN_FRAME);
	host_main_sync(^{ ran++; });
	assert(host_main_forbidden_waits_in(HOST_MAIN_WAIT_OPEN_FRAME) == 2 && host_main_forbidden_waits() == 1);
	atomic_store(&hop_done, 1);
	return NULL;
}

int main(void)
{
	pthread_t thread;

	latch_cases();
	latch_stress();
	/* the main thread serves the hops, as UIKit's run loop does */
	pthread_create(&thread, NULL, hop_thread, NULL);
	while (!atomic_load(&hop_done))
		CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, true);
	pthread_join(thread, NULL);
	puts("PASS: renderer latch, the open frame's no-wait zone");
	return 0;
}
