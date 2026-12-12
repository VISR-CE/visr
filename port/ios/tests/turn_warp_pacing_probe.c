/* the re-aim presenter's pacing (turn_warp_pacing.h) against a stub layer with the faults a compositor can show it:
   presents reported not shown, presents that never get word (given back after TURN_WARP_PACING_STUCK), presents held
   without word until a later present displaces them, and a drawable that takes a second and then does not come. The
   fault runs repeat at both caps: the link's rate set as at 60 Hz (TURN_WARP_PACING_CAP) and at 120 Hz (1).
   The stub runs the presenter's order of calls (host_turn_warp.m's present): decide, ask the layer for a drawable,
   present it, and resolve it when the stub's compositor answers, one refresh later or never */
#include "turn_warp.h"
#include "turn_warp_pacing.h"
#include <assert.h>
#include <stdio.h>

#define RATE 120.0
#define PERIOD (1.0 / RATE)

enum fault { HEALTHY, UNSHOWN, SILENT, SLOW_NONE, CRASH, HELD };

struct stub {
	struct turn_warp_pacing pacing;
	enum fault fault;
	double hz; /* the link rate given to turn_warp_pacing_set_rate at each refresh, as host_turn_warp.m does */
	int hold; /* HELD: the next this many presents get no word until a later present displaces them */
	double now;
	int refresh;
	double answer_at[64]; /* the compositor's pending answers, in order */
	unsigned long answer_epoch[64]; /* the epoch each answered place was taken in */
	int answer_held[64]; /* held without word: answered not shown once a later present is made */
	int answers;
	int presents, normal_presents, probes, max_in_flight, slow_waits;
	int last_in_flight, in_flight_drops; /* drops other than the stuck give-back */
	int last_expired;
	double last_probe, min_probe_gap;
	int backoff_refresh, last_normal_refresh, resumed_refresh, first_normal_after_resume;
	int fresh, input;
	struct turn_warp_path path; /* the player's predicted motion (host_turn_warp.m's path) */
	int ticking; /* the game ticks at 30 Hz: a new frame every fourth refresh, and the path restarts from it */
	int (*shown_rule)(struct stub *);
};

static int never_shown(struct stub *s) { (void)s; return 0; }
static int always_shown(struct stub *s) { (void)s; return 1; }

static void stub_init(struct stub *s, enum fault fault, double hz)
{
	struct stub zero = { 0 };

	*s = zero;
	turn_warp_pacing_init(&s->pacing);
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
	double waited = 0.0;
	unsigned long epoch;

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
		s->fresh = s->refresh % 4 == 0;
		if (s->fresh)
			s->path.time = s->now;
	}
	turn_warp_pacing_set_rate(&s->pacing, s->hz);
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
			if (s->fault != SILENT) {
				int held = s->fault == HELD && s->hold > 0;

				if (held)
					s->hold--;
				else /* a later present displaces the held ones: their word comes with its own */
					for (i = 0; i < s->answers; i++)
						if (s->answer_held[i])
							s->answer_at[i] = s->now + PERIOD;
				s->answer_epoch[s->answers] = epoch;
				s->answer_held[s->answers] = held;
				s->answer_at[s->answers++] = held ? 1.0e9 : s->now + PERIOD;
			}
		}
	}
	if (s->pacing.in_flight > s->max_in_flight)
		s->max_in_flight = s->pacing.in_flight;
	/* exact count: it falls only by answers, given-back drawables and the stuck give-back */
	if (s->pacing.in_flight < s->last_in_flight && s->fault == SILENT && s->pacing.expired == (unsigned)s->last_expired)
		s->in_flight_drops++;
	s->last_in_flight = s->pacing.in_flight;
	s->last_expired = (int)s->pacing.expired;
	assert(s->answers <= s->pacing.cap + 1);
	s->refresh++;
	s->now += PERIOD;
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
	int cap = turn_warp_pacing_cap_for_rate(hz);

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

	/* handlers never fire: the cap holds, backoff within the silence, the places come back after
	   TURN_WARP_PACING_STUCK and probes go on at most once a second (without the give-back they stopped for good) */
	stub_init(&s, SILENT, hz);
	run(&s, 40.0);
	assert(s.max_in_flight == cap + 1);
	assert(s.in_flight_drops == 0);
	assert(s.pacing.backoff);
	assert(s.backoff_refresh >= 0 && s.backoff_refresh <= (int)(TURN_WARP_PACING_SILENCE * RATE) + 2);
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

