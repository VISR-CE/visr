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

/* What bears on a session's rate. Zero in any field means "nothing to say". */
struct halo_tick_rate_request
{
	int requested;     /* the player's setting; 0 = automatic (the highest that fits) */
	int device_limit;  /* the device profile's cap */
	int frame_rate;    /* paced frames a second: a session never steps finer than it draws */
	int original;      /* nonzero: the original game's rules are in force, which are 30 */
	int session;       /* the rate a host offers or a recording was made at */
	int session_exact; /* nonzero: `session` must be run exactly (a replay), or not at all */
};

/* 30, 60 and 120 are rates; nothing else is */
int halo_tick_rate_valid(int rate);

/* The rate a session with this request runs at: 30, 60 or 120, or 0 when
`session_exact` names a rate this build cannot run. */
int halo_tick_rate_resolve(const struct halo_tick_rate_request *request);

/* A session (one loaded map) begins at `rate` and ends; outside one the rate is 30.
A rate that is not valid, or above the build's limit, begins at 30. */
void halo_tick_rate_session_begin(int rate);
void halo_tick_rate_session_end(void);
int halo_tick_rate_session(void);

/* fast steps in one world tick (1, 2 or 4), and one fast step's length in seconds */
int game_fast_steps(void);
float game_time_get_fast_step(void);

#endif
