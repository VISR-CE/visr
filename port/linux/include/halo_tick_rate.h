/*
HALO_TICK_RATE.H

A session's tick rate (port/linux/game/tick_rate.c): 30, 60 or 120 steps a
second for the parts of the simulation that can run finer than the world's
30 Hz tick. The world tick itself never changes; a session at 60 or 120
runs 2 or 4 fast steps inside each one. This build's limit is 30, so every
session resolves to 30 and one fast step is one tick.
*/
#ifndef __HALO_TICK_RATE_H
#define __HALO_TICK_RATE_H

/* the world tick; game_time.c checks it against TICKS_PER_SECOND */
#define HALO_WORLD_TICKS_PER_SECOND 30

/* the highest rate this build runs: 30 until the fast phase steps something */
#define HALO_TICK_RATE_BUILD_LIMIT 30

/* What bears on the rate of a session this device decides for itself (a
campaign, a game it hosts). Zero in any field means "nothing to say". A
rate somebody else fixed is not in here: see halo_tick_rate_accept_session. */
struct halo_tick_rate_local
{
	int requested;    /* the player's setting; 0 = automatic (the highest that fits) */
	int device_limit; /* the device profile's cap */
	int frame_rate;   /* paced frames a second: a session never steps finer than it draws */
	int original;     /* nonzero: the original game's rules are in force, which are 30 */
};

/* 30, 60 and 120 are rates; nothing else is */
int halo_tick_rate_valid(int rate);

/* The rate of a session this device decides: the lowest of what bears on
it and the build's limit, snapped down to 30, 60 or 120. Never refuses. */
int halo_tick_rate_resolve_local(const struct halo_tick_rate_local *local);

/* The rate of a session somebody else fixed (a host's game, a recording):
`session_rate` itself when this build can run it, otherwise 0, and then the
session must not start at that rate. Nothing local bends it: a caller that
would rather not run it (the device's cap, the original rules) decides that
before asking, and joins some other way or not at all. */
int halo_tick_rate_accept_session(int session_rate);

/* A session (one loaded map) begins at `rate` and ends; outside one the rate
is 30. Begin returns 1, or 0 when it refuses `rate` (not a rate, or above
the build's limit, which is also what a refused accept returns): no session
has begun then, the rate reads 30, and the caller must not go on as if at
`rate`. A local session's rate may change later, at a world tick boundary,
when the paced frame rate changes; nothing does that yet. */
int halo_tick_rate_session_begin(int rate);
void halo_tick_rate_session_end(void);
int halo_tick_rate_session(void);

/* fast steps in one world tick (1, 2 or 4), and one fast step's length in seconds */
int game_fast_steps(void);
float game_time_get_fast_step(void);

#endif
