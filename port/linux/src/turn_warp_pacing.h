/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TURN_WARP_PACING_H
#define TURN_WARP_PACING_H

/* When the re-aim's presenter (host_turn_warp.m) may take a drawable. The presenter has its own thread and presents at
every refresh, so the compositor's word is the only thing that says whether its pictures reach the screen. These rules
make it stop when that word is missing or says no, instead of presenting into a layer that does not show them:

- in flight counts drawables from the moment one is asked for until its present is resolved (shown, or reported not
  shown), and nothing is asked for while the cap is out, except one probe in backoff (so at most cap + 1, or one more than a
  higher cap the drawables still out were taken under). The cap
  follows the display link's rate (turn_warp_pacing_cap_for_rate): TURN_WARP_PACING_CAP at 60 Hz,
  TURN_WARP_PACING_CAP_FAST at 120 Hz, where iOS can hold two presents in a row without word and only the stuck
  give-back would free them. Between TURN_WARP_PACING_CAP_RATE_SLOW and TURN_WARP_PACING_CAP_RATE_FAST the cap stays
  as it is, so a rate measured near one threshold does not flip it at every refresh. The probe that
  may go out at the cap reports such a held present within TURN_WARP_PACING_SILENCE of being sent instead of
  TURN_WARP_PACING_STUCK. Places out longer than TURN_WARP_PACING_STUCK
  without word are given back all at once, with the presenter already in backoff, so a compositor that loses a pair of
  presents still gets its probes; each place carries the epoch it was taken in, and a word that comes after its place
  was given back changes nothing in flight.
- at a cap of 2 or more, the cap that stops ordinary presents counts only the presents still due: those whose refresh
  to show, cap refreshes after they went, is still ahead. The compositor's word on a shown present comes after the
  refresh that shows it (about two refreshes after the present at 60 Hz), so counting a present until its word would
  leave every third refresh empty. In flight still bounds them (cap + 1 out at most) and still drives the silence,
  stuck and probe rules. At the fast cap of 1, in flight decides, as before.
- on the Mac (HALO_NATIVE_MAC) places are free at schedule instead (TURN_WARP_PACING_FREE_AT_SCHEDULE), and the due
  count plays no part. The fast cap is 2 there: the presented handler comes about three refreshes after a present, so
  a cap of 1 counted until that word left the view re-aimed about 30 times a second at 120 Hz. The cap counts the
  places whose command buffer is not scheduled yet, and in flight, which still counts until the word, is bounded by
  TURN_WARP_PACING_UNRESOLVED_MAX: one less than the layer's pool of TURN_WARP_PACING_POOL drawables, so one is free
  when the presenter asks. The exception is the TURN_WARP_PACING_STUCK give-back, which returns places while their
  drawables may still be held; TURN_WARP_PACING_DRAWABLE_WAIT and the silence rule cover that.
- TURN_WARP_PACING_UNSHOWN presents in a row reported not shown, a drawable that took longer than
  TURN_WARP_PACING_DRAWABLE_WAIT to arrive, no drawable at all, or one out longer than TURN_WARP_PACING_SILENCE without
  word, put the presenter in backoff: it presents one probe each TURN_WARP_PACING_PROBE seconds and nothing else. A
  probe that is shown ends it.
- a refresh presents nothing only when the picture would not change: no new game frame, no look input, and no predicted
  movement (turn_warp_path_moving). Walking still presents at every refresh; menus, loads and pauses leave the layer idle.
- while a change to the layer is pending (paused) nothing is asked for; the code changing the layer waits for in flight
  to reach 0 (host_turn_warp_pause), except on the main thread, where the presents' handlers may be waiting to run: there
  it does not wait and the presenter backs off instead (turn_warp_pacing_pause).
- where the presenter falls (the Mac), any TURN_WARP_PACING_BLANK (2 s) of the game drawing frames with nothing
  confirmed shown ends SMOOTH VIEW for the rest of the run. A long full-screen or display change or a long pause counts
  too if the game keeps drawing through it: hidden, paused and disturbed do not excuse it.
- where the presenter falls, three bounds hold whatever the window's state, so no run of events can make it send
  pictures the compositor does not show without end: presents out without word never pass
  TURN_WARP_PACING_UNRESOLVED_MAX and are never written off by age; TURN_WARP_PACING_UNSHOWN_MOST words in a row that
  say not shown end it, hidden and disturbed included; and a window that keeps being disturbed is excused for
  TURN_WARP_PACING_DISTURBED_MOST seconds at most in any stretch twice as long.
- where the presenter falls, the host writes a launch marker before the presenter starts and takes it away only when
  the app is left after a clean stop (turn_warp_pacing_clean_stop). A launch that finds the marker keeps SMOOTH VIEW
  off for that launch, so a run that ended badly is not repeated at the next start by itself.
- where the presenter falls, the host keeps every call it makes on the layer (asking for a drawable, presenting it)
  inside one section that a change to the layer waits out (host_turn_warp.m's layer_gate). A section that does not
  end within the host's wait ends the presenter (turn_warp_pacing_gate_lost), and nothing is presented after a fall.

The functions are pure and take the time they are told, so a probe can replay any fault (turn_warp_pacing_probe.c). The
caller holds its own lock around each of them. */

