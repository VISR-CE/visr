/*
COMPILE_DRAIN.H

Waiting for the backend's compiles to finish (gpu_compiles_outstanding): one account of the headway they make,
for the loading screen's hold (loading_screen.c) and the launch's warm-up (d3d8_device.c, shader_list_warm_launch).
The waiter owns its clock and what it does between looks; this says, from each look, whether the compiles are done,
making headway, waiting, or stalled.
*/
#ifndef COMPILE_DRAIN_H
#define COMPILE_DRAIN_H

enum
{
	COMPILE_DRAIN_DONE,     /* nothing is outstanding */
	COMPILE_DRAIN_HEADWAY,  /* the count changed since the last look */
	COMPILE_DRAIN_WAITING,  /* the same count as at the last look */
	COMPILE_DRAIN_STALLED,  /* the same count for longer than the waiter's limit */
};

struct compile_drain
{
	unsigned long last_outstanding;
	unsigned long last_change; /* the waiter's clock, in milliseconds, when the count last changed */
};

/* begins an account at the waiter's clock */
static inline void compile_drain_begin(struct compile_drain *drain, unsigned long outstanding, unsigned long now)
{
	drain->last_outstanding = outstanding;
	drain->last_change = now;
}

/* one look: the count now, the waiter's clock, and how long the same count may stand before it is a stall
(0: never). A change in the count is headway whichever way it went, since a warm-up adds jobs as it finishes others. */
static inline int compile_drain_look(struct compile_drain *drain, unsigned long outstanding, unsigned long now,
	unsigned long stall_milliseconds)
{
	if (outstanding != drain->last_outstanding)
	{
		drain->last_outstanding = outstanding;
		drain->last_change = now;
		return outstanding ? COMPILE_DRAIN_HEADWAY : COMPILE_DRAIN_DONE;
	}
	if (!outstanding)
		return COMPILE_DRAIN_DONE;
	if (stall_milliseconds && now - drain->last_change > stall_milliseconds)
		return COMPILE_DRAIN_STALLED;
	return COMPILE_DRAIN_WAITING;
}

#endif
