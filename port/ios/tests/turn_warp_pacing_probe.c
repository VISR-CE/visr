/* the re-aim presenter's pacing (turn_warp_pacing.h) against a stub layer with the faults a compositor can show it:
   presents reported not shown, presents that never get word (given back after TURN_WARP_PACING_STUCK), presents held
   without word until a later present displaces them, and a drawable that takes a second and then does not come. The
   fault runs repeat at both caps: the link's rate set as at 60 Hz (TURN_WARP_PACING_CAP) and at 120 Hz
   (TURN_WARP_PACING_CAP_FAST).
   The stub runs the presenter's order of calls (host_turn_warp.m's present): decide, ask the layer for a drawable,
   present it, and resolve it when the stub's compositor answers, word_delay + 1 refreshes later or never. The stub
   steps one refresh at a time at the link's rate */
#include "turn_warp.h"
#include "turn_warp_pacing.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>

#define FAST_HZ 120.0
#define SLOW_HZ 60.0

enum fault { HEALTHY, UNSHOWN, SILENT, SLOW_NONE, CRASH, HELD, SCHEDULED_ONLY };

struct stub {
	struct turn_warp_pacing pacing;
	enum fault fault;
	double hz; /* the link rate given to turn_warp_pacing_set_rate at each refresh, as host_turn_warp.m does */
	int hold; /* HELD: the next this many presents get no word until a later present displaces them */
	int word_delay; /* the refreshes between the one after a present and the one at whose start its word is handled */
	double now;
	int refresh;
	double answer_at[64]; /* the compositor's pending answers, in order */
	unsigned long answer_epoch[64]; /* the epoch each answered place was taken in */
	int answer_held[64]; /* held without word: answered not shown once a later present is made */
	int answers;
	double sched_at[64]; /* free_at_schedule: when each present's command buffer is scheduled, in order */
	unsigned long sched_epoch[64];
	int scheds, max_queued;
	int presents, normal_presents, probes, max_in_flight, slow_waits;
	int last_in_flight, in_flight_drops; /* drops other than the stuck give-back */
	int last_expired;
	double last_probe, min_probe_gap;
	int backoff_refresh, last_normal_refresh, resumed_refresh, first_normal_after_resume;
	int fresh, input;
	struct turn_warp_path path; /* the player's predicted motion (host_turn_warp.m's path) */
	int ticking; /* the game ticks every TURN_WARP_TICK: a new frame then, and the path restarts from it */
	int fixed_cap; /* above 0: this cap is kept at every refresh in place of the one for the link's rate */
	int (*shown_rule)(struct stub *);
};

static int never_shown(struct stub *s) { (void)s; return 0; }
static int always_shown(struct stub *s) { (void)s; return 1; }

/* a model that backs off and recovers, as iOS, tvOS and visionOS run it; the latch's cases are falls_init's */
static void backoff_init(struct turn_warp_pacing *p)
{
	turn_warp_pacing_init(p);
	p->falls = 0;
}

static void stub_init(struct stub *s, enum fault fault, double hz)
{
	struct stub zero = { 0 };

	*s = zero;
	backoff_init(&s->pacing);
	s->pacing.count_due = 1; /* every platform; the case for the Mac as it ran before sets 0 */
	s->fault = fault;
	s->hz = hz;
	s->last_probe = TURN_WARP_PACING_NEVER;
	s->min_probe_gap = 1.0e9;
	s->backoff_refresh = s->last_normal_refresh = s->resumed_refresh = s->first_normal_after_resume = -1;
	s->fresh = 1;
	s->shown_rule = fault == HEALTHY || fault == HELD ? always_shown : never_shown;
}

static void note(struct stub *s, enum turn_warp_pacing_event event)
{
	if (event == TURN_WARP_PACING_SAME)
		return;
	if (event == TURN_WARP_PACING_RESUMED)
		s->resumed_refresh = s->refresh, s->first_normal_after_resume = -1;
	else if (s->backoff_refresh < 0)
		s->backoff_refresh = s->refresh;
}

/* one refresh of the display link */
static void refresh(struct stub *s)
{
	enum turn_warp_pacing_event event;
	enum turn_warp_pacing_choice choice;
	int i, got = 1;
	double waited = 0.0, word = (s->word_delay + 0.5) / s->hz; /* due mid-refresh: handled at the next start */
	unsigned long epoch;

	/* the command buffers scheduled by now: half a refresh after their present (never, for SILENT: the
	   handlers stopped) */
	while (s->scheds > 0 && s->sched_at[0] <= s->now) {
		turn_warp_pacing_scheduled(&s->pacing, s->sched_epoch[0]);
		for (i = 1; i < s->scheds; i++) {
			s->sched_at[i - 1] = s->sched_at[i];
			s->sched_epoch[i - 1] = s->sched_epoch[i];
		}
		s->scheds--;
	}
	/* the compositor's answers due by now (never, for SILENT) */
	while (s->answers > 0 && s->answer_at[0] <= s->now) {
		note(s, turn_warp_pacing_resolved(&s->pacing, s->now, !s->answer_held[0] && s->shown_rule(s),
			s->answer_epoch[0]));
		for (i = 1; i < s->answers; i++) {
			s->answer_at[i - 1] = s->answer_at[i];
			s->answer_epoch[i - 1] = s->answer_epoch[i];
			s->answer_held[i - 1] = s->answer_held[i];
		}
		s->answers--;
	}
	if (s->ticking)
	{
		s->fresh = s->refresh % (int)(TURN_WARP_TICK * s->hz + 0.5) == 0;
		if (s->fresh)
			s->path.time = s->now;
	}
	turn_warp_pacing_set_rate(&s->pacing, s->hz);
	if (s->fixed_cap > 0)
		s->pacing.cap = s->fixed_cap;
	choice = turn_warp_pacing_decide(&s->pacing, s->now, s->fresh, s->input, turn_warp_path_moving(&s->path, s->now),
		&event);
	epoch = s->pacing.epoch; /* the place's epoch, as host_turn_warp.m keeps it */
	note(s, event);
	if (choice != TURN_WARP_SKIP) {
		/* nextDrawable */
		if ((s->fault == SLOW_NONE && s->slow_waits < 3) || (s->fault == CRASH && s->slow_waits < 1)) {
			s->slow_waits++;
			waited = 1.0;
			got = s->fault == CRASH;
			s->now += waited; /* the presenter's thread was stuck that long */
		}
		note(s, turn_warp_pacing_drawable(&s->pacing, s->now, waited, got, epoch));
		if (got) {
			s->presents++;
			if (choice == TURN_WARP_PROBE) {
				s->probes++;
				if (s->now - s->last_probe < s->min_probe_gap)
					s->min_probe_gap = s->now - s->last_probe;
				s->last_probe = s->now;
			} else {
				s->normal_presents++;
				s->last_normal_refresh = s->refresh;
				if (s->resumed_refresh >= 0 && s->first_normal_after_resume < 0)
					s->first_normal_after_resume = s->refresh;
			}
			if (s->fault != SILENT && s->pacing.free_at_schedule) {
				s->sched_epoch[s->scheds] = epoch;
				s->sched_at[s->scheds++] = s->now + 0.5 / s->hz;
			}
			if (s->fault != SILENT) {
				int held = s->fault == HELD && s->hold > 0;

				if (held)
					s->hold--;
				else /* a later present displaces the held ones: their word comes with its own */
					for (i = 0; i < s->answers; i++)
						if (s->answer_held[i])
							s->answer_at[i] = s->now + word;
				s->answer_epoch[s->answers] = epoch;
				s->answer_held[s->answers] = held;
				s->answer_at[s->answers++] = held || s->fault == SCHEDULED_ONLY ? 1.0e9 : s->now + word;
			}
		}
	}
	if (s->pacing.in_flight > s->max_in_flight)
		s->max_in_flight = s->pacing.in_flight;
	if (s->pacing.queued > s->max_queued)
		s->max_queued = s->pacing.queued;
	/* exact count: it falls only by answers, given-back drawables and the stuck give-back */
	if (s->pacing.in_flight < s->last_in_flight && s->fault == SILENT && s->pacing.expired == (unsigned)s->last_expired)
		s->in_flight_drops++;
	s->last_in_flight = s->pacing.in_flight;
	s->last_expired = (int)s->pacing.expired;
	/* at most one probe over the cap, or over the higher cap the drawables still out were taken under */
	assert(s->pacing.queued <= (s->pacing.cap_out > s->pacing.cap ? s->pacing.cap_out : s->pacing.cap) + 1);
	if (s->pacing.free_at_schedule) /* places free at schedule: the drawables out are bounded on their own, except
		that the stuck give-back returns places whose drawables may still be out */
		assert(s->answers <= TURN_WARP_PACING_UNRESOLVED_MAX + (int)s->pacing.expired);
	else
		assert(s->answers <= (s->pacing.cap_out > s->pacing.cap ? s->pacing.cap_out : s->pacing.cap) + 1);
	s->refresh++;
	s->now += 1.0 / s->hz;
}

static void run(struct stub *s, double seconds)
{
	double until = s->now + seconds;

	while (s->now < until)
		refresh(s);
}