#define TURN_WARP_PACING_CAP 2        /* drawables out at once at 60 Hz or below: the one on the screen's way and the
                                         one after it */
#ifdef HALO_NATIVE_MAC
#define TURN_WARP_PACING_CAP_FAST 2   /* Mac: places not yet scheduled at once above TURN_WARP_PACING_CAP_RATE_FAST */
#else
#define TURN_WARP_PACING_CAP_FAST 1   /* drawables out at once above TURN_WARP_PACING_CAP_RATE_FAST */
#endif
#define TURN_WARP_PACING_CAP_RATE_FAST 70.0 /* Hz: above this the fast cap applies. Clear of 60 Hz links, which measure
                                               a little either side and at the fast cap would present at half rate */
#define TURN_WARP_PACING_CAP_RATE_SLOW 65.0 /* Hz: at or below this TURN_WARP_PACING_CAP applies again */
#define TURN_WARP_PACING_UNSHOWN 12   /* presents in a row not shown before backoff */
#define TURN_WARP_PACING_DRAWABLE_WAIT 0.25 /* seconds: a longer wait in nextDrawable backs off */
#define TURN_WARP_PACING_SILENCE 0.25 /* seconds: a present out longer than this without word backs off */
#define TURN_WARP_PACING_STUCK 3.0    /* seconds: places out longer than this without word are given back */
#define TURN_WARP_PACING_PROBE 1.0    /* seconds between probes in backoff */
#define TURN_WARP_PACING_INPUT 0.25   /* seconds: look input this recent still changes the picture */
#define TURN_WARP_PACING_NEVER (-1.0e9) /* a time long past: the next probe may go at once */
#define TURN_WARP_PACING_DUE_MAX 4      /* presents tracked as due; the in-flight bound keeps the count below it */
#define TURN_WARP_PACING_PERIOD_DEFAULT (1.0 / 60.0) /* seconds per refresh assumed until the link's rate is known */
#define TURN_WARP_PACING_DUE_EARLY 0.5 /* refreshes: a due present counts as shown this much before its show time, so a
                                          display link that fires a little ahead of it still counts it */
#define TURN_WARP_PACING_COUNT_DUE 1    /* at a cap of 2 or more the presents still due decide; no effect where places
                                           are freed at schedule (the Mac) */
/* TURN_WARP_PACING_FALLS 1: silent or withheld presents end the presenter for the run (struct turn_warp_pacing's
   falls), and the game presents through its ordinary path from the next frame. The Mac only: iOS, tvOS and visionOS
   back off, probe and recover */
#ifdef HALO_NATIVE_MAC
#define TURN_WARP_PACING_FALLS 1
#define TURN_WARP_PACING_FREE_AT_SCHEDULE 1 /* Mac: a place is free once its command buffer is scheduled, so presented
                                               handlers several refreshes late do not cut the present rate */
