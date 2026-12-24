#pragma once
/* The loop thread's answer to a quit main requested (the game's window scene closed): a frame held open
   is ended first, then the game leaves through its own exit, which posts to main. Returns 1 when it quit. */
#include <stdatomic.h>

static inline int host_loop_quit_poll(_Atomic int *requested, void (*end_frame)(void), void (*leave)(int))
{
	if (!atomic_load(requested))
		return 0;
	end_frame();
	leave(0);
	return 1;
}