/* the fault runs, with the link at hz: its cap, and in backoff one probe more */
static void fault_runs(double hz)
{
	struct stub s;
	int cap = turn_warp_pacing_cap_for_rate(hz, TURN_WARP_PACING_CAP);

	/* shown time 0: presents stop once 12 in a row come back not shown, then one probe a second */
	stub_init(&s, UNSHOWN, hz);
	run(&s, 40.0);
	assert(s.backoff_refresh >= 0 && s.backoff_refresh <= TURN_WARP_PACING_UNSHOWN + 1);
	assert(s.last_normal_refresh <= s.backoff_refresh);
	assert(s.normal_presents <= TURN_WARP_PACING_UNSHOWN + cap);
	assert(s.min_probe_gap >= TURN_WARP_PACING_PROBE - 1e-9);
	assert(s.probes <= 40);
	assert(s.max_in_flight <= cap + 1);
	printf("%.0f Hz, cap %d: not shown: backoff at refresh %d, %d presents and %d probes in 40 s\n", hz, cap, s.backoff_refresh,
		s.normal_presents, s.probes);

	/* ...and once a probe is shown, normal cadence returns within two refreshes */
	s.shown_rule = always_shown;
	run(&s, 2.0);
	assert(s.resumed_refresh >= 0);
	assert(s.first_normal_after_resume >= 0 && s.first_normal_after_resume - s.resumed_refresh <= 2);
	assert(!s.pacing.backoff);

	/* scheduled handlers fire and presented ones never do: the presenter stops asking while the layer's pool (at
	   most 3 drawables) still has one to give, so nextDrawable never waits; checked before the stuck give-back */
	stub_init(&s, SCHEDULED_ONLY, hz);
	run(&s, 2.0);
	printf("%.0f Hz, cap %d: scheduled, never presented: %d drawables out\n", hz, cap, s.answers);
	fflush(stdout);
	assert(!s.pacing.free_at_schedule || s.answers <= TURN_WARP_PACING_UNRESOLVED_MAX);

	/* handlers never fire: the cap holds, backoff within the silence, the places come back after
	   TURN_WARP_PACING_STUCK and probes go on at most once a second (without the give-back they stopped for good) */
	stub_init(&s, SILENT, hz);
	run(&s, 40.0);
	assert(s.max_in_flight == (s.pacing.free_at_schedule ? TURN_WARP_PACING_UNRESOLVED_MAX : cap + 1));
	assert(s.in_flight_drops == 0);
	assert(s.pacing.backoff);
	assert(s.backoff_refresh >= 0 && s.backoff_refresh <= (int)(TURN_WARP_PACING_SILENCE * hz) + 2);
	/* two probes fill the cap, the next give-back comes STUCK after the first: about two probes every three seconds */
	assert(s.probes >= 20 && s.probes <= 40);
	assert(s.pacing.expired >= 10);
	assert(s.min_probe_gap >= TURN_WARP_PACING_PROBE - 1e-9);
	assert(s.presents <= cap + 40);
	printf("%.0f Hz, cap %d: never answered: %d presents and %d probes in 40 s, %lu give-backs, backoff at refresh %d\n", hz, cap, s.presents,
		s.probes, s.pacing.expired, s.backoff_refresh);

	/* nextDrawable blocks a second and then gives nothing: backoff at once, at most one try a second */
	stub_init(&s, SLOW_NONE, hz);
	run(&s, 40.0);
	assert(s.backoff_refresh == 0);
	assert(s.normal_presents == 0);
	assert(s.min_probe_gap >= TURN_WARP_PACING_PROBE - 1e-9);
	assert(s.probes <= 40);
	printf("%.0f Hz, cap %d: slow then none: %d probes in 40 s\n", hz, cap, s.probes);

	/* the Dec 11 crash: one 1 s wait, then every present not shown. That run made about 4,800 presents in 40 s */
	stub_init(&s, CRASH, hz);
	run(&s, 40.0);
	assert(s.presents < 60);
	assert(s.max_in_flight <= cap + 1);
	printf("%.0f Hz, cap %d: crash replay: %d presents in 40 s\n", hz, cap, s.presents);
}

/* one present out on a presenter that can fall, asked for at `now` */
static void present_one(struct turn_warp_pacing *p, double now)
{
	enum turn_warp_pacing_event event;

	assert(turn_warp_pacing_decide(p, now, 1, 1, 1, &event) == TURN_WARP_PRESENT);
	assert(turn_warp_pacing_drawable(p, now, 0.0, 1, p->epoch) == TURN_WARP_PACING_SAME);
}

#ifdef HALO_NATIVE_MAC
static void falls_init(struct turn_warp_pacing *p)
{
	turn_warp_pacing_init(p);
	p->falls = 1;
}

static enum turn_warp_pacing_choice decide_at(struct turn_warp_pacing *p, double now)
{
	enum turn_warp_pacing_event event;

	return turn_warp_pacing_decide(p, now, 1, 1, 1, &event);
}

/* game frames at `hz` from `from` to `to` with nothing sent to the display: when SMOOTH VIEW ended, or `to` */
static double frames_until_fall(struct turn_warp_pacing *p, double from, double to, double hz)
{
	double now;

	for (now = from; now < to; now += 1.0 / hz)
		if (turn_warp_pacing_game_frame(p, now) == TURN_WARP_PACING_FELL)
			return now;
	return to;
}

/* the class: the game keeps drawing and no picture is sent, whatever the reason */
static void blank_cases(double hz)
{
	struct turn_warp_pacing p;
	int mix, i, unshown;
	double now, fell;

	for (mix = 0; mix < 16; mix++)
	{
		falls_init(&p);
		if (mix & 1)
			turn_warp_pacing_set_visible(&p, 0, 1.0);
		if (mix & 2)
		{
			enum turn_warp_pacing_event event;

			turn_warp_pacing_pause(&p, 1.0, 1, &event);
		}
		if (mix & 4)
			turn_warp_pacing_disturbed(&p, 1.0);
		for (now = 1.0, fell = 0.0; now < 9.0 && !p.fallen; now += 1.0 / hz)
		{
			/* a disturbance that keeps coming, and a layer that hands out no drawable */
			if (mix & 4)
				turn_warp_pacing_disturbed(&p, now);
			if ((mix & 8) && turn_warp_pacing_decide(&p, now, 1, 1, 1, &(enum turn_warp_pacing_event){0})
				== TURN_WARP_PRESENT)
				turn_warp_pacing_drawable(&p, now, 1.0, 0, p.epoch);
			if (turn_warp_pacing_game_frame(&p, now) == TURN_WARP_PACING_FELL)
				fell = now;
		}
		assert(p.fallen);
		/* fatal drawable waits may end it sooner; nothing ends it later */
		assert(!fell || fell - 1.0 < TURN_WARP_PACING_BLANK + 2.0 / hz);
	}

	/* a disturbance that keeps coming, and presents that are scheduled and never shown: the presenter's own triggers
	stay suspended, and the watchdog is not fed by scheduling */
	falls_init(&p);
	for (now = 1.0, fell = 0.0, unshown = 0; now < 9.0 && !p.fallen; now += 1.0 / hz)
	{
		turn_warp_pacing_disturbed(&p, now);
		if (turn_warp_pacing_decide(&p, now, 1, 1, 1, &(enum turn_warp_pacing_event){0}) == TURN_WARP_PRESENT)
		{
			turn_warp_pacing_drawable(&p, now, 0.0, 1, p.epoch);
			turn_warp_pacing_scheduled(&p, p.epoch);
			turn_warp_pacing_resolved(&p, now, 0, p.epoch);
			unshown++;
		}
		if (turn_warp_pacing_game_frame(&p, now) == TURN_WARP_PACING_FELL)
			fell = now;
	}
	/* (the watchdog, or before it the bound on words in a row that say not shown: budget_cases) */
	assert(unshown > 0 && p.fallen && unshown <= TURN_WARP_PACING_UNSHOWN_MOST);
	assert(fell ? fell - 1.0 < TURN_WARP_PACING_BLANK + 2.0 / hz : p.fall_cause == TURN_WARP_PACING_UNCONFIRMED);

	/* normal play: pictures keep being shown, each confirmed by a handler three refreshes late */
	falls_init(&p);
	for (i = 0, now = 1.0; i < (int)(60.0 * hz); i++, now += 1.0 / hz)
	{
		assert(turn_warp_pacing_game_frame(&p, now) == TURN_WARP_PACING_SAME);
		if (i >= 3)
			turn_warp_pacing_shown(&p, now);
	}

	/* a brief stall under the bound, again and again */
	for (i = 0; i < 5; i++)
	{
		assert(frames_until_fall(&p, now, now + TURN_WARP_PACING_BLANK - 0.1, hz) == now + TURN_WARP_PACING_BLANK - 0.1);
		now += TURN_WARP_PACING_BLANK - 0.1;
		turn_warp_pacing_shown(&p, now);
	}

	/* a 5 s load without frames starts the clock afresh */
	assert(frames_until_fall(&p, now, now + 1.5, hz) == now + 1.5);
	now += 1.5 + 5.0;
	assert(frames_until_fall(&p, now, now + 1.5, hz) == now + 1.5);
	assert(!p.fallen);

	/* slow frames are still frames: 4 fps with nothing shown falls */
	falls_init(&p);
	assert(frames_until_fall(&p, 1.0, 9.0, 4.0) <= 1.0 + TURN_WARP_PACING_BLANK + 0.25);
}

/* without the latch (iOS, tvOS, visionOS) none of the triggers ends the presenter */
#endif

