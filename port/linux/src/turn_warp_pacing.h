/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TURN_WARP_PACING_H
#define TURN_WARP_PACING_H

/* When the re-aim's presenter (host_turn_warp.m) may take a drawable. The presenter has its own thread and presents at
every refresh, so the compositor's word is the only thing that says whether its pictures reach the screen. These rules
make it stop when that word is missing or says no, instead of presenting into a layer that does not show them:

- in flight counts drawables from the moment one is asked for until its present is resolved (shown, or reported not
  shown). It is exact: it is never reset by age, and nothing is asked for while TURN_WARP_PACING_CAP are out. A present
  whose word never comes keeps its place for good, so the presenter stops rather than guesses.
- TURN_WARP_PACING_UNSHOWN presents in a row reported not shown, a drawable that took longer than
  TURN_WARP_PACING_WAIT to arrive, no drawable at all, or one out longer than that without word, put the presenter in
  backoff: it presents one probe each TURN_WARP_PACING_PROBE seconds and nothing else. A probe that is shown ends it.
- a refresh presents nothing only when the picture would not change: no new game frame, no look input, and no predicted
  movement (turn_warp_path_moving). Walking still presents at every refresh; menus, loads and pauses leave the layer idle.
- while a change to the layer is pending (paused) nothing is asked for; the code changing the layer waits for in flight
  to reach 0 (host_turn_warp_pause), except on the main thread, where the presents' handlers may be waiting to run: there
  it does not wait and the presenter backs off instead (turn_warp_pacing_pause).

The functions are pure and take the time they are told, so a probe can replay any fault (turn_warp_pacing_probe.c). The
caller holds its own lock around each of them. */

#define TURN_WARP_PACING_CAP 2        /* drawables out at once: the one on the screen's way and the one after it */
#define TURN_WARP_PACING_UNSHOWN 12   /* presents in a row not shown before backoff */
#define TURN_WARP_PACING_WAIT 0.25    /* seconds: a longer wait for a drawable, or a longer silence after one, backs off */
#define TURN_WARP_PACING_PROBE 1.0    /* seconds between probes in backoff */
#define TURN_WARP_PACING_INPUT 0.25   /* seconds: look input this recent still changes the picture */

enum turn_warp_pacing_choice { TURN_WARP_SKIP, TURN_WARP_PRESENT, TURN_WARP_PROBE };

/* what changed, for the caller's log line (it logs each one outside its lock) */
enum turn_warp_pacing_event {
	TURN_WARP_PACING_SAME,
	TURN_WARP_PACING_BACKOFF_UNSHOWN, /* presents in a row were not shown */
	TURN_WARP_PACING_BACKOFF_WAIT,    /* a drawable took too long to arrive */
	TURN_WARP_PACING_BACKOFF_NONE,    /* no drawable came */
	TURN_WARP_PACING_BACKOFF_SILENT,  /* a present went too long without word */
	TURN_WARP_PACING_BACKOFF_MAIN,    /* the layer changed on the main thread with presents out */
	TURN_WARP_PACING_RESUMED          /* a present was shown again */
};

struct turn_warp_pacing {
	int in_flight;          /* drawables asked for and not yet resolved */
	int unshown_run;        /* presents in a row reported not shown */
	int backoff;            /* 1 while only probes go out */
	int paused;             /* pending changes to the layer; nothing is asked for while it is above 0 */
	double backoff_since;   /* when backoff began */
	double backoff_taken;   /* where the last turn_warp_pacing_take_backoff stopped counting */
	double backoff_ended;   /* seconds of backoff that ended since then, not yet taken */
	double last_probe;      /* when the last probe went out */
	double oldest_out;      /* when the oldest unresolved drawable was asked for, 0 with none out */
	unsigned long presents, probes, unshown, shown;
};

static inline void turn_warp_pacing_init(struct turn_warp_pacing *p)
{
	struct turn_warp_pacing zero = { 0 };

	*p = zero;
	p->last_probe = -1.0e9;
}

static inline enum turn_warp_pacing_event turn_warp_pacing_back_off(struct turn_warp_pacing *p, double now,
	enum turn_warp_pacing_event why)
{
	if (p->backoff)
		return TURN_WARP_PACING_SAME;
	p->backoff = 1;
	p->backoff_since = now;
	return why;
}

/* at each refresh: whether to ask for a drawable. A present or probe takes its place in flight here, so a pause that
   checks in flight under the same lock cannot miss it. fresh: a game frame not yet shown; input: look input within
   TURN_WARP_PACING_INPUT (or an ease still running); moving: the predicted position still changes
   (turn_warp_path_moving). *event says if backoff began because a drawable went silent. */