#else
#define TURN_WARP_PACING_FALLS 0
#define TURN_WARP_PACING_FREE_AT_SCHEDULE 0 /* a place is free once its present resolves (or comes due) */
#endif
#define TURN_WARP_PACING_POOL 3 /* the drawables in the Mac window layer's pool, set on the layer where the presenter
                                   starts */
/* with places freed at schedule: presents out without word at most, at every refresh rate. It stays below the pool
on purpose: if the words stop with all of them held, the game's ordinary path has no drawable left and stalls on its
own thread, which defeats the fallback. Handlers 2 or 3 refreshes late then give up presents (the probe: 80 and 60 a
second at 120 Hz, 40 and 30 at 60 Hz); that stays until the delay counts from a real run say it matters */
#define TURN_WARP_PACING_UNRESOLVED_MAX (TURN_WARP_PACING_POOL - 1)
/* after a change of window, screen or visibility the system may hold presents back: no trigger ends the presenter
for this long */
#define TURN_WARP_PACING_DISTURBED 2.0
/* disturbances that keep coming excuse it for this long at most, counted from the first of them; a new stretch may
begin only twice this long after that first one */
#define TURN_WARP_PACING_DISTURBED_MOST 6.0
/* words in a row that say a present was not shown, after which the presenter ends whatever the window's state: no
hidden, paused or disturbed time excuses it. One second of presents at 120 Hz */
#define TURN_WARP_PACING_UNSHOWN_MOST 120
#define TURN_WARP_PACING_INITIAL { .cap = TURN_WARP_PACING_CAP, .last_probe = TURN_WARP_PACING_NEVER, \
	.disarm_from = TURN_WARP_PACING_NEVER, \
	.count_due = TURN_WARP_PACING_COUNT_DUE, .free_at_schedule = TURN_WARP_PACING_FREE_AT_SCHEDULE, \
	.falls = TURN_WARP_PACING_FALLS }

enum turn_warp_pacing_choice { TURN_WARP_SKIP, TURN_WARP_PRESENT, TURN_WARP_PROBE };

/* the fallback's backstop, counted on the game's frames and independent of the presenter: this long without a warp
drawable confirmed shown and the picture is frozen, whatever the cause. A gap between game frames longer than the second (paused by
the system, suspended, a long load) starts the clock afresh */
#define TURN_WARP_PACING_BLANK 2.0
#define TURN_WARP_PACING_BLANK_GAP 0.5

/* what changed, for the caller's log line (it logs each one outside its lock) */
enum turn_warp_pacing_event {
	TURN_WARP_PACING_SAME,
	TURN_WARP_PACING_BACKOFF_UNSHOWN, /* presents in a row were not shown */
	TURN_WARP_PACING_BACKOFF_WAIT,    /* a drawable took too long to arrive */
	TURN_WARP_PACING_BACKOFF_NONE,    /* no drawable came */
	TURN_WARP_PACING_BACKOFF_SILENT,  /* a present went too long without word */
	TURN_WARP_PACING_BACKOFF_MAIN,    /* the layer changed on the main thread with presents out */
	TURN_WARP_PACING_BACKOFF_LAYER,   /* the layer changed, or was swapped, with presents still out */
	TURN_WARP_PACING_RESUMED,         /* a present was shown again */
	TURN_WARP_PACING_FELL,            /* the presenter has ended for the rest of the run */
	TURN_WARP_PACING_EXPIRED,         /* places out too long without word were given back */
	/* (a fall cause only: frames for TURN_WARP_PACING_BLANK and no warp drawable shown) */
	TURN_WARP_PACING_BLANKED,
	TURN_WARP_PACING_FORCED,          /* (a fall cause only: debug.turn_warp_force_fall) */
	TURN_WARP_PACING_UNCONFIRMED,     /* (a fall cause only: TURN_WARP_PACING_UNSHOWN_MOST words in a row said not shown) */
	TURN_WARP_PACING_GATE             /* (a fall cause only: the presenter did not leave its layer section in time) */
};