static void no_latch_cases(void)
{
	struct turn_warp_pacing p;
	enum turn_warp_pacing_event event;
	int i;

	backoff_init(&p);
	assert(turn_warp_pacing_drawable(&p, 1.0, 0.3, 1, 0) == TURN_WARP_PACING_BACKOFF_WAIT);
	for (i = 0; i < 3 * TURN_WARP_PACING_UNSHOWN; i++)
		turn_warp_pacing_resolved(&p, 1.0, 0, 0);
	assert(turn_warp_pacing_layer_lost(&p, 1.0) != TURN_WARP_PACING_FELL);
	assert(!p.fallen);

	backoff_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_decide(&p, 1.3, 1, 1, 1, &event);
	assert(event == TURN_WARP_PACING_BACKOFF_SILENT && !p.fallen);
	assert(turn_warp_pacing_pause(&p, 1.3, 0, &event) == 1);
	turn_warp_pacing_resume(&p, 1.3);
	turn_warp_pacing_decide(&p, 1.3 + TURN_WARP_PACING_STUCK, 1, 1, 1, &event);
	/* the stuck place comes back and the same call takes a new one, as today */
	assert(event == TURN_WARP_PACING_EXPIRED && p.in_flight == 1 && !p.fallen);
}

#ifdef HALO_NATIVE_MAC
/* the presenter's one-way fall back to the game's own drawing */
static void guard_cases(void)
{
	struct turn_warp_pacing p;
	int i;
	enum turn_warp_pacing_event event;

	/* debug.turn_warp_force_fall: the same one-way fall, once, and nothing where nothing falls */
	falls_init(&p);
	assert(turn_warp_pacing_force(&p, 1.0) == TURN_WARP_PACING_FELL && p.fallen);
	assert(turn_warp_pacing_force(&p, 2.0) == TURN_WARP_PACING_SAME);
	assert(decide_at(&p, 3.0) == TURN_WARP_SKIP);
	turn_warp_pacing_init(&p);
	p.falls = 0;
	assert(turn_warp_pacing_force(&p, 1.0) == TURN_WARP_PACING_SAME && !p.fallen);

	/* hidden: none of the presenter's triggers ends SMOOTH VIEW (the game-side watchdog does), and none of them
	even backs off */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	assert(turn_warp_pacing_decide(&p, 5.0, 1, 0, 0, &event) == TURN_WARP_SKIP);
	assert(event == TURN_WARP_PACING_SAME);
	turn_warp_pacing_layer_lost(&p, 5.0);
	assert(!p.fallen);
	turn_warp_pacing_drawable(&p, 6.0, 1.0, 0, p.epoch);
	assert(!p.fallen);

	/* a covered window shows nothing: no streak and no backoff */
	falls_init(&p);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	for (i = 0; i < 2 * TURN_WARP_PACING_UNSHOWN; i++)
		assert(turn_warp_pacing_resolved(&p, 1.0 + i * 0.01, 0, p.epoch) == TURN_WARP_PACING_SAME);

	/* a disturbed window (fullscreen, display change) is not judged */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_disturbed(&p, 1.0);
	turn_warp_pacing_layer_lost(&p, 1.5);
	assert(!p.fallen);

	/* a run of unshown presents does not carry over a time hidden */
	falls_init(&p);
	for (i = 0; i < TURN_WARP_PACING_UNSHOWN - 1; i++)
		turn_warp_pacing_resolved(&p, 1.0 + i * 0.01, 0, p.epoch);
	turn_warp_pacing_set_visible(&p, 0, 2.0);
	turn_warp_pacing_set_visible(&p, 1, 3.0);
	turn_warp_pacing_resolved(&p, 10.0, 0, p.epoch);
	assert(!p.fallen);

	/* word that arrives after the fall is only counted */
	falls_init(&p);
	present_one(&p, 1.0);
	assert(decide_at(&p, 2.0) == TURN_WARP_SKIP && p.fallen);
	assert(turn_warp_pacing_resolved(&p, 2.1, 0, p.epoch) == TURN_WARP_PACING_SAME);
	assert(p.resolved_after == 1);
}

static void falls_cases(double hz)
{
	struct turn_warp_pacing p;
	struct stub s;
	enum turn_warp_pacing_event event;
	unsigned long asked, epoch, seed = 1;
	int i, d;

	/* 1, 2: silence ends it; then no drawable is asked for again, probes included, and nothing is given back by age */
	stub_init(&s, SILENT, hz);
	s.pacing.falls = 1;
	run(&s, 1.0);
	assert(s.pacing.fallen && s.pacing.in_flight > 0);
	asked = s.presents + s.probes;
	epoch = s.pacing.epoch;
	i = s.pacing.in_flight;
	run(&s, 10.0);
	assert(s.presents + s.probes == (int)asked && asked <= (int)TURN_WARP_PACING_UNRESOLVED_MAX);
	run(&s, 60.0);
	assert(s.pacing.in_flight == i && s.pacing.epoch == epoch && s.pacing.expired == 0);

	/* 3: late words give each place back once, and do not bring the presenter back */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_scheduled(&p, p.epoch);
	present_one(&p, 1.01);
	turn_warp_pacing_decide(&p, 1.4, 1, 1, 1, &event);
	assert(event == TURN_WARP_PACING_FELL && p.in_flight == 2);
	turn_warp_pacing_resolved(&p, 2.0, 1, p.epoch);
	assert(p.in_flight == 1 && p.fallen);
	turn_warp_pacing_resolved(&p, 2.0, 1, p.epoch);
	turn_warp_pacing_resolved(&p, 2.0, 1, p.epoch);
	assert(p.in_flight == 0 && p.fallen && decide_at(&p, 3.0) == TURN_WARP_SKIP);

	/* 4: the drawable wait */
	falls_init(&p);
	assert(turn_warp_pacing_drawable(&p, 1.0, 0.2, 1, 0) == TURN_WARP_PACING_SAME && !p.fallen);
	assert(turn_warp_pacing_drawable(&p, 1.0, 0.3, 1, 0) == TURN_WARP_PACING_FELL && p.fallen);

	/* 5: a run of unshown presents, only while the window can be seen */
	falls_init(&p);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	for (i = 0; i < 3 * TURN_WARP_PACING_UNSHOWN; i++)
		turn_warp_pacing_resolved(&p, 1.0, 0, 0);
	assert(!p.fallen);
	turn_warp_pacing_set_visible(&p, 1, 1.0);
	for (i = 0; i < TURN_WARP_PACING_UNSHOWN - 1; i++)
		turn_warp_pacing_resolved(&p, 4.0, 0, 0);
	assert(!p.fallen);
	assert(turn_warp_pacing_resolved(&p, 4.0, 0, 0) == TURN_WARP_PACING_FELL && p.fallen);
	stub_init(&s, UNSHOWN, hz);
	s.pacing.falls = 1;
	run(&s, 2.0);
	assert(s.pacing.fallen);

	/* 6: a nil drawable backs off and recovers */
	falls_init(&p);
	assert(decide_at(&p, 1.0) == TURN_WARP_PRESENT);
	assert(turn_warp_pacing_drawable(&p, 1.0, 0.0, 0, p.epoch) == TURN_WARP_PACING_BACKOFF_NONE);
	assert(!p.fallen && p.in_flight == 0);
	assert(decide_at(&p, 3.0) == TURN_WARP_PROBE);
	assert(turn_warp_pacing_drawable(&p, 3.0, 0.0, 1, p.epoch) == TURN_WARP_PACING_SAME);
	assert(turn_warp_pacing_resolved(&p, 3.01, 1, p.epoch) == TURN_WARP_PACING_RESUMED && !p.fallen);

	/* 7: paused time does not count, and the silence clock restarts at the resume */
	falls_init(&p);
	present_one(&p, 1.0);
	assert(turn_warp_pacing_pause(&p, 1.0, 0, &event) == 1);
	assert(decide_at(&p, 3.0) == TURN_WARP_SKIP && !p.fallen);
	turn_warp_pacing_resume(&p, 3.0);
	decide_at(&p, 3.2);
	assert(!p.fallen);
	/* the decide at 3.2 took a second place; both get their word */
	turn_warp_pacing_resolved(&p, 3.2, 1, p.epoch);
	turn_warp_pacing_resolved(&p, 3.2, 1, p.epoch);
	decide_at(&p, 4.0);
	assert(!p.fallen);
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_pause(&p, 1.0, 0, &event);
	turn_warp_pacing_resume(&p, 3.0);
	decide_at(&p, 3.2);
	assert(!p.fallen);
	decide_at(&p, 3.3);
	assert(p.fallen);

	/* 8: an off-main pause that waited in vain ends it; a main-thread pause backs off and ends it only if the
	silence goes on */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_pause(&p, 1.0, 0, &event);
	assert(turn_warp_pacing_layer_lost(&p, 1.1) == TURN_WARP_PACING_FELL && p.fallen);
	falls_init(&p);
	present_one(&p, 1.0);
	assert(turn_warp_pacing_pause(&p, 1.0, 1, &event) == 0);
	assert(event == TURN_WARP_PACING_BACKOFF_MAIN && !p.fallen);
	turn_warp_pacing_resume(&p, 2.0);
	decide_at(&p, 2.2);
	assert(!p.fallen);
	decide_at(&p, 2.3);
	assert(p.fallen);

	/* 9: once ended, a pause returns at once with presents still out */
	assert(p.in_flight > 0 && turn_warp_pacing_pause(&p, 3.0, 0, &event) == 0);

	/* 10: hidden with a present out while the game keeps drawing: the game-side watchdog ends it. A game that stops
	drawing too keeps SMOOTH VIEW, however long it is away */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_shown(&p, 1.0);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	assert(frames_until_fall(&p, 1.0, 11.0, hz) - 1.0 < TURN_WARP_PACING_BLANK + 2.0 / hz);
	assert(p.fallen && p.fall_cause == TURN_WARP_PACING_BLANKED);

	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	assert(turn_warp_pacing_game_frame(&p, 1.0) == TURN_WARP_PACING_SAME);
	turn_warp_pacing_set_visible(&p, 1, 31.0);
	assert(turn_warp_pacing_game_frame(&p, 31.0) == TURN_WARP_PACING_SAME);
	turn_warp_pacing_resolved(&p, 31.1, 1, p.epoch);
	decide_at(&p, 34.0);
	assert(!p.fallen);
	blank_cases(hz);
	stub_init(&s, HEALTHY, hz);
	s.pacing.falls = 1;
	run(&s, 1.0);
	turn_warp_pacing_set_visible(&s.pacing, 0, s.now);
	asked = s.presents + s.probes;
	run(&s, 30.0);
	assert(s.presents + s.probes == (int)asked && !s.pacing.fallen);
	turn_warp_pacing_set_visible(&s.pacing, 1, s.now);
	run(&s, 1.0);
	assert(s.presents + s.probes > (int)asked && !s.pacing.fallen);

	/* a window being moved or resized: neither silence nor unshown presents count until it has settled */
	falls_init(&p);
	present_one(&p, 1.0);
	turn_warp_pacing_disturbed(&p, 1.0);
	decide_at(&p, 1.0 + TURN_WARP_PACING_DISTURBED + 0.2);
	assert(!p.fallen);
	decide_at(&p, 1.0 + TURN_WARP_PACING_DISTURBED + 0.3);
	assert(p.fallen);
	falls_init(&p);
	turn_warp_pacing_disturbed(&p, 1.0);
	for (i = 0; i < 3 * TURN_WARP_PACING_UNSHOWN; i++)
		turn_warp_pacing_resolved(&p, 1.5, 0, 0);
	assert(!p.fallen);
	for (i = 0; i < TURN_WARP_PACING_UNSHOWN - 1; i++)
		turn_warp_pacing_resolved(&p, 4.0, 0, 0);
	assert(!p.fallen);

	/* 11: the display period changes under it */
	stub_init(&s, HEALTHY, 120.0);
	s.pacing.falls = 1;
	run(&s, 2.0);
	s.hz = 60.0;
	run(&s, 2.0);
	s.hz = 120.0;
	run(&s, 2.0);
	assert(!s.pacing.fallen && s.pacing.cap == TURN_WARP_PACING_CAP_FAST);

	/* 12: words d refreshes late: two places give the full rate, two thirds, half */
	for (d = 1; d <= 3; d++) {
		double want = hz * 2.0 / (d + 1), got;

		stub_init(&s, HEALTHY, hz);
		s.pacing.falls = 1;
		s.word_delay = d;
		run(&s, 2.0);
		asked = s.presents;
		run(&s, 10.0);
		got = (s.presents - asked) / 10.0;
		printf("  falls, %3.0f Hz, word %d late: %.1f/s\n", hz, d, got);
		assert(!s.pacing.fallen && fabs(got - want) < 0.03 * want);
		assert(s.max_in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX);
	}

	/* 13: never answered, and scheduled but never presented */
	for (d = 0; d < 2; d++) {
		stub_init(&s, d ? SCHEDULED_ONLY : SILENT, hz);
		s.pacing.falls = 1;
		run(&s, 10.0);
		assert(s.pacing.fallen && s.presents + s.probes <= TURN_WARP_PACING_UNRESOLVED_MAX);
	}

	/* 15: whatever happens afterwards, no drawable is asked for again */
	falls_init(&p);
	present_one(&p, 1.0);
	decide_at(&p, 2.0);
	assert(p.fallen);
	for (i = 0; i < 20000; i++) {
		double now = 2.0 + i * 0.01;

		seed = seed * 1103515245UL + 12345UL;
		switch ((seed >> 16) % 9) {
		case 0: turn_warp_pacing_resolved(&p, now, (seed >> 24) & 1, p.epoch); break;
		case 1: turn_warp_pacing_pause(&p, now, (seed >> 24) & 1, &event); break;
		case 2: turn_warp_pacing_resume(&p, now); break;
		case 3: turn_warp_pacing_set_visible(&p, (seed >> 24) & 1, now); break;
		case 4: turn_warp_pacing_disturbed(&p, now); break;
		case 5: turn_warp_pacing_set_rate(&p, (seed >> 24) & 1 ? 60.0 : 120.0); break;
		case 6: turn_warp_pacing_release(&p, now, p.epoch); break;
		case 7: turn_warp_pacing_layer_lost(&p, now); break;
		default: turn_warp_pacing_scheduled(&p, p.epoch); break;
		}
		assert(p.fallen && decide_at(&p, now) == TURN_WARP_SKIP);
	}
}
#endif