static inline enum turn_warp_pacing_choice turn_warp_pacing_decide(struct turn_warp_pacing *p, double now, int fresh,
	int input, int moving, enum turn_warp_pacing_event *event)
{
	*event = TURN_WARP_PACING_SAME;
	if (p->in_flight > 0 && now - p->oldest_out > TURN_WARP_PACING_WAIT)
		*event = turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_SILENT);
	if (p->paused > 0 || p->in_flight >= TURN_WARP_PACING_CAP)
		return TURN_WARP_SKIP;
	if (p->backoff) {
		if (now - p->last_probe < TURN_WARP_PACING_PROBE)
			return TURN_WARP_SKIP;
		p->last_probe = now;
		p->probes++;
	} else if (!fresh && !input && !moving)
		return TURN_WARP_SKIP;
	if (p->in_flight++ == 0)
		p->oldest_out = now;
	p->presents++;
	return p->backoff ? TURN_WARP_PROBE : TURN_WARP_PRESENT;
}

/* a change to the layer begins: nothing more is asked for until turn_warp_pacing_resume. Returns 1 when the caller
   should wait (about 100 ms) for in flight to drain. On the main thread it never should: the presents' handlers may be
   delivered there, so waiting could only time out with the main thread blocked. With presents out it backs off instead:
   the first refresh after the resume probes at once, and a shown probe ends the backoff, so a rotation costs a refresh
   or two while a compositor that stays silent still gets at most one probe a second. */
static inline int turn_warp_pacing_pause(struct turn_warp_pacing *p, double now, int on_main,
	enum turn_warp_pacing_event *event)
{
	*event = TURN_WARP_PACING_SAME;
	p->paused++;
	if (p->in_flight == 0)
		return 0;
	if (on_main) {
		*event = turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_MAIN);
		if (*event == TURN_WARP_PACING_BACKOFF_MAIN)
			p->last_probe = -1.0e9;
		return 0;
	}
	return 1;
}

static inline void turn_warp_pacing_resume(struct turn_warp_pacing *p)
{
	if (p->paused > 0)
		p->paused--;
}

/* a drawable asked for gave back its place without a present (it never came, or the frame could not be drawn) */
static inline void turn_warp_pacing_release(struct turn_warp_pacing *p, double now)
{
	if (p->in_flight > 0 && --p->in_flight == 0)
		p->oldest_out = 0.0;
	else if (p->in_flight > 0)
		p->oldest_out = now; /* the order of the others is not known; restart the silence clock at the newest word */
}

/* once nextDrawable returns: how long it waited and whether a drawable came. With none, the place is given back. */
static inline enum turn_warp_pacing_event turn_warp_pacing_drawable(struct turn_warp_pacing *p, double now,
	double waited, int got)
{
	if (!got) {
		turn_warp_pacing_release(p, now);
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_NONE);
	}
	if (waited > TURN_WARP_PACING_WAIT) {
		/* the present still goes out, as this second's probe */
		p->last_probe = now;
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_WAIT);
	}
	return TURN_WARP_PACING_SAME;
}

/* the compositor's word on one present: shown (its presented time above 0) or not. Called once per present. */
static inline enum turn_warp_pacing_event turn_warp_pacing_resolved(struct turn_warp_pacing *p, double now, int shown)
{
	turn_warp_pacing_release(p, now);
	if (shown) {
		p->shown++;
		p->unshown_run = 0;
		if (!p->backoff)
			return TURN_WARP_PACING_SAME;
		p->backoff = 0;
		p->backoff_ended += now - (p->backoff_taken > p->backoff_since ? p->backoff_taken : p->backoff_since);
		p->backoff_taken = now;
		return TURN_WARP_PACING_RESUMED;
	}
	p->unshown++;
	if (++p->unshown_run >= TURN_WARP_PACING_UNSHOWN)
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_UNSHOWN);
	return TURN_WARP_PACING_SAME;
}

/* seconds spent in backoff since the last call, for the window's log line */
static inline double turn_warp_pacing_take_backoff(struct turn_warp_pacing *p, double now)
{
	double seconds = p->backoff_ended;

	if (p->backoff)
		seconds += now - (p->backoff_taken > p->backoff_since ? p->backoff_taken : p->backoff_since);
	p->backoff_ended = 0.0;
	p->backoff_taken = now;
	return seconds > 0.0 ? seconds : 0.0;
}

static inline const char *turn_warp_pacing_event_name(enum turn_warp_pacing_event event)
{
	switch (event) {
	case TURN_WARP_PACING_BACKOFF_UNSHOWN: return "backing off: presents in a row were not shown";
	case TURN_WARP_PACING_BACKOFF_WAIT: return "backing off: the drawable was slow to arrive";
	case TURN_WARP_PACING_BACKOFF_NONE: return "backing off: no drawable came";
	case TURN_WARP_PACING_BACKOFF_SILENT: return "backing off: a present went without word";
	case TURN_WARP_PACING_BACKOFF_MAIN: return "backing off: the layer changed on the main thread with presents out";
	case TURN_WARP_PACING_RESUMED: return "resumed: a probe was shown";
	default: return "";
	}
}

#endif