struct turn_warp_pacing {
	int in_flight;          /* drawables asked for and not yet resolved */
	int cap;                /* drawables out at once outside a probe (turn_warp_pacing_set_rate) */
	int cap_out;            /* the higher cap the drawables still out were taken under, 0 when none are over the cap */
	int unshown_run;        /* presents in a row reported not shown */
	int backoff;            /* 1 while only probes go out */
	int paused;             /* pending changes to the layer; nothing is asked for while it is above 0 */
	double backoff_since;   /* when backoff began */
	double backoff_taken;   /* where the last turn_warp_pacing_take_backoff stopped counting */
	double backoff_ended;   /* seconds of backoff that ended since then, not yet taken */
	double last_probe;      /* when the last probe went out */
	double oldest_out;      /* when the oldest unresolved drawable was asked for, 0 with none out */
	double period;          /* seconds per refresh from turn_warp_pacing_set_rate, 0 until then (1/60 assumed) */
	double due_at[TURN_WARP_PACING_DUE_MAX]; /* when each present still due should show, oldest first */
	int due;                /* presents still due; at a cap of 2 or more the cap counts these when count_due */
	int count_due;          /* 1: the due count decides at a cap of 2 or more; 0: in flight always decides */
	int queued;             /* places taken and not yet scheduled; the cap counts these when free_at_schedule */
	int free_at_schedule;   /* 1: a place is free once its command buffer is scheduled (turn_warp_pacing_scheduled) */
	/* the one-way latch (falls): set by turn_warp_pacing_fall alone and never cleared */
	int falls, fallen;
	/* the game-side watchdog: its last frame, and since when it has drawn with no warp drawable shown */
	int drawing;
	double frame_at, blank_since;
	enum turn_warp_pacing_event fall_cause;
	int fall_hidden;                /* the window was not visible when it fell */
	int hidden;                     /* the window is not visible: nothing is asked for and nothing ends it */
	double disarm_until;            /* see TURN_WARP_PACING_DISTURBED */
	double disarm_from;             /* when the stretch of disturbances that set it began (TURN_WARP_PACING_DISTURBED_MOST) */
	int unshown_hard;               /* words in a row that said not shown, with nothing excused (TURN_WARP_PACING_UNSHOWN_MOST) */
	unsigned long resolved_after;   /* presents whose word came after the fall */
	unsigned long epoch;    /* bumped when stuck places are given back; each place keeps the one it was taken in */
	unsigned long presents, probes, unshown, shown, expired;
	/* why refreshes went without a present, counted at the point that decided it */
	unsigned long skip_paused;      /* the layer had changes pending */
	unsigned long skip_in_flight;   /* the cap's places were all taken (or still due) */
	unsigned long skip_same;        /* nothing changed: no new frame, no input, no camera motion */
	unsigned long skip_wait;        /* backing off and the next probe was not due yet */
	unsigned long no_drawable;      /* the layer gave no drawable */
};

static inline void turn_warp_pacing_init(struct turn_warp_pacing *p)
{
	struct turn_warp_pacing initial = TURN_WARP_PACING_INITIAL;

	*p = initial;
}

/* the cap for a display link running at hz, given the cap in use: between the two thresholds it is kept */
static inline int turn_warp_pacing_cap_for_rate(double hz, int cap)
{
	if (hz > TURN_WARP_PACING_CAP_RATE_FAST)
		return TURN_WARP_PACING_CAP_FAST;
	if (hz <= TURN_WARP_PACING_CAP_RATE_SLOW)
		return TURN_WARP_PACING_CAP;
	return cap;
}

/* sets the cap for the link's measured rate; returns 1 when it changed. A lower cap with more out than it allows
   stops new presents until enough of them resolve, but the probe still goes as it would under the cap they were taken
   under: presents held without word under the old cap are reported by it, not given back after
   TURN_WARP_PACING_STUCK */