#ifdef HALO_NATIVE_MAC
/* the bounds nothing excuses, where the presenter falls. The class: whatever the window, the layer and the compositor
do, in whatever order, the presenter cannot keep sending pictures that are not shown */
static void budget_cases(double hz)
{
	struct turn_warp_pacing p;
	struct stub s;
	enum turn_warp_pacing_event event = TURN_WARP_PACING_SAME;
	unsigned long seed;
	int i, state, walk;
	double now;

	/* words in a row that say not shown end it at TURN_WARP_PACING_UNSHOWN_MOST, in every state that excuses the
	shorter run: hidden, disturbed again and again, paused, and all three at once */
	for (state = 0; state < 8; state++) {
		falls_init(&p);
		if (state & 1)
			turn_warp_pacing_set_visible(&p, 0, 1.0);
		if (state & 2)
			turn_warp_pacing_pause(&p, 1.0, 1, &event);
		for (i = 0, now = 1.0; i < TURN_WARP_PACING_UNSHOWN_MOST && !p.fallen; i++, now += 0.001) {
			if (state & 4)
				turn_warp_pacing_disturbed(&p, now);
			event = turn_warp_pacing_resolved(&p, now, 0, p.epoch);
		}
		assert(p.fallen && event == TURN_WARP_PACING_FELL);
		/* (with nothing excusing it the run of TURN_WARP_PACING_UNSHOWN ends it first) */
		if (state & 5)
			assert(i == TURN_WARP_PACING_UNSHOWN_MOST && p.fall_cause == TURN_WARP_PACING_UNCONFIRMED);
		else
			assert(i == TURN_WARP_PACING_UNSHOWN && p.fall_cause == TURN_WARP_PACING_BACKOFF_UNSHOWN);
	}

	/* one shown word starts the count again, and nothing counts where nothing falls */
	falls_init(&p);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	for (i = 0; i < TURN_WARP_PACING_UNSHOWN_MOST - 1; i++)
		turn_warp_pacing_resolved(&p, 1.0, 0, p.epoch);
	turn_warp_pacing_resolved(&p, 1.0, 1, p.epoch);
	for (i = 0; i < TURN_WARP_PACING_UNSHOWN_MOST - 1; i++)
		turn_warp_pacing_resolved(&p, 1.0, 0, p.epoch);
	assert(!p.fallen && p.unshown_hard == TURN_WARP_PACING_UNSHOWN_MOST - 1);
	backoff_init(&p);
	for (i = 0; i < 4 * TURN_WARP_PACING_UNSHOWN_MOST; i++)
		turn_warp_pacing_resolved(&p, 1.0, 0, p.epoch);
	assert(!p.fallen);

	/* a healthy minute never comes near it */
	stub_init(&s, HEALTHY, hz);
	s.pacing.falls = 1;
	run(&s, 60.0);
	assert(!s.pacing.fallen && s.pacing.unshown_hard == 0);

	/* a window disturbed at every refresh for a minute is excused TURN_WARP_PACING_DISTURBED_MOST from the first
	disturbance, no longer: a present out without word then ends the presenter by the silence rule */
	falls_init(&p);
	present_one(&p, 1.0);
	for (now = 1.0; now < 61.0 && !p.fallen; now += 1.0 / hz) {
		turn_warp_pacing_disturbed(&p, now);
		assert(p.disarm_until <= 1.0 + TURN_WARP_PACING_DISTURBED_MOST + 1e-9);
		turn_warp_pacing_decide(&p, now, 0, 0, 0, &event);
	}
	assert(p.fallen && p.fall_cause == TURN_WARP_PACING_BACKOFF_SILENT);
	assert(now - 1.0 < TURN_WARP_PACING_DISTURBED_MOST + TURN_WARP_PACING_SILENCE + 3.0 / hz);
	/* a single disturbance still excuses TURN_WARP_PACING_DISTURBED, and a later stretch gets its own allowance */
	falls_init(&p);
	turn_warp_pacing_disturbed(&p, 1.0);
	assert(fabs(p.disarm_until - (1.0 + TURN_WARP_PACING_DISTURBED)) < 1e-9);
	turn_warp_pacing_disturbed(&p, 1.0 + 2.0 * TURN_WARP_PACING_DISTURBED_MOST + 0.5);
	assert(fabs(p.disarm_until - (1.0 + 2.0 * TURN_WARP_PACING_DISTURBED_MOST + 0.5 + TURN_WARP_PACING_DISTURBED)) < 1e-9);
	/* (and inside the first stretch's shadow a disturbance adds nothing past its allowance) */
	falls_init(&p);
	turn_warp_pacing_disturbed(&p, 1.0);
	turn_warp_pacing_disturbed(&p, 1.0 + TURN_WARP_PACING_DISTURBED_MOST + 1.0);
	assert(p.disarm_until <= 1.0 + TURN_WARP_PACING_DISTURBED_MOST + 1e-9);

	/* a layer that says no after a long wait has no drawable to give: that ends it; a quick no (a layer of no size)
	only backs off, and where nothing falls a slow no backs off as before */
	falls_init(&p);
	assert(decide_at(&p, 1.0) == TURN_WARP_PRESENT);
	assert(turn_warp_pacing_drawable(&p, 2.0, 1.0, 0, p.epoch) == TURN_WARP_PACING_FELL);
	assert(p.fallen && p.in_flight == 0 && p.fall_cause == TURN_WARP_PACING_BACKOFF_WAIT);
	backoff_init(&p);
	turn_warp_pacing_decide(&p, 1.0, 1, 1, 1, &event);
	assert(turn_warp_pacing_drawable(&p, 2.0, 1.0, 0, p.epoch) == TURN_WARP_PACING_BACKOFF_NONE && !p.fallen);

	/* the layer section the presenter did not leave in time (host_turn_warp_pause): the fall, once, by the one door,
	whatever the window's state; nothing where nothing falls */
	falls_init(&p);
	present_one(&p, 0.5);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	turn_warp_pacing_disturbed(&p, 1.0);
	assert(turn_warp_pacing_gate_lost(&p, 1.0) == TURN_WARP_PACING_FELL);
	assert(p.fallen && p.fall_cause == TURN_WARP_PACING_GATE && p.in_flight == 1);
	assert(turn_warp_pacing_gate_lost(&p, 2.0) == TURN_WARP_PACING_SAME);
	assert(decide_at(&p, 3.0) == TURN_WARP_SKIP);
	backoff_init(&p);
	assert(turn_warp_pacing_gate_lost(&p, 1.0) == TURN_WARP_PACING_SAME && !p.fallen);

	/* the class test: a compositor that never shows a picture, against random runs of everything else that can
	happen to the presenter. However the events fall, presents out without word stay within
	TURN_WARP_PACING_UNRESOLVED_MAX, the drawables the presenter gets in the whole run stay within
	TURN_WARP_PACING_UNSHOWN_MOST plus those, and after the fall nothing is asked for */
	for (walk = 0; walk < 200; walk++) {
		int out = 0, got = 0;

		seed = 7919UL * (unsigned long)(walk + 1);
		falls_init(&p);
		for (i = 0, now = 1.0; i < 40000; i++, now += 0.25 / hz) {
			unsigned long roll, bit;

			seed = seed * 1103515245UL + 12345UL;
			roll = (seed >> 16) % 16;
			bit = (seed >> 24) & 1;
			switch (roll) {
			case 0: turn_warp_pacing_pause(&p, now, (int)bit, &event); break;
			case 1: case 2: turn_warp_pacing_resume(&p, now); break;
			case 3: turn_warp_pacing_set_visible(&p, (int)bit, now); break;
			case 4: turn_warp_pacing_set_visible(&p, 1, now); break;
			case 5: turn_warp_pacing_disturbed(&p, now); break;
			case 6: turn_warp_pacing_set_rate(&p, bit ? 60.0 : 120.0); break;
			case 7: turn_warp_pacing_scheduled(&p, p.epoch); break;
			case 8: case 9: case 10:
				/* the compositor's word on one present: never shown */
				if (out > 0) {
					turn_warp_pacing_resolved(&p, now, 0, p.epoch);
					out--;
				}
				break;
			default:
				/* a refresh: the presenter's order of calls. One drawable in sixteen does not come */
				if (turn_warp_pacing_decide(&p, now, 1, 1, 1, &event) != TURN_WARP_SKIP) {
					assert(!p.fallen || event == TURN_WARP_PACING_FELL);
					if (((seed >> 20) & 15) == 0)
						turn_warp_pacing_drawable(&p, now, 0.0, 0, p.epoch);
					else {
						turn_warp_pacing_drawable(&p, now, 0.0, 1, p.epoch);
						got++, out++;
					}
				}
				break;
			}
			assert(p.in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX && p.in_flight == out);
			assert(got <= TURN_WARP_PACING_UNSHOWN_MOST + TURN_WARP_PACING_UNRESOLVED_MAX);
			assert(p.expired == 0 && p.epoch == 0);
			if (p.fallen)
				assert(decide_at(&p, now) == TURN_WARP_SKIP);
		}
	}
}