int main(void)
{
	struct stub s;

	/* healthy: a present at every refresh with a new frame, never more than the cap out */
	stub_init(&s, HEALTHY, 60.0);
	run(&s, 10.0);
	assert(s.backoff_refresh < 0);
	assert(s.normal_presents >= (int)(10.0 * RATE) - 2);
	assert(s.max_in_flight <= TURN_WARP_PACING_CAP);

	/* nothing changed (no new frame, no look input): menus, loads and pauses leave the layer idle */
	stub_init(&s, HEALTHY, 60.0);
	run(&s, 1.0);
	s.fresh = 0;
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents == 0);
	s.input = 1;
	run(&s, 1.0);
	assert(s.presents >= (int)RATE - 2);

	/* walking at a 30 Hz tick: the prediction moves the view between frames, so every refresh presents */
	stub_init(&s, HEALTHY, 60.0);
	s.ticking = 1;
	s.path.known = 1;
	s.path.most = 2.0;
	s.path.position[0] = 0.1;
	run(&s, 1.0);
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents >= (int)(5.0 * RATE) - 2);
	printf("walking: %d presents in 5 s\n", s.presents);

	/* standing still while the game ticks: only the new frames present */
	s.path.previous[0] = s.path.position[0];
	run(&s, 1.0);
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents <= (int)(5.0 * RATE / 4.0) + 2 && s.presents >= (int)(5.0 * RATE / 4.0) - 2);
	printf("standing: %d presents in 5 s\n", s.presents);

	/* the ticks stop mid-stride: the prediction carries on for its ticks, then the layer goes idle */
	s.path.previous[0] = 0.0;
	run(&s, 1.0);
	s.ticking = 0;
	s.fresh = 0;
	s.path.time = s.now;
	s.presents = 0;
	run(&s, 5.0);
	assert(s.presents >= (int)(2.0 * TURN_WARP_TICK * RATE) - 1 && s.presents <= (int)(2.0 * TURN_WARP_TICK * RATE) + 1);
	printf("ticks stop while moving: %d presents, then idle\n", s.presents);

	fault_runs(60.0);
	fault_runs(RATE);

	/* a pending layer change: nothing is asked for while paused; in flight drains to 0 as answers come */
	stub_init(&s, HEALTHY, 60.0);
	run(&s, 1.0);
	{
		enum turn_warp_pacing_event event;

		assert(turn_warp_pacing_pause(&s.pacing, s.now, 0, &event) == (s.pacing.in_flight > 0));
	}
	s.presents = 0;
	run(&s, 3 * PERIOD);
	assert(s.pacing.in_flight == 0);
	run(&s, 1.0);
	assert(s.presents == 0);
	turn_warp_pacing_resume(&s.pacing);
	run(&s, 2 * PERIOD);
	assert(s.presents > 0);

	/* a pause from the main thread never waits, since the presents' handlers may need the main thread to run:
	   with presents out it backs off instead; with none out there is nothing to wait for */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;

		turn_warp_pacing_init(&p);
		turn_warp_pacing_decide(&p, 1.0, 1, 0, 0, &event);
		turn_warp_pacing_drawable(&p, 1.0, 0.0, 1, p.epoch);
		assert(p.in_flight == 1);
		assert(turn_warp_pacing_pause(&p, 1.0, 0, &event) == 1 && event == TURN_WARP_PACING_SAME && !p.backoff);
		turn_warp_pacing_resume(&p);
		p.last_probe = 0.9; /* a probe went out recently */
		assert(turn_warp_pacing_pause(&p, 1.0, 1, &event) == 0);
		assert(event == TURN_WARP_PACING_BACKOFF_MAIN && p.backoff && p.paused == 1);
		turn_warp_pacing_resume(&p);
		assert(p.paused == 0);
		/* the backoff costs a refresh, not a second: the next refresh probes and a shown probe ends it */
		assert(turn_warp_pacing_decide(&p, 1.0 + PERIOD, 0, 0, 0, &event) == TURN_WARP_PROBE);
		turn_warp_pacing_drawable(&p, 1.0 + PERIOD, 0.0, 1, p.epoch);
		assert(turn_warp_pacing_resolved(&p, 1.1, 0, p.epoch) == TURN_WARP_PACING_SAME && p.backoff);
		assert(turn_warp_pacing_resolved(&p, 1.1, 1, p.epoch) == TURN_WARP_PACING_RESUMED && !p.backoff);
		assert(p.in_flight == 0);
		assert(turn_warp_pacing_pause(&p, 1.2, 1, &event) == 0 && event == TURN_WARP_PACING_SAME);
		turn_warp_pacing_resume(&p);
		printf("main-thread pause: no wait, backoff with presents out\n");
	}

	/* backoff time for the window's log line */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;
		double seconds;

		turn_warp_pacing_init(&p);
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

		turn_warp_pacing_init(&p);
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
	/* the cap follows the link: TURN_WARP_PACING_CAP at 60 Hz (which measures a little either side), 1 above */
	{
		struct turn_warp_pacing p;

		assert(turn_warp_pacing_cap_for_rate(59.94) == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_cap_for_rate(60.0) == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_cap_for_rate(60.9) == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_cap_for_rate(90.0) == 1);
		assert(turn_warp_pacing_cap_for_rate(120.0) == 1);
		turn_warp_pacing_init(&p);
		assert(p.cap == TURN_WARP_PACING_CAP);
		assert(turn_warp_pacing_set_rate(&p, 60.0) == 0);
		assert(turn_warp_pacing_set_rate(&p, 120.0) == 1 && p.cap == 1);
		assert(turn_warp_pacing_set_rate(&p, 119.88) == 0 && p.cap == 1);
		assert(turn_warp_pacing_set_rate(&p, 60.0) == 1 && p.cap == TURN_WARP_PACING_CAP);
		printf("cap: %d at 60 Hz, 1 at 120 Hz\n", TURN_WARP_PACING_CAP);
	}

	/* at the cap: outside backoff nothing goes; in backoff one probe may (cap + 1 out), then nothing until a place
	   comes back, and never two probes within TURN_WARP_PACING_PROBE */
	{
		struct turn_warp_pacing p;
		enum turn_warp_pacing_event event;
		double t;

		for (int hz = 60; hz <= 120; hz += 60) {
			int cap = turn_warp_pacing_cap_for_rate(hz), i;

			turn_warp_pacing_init(&p);
			turn_warp_pacing_set_rate(&p, hz);
			t = 10.0;
			for (i = 0; i < cap; i++, t += 0.01) {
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
	   with cap 2 (the Dec 12 trial), and the single one seen with cap 1. The probe at the cap is that later present,
	   so they are reported within the silence, not after TURN_WARP_PACING_STUCK. */
	for (int cap = TURN_WARP_PACING_CAP; cap >= 1; cap--) {
		int start;

		stub_init(&s, HELD, cap == 1 ? RATE : 60.0);
		run(&s, 2.0);
		assert(s.backoff_refresh < 0 && s.pacing.cap == cap);
		start = s.refresh;
		s.hold = cap;
		run(&s, 4.0);
		assert(s.backoff_refresh >= start);
		assert((s.backoff_refresh - start) * PERIOD <= TURN_WARP_PACING_SILENCE + 2.0 * PERIOD);
		assert(s.resumed_refresh > s.backoff_refresh);
		assert((s.resumed_refresh - start) * PERIOD <= TURN_WARP_PACING_SILENCE + 4.0 * PERIOD);
		assert(s.pacing.expired == 0);
		assert(s.max_in_flight <= cap + 1);
		assert(!s.pacing.backoff);
		printf("cap %d, %d held: backoff after %.3f s, resumed after %.3f s, no give-back\n", cap, cap,
			(s.backoff_refresh - start) * PERIOD, (s.resumed_refresh - start) * PERIOD);
	}

	/* healthy at 120 Hz with cap 1: a present at every refresh all the same */
	stub_init(&s, HEALTHY, RATE);
	run(&s, 10.0);
	assert(s.backoff_refresh < 0);
	assert(s.normal_presents >= (int)(10.0 * RATE) - 2);
	assert(s.max_in_flight <= 1);
	printf("turn_warp_pacing_probe: ok\n");
	return 0;
}