static inline int turn_warp_pacing_set_rate(struct turn_warp_pacing *p, double hz)
{
	int cap = turn_warp_pacing_cap_for_rate(hz, p->cap);

	if (hz > 0.0)
		p->period = 1.0 / hz;
	if (cap == p->cap)
		return 0;
	if (cap < p->cap && p->in_flight > cap && p->cap > p->cap_out)
		p->cap_out = p->cap;
	p->cap = cap;
	return 1;
}

/* the one place SMOOTH VIEW ends for the run */
static inline void turn_warp_pacing_fall(struct turn_warp_pacing *p, enum turn_warp_pacing_event why, double now)
{
	p->fallen = 1;
	p->fall_cause = why;
	p->fall_hidden = p->hidden;
	p->backoff = 1;
	p->backoff_since = now;
}

static inline enum turn_warp_pacing_event turn_warp_pacing_back_off(struct turn_warp_pacing *p, double now,
	enum turn_warp_pacing_event why)
{
	int fatal = why == TURN_WARP_PACING_BACKOFF_SILENT || why == TURN_WARP_PACING_BACKOFF_WAIT ||
		why == TURN_WARP_PACING_BACKOFF_UNSHOWN || why == TURN_WARP_PACING_BACKOFF_LAYER;

	if (p->fallen)
		return TURN_WARP_PACING_SAME;
	if (p->falls && fatal && !p->hidden && now >= p->disarm_until) {
		turn_warp_pacing_fall(p, why, now);
		return TURN_WARP_PACING_FELL;
	}
	/* a layer change is only logged where nothing falls */
	if (why == TURN_WARP_PACING_BACKOFF_LAYER)
		return TURN_WARP_PACING_SAME;
	if (p->backoff)
		return TURN_WARP_PACING_SAME;
	p->backoff = 1;
	p->backoff_since = now;
	return why;
}

/* at each refresh: whether to ask for a drawable. A present or probe takes its place in flight here, so a pause that
   checks in flight under the same lock cannot miss it. fresh: a game frame not yet shown; input: look input within
   TURN_WARP_PACING_INPUT (or an ease still running); moving: the predicted position still changes
   (turn_warp_path_moving). *event says if backoff began because a drawable went silent, or stuck places were given
   back (never where the presenter falls), or that it fell. A place taken here belongs to p->epoch as it is on return: the caller keeps it for that place's word. */
static inline enum turn_warp_pacing_choice turn_warp_pacing_decide(struct turn_warp_pacing *p, double now, int fresh,
	int input, int moving, enum turn_warp_pacing_event *event)
{
	double period = p->period > 0.0 ? p->period : TURN_WARP_PACING_PERIOD_DEFAULT;
	int by_queue = p->free_at_schedule;
	int by_due = !by_queue && p->count_due && p->cap >= 2;
	int out;

	*event = TURN_WARP_PACING_SAME;
	if (p->falls) {
		/* nothing is given back by age: a present without word keeps its place for good. Paused and hidden time
		does not count, nor time the window was being moved or resized */
		double since = p->oldest_out > p->disarm_until ? p->oldest_out : p->disarm_until;
		if (p->paused == 0 && !p->hidden && p->in_flight > 0 && now - since > TURN_WARP_PACING_SILENCE)
			*event = turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_SILENT);
		if (p->fallen || p->hidden)
			return TURN_WARP_SKIP;
	} else if (p->in_flight > 0 && now - p->oldest_out > TURN_WARP_PACING_STUCK) {
		turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_SILENT);
		p->in_flight = 0;
		p->queued = 0;
		p->oldest_out = 0.0;
		p->epoch++;
		p->expired++;
		p->due = 0;
		*event = TURN_WARP_PACING_EXPIRED;
	} else if (p->in_flight > 0 && now - p->oldest_out > TURN_WARP_PACING_SILENCE)
		*event = turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_SILENT);
	out = by_queue ? p->queued : p->in_flight;
	if (out <= p->cap)
		p->cap_out = 0;
	while (p->due > 0 && now >= p->due_at[0] - TURN_WARP_PACING_DUE_EARLY * period) {
		for (int i = 1; i < p->due; i++)
			p->due_at[i - 1] = p->due_at[i];
		p->due--;
	}
	/* at the cap only a backoff probe may go: it is how a present held without word gets reported */
	if (p->paused > 0) {
		p->skip_paused++;
		return TURN_WARP_SKIP;
	}
	if (out > (p->cap_out > p->cap ? p->cap_out : p->cap) ||
		(by_queue && p->in_flight >= TURN_WARP_PACING_UNRESOLVED_MAX) ||
		(!p->backoff && (by_due ? p->due : out) >= p->cap)) {
		p->skip_in_flight++;
		return TURN_WARP_SKIP;
	}
	if (p->backoff) {
		if (now - p->last_probe < TURN_WARP_PACING_PROBE) {
			p->skip_wait++;
			return TURN_WARP_SKIP;
		}
		p->last_probe = now;
		p->probes++;
	} else if (!fresh && !input && !moving) {
		p->skip_same++;
		return TURN_WARP_SKIP;
	}
	if (p->in_flight++ == 0)
		p->oldest_out = now;
	if (by_queue)
		p->queued++;
	p->presents++;
	/* a present shows cap refreshes after it goes: the one on the screen's way and the ones queued ahead of it */
	if (!p->backoff && by_due && p->due < TURN_WARP_PACING_DUE_MAX)
		p->due_at[p->due++] = now + p->cap * period;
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
	if (p->fallen || p->in_flight == 0)
		return 0; /* a fallen presenter has no present worth waiting for */
	if (on_main) {
		*event = turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_MAIN);
		if (*event == TURN_WARP_PACING_BACKOFF_MAIN)
			p->last_probe = TURN_WARP_PACING_NEVER;
		return 0;
	}
	return 1;
}