/* the launch marker's rule (turn_warp_pacing_clean_stop): the next launch may start SMOOTH VIEW again only after a
run that ended with no present out without word and no fall the compositor caused */
static void marker_cases(void)
{
	static const enum turn_warp_pacing_event faults[] = { TURN_WARP_PACING_BACKOFF_SILENT, TURN_WARP_PACING_BACKOFF_WAIT,
		TURN_WARP_PACING_BACKOFF_UNSHOWN, TURN_WARP_PACING_BACKOFF_LAYER, TURN_WARP_PACING_UNCONFIRMED,
		TURN_WARP_PACING_GATE, TURN_WARP_PACING_BLANKED };
	struct turn_warp_pacing p;
	enum turn_warp_pacing_event event;
	unsigned i;

	/* a run that never started a present, and one whose presents all got their word */
	falls_init(&p);
	assert(turn_warp_pacing_clean_stop(&p));
	present_one(&p, 1.0);
	assert(!turn_warp_pacing_clean_stop(&p));
	turn_warp_pacing_resolved(&p, 1.02, 1, p.epoch);
	assert(turn_warp_pacing_clean_stop(&p));
	/* stopped for leaving with a present out that never gets its word (the window server gone): not clean, however
	long the app waits */
	present_one(&p, 2.0);
	turn_warp_pacing_pause(&p, 2.0, 1, &event);
	turn_warp_pacing_decide(&p, 2.1, 1, 1, 1, &event);
	assert(!turn_warp_pacing_clean_stop(&p));
	/* every fall a compositor fault causes leaves the marker, with nothing out as well */
	for (i = 0; i < sizeof faults / sizeof *faults; i++) {
		falls_init(&p);
		turn_warp_pacing_fall(&p, faults[i], 1.0);
		assert(p.in_flight == 0 && !turn_warp_pacing_clean_stop(&p));
	}
	/* the silence fall as it really happens */
	falls_init(&p);
	present_one(&p, 1.0);
	assert(decide_at(&p, 2.0) == TURN_WARP_SKIP && p.fallen);
	turn_warp_pacing_resolved(&p, 2.1, 1, p.epoch);
	assert(p.in_flight == 0 && !turn_warp_pacing_clean_stop(&p));
	/* the supervised test's fall, and the watchdog's under a window that was not visible, are no fault */
	falls_init(&p);
	assert(turn_warp_pacing_force(&p, 1.0) == TURN_WARP_PACING_FELL && turn_warp_pacing_clean_stop(&p));
	falls_init(&p);
	turn_warp_pacing_set_visible(&p, 0, 1.0);
	assert(frames_until_fall(&p, 1.0, 9.0, 60.0) < 9.0 && p.fall_cause == TURN_WARP_PACING_BLANKED);
	turn_warp_pacing_set_visible(&p, 1, 10.0);
	assert(p.fall_hidden && turn_warp_pacing_clean_stop(&p));
}
#endif

