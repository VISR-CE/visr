#pragma once
/* The CompositorLayer's content closure runs on main and the loop thread owns the renderer. Main
   publishes a retained renderer here; the loop thread takes it between frames. A newer publish
   replaces an older one that was never taken, so a space closed and reopened before adoption
   adopts the newest renderer and the stale one is released exactly once. */
#include <stdatomic.h>
#include <stddef.h>

typedef _Atomic(void *) host_renderer_latch;

/* main: publishes `renderer` (already retained). Returns the replaced, never-taken renderer, which the
   caller releases, or NULL. */
static inline void *host_renderer_latch_publish(host_renderer_latch *latch, void *renderer)
{
	return atomic_exchange(latch, renderer);
}

/* the loop thread: the pending renderer, or NULL when none is pending or a frame is open (the renderer
   stays pending until a frame boundary). */
static inline void *host_renderer_latch_take(host_renderer_latch *latch, int frame_open)
{
	if (frame_open)
		return NULL;
	return atomic_exchange(latch, NULL);
}