static inline void turn_warp_pacing_resume(struct turn_warp_pacing *p, double now)
{
	if (p->paused > 0)
		p->paused--;
	/* the wait for word starts over: the time paused does not count */
	if (p->falls && p->paused == 0 && p->in_flight > 0)
		p->oldest_out = now;
}

/* the layer changes with presents still out after the wait, or a different layer arrived with them out */
static inline enum turn_warp_pacing_event turn_warp_pacing_layer_lost(struct turn_warp_pacing *p, double now)
{
	return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_LAYER);
}

/* the window moved, resized to or from fullscreen or changed screen */
static inline void turn_warp_pacing_disturbed(struct turn_warp_pacing *p, double now)
{
	double until = now + TURN_WARP_PACING_DISTURBED, most;

	/* a stretch of disturbances excuses TURN_WARP_PACING_DISTURBED_MOST at most, and the next stretch starts no sooner
	than twice that after this one began: a window that never settles is judged like any other for half the time */
	if (now - p->disarm_from > 2.0 * TURN_WARP_PACING_DISTURBED_MOST)
		p->disarm_from = now;
	most = p->disarm_from + TURN_WARP_PACING_DISTURBED_MOST;
	if (until > most)
		until = most;
	if (until > p->disarm_until)
		p->disarm_until = until;
}

/* hidden, minimized or covered, and back. Presents out stay counted; on return the timers start over */
static inline void turn_warp_pacing_set_visible(struct turn_warp_pacing *p, int visible, double now)
{
	if (p->hidden == !visible)
		return;
	p->hidden = !visible;
	if (!visible)
		return;
	p->unshown_run = 0;
	if (p->in_flight > 0)
		p->oldest_out = now;
	turn_warp_pacing_disturbed(p, now);
}

/* a drawable asked for gave back its place without a present (it never came, or the frame could not be drawn). A place
   from an earlier epoch was given back already. */
static inline void turn_warp_pacing_release(struct turn_warp_pacing *p, double now, unsigned long epoch)
{
	if (epoch != p->epoch)
		return;
	if (p->in_flight > 0 && --p->in_flight == 0)
		p->oldest_out = 0.0;
	else if (p->in_flight > 0)
		p->oldest_out = now; /* the order of the others is not known; restart the silence clock at the newest word */
}

/* a place's command buffer was scheduled, or the place was given back before it could be: with free_at_schedule the
   place is free for the next present, though the present stays in flight until it resolves. Called once per place;
   the caller makes sure of that. A place from an earlier epoch was given back already. */