int main(void)
{
	/* handler lateness: one refresh after asking is on time, give or take half a refresh */
	assert(turn_warp_pacing_late_refreshes(0.4 / 120.0, 1.0 / 120.0) == 0);
	assert(turn_warp_pacing_late_refreshes(1.0 / 120.0, 1.0 / 120.0) == 0);
	assert(turn_warp_pacing_late_refreshes(2.0 / 120.0, 1.0 / 120.0) == 1);
	assert(turn_warp_pacing_late_refreshes(5.2 / 120.0, 1.0 / 120.0) == 4);
	assert(turn_warp_pacing_late_refreshes(2.0 / 60.0, 0.0) == 1);
	struct stub s;

	/* the system link waits for the presents in flight, and not forever */
	struct turn_warp_pacing draining;
	turn_warp_pacing_init(&draining);
	assert(turn_warp_pacing_drained(&draining, 1.0, 1.0));
	draining.in_flight = 1;
	assert(!turn_warp_pacing_drained(&draining, 1.0, 1.0 + 0.9 * TURN_WARP_PACING_DRAIN_WAIT));
	assert(turn_warp_pacing_drained(&draining, 1.0, 1.0 + TURN_WARP_PACING_DRAIN_WAIT));

	/* only the Mac build ends the presenter */
	struct turn_warp_pacing initial;
	turn_warp_pacing_init(&initial);
#ifdef HALO_NATIVE_MAC
	assert(initial.falls == 1);
#else
	assert(initial.falls == 0);
#endif

	/* healthy: a present at every refresh with a new frame, never more than the cap out */
	stub_init(&s, HEALTHY, SLOW_HZ);
	run(&s, 10.0);
	assert(s.backoff_refresh < 0);
	assert(s.normal_presents >= (int)(10.0 * SLOW_HZ) - 2);
	assert(s.max_in_flight <= TURN_WARP_PACING_CAP);

	/* nothing changed (no new frame, no look input): menus, loads and pauses leave the layer idle */
	stub_init(&s, HEALTHY, SLOW_HZ);
	run(&s, 1.0);
	s.fresh = 0;
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents == 0);
	s.input = 1;
	run(&s, 1.0);
	assert(s.presents >= (int)SLOW_HZ - 2);

	/* walking at a 30 Hz tick: the prediction moves the view between frames, so every refresh presents */
	stub_init(&s, HEALTHY, SLOW_HZ);
	s.ticking = 1;
	s.path.known = 1;
	s.path.most = 2.0;
	s.path.position[0] = 0.1;
	run(&s, 1.0);
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents >= (int)(5.0 * SLOW_HZ) - 2);
	printf("walking: %d presents in 5 s\n", s.presents);

	/* standing still while the game ticks: only the new frames present */
	s.path.previous[0] = s.path.position[0];
	run(&s, 1.0);
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents <= (int)(5.0 / TURN_WARP_TICK) + 2 && s.presents >= (int)(5.0 / TURN_WARP_TICK) - 2);
	printf("standing: %d presents in 5 s\n", s.presents);

	/* the ticks stop mid-stride: the prediction carries on for its ticks, then the layer goes idle */
	s.path.previous[0] = 0.0;
	run(&s, 1.0);
	s.ticking = 0;
	s.fresh = 0;
	s.path.time = s.now;
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents >= (int)(2.0 * TURN_WARP_TICK * SLOW_HZ) - 1 &&
		s.presents <= (int)(2.0 * TURN_WARP_TICK * SLOW_HZ) + 1);
	printf("ticks stop while moving: %d presents, then idle\n", s.presents);

	fault_runs(SLOW_HZ);
	fault_runs(FAST_HZ);

	/* a pending layer change: nothing is asked for while paused; in flight drains to 0 as answers come */
	stub_init(&s, HEALTHY, SLOW_HZ);
	run(&s, 1.0);
	{
		enum turn_warp_pacing_event event;

		assert(turn_warp_pacing_pause(&s.pacing, s.now, 0, &event) == (s.pacing.in_flight > 0));
	}
	s.presents = 0;
	run(&s, 3.0 / SLOW_HZ);
	assert(s.pacing.in_flight == 0);
	run(&s, 1.0);
	assert(s.presents == 0);
	turn_warp_pacing_resume(&s.pacing, s.now);
	run(&s, 2.0 / SLOW_HZ);
	assert(s.presents > 0);

	/* a pause from the main thread never waits, since the presents' handlers may need the main thread to run:
	   with presents out it backs off instead; with none out there is nothing to wait for */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;

		backoff_init(&p);
		p.count_due = 1; /* the iOS path: the cases below that are not the Mac path model it */
		p.free_at_schedule = 0;
		turn_warp_pacing_decide(&p, 1.0, 1, 0, 0, &event);
		turn_warp_pacing_drawable(&p, 1.0, 0.0, 1, p.epoch);
		assert(p.in_flight == 1);
		assert(turn_warp_pacing_pause(&p, 1.0, 0, &event) == 1 && event == TURN_WARP_PACING_SAME && !p.backoff);
		turn_warp_pacing_resume(&p, 1.0);
		p.last_probe = 0.9; /* a probe went out recently */
		assert(turn_warp_pacing_pause(&p, 1.0, 1, &event) == 0);
		assert(event == TURN_WARP_PACING_BACKOFF_MAIN && p.backoff && p.paused == 1);
		turn_warp_pacing_resume(&p, 1.0);
		assert(p.paused == 0);
		/* the backoff costs a refresh, not a second: the next refresh probes and a shown probe ends it */
		assert(turn_warp_pacing_decide(&p, 1.0 + 1.0 / SLOW_HZ, 0, 0, 0, &event) == TURN_WARP_PROBE);
		turn_warp_pacing_drawable(&p, 1.0 + 1.0 / SLOW_HZ, 0.0, 1, p.epoch);
		assert(turn_warp_pacing_resolved(&p, 1.1, 0, p.epoch) == TURN_WARP_PACING_SAME && p.backoff);
		assert(turn_warp_pacing_resolved(&p, 1.1, 1, p.epoch) == TURN_WARP_PACING_RESUMED && !p.backoff);
		assert(p.in_flight == 0);
		assert(turn_warp_pacing_pause(&p, 1.2, 1, &event) == 0 && event == TURN_WARP_PACING_SAME);
		turn_warp_pacing_resume(&p, 1.2);
		printf("main-thread pause: no wait, backoff with presents out\n");
	}

	/* backoff time for the window's log line */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;
		double seconds;

		backoff_init(&p);
		p.count_due = 1; /* the iOS path: the cases below that are not the Mac path model it */
		p.free_at_schedule = 0;
		assert(turn_warp_pacing_take_backoff(&p, 1.0) == 0.0);
		turn_warp_pacing_decide(&p, 1.0, 1, 0, 0, &event);
		assert(turn_warp_pacing_drawable(&p, 1.0, 0.0, 0, p.epoch) == TURN_WARP_PACING_BACKOFF_NONE);
		seconds = turn_warp_pacing_take_backoff(&p, 3.0);
		assert(seconds > 1.99 && seconds < 2.01);
		turn_warp_pacing_decide(&p, 3.5, 1, 0, 0, &event);
		turn_warp_pacing_drawable(&p, 3.5, 0.0, 1, p.epoch);
		assert(turn_warp_pacing_resolved(&p, 4.0, 1, p.epoch) == TURN_WARP_PACING_RESUMED);
		seconds = turn_warp_pacing_take_backoff(&p, 5.0);
		assert(seconds > 0.99 && seconds < 1.01);
		assert(turn_warp_pacing_take_backoff(&p, 6.0) == 0.0);
	}

	/* a word that comes after its place was given back does not free a newer place, though a shown one still ends
	   the backoff */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;
		unsigned long old;

		backoff_init(&p);
		p.count_due = 1; /* the iOS path: the cases below that are not the Mac path model it */
		p.free_at_schedule = 0;
		assert(turn_warp_pacing_decide(&p, 1.0, 1, 0, 0, &event) == TURN_WARP_PRESENT);
		old = p.epoch;
		turn_warp_pacing_drawable(&p, 1.0, 0.0, 1, old);
		turn_warp_pacing_decide(&p, 1.0 + TURN_WARP_PACING_STUCK + 0.1, 1, 0, 0, &event);
		assert(event == TURN_WARP_PACING_EXPIRED && p.expired == 1 && p.epoch != old && p.backoff);
		assert(p.in_flight == 1); /* the give-back, then the probe that refresh sent */
		turn_warp_pacing_drawable(&p, 4.1, 0.0, 1, p.epoch);
		assert(turn_warp_pacing_resolved(&p, 4.2, 0, old) == TURN_WARP_PACING_SAME && p.in_flight == 1);
		assert(turn_warp_pacing_resolved(&p, 4.2, 1, old) == TURN_WARP_PACING_RESUMED && p.in_flight == 1);
		assert(turn_warp_pacing_resolved(&p, 4.3, 1, p.epoch) == TURN_WARP_PACING_SAME && p.in_flight == 0);
		printf("late word after a give-back: newer place kept\n");
	}
	/* the cap follows the link: TURN_WARP_PACING_CAP at 60 Hz (which measures a little either side),
	   TURN_WARP_PACING_CAP_FAST above TURN_WARP_PACING_CAP_RATE_FAST, and between the two thresholds the cap in use is
	   kept, so a link measured near one of them does not flip it at every refresh */
	{
		struct turn_warp_pacing p;
		const int caps[2] = { TURN_WARP_PACING_CAP, TURN_WARP_PACING_CAP_FAST };

		for (int i = 0; i < 2; i++) {
			assert(turn_warp_pacing_cap_for_rate(59.94, caps[i]) == TURN_WARP_PACING_CAP);
			assert(turn_warp_pacing_cap_for_rate(60.0, caps[i]) == TURN_WARP_PACING_CAP);
			assert(turn_warp_pacing_cap_for_rate(60.9, caps[i]) == TURN_WARP_PACING_CAP);
			assert(turn_warp_pacing_cap_for_rate(TURN_WARP_PACING_CAP_RATE_SLOW, caps[i]) == TURN_WARP_PACING_CAP);
			assert(turn_warp_pacing_cap_for_rate(66.0, caps[i]) == caps[i]);
			assert(turn_warp_pacing_cap_for_rate(68.0, caps[i]) == caps[i]);
			assert(turn_warp_pacing_cap_for_rate(TURN_WARP_PACING_CAP_RATE_FAST, caps[i]) == caps[i]);
			assert(turn_warp_pacing_cap_for_rate(70.1, caps[i]) == TURN_WARP_PACING_CAP_FAST);
			assert(turn_warp_pacing_cap_for_rate(90.0, caps[i]) == TURN_WARP_PACING_CAP_FAST);
			assert(turn_warp_pacing_cap_for_rate(120.0, caps[i]) == TURN_WARP_PACING_CAP_FAST);
		}
		backoff_init(&p);
		p.count_due = 1; /* the iOS path: the cases below that are not the Mac path model it */
		p.free_at_schedule = 0;
		assert(p.cap == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_set_rate(&p, 60.0) == 0);
		assert(turn_warp_pacing_set_rate(&p, 120.0) == (TURN_WARP_PACING_CAP_FAST != TURN_WARP_PACING_CAP) &&
			p.cap == TURN_WARP_PACING_CAP_FAST);
		assert(turn_warp_pacing_set_rate(&p, 119.88) == 0 && p.cap == TURN_WARP_PACING_CAP_FAST);
		assert(turn_warp_pacing_set_rate(&p, 68.0) == 0 && p.cap == TURN_WARP_PACING_CAP_FAST);
		assert(turn_warp_pacing_set_rate(&p, 60.0) == (TURN_WARP_PACING_CAP_FAST != TURN_WARP_PACING_CAP) &&
			p.cap == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_set_rate(&p, 68.0) == 0 && p.cap == TURN_WARP_PACING_CAP);
		printf("cap: %d at 60 Hz, %d at 120 Hz, kept between %.0f and %.0f Hz\n", TURN_WARP_PACING_CAP,
			TURN_WARP_PACING_CAP_FAST, TURN_WARP_PACING_CAP_RATE_SLOW, TURN_WARP_PACING_CAP_RATE_FAST);
	}

	/* at the cap: outside backoff nothing goes; in backoff one probe may (cap + 1 out), then nothing until a place
	   comes back, and never two probes within TURN_WARP_PACING_PROBE */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;
		double t;

		for (int hz = 60; hz <= 120; hz += 60) {
			int cap = turn_warp_pacing_cap_for_rate(hz, TURN_WARP_PACING_CAP), i;

			backoff_init(&p);
			p.count_due = 1; /* the iOS path: the cases below that are not the Mac path model it */
		p.free_at_schedule = 0;
			turn_warp_pacing_set_rate(&p, hz);
			t = 10.0;
			/* the cap's presents go within a refresh, so none is due to show yet when the next decision comes */
			for (i = 0; i < cap; i++, t += 0.001) {
				assert(turn_warp_pacing_decide(&p, t, 1, 0, 0, &event) == TURN_WARP_PRESENT);
				turn_warp_pacing_drawable(&p, t, 0.0, 1, p.epoch);
			}
			assert(p.in_flight == cap);
			assert(turn_warp_pacing_decide(&p, t, 1, 1, 1, &event) == TURN_WARP_SKIP && !p.backoff);
			t = 10.0 + TURN_WARP_PACING_SILENCE + 0.01;
			assert(turn_warp_pacing_decide(&p, t, 1, 0, 0, &event) == TURN_WARP_PROBE);
			assert(event == TURN_WARP_PACING_BACKOFF_SILENT && p.in_flight == cap + 1);
			turn_warp_pacing_drawable(&p, t, 0.0, 1, p.epoch);
			assert(turn_warp_pacing_decide(&p, t + TURN_WARP_PACING_PROBE + 0.01, 1, 1, 1, &event) == TURN_WARP_SKIP);
			assert(p.in_flight == cap + 1);
			/* the oldest is reported not shown: back at the cap, the next probe waits out its second */
			assert(turn_warp_pacing_resolved(&p, t + 0.02, 0, p.epoch) == TURN_WARP_PACING_SAME && p.in_flight == cap);
			assert(turn_warp_pacing_decide(&p, t + 0.5, 1, 1, 1, &event) == TURN_WARP_SKIP);
			assert(turn_warp_pacing_decide(&p, t + TURN_WARP_PACING_PROBE + 0.001, 1, 1, 1, &event) == TURN_WARP_PROBE);
			assert(p.in_flight == cap + 1);
		}
		printf("probe at the cap: one more out, in backoff only\n");
	}

	/* iOS holds presents without word until a later present displaces them: the pair seen at 120 presents a second
	   with cap 2 (the Dec 12 trial), and the single one seen with TURN_WARP_PACING_CAP_FAST. The probe at the cap is
	   that later present, so they are reported within the silence, not after TURN_WARP_PACING_STUCK. */
	{
		const int caps[2] = { TURN_WARP_PACING_CAP, TURN_WARP_PACING_CAP_FAST };

		for (int i = 0; i < 2; i++) {
			int cap = caps[i], start;
			double period;

			stub_init(&s, HELD, cap == TURN_WARP_PACING_CAP_FAST ? FAST_HZ : SLOW_HZ);
			period = 1.0 / s.hz;
			run(&s, 2.0);
			assert(s.backoff_refresh < 0 && s.pacing.cap == cap);
			start = s.refresh;
			s.hold = cap;
			if (cap >= 2 && !s.pacing.free_at_schedule) { /* freed at schedule, a held pair is at the bound and
				backs off like a held single */
				/* the held pair stops counting against the cap at its show time, so the next present goes as
				   usual and displaces it: no backoff, no gap of more than one refresh */
				s.normal_presents = 0;
				run(&s, 4.0);
				assert(s.backoff_refresh < 0 && s.probes == 0);
				assert(s.normal_presents >= (int)(4.0 * s.hz) - 4);
				assert(s.pacing.expired == 0 && s.max_in_flight <= cap + 1);
				printf("cap %d, %d held: displaced by the next present, %d presents in 4 s, no backoff\n", cap, cap,
					s.normal_presents);
				continue;
			}
			run(&s, 4.0);
			assert(s.backoff_refresh >= start);
			assert((s.backoff_refresh - start) * period <= TURN_WARP_PACING_SILENCE + 2.0 * period);
			assert(s.resumed_refresh > s.backoff_refresh);
			/* on the Mac a held pair is the whole bound, so no present can displace it: only the age give-back resumes */
			int stuck = s.pacing.free_at_schedule && cap >= TURN_WARP_PACING_UNRESOLVED_MAX;
			if (stuck) {
				assert((s.resumed_refresh - start) * period >= TURN_WARP_PACING_STUCK);
				assert((s.resumed_refresh - start) * period <= TURN_WARP_PACING_STUCK + 4.0 * period);
				assert(s.pacing.expired == 1);
			} else {
				assert((s.resumed_refresh - start) * period <= TURN_WARP_PACING_SILENCE + 4.0 * period);
				assert(s.pacing.expired == 0);
			}
			assert(s.max_in_flight <= cap + 1);
			assert(!s.pacing.backoff);
			printf("cap %d, %d held: backoff after %.3f s, resumed after %.3f s, %s\n", cap, cap,
				(s.backoff_refresh - start) * period, (s.resumed_refresh - start) * period,
				stuck ? "by give-back" : "no give-back");
		}
	}

	/* the cap falls from TURN_WARP_PACING_CAP to TURN_WARP_PACING_CAP_FAST (the link goes from 60 to 120 Hz) with
	   two presents held: more are out than the new cap allows, and without the old cap's probe they would wait for the
	   stuck give-back (on the Mac both caps are 2, so the case does not arise) */
	if (TURN_WARP_PACING_CAP_FAST < TURN_WARP_PACING_CAP) {
		int start;

		stub_init(&s, HELD, SLOW_HZ);
		run(&s, 2.0);
		assert(s.pacing.cap == TURN_WARP_PACING_CAP);
		s.hold = TURN_WARP_PACING_CAP;
		while (s.pacing.in_flight < TURN_WARP_PACING_CAP || s.hold > 0)
			refresh(&s);
		s.hz = FAST_HZ;
		start = s.refresh;
		run(&s, 5.0);
		/* the probe goes as it would under the old cap and reports the held pair within the silence */
		assert(s.pacing.cap == TURN_WARP_PACING_CAP_FAST && s.pacing.cap_out == 0);
		assert(s.backoff_refresh >= start);
		assert(s.resumed_refresh > s.backoff_refresh);
		assert((s.resumed_refresh - start) / FAST_HZ <= TURN_WARP_PACING_SILENCE + 4.0 / FAST_HZ);
		assert(s.pacing.expired == 0);
		assert(s.max_in_flight <= TURN_WARP_PACING_CAP + 1);
		assert(!s.pacing.backoff);
		printf("cap %d to %d, %d held: backoff after %.3f s, resumed after %.3f s, %lu give-backs\n",
			TURN_WARP_PACING_CAP, TURN_WARP_PACING_CAP_FAST, TURN_WARP_PACING_CAP, (s.backoff_refresh - start) / FAST_HZ,
			(s.resumed_refresh - start) / FAST_HZ, s.pacing.expired);
	}

	/* a fault that starts right after that cap fall: the probe under the old cap adds no more than one over it, probes
	   stay at most one a second, and when nothing answers the give-back clears the old cap with the places */
	{
		const enum fault faults[2] = { UNSHOWN, SILENT };
		int f;

		for (f = 0; f < 2; f++) {
			stub_init(&s, HELD, SLOW_HZ);
			run(&s, 2.0);
			s.hold = TURN_WARP_PACING_CAP;
			while (s.pacing.in_flight < TURN_WARP_PACING_CAP || s.hold > 0)
				refresh(&s);
			s.hz = FAST_HZ;
			s.fault = faults[f];
			s.shown_rule = never_shown;
			s.max_queued = 0;
			run(&s, 40.0);
			assert(s.pacing.cap == TURN_WARP_PACING_CAP_FAST);
			assert(s.pacing.backoff);
			/* freed at schedule, the held places stay unresolved beside the unscheduled ones: the queue keeps the
			   cap bound and the unresolved guard bounds the rest */
			assert(s.pacing.free_at_schedule ? s.max_queued <= TURN_WARP_PACING_CAP + 1 &&
				s.max_in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX : s.max_in_flight <= TURN_WARP_PACING_CAP + 1);
			assert(s.min_probe_gap >= TURN_WARP_PACING_PROBE - 1e-9);
			assert(s.probes <= 41);
			if (faults[f] == SILENT) {
				assert(s.pacing.expired >= 10);
				assert(s.in_flight_drops == 0);
			}
			assert(s.pacing.in_flight > s.pacing.cap || s.pacing.cap_out == 0);
			printf("cap %d to %d, %d held, then %s: %d probes in 40 s, %lu give-backs, most out %d\n",
				TURN_WARP_PACING_CAP, TURN_WARP_PACING_CAP_FAST, TURN_WARP_PACING_CAP,
				faults[f] == SILENT ? "never answered" : "not shown", s.probes, s.pacing.expired, s.max_in_flight);
		}
	}

	/* the presents a second follow the delay before word: with word handled L + 1 refreshes after a present, cap 1
	   sends one present per L + 1 refreshes, so refresh / (L + 1). The Dec 12 trial measured about 40 a second at
	   120 Hz with TURN_WARP_PACING_CAP_FAST, which is L = 2. A cap of 2 counts a present only until its show time and
	   allows cap + 1 out, so late word costs nothing until L + 1 passes cap + 1: at 60 Hz with word two refreshes late
	   (the iPad Air 4 on Dec 13, 40 a second before this rule) every refresh still gets its present */
	{
		const double rates[2] = { FAST_HZ, SLOW_HZ };

		for (int i = 0; i < 2; i++)
			for (int delay = 1; delay <= 3; delay++) {
				int cap, expect;

				stub_init(&s, HEALTHY, rates[i]);
				s.word_delay = delay;
				run(&s, 1.0);
				cap = s.pacing.cap;
				assert(cap == turn_warp_pacing_cap_for_rate(rates[i], TURN_WARP_PACING_CAP));
				s.normal_presents = 0;
				s.max_in_flight = 0;
				s.max_queued = 0;
				run(&s, 10.0);
				if (s.pacing.free_at_schedule) /* a place frees at schedule: only the bound on unresolved presents costs any */
					expect = (int)(10.0 * rates[i] * (TURN_WARP_PACING_UNRESOLVED_MAX < delay + 1 ?
						(double)TURN_WARP_PACING_UNRESOLVED_MAX / (delay + 1) : 1.0) + 0.5);
				else if (cap >= 2)
					expect = (int)(10.0 * rates[i] * (cap + 1 < delay + 1 ? (double)(cap + 1) / (delay + 1) : 1.0) + 0.5);
				else
					expect = (int)(10.0 * rates[i] / (delay + 1) + 0.5);
				assert(s.backoff_refresh < 0);
				assert(s.normal_presents >= expect - 2 && s.normal_presents <= expect + 2);
				assert(s.probes == 0);
				assert(s.pacing.free_at_schedule ? s.max_queued <= cap + 1 &&
					s.max_in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX : s.max_in_flight <= (cap >= 2 ? cap + 1 : cap));
				printf("%.0f Hz, cap %d, word after %d refreshes: %.1f presents a second\n", rates[i], cap, delay + 1,
					s.normal_presents / 10.0);
			}
	}

	/* the Mac path (HALO_NATIVE_MAC: cap 2 at every rate, places freed at schedule; elsewhere due counting): outside a
	   backoff probe no more than cap + 1 = 3 drawables are ever out unscheduled (out, without the schedule rule), every
	   refresh gets its present with the schedule rule however late word comes, and the fault runs still back off */
	{
		const double rates[2] = { FAST_HZ, SLOW_HZ };

		for (int i = 0; i < 2; i++)
			for (int delay = 0; delay <= 3; delay++) {
				const int cap = 2;

				stub_init(&s, HEALTHY, rates[i]);
				s.fixed_cap = cap;
				s.word_delay = delay;
				run(&s, 11.0);
				assert(s.backoff_refresh < 0 && s.probes == 0);
				assert(s.pacing.free_at_schedule ? s.max_queued <= cap + 1 &&
					s.max_in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX : s.max_in_flight <= cap + 1);
				int bound = s.pacing.free_at_schedule ? TURN_WARP_PACING_UNRESOLVED_MAX : cap + 1;
				assert(s.normal_presents >= (int)(11.0 * rates[i] *
					(delay + 1 <= bound ? 1.0 : (double)bound / (delay + 1))) - 4);
				printf("Mac path: %.0f Hz, cap %d, word after %d refreshes: at most %d out, %.1f presents a second\n",
					rates[i], cap, delay + 1, s.max_in_flight, s.normal_presents / 11.0);
			}
		for (int f = 0; f < 2; f++) {
			stub_init(&s, f == 0 ? UNSHOWN : CRASH, FAST_HZ);
			s.fixed_cap = 2;
			run(&s, 40.0);
			assert(s.backoff_refresh >= 0);
			assert(s.max_in_flight <= s.pacing.cap + 1); /* the one backoff probe, as on every path */
			assert(s.normal_presents <= TURN_WARP_PACING_UNSHOWN + s.pacing.cap);
		}
	}

	/* the Mac at 120 Hz as it ran before due counting: cap 1 held from decide until the presented handler, a game
	   frame every 4 refreshes, the stick held. With the handler 3 refreshes late the place frees about once per game
	   frame and the fresh frame takes it, so the view re-aims about 30 times a second instead of 120 */
	for (int delay = 1; delay <= 3; delay++) {
		double rate;

		stub_init(&s, HEALTHY, FAST_HZ);
		s.pacing.count_due = 0;
		s.pacing.free_at_schedule = 0;
		s.fixed_cap = 1;
		s.word_delay = delay;
		s.ticking = 1;
		s.input = 1;
		s.path.known = 1;
		s.path.most = 2.0;
		s.path.position[0] = 0.1;
		run(&s, 1.0);
		s.presents = 0;
		s.max_in_flight = 0;
		run(&s, 10.0);
		rate = s.presents / 10.0;
		assert(s.pacing.cap == 1 && s.max_in_flight <= 1);
		assert(rate >= FAST_HZ / (delay + 1) - 3.0 && rate <= FAST_HZ / (delay + 1) + 3.0);
		printf("Mac 120 Hz, cap 1, no due counting, handler %d refreshes late: %.1f presents a second, at most %d out\n",
			delay, rate, s.max_in_flight);
	}

	/* the same Mac at 120 Hz at cap 2, two ways of freeing a place. By due time (by_schedule 0) a place frees at its
	   show time, which keeps every refresh only while the handler is at most 2 refreshes late: 3 late gives 90 a
	   second. At schedule (by_schedule 1, the Mac's design) a place frees once its command buffer is scheduled, so
	   every refresh gets a present up to 3 refreshes late, with at most 3 places taken and unscheduled and at most
	   TURN_WARP_PACING_UNRESOLVED_MAX drawables out */
	for (int by_schedule = 0; by_schedule <= 1; by_schedule++)
	for (int delay = 1; delay <= 3; delay++) {
		double rate;

		stub_init(&s, HEALTHY, FAST_HZ);
		s.pacing.count_due = 1;
		s.pacing.free_at_schedule = by_schedule;
		s.fixed_cap = 2;
		s.word_delay = delay;
		s.ticking = 1;
		s.input = 1;
		s.path.known = 1;
		s.path.most = 2.0;
		s.path.position[0] = 0.1;
		run(&s, 1.0);
		s.presents = 0;
		s.max_in_flight = 0;
		s.max_queued = 0;
		run(&s, 10.0);
		rate = s.presents / 10.0;
		assert(s.pacing.cap == 2);
		assert(by_schedule ? s.max_queued <= 3 && s.max_in_flight <= TURN_WARP_PACING_UNRESOLVED_MAX
			: s.max_in_flight <= 3);
		assert(s.backoff_refresh < 0 && s.probes == 0);
		/* freed at schedule, the two unresolved presents allowed cover handlers 1 refresh late, not 2 or 3 */
		assert(rate >= (by_schedule ? (delay < 2 ? 100.0 : delay == 2 ? 75.0 : 55.0) : delay < 3 ? 100.0 : 85.0));
		printf("Mac 120 Hz, cap 2, freed %s, handler %d refreshes late: %.1f presents a second, at most %d out, "
			"%d unscheduled\n", by_schedule ? "at schedule" : "by due time", delay, rate, s.max_in_flight,
			s.max_queued);
	}
#ifdef HALO_NATIVE_MAC
	{
		struct turn_warp_pacing p;

		backoff_init(&p);
		assert(p.count_due == 1 && p.free_at_schedule == 1);
		assert(TURN_WARP_PACING_CAP_FAST == 2);
	}
#else
	{
		struct turn_warp_pacing p;

		backoff_init(&p);
		assert(p.count_due == 1 && p.free_at_schedule == 0);
	}
#endif
	no_latch_cases();
#ifdef HALO_NATIVE_MAC
	guard_cases();
	falls_cases(60.0);
	falls_cases(120.0);
	budget_cases(60.0);
	budget_cases(120.0);
	marker_cases();
#endif
	printf("turn_warp_pacing_probe: ok\n");
	return 0;
}