static inline void turn_warp_pacing_scheduled(struct turn_warp_pacing *p, unsigned long epoch)
{
	if (epoch == p->epoch && p->queued > 0)
		p->queued--;
}

/* after the fall, the system's link takes the layer once the presents still in flight are done, or
   after this long when one never is */
#define TURN_WARP_PACING_DRAIN_WAIT 0.25

static inline int turn_warp_pacing_drained(const struct turn_warp_pacing *p, double fell_at, double now)
{
	return !p->in_flight || now - fell_at >= TURN_WARP_PACING_DRAIN_WAIT;
}

/* once nextDrawable returns: how long it waited and whether a drawable came. With none, the place is given back. */
static inline enum turn_warp_pacing_event turn_warp_pacing_drawable(struct turn_warp_pacing *p, double now,
	double waited, int got, unsigned long epoch)
{
	if (!got) {
		p->no_drawable++;
		turn_warp_pacing_scheduled(p, epoch);
		turn_warp_pacing_release(p, now, epoch);
		/* where the presenter falls: a layer of no size says no at once, so a no that took this long is a layer
		with no drawable to give, the same fault as a slow one */
		if (p->falls && waited > TURN_WARP_PACING_DRAWABLE_WAIT)
			return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_WAIT);
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_NONE);
	}
	if (waited > TURN_WARP_PACING_DRAWABLE_WAIT) {
		/* the present still goes out, as this second's probe */
		p->last_probe = now;
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_WAIT);
	}
	return TURN_WARP_PACING_SAME;
}

/* the compositor's word on one present: shown (its presented time above 0) or not. Called once per present. A word
   for a place given back already still counts: a shown one says the compositor is showing pictures again. */
static inline enum turn_warp_pacing_event turn_warp_pacing_resolved(struct turn_warp_pacing *p, double now, int shown,
	unsigned long epoch)
{
	turn_warp_pacing_release(p, now, epoch);
	if (p->fallen) {
		p->resolved_after++;
		return TURN_WARP_PACING_SAME;
	}
	/* the bound nothing excuses: this many words in a row saying not shown, and the presenter ends */
	if (shown)
		p->unshown_hard = 0;
	else if (p->falls && ++p->unshown_hard >= TURN_WARP_PACING_UNSHOWN_MOST) {
		p->unshown++;
		turn_warp_pacing_fall(p, TURN_WARP_PACING_UNCONFIRMED, now);
		return TURN_WARP_PACING_FELL;
	}
	if (p->hidden && !shown) {
		/* a covered window is not shown anything: no streak */
		p->unshown++;
		p->unshown_run = 0;
		return TURN_WARP_PACING_SAME;
	}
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
	/* presents dropped while the window moves or resizes do not add to the run that ends the presenter */
	if (p->falls && now < p->disarm_until) {
		p->unshown_run = 0;
		return TURN_WARP_PACING_SAME;
	}
	if (++p->unshown_run >= TURN_WARP_PACING_UNSHOWN)
		return turn_warp_pacing_back_off(p, now, TURN_WARP_PACING_BACKOFF_UNSHOWN);
	return TURN_WARP_PACING_SAME;
}

/* How many refreshes late the word on a present came: `waited` is the time from asking for its drawable to the
   handler, and one refresh of that is on time. */
static inline int turn_warp_pacing_late_refreshes(double waited, double period)
{
	int late;
	if (period <= 0.0)
		period = TURN_WARP_PACING_PERIOD_DEFAULT;
	late = (int)(waited / period + 0.5) - 1;
	return late > 0 ? late : 0;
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

/* a warp drawable was confirmed shown (its presented time above 0). Scheduling one is not enough: a present that is
scheduled and never reaches the screen leaves the picture frozen. A handler a few refreshes late only moves the
confirmation by that much, far short of TURN_WARP_PACING_BLANK */
static inline void turn_warp_pacing_shown(struct turn_warp_pacing *p, double now)
{
	p->blank_since = now;
}

/* the supervised test's fall (debug.turn_warp_force_fall): the same latch by the same door as a real one. Only a
build that can fall takes it */
static inline enum turn_warp_pacing_event turn_warp_pacing_force(struct turn_warp_pacing *p, double now)
{
	if (!p->falls || p->fallen)
		return TURN_WARP_PACING_SAME;
	turn_warp_pacing_fall(p, TURN_WARP_PACING_FORCED, now);
	return TURN_WARP_PACING_FELL;
}

/* as the app is left, after the presenter was stopped and its presents given a moment to resolve: whether the run
ended well, so the next launch may start SMOOTH VIEW again (host_turn_warp.m's launch marker). Not with a present
still out without word, and not after a fall that the compositor's silence or refusals caused; the supervised test's
fall and the watchdog's fall under a window that was not visible are no fault */
static inline int turn_warp_pacing_clean_stop(const struct turn_warp_pacing *p)
{
	if (p->in_flight > 0)
		return 0;
	if (!p->fallen)
		return 1;
	return p->fall_cause == TURN_WARP_PACING_FORCED ||
		(p->fall_cause == TURN_WARP_PACING_BLANKED && p->fall_hidden);
}

/* the host waited for the presenter to leave its layer section (asking for a drawable, drawing, presenting) before a
change to the layer, and it did not leave in time: the change goes ahead, and the presenter has ended first */
static inline enum turn_warp_pacing_event turn_warp_pacing_gate_lost(struct turn_warp_pacing *p, double now)
{
	if (!p->falls || p->fallen)
		return TURN_WARP_PACING_SAME;
	turn_warp_pacing_fall(p, TURN_WARP_PACING_GATE, now);
	return TURN_WARP_PACING_FELL;
}

/* once for each frame the game hands to the warp. TURN_WARP_PACING_FELL when none has been shown for too long: hidden,
paused and disturbed do not excuse it, for the picture is frozen all the same */
static inline enum turn_warp_pacing_event turn_warp_pacing_game_frame(struct turn_warp_pacing *p, double now)
{
	if (!p->falls || p->fallen)
		return TURN_WARP_PACING_SAME;
	if (!p->drawing || now - p->frame_at > TURN_WARP_PACING_BLANK_GAP)
		p->blank_since = now;
	p->drawing = 1;
	p->frame_at = now;
	if (now - p->blank_since < TURN_WARP_PACING_BLANK)
		return TURN_WARP_PACING_SAME;
	turn_warp_pacing_fall(p, TURN_WARP_PACING_BLANKED, now);
	return TURN_WARP_PACING_FELL;
}

static inline const char *turn_warp_pacing_event_name(enum turn_warp_pacing_event event)
{
	switch (event) {
	case TURN_WARP_PACING_BACKOFF_UNSHOWN: return "backing off: presents in a row were not shown";
	case TURN_WARP_PACING_BACKOFF_WAIT: return "backing off: the drawable was slow to arrive";
	case TURN_WARP_PACING_BACKOFF_NONE: return "backing off: no drawable came";
	case TURN_WARP_PACING_BACKOFF_SILENT: return "backing off: a present went without word";
	case TURN_WARP_PACING_BACKOFF_MAIN: return "backing off: the layer changed on the main thread with presents out";
	case TURN_WARP_PACING_BACKOFF_LAYER: return "the layer changed with presents still out";
	case TURN_WARP_PACING_FELL: return "fell back to the game's own presents until VISR restarts";
	case TURN_WARP_PACING_RESUMED: return "resumed: a probe was shown";
	case TURN_WARP_PACING_BLANKED:
		return "no picture for seconds while the game kept drawing";
	case TURN_WARP_PACING_FORCED: return "forced by debug.turn_warp_force_fall";
	case TURN_WARP_PACING_UNCONFIRMED: return "too many presents in a row were not shown";
	case TURN_WARP_PACING_GATE: return "the presenter was still using the layer when it had to change";
	case TURN_WARP_PACING_EXPIRED: return "giving back places: presents went seconds without word";
	default: return "";
	}
}

#endif
