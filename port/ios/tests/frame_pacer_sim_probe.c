/* The extended late start (frame_pacer.h, display.late_start = "extended")
in a model of the whole paced loop (frame_pacer_sim.h): the class under test
is "the wait for the display sits before the input read, and nothing else in
the loop waits". Each case runs the same loads with late start off, with the
late start as it was ("classic") and extended, and checks what the player
gets: the time from the input read to the screen, frames shown late, and
that dynamic resolution still lowers and raises the picture.

tools/ios_test.py builds and runs it. With "table" it prints the delays for
a set of loads instead (the sizing table in the design document). */
#include "frame_pacer_sim.h"

#include <stdio.h>

static int failures;

#define CHECK(condition) \
	do \
	{ \
		if (!(condition)) \
		{ \
			printf("frame_pacer_sim_probe: line %d: %s\n", __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

#define P120 (1.0 / 120.0)
#define P60 (1.0 / 60.0)
/* the most frames of the game's-hold rows' 1,700 shown over half a refresh after their aim */
#define HOLD_MISSED_MOST 8

/* a load: steady costs with noise, a spike on one frame, and a GPU load that rises and falls over time */
struct load
{
	double cpu, gpu_fixed, gpu_pixels;  /* gpu_pixels: the per-pixel part at the full picture */
	double cpu_noise, gpu_noise;        /* each frame adds up to this much, evenly spread */
	double gpu_tail;                    /* and the GPU an exponential tail with this mean (0: none) */
	double heavy_every, heavy_for, heavy_gpu, heavy_until; /* a fight: every so many seconds, for so many, the GPU's
	                                    fixed part is heavy_gpu; none after heavy_until seconds (0: no end) */
	long spike_frame;                   /* 0 none */
	long spike_every;                   /* 0: only spike_frame; else every so many frames from it */
	long tick_every;                    /* 0 none: every so many frames the CPU's work is tick_cpu longer (a game tick) */
	double spike_cpu, spike_gpu, tick_cpu;
	double rise_from, rise_to, fall_from, fall_to, risen; /* the GPU's per-pixel part times up to `risen` */
	double full_pixels;
	unsigned random;
};

static double load_noise(struct load *load)
{
	load->random = load->random * 1664525u + 1013904223u;
	return (double)(load->random >> 8) / (double)(1u << 24);
}

static void load_cost(const struct sim *sim, long frame, double now, double *cpu, double *gpu_fixed, double *gpu_per_pixel)
{
	struct load *load = sim->user;
	double scale = 1.0, since = now - 100.0;

	if (load->risen > 0.0)
	{
		if (since >= load->fall_to)
			scale = 1.0;
		else if (since >= load->fall_from)
			scale = load->risen + (1.0 - load->risen) * (since - load->fall_from) / (load->fall_to - load->fall_from);
		else if (since >= load->rise_to)
			scale = load->risen;
		else if (since >= load->rise_from)
			scale = 1.0 + (load->risen - 1.0) * (since - load->rise_from) / (load->rise_to - load->rise_from);
	}
	*cpu = load->cpu + load->cpu_noise * load_noise(load);
	if (load->spike_frame && (frame == load->spike_frame || (load->spike_every && frame > load->spike_frame &&
		(frame - load->spike_frame) % load->spike_every == 0)))
		*cpu += load->spike_cpu;
	if (load->tick_every && frame % load->tick_every == 0)
		*cpu += load->tick_cpu;
	*gpu_fixed = load->gpu_fixed + load->gpu_noise * load_noise(load);
	if (load->spike_gpu > 0.0 && load->spike_every && frame >= load->spike_frame && (frame - load->spike_frame) % load->spike_every == 0)
		*gpu_fixed += load->spike_gpu;
	if (load->heavy_every > 0.0 && (load->heavy_until <= 0.0 || since < load->heavy_until) &&
		fmod(since, load->heavy_every) > load->heavy_every - load->heavy_for)
		*gpu_fixed = load->heavy_gpu + load->gpu_noise * load_noise(load);
	if (load->gpu_tail > 0.0)
		*gpu_fixed -= load->gpu_tail * log(1.0 - 0.999999 * load_noise(load));
	*gpu_per_pixel = load->gpu_pixels * scale / (load->full_pixels > 0.0 ? load->full_pixels : 1.0);
}

static struct sim *run(int mode, double panel, double link, double share, int limit, struct load *load, long frames)
{
	struct sim *sim = calloc(1, sizeof(*sim));

	load->random = 2026u;
	sim->panel = panel;
	sim->link = link;
	sim->share = share;
	sim->limit = limit;
	sim->mode = mode;
	sim->latch = 0.0015;
	sim->notice = 0.0008;
	sim->cost = load_cost;
	sim->user = load;
	sim_start(sim, frames);
	return sim;
}

/* the same load with no late start and with the extended one, on a display that needs a frame 4.5 ms early and
shows one in 1,000 late by itself, with frames that start at once reporting three quarters of their work (as measured
on devices); *off and *extended are measured after a tenth of the frames */
static void pair(double panel, double link, double share, int limit, struct load load, long frames, struct sim **off,
	struct sim **extended, struct sim_result *baseline, struct sim_result *result)
{
	static struct load loads[2];

	loads[0] = loads[1] = load;
	*off = run(SIM_OFF, panel, link, share, limit, &loads[0], frames);
	*extended = run(SIM_EXTENDED, panel, link, share, limit, &loads[1], frames);
	(*off)->latch = (*extended)->latch = 0.0045;
	(*off)->slip_every = (*extended)->slip_every = 1000;
	(*extended)->unaimed_cost = 0.75;
	(*extended)->slot_least = frame_pacer_extended_slot_least(FRAME_PACER_EXTENDED_RATE);
	sim_run(*off, frames);
	sim_run(*extended, frames);
	*baseline = sim_measure(*off, frames / 10, frames);
	*result = sim_measure(*extended, frames / 10, frames);
}

static void pair_row(const char *name, struct sim *off, struct sim *extended, const struct sim_result *baseline,
	const struct sim_result *result)
{
	const struct frame_pacer_extended *rules = sim_rules(extended);

	printf("%-40s read %5.1f (off %5.1f) fps %5.2f (off %5.2f) late %ld (off %ld) of %ld, aim %5.1f%%, lead %.1f margin %.1f, below %lu "
		"stops %lu%s, GPU idle %.1f%% (off %.1f%%)\n", name, result->read_to_shown_median * 1e3,
		baseline->read_to_shown_median * 1e3, result->rate, baseline->rate, result->late, baseline->late, result->frames,
		100.0 * (double)result->engaged / (double)result->frames, frame_pacer_extended_lead(rules) * 1e3, rules->margin * 1e3,
		rules->below, rules->stops, rules->off ? " (off)" : "", 100.0 * extended->gpu_idle / (extended->now - 100.0),
		100.0 * off->gpu_idle / (off->now - 100.0));
}

static void finish(struct sim *sim)
{
	free(sim->frames);
	free(sim);
}

static const char *mode_name(int mode)
{
	return mode == SIM_OFF ? "off" : mode == SIM_CLASSIC ? "classic" : "extended";
}

static void row(const char *name, int mode, struct sim *sim, long first)
{
	struct sim_result result = sim_measure(sim, first, sim->count);

	printf("%-34s %-8s %6.1f %6.1f %6.1f  %6.1f fps  late %4ld  engaged %5.1f%%  missed %3ld  waits %5.2f ms  lead %.1f\n",
		name, mode_name(mode), result.read_to_shown_median * 1e3, result.read_to_shown_p95 * 1e3,
		result.read_to_shown_worst * 1e3, result.rate, result.late,
		100.0 * (double)result.engaged / (double)result.frames, result.missed, result.waited_mean * 1e3,
		(mode == SIM_EXTENDED ? frame_pacer_extended_lead(sim_rules(sim)) : frame_pacer_late_lead(&sim->classic)) * 1e3);
}

static void table(void)
{
	static const struct
	{
		const char *name;
		double panel, link, share;
		int limit;
		struct load load;
	} cases[] = {
		{ "120 Hz light (2+3 ms)", P120, P120, 1.0, 2, { .cpu = 0.002, .gpu_fixed = 0.003, .cpu_noise = 0.0005, .gpu_noise = 0.0005 } },
		{ "120 Hz DRS band (3+7 ms)", P120, P120, 1.0, 2, { .cpu = 0.003, .gpu_fixed = 0.007, .cpu_noise = 0.0008, .gpu_noise = 0.0005 } },
		{ "120 Hz CPU-heavy (6+7 ms)", P120, P120, 1.0, 2, { .cpu = 0.006, .gpu_fixed = 0.007, .cpu_noise = 0.001, .gpu_noise = 0.0005 } },
		{ "120 Hz, one in flight (3+7 ms)", P120, P120, 1.0, 1, { .cpu = 0.003, .gpu_fixed = 0.007, .cpu_noise = 0.0008, .gpu_noise = 0.0005 } },
		{ "120 Hz, one in flight (2+3 ms)", P120, P120, 1.0, 1, { .cpu = 0.002, .gpu_fixed = 0.003, .cpu_noise = 0.0005, .gpu_noise = 0.0005 } },
		{ "60 cap on 120 panel (3+7 ms)", P120, P60, 1.0, 2, { .cpu = 0.003, .gpu_fixed = 0.007, .cpu_noise = 0.0008, .gpu_noise = 0.0005 } },
		{ "60 cap on 120 panel (3+14 ms)", P120, P60, 1.0, 2, { .cpu = 0.003, .gpu_fixed = 0.014, .cpu_noise = 0.0008, .gpu_noise = 0.0008 } },
		{ "60 Hz DRS band (6+14.5 ms)", P60, P60, 1.0, 2, { .cpu = 0.006, .gpu_fixed = 0.0145, .cpu_noise = 0.001, .gpu_noise = 0.0008 } },
		{ "60 Hz light (4+5 ms)", P60, P60, 1.0, 2, { .cpu = 0.004, .gpu_fixed = 0.005, .cpu_noise = 0.001, .gpu_noise = 0.0008 } },
		{ "60 Hz steady (4+4 ms, no noise)", P60, P60, 1.0, 2, { .cpu = 0.004, .gpu_fixed = 0.004 } },
		{ "30 cap on 60 link (8+14 ms)", P60, P60, 2.0, 2, { .cpu = 0.008, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.001 } },
		{ "30 cap on 60 link (12+28 ms)", P60, P60, 2.0, 2, { .cpu = 0.012, .gpu_fixed = 0.028, .cpu_noise = 0.002, .gpu_noise = 0.001 } },
		{ "120 Hz below rate (3+10 ms)", P120, P120, 1.0, 2, { .cpu = 0.003, .gpu_fixed = 0.010, .cpu_noise = 0.0008, .gpu_noise = 0.0005 } },
	};
	unsigned index;
	int mode;

	printf("%-34s %-8s %6s %6s %6s\n", "load (CPU+GPU)", "start", "median", "p95", "worst");
	for (index = 0; index < sizeof(cases) / sizeof(cases[0]); index++)
		for (mode = SIM_OFF; mode <= SIM_EXTENDED; mode++)
		{
			struct load load = cases[index].load;
			struct sim *sim = run(mode, cases[index].panel, cases[index].link, cases[index].share, cases[index].limit,
				&load, 6000);

			sim_run(sim, 6000);
			row(cases[index].name, mode, sim, 1200);
			finish(sim);
		}
}

int main(int argc, char **argv)
{
	if (argc > 1 && !strcmp(argv[1], "table"))
	{
		table();
		return 0;
	}
	int verbose = argc > 1 && !strcmp(argv[1], "verbose");

	/* ---- starting from frames in flight (the loop without a late start keeps two there): the late start as it was
	aims at a refresh they own, is shown late and gives up; extended waits for them and is never late */
	{
		struct load load = { .cpu = 0.004, .gpu_fixed = 0.004 };
		struct sim *off = run(SIM_OFF, P60, P60, 1.0, 2, &load, 3000), *classic, *extended;
		struct sim_result result;

		sim_run(off, 3000);
		result = sim_measure(off, 600, 3000);
		/* three slots from the read to the screen, two frames in flight at each Present's start */
		CHECK(fabs(result.read_to_shown_median - 3.0 * P60) < 0.002);
		CHECK(off->frames[2000].in_flight_at_present == 2);
		classic = run(SIM_CLASSIC, P60, P60, 1.0, 2, &load, 3000);
		sim_run(classic, 3000);
		result = sim_measure(classic, 600, 3000);
		if (verbose)
			row("from two in flight", SIM_CLASSIC, classic, 600);
		CHECK(result.engaged == 0 && fabs(result.read_to_shown_median - 3.0 * P60) < 0.002);
		extended = run(SIM_EXTENDED, P60, P60, 1.0, 2, &load, 3000);
		sim_run(extended, 3000);
		result = sim_measure(extended, 0, 3000);
		if (verbose)
			row("from two in flight", SIM_EXTENDED, extended, 0);
		CHECK(result.missed == 0 && result.late == 0);
		CHECK(sim_rules(extended)->misses == 0 && sim_rules(extended)->stops == 0);
		result = sim_measure(extended, 600, 3000);
		CHECK(result.engaged == result.frames);
		/* the read is the cost and the lead before the screen, to within a millisecond; nothing waits in Present */
		CHECK(result.read_to_shown_p95 < 0.008 + FRAME_PACER_EXTENDED_LEAD + 0.001);
		CHECK(result.waited == 0);
		finish(off);
		finish(classic);
		finish(extended);
	}
	/* ---- 120 Hz with the GPU where dynamic resolution keeps it (85% of a refresh): the budget is 1.4 refreshes,
	the CPU's work overlaps the GPU's on the frame before, and no frame waits for a slot */
	{
		struct load load = { .cpu = 0.003, .gpu_fixed = 0.007, .cpu_noise = 0.0008, .gpu_noise = 0.0005 };
		struct sim *off = run(SIM_OFF, P120, P120, 1.0, 2, &load, 6000), *extended;
		struct sim_result before, after;

		sim_run(off, 6000);
		before = sim_measure(off, 1200, 6000);
		extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 6000);
		sim_run(extended, 6000);
		after = sim_measure(extended, 1200, 6000);
		if (verbose)
			row("120 Hz, GPU at 85%", SIM_EXTENDED, extended, 1200);
		CHECK(fabs(before.read_to_shown_median - 3.0 * P120) < 0.002);
		CHECK(after.engaged == after.frames && after.missed == 0 && after.late == 0 && after.waited == 0);
		CHECK(after.read_to_shown_p95 < 0.0038 + 0.0075 + FRAME_PACER_EXTENDED_LEAD + 0.001);
		CHECK(fabs(after.rate - 120.0) < 0.1 && fabs(before.rate - 120.0) < 0.1);
		/* noise alone is not a jump: late starts never stopped */
		CHECK(sim_rules(extended)->stops == 0 && sim_rules(extended)->held == 0);
		finish(off);
		finish(extended);
	}
	/* ---- the GPU's time a hair under one refresh: each frame's own GPU time is what is measured, so the cost does
	not swing between nothing and double as the frames' ends fall either side of a frame start */
	{
		struct load load = { .cpu = 0.002, .gpu_fixed = 0.0079, .gpu_noise = 0.0002 };
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 6000);
		struct sim_result result;

		sim_run(extended, 6000);
		result = sim_measure(extended, 1200, 6000);
		if (verbose)
			row("120 Hz, GPU at 97%", SIM_EXTENDED, extended, 1200);
		CHECK(result.engaged == result.frames && result.missed == 0 && result.late == 0);
		finish(extended);
	}
	/* ---- a spike: one frame's work takes 6 ms longer. One frame is shown late and nothing stops: the cost margin
	answers for it, and the window has the cost for the next start */
	{
		struct load load = { .cpu = 0.002, .gpu_fixed = 0.003, .cpu_noise = 0.0003, .spike_frame = 3000, .spike_cpu = 0.006 };
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 6000);
		struct sim_result result;
		long index, held = 0;

		sim_run(extended, 6000);
		result = sim_measure(extended, 1200, 6000);
		if (verbose)
			row("a 6 ms spike", SIM_EXTENDED, extended, 1200);
		CHECK(result.late == 1);
		CHECK(sim_rules(extended)->misses >= 1 && sim_rules(extended)->misses <= 2);
		for (index = 3000; index < 6000; index++)
			held += extended->frames[index].state == FRAME_PACER_START_HELD;
		CHECK(held == 0 && sim_rules(extended)->stops == 0);
		result = sim_measure(extended, 3040, 6000);
		CHECK(result.engaged == result.frames && result.missed == 0);
		finish(extended);
	}
	/* ---- dynamic resolution keeps dropping and climbing. The GPU's load rises by half over two seconds, stays, and
	falls back: with the extended late start the picture is lowered as far as without it, no more frames are late
	than without it plus a few, and the climb back (each step up costs more than the window's worst) does not stop
	late starts */
	{
		struct load load = { .cpu = 0.003, .gpu_fixed = 0.0015, .gpu_pixels = 0.0052, .cpu_noise = 0.0005,
			.gpu_noise = 0.0003, .rise_from = 5.0, .rise_to = 7.0, .fall_from = 15.0, .fall_to = 17.0, .risen = 1.5 };
		struct sim *sims[2];
		struct sim_result results[2], climb;
		int mode;
		long index, first_climb = 0, held_in_climb = 0, steps_up = 0;

		for (mode = 0; mode < 2; mode++)
		{
			struct load copy = load;
			struct sim *sim = sims[mode] = run(mode ? SIM_EXTENDED : SIM_OFF, P120, P120, 1.0, 2, &copy, 6000);

			sim->drs_width = 1600;
			sim->drs_height = 1200;
			sim->drs_floor = 600;
			dynamic_resolution_init(&sim->plan, sim->drs_width, sim->drs_height, sim->drs_floor, 0.0, 0.0);
			copy.full_pixels = sim->plan.pixels[0];
			sim_run(sim, 6000);
			results[mode] = sim_measure(sim, 240, sim->count);
			if (verbose)
			{
				row("dynamic resolution, load x1.5", mode ? SIM_EXTENDED : SIM_OFF, sim, 240);
				printf("  lowest level %d, last level %d, jumps %lu, held %lu, no fit %lu\n", results[mode].level_low,
					results[mode].level_last, sim_rules(sim)->stops, sim_rules(sim)->held, sim_rules(sim)->no_fit);
			}
		}
		CHECK(results[0].level_low > 0);
		CHECK(results[1].level_low >= results[0].level_low);
		CHECK(results[1].late <= results[0].late + 6);
		CHECK(results[0].level_last == 0 && results[1].level_last == 0);
		/* the climb: from the first step up after the load fell */
		for (index = 1; index < sims[1]->count; index++)
		{
			const struct sim_frame *frame = &sims[1]->frames[index];

			if (frame->read - 100.0 < 17.0)
				continue;
			if (frame->level < sims[1]->frames[index - 1].level)
			{
				steps_up++;
				if (!first_climb)
					first_climb = index;
			}
			if (first_climb)
				held_in_climb += frame->state == FRAME_PACER_START_HELD;
		}
		CHECK(steps_up >= 3);
		CHECK(first_climb && held_in_climb == 0);
		climb = sim_measure(sims[1], first_climb, sims[1]->count);
		CHECK(climb.missed == 0 && climb.late == 0);
		CHECK(climb.engaged > climb.frames * 9 / 10);
		finish(sims[0]);
		finish(sims[1]);
	}
	/* ---- below its rate: the GPU needs 1.2 refreshes and there is nothing lower to drop to. No late start can
	help, and trying must not cost frames: none starts late, and the frame rate is the same as without */
	{
		struct load load = { .cpu = 0.003, .gpu_fixed = 0.010, .cpu_noise = 0.0005, .gpu_noise = 0.0005 };
		struct sim *off = run(SIM_OFF, P120, P120, 1.0, 2, &load, 4000), *extended;
		struct sim_result before, after;

		sim_run(off, 4000);
		before = sim_measure(off, 600, 4000);
		extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 4000);
		sim_run(extended, 4000);
		after = sim_measure(extended, 600, 4000);
		CHECK(after.engaged == 0 && sim_rules(extended)->misses == 0);
		CHECK(fabs(after.rate - before.rate) < 0.01 && after.late == before.late);
		finish(off);
		finish(extended);
	}
	/* ---- a 30 cap on a 60 Hz link (display.frame_rate = 30, Low Power Mode): a frame's slot is every second
	refresh, in the phase of the frames before it */
	{
		struct load load = { .cpu = 0.008, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.001 };
		struct sim *off = run(SIM_OFF, P60, P60, 2.0, 2, &load, 3000), *extended;
		struct sim_result before, after;
		long index;

		sim_run(off, 3000);
		before = sim_measure(off, 600, 3000);
		extended = run(SIM_EXTENDED, P60, P60, 2.0, 2, &load, 3000);
		sim_run(extended, 3000);
		after = sim_measure(extended, 600, 3000);
		if (verbose)
			row("30 cap on a 60 Hz link", SIM_EXTENDED, extended, 600);
		CHECK(fabs(before.read_to_shown_median - 3.0 * 2.0 * P60) < 0.002);
		CHECK(after.engaged == after.frames && after.missed == 0 && after.late == 0 && after.waited == 0);
		CHECK(after.read_to_shown_p95 < 0.009 + 0.015 + FRAME_PACER_EXTENDED_LEAD + 0.001);
		for (index = 600; index < 3000; index++)
			CHECK(fabs(extended->frames[index].interval - 2.0 * P60) < 1e-6);
		finish(off);
		finish(extended);
	}
	/* ---- a scene class's 30 on a 60 Hz link: without an aim Present waits for the frame's refreshes
	(frame_context_wait), after the input read; a frame with an aim has done its waiting before the read */
	{
		struct load load = { .cpu = 0.008, .gpu_fixed = 0.020, .cpu_noise = 0.001, .gpu_noise = 0.001 };
		struct sim *off = run(SIM_OFF, P60, P60, 2.0, 2, &load, 3000), *extended;
		struct sim_result before, after;

		off->context_wait = 1;
		sim_run(off, 3000);
		before = sim_measure(off, 600, 3000);
		extended = run(SIM_EXTENDED, P60, P60, 2.0, 2, &load, 3000);
		extended->context_wait = 1;
		sim_run(extended, 3000);
		after = sim_measure(extended, 600, 3000);
		if (verbose)
		{
			row("scene class 30", SIM_OFF, off, 600);
			row("scene class 30", SIM_EXTENDED, extended, 600);
		}
		CHECK(before.waited == before.frames);
		CHECK(after.engaged == after.frames && after.missed == 0 && after.late == 0 && after.waited == 0);
		CHECK(after.read_to_shown_median < before.read_to_shown_median - 0.010);
		CHECK(fabs(after.rate - 30.0) < 0.1);
		finish(off);
		finish(extended);
	}
	/* ---- the system needs 5 ms between the GPU's end and the refresh, more than the lead starts at: a few frames
	are shown late while the lead learns it, then none, and the slow shrink does not go back under it */
	{
		struct load load = { .cpu = 0.004, .gpu_fixed = 0.004, .cpu_noise = 0.0003 };
		struct sim *extended = run(SIM_EXTENDED, P60, P60, 1.0, 2, &load, 30000);
		struct sim_result result;

		extended->latch = 0.005;
		sim_run(extended, 30000);
		result = sim_measure(extended, 3000, 30000);
		if (verbose)
			row("a 5 ms latch", SIM_EXTENDED, extended, 3000);
		if (verbose)
			printf("  misses %lu pushed %lu failed %.1f\n", sim_rules(extended)->misses, sim_rules(extended)->pushed, sim_rules(extended)->lead_failed * 1e3);
		CHECK(sim_rules(extended)->misses >= 1 && sim_rules(extended)->misses <= FRAME_PACER_EXTENDED_LEAD_MISSES);
		CHECK(result.missed == 0 && result.late == 0);
		CHECK(frame_pacer_extended_lead(sim_rules(extended)) >= 0.005);
		CHECK(frame_pacer_extended_lead(sim_rules(extended)) <= 0.0075);
		finish(extended);
	}
	/* ---- one frame in flight: the frame may not reach its Present before the frame before is shown, so only a
	budget that leaves the CPU's part inside one slot fits */
	{
		struct load heavy = { .cpu = 0.003, .gpu_fixed = 0.007 }, light = { .cpu = 0.003, .gpu_fixed = 0.002 };
		struct sim *sim = run(SIM_EXTENDED, P120, P120, 1.0, 1, &heavy, 3000);
		struct sim_result result;

		sim_run(sim, 3000);
		result = sim_measure(sim, 600, 3000);
		CHECK(result.engaged == 0);
		finish(sim);
		sim = run(SIM_EXTENDED, P120, P120, 1.0, 1, &light, 3000);
		sim_run(sim, 3000);
		result = sim_measure(sim, 600, 3000);
		if (verbose)
			row("one in flight, light", SIM_EXTENDED, sim, 600);
		/* (the lead does not shrink under the one it starts from, and with it this cost does not fit one slot: frames
		start at once, as with no late start) */
		CHECK(result.engaged == 0 && result.missed == 0);
		finish(sim);
	}
	/* ---- the CPU's work over a slot, on every frame or on the frames that run a game tick: no start can help, and
	the frame after a long one must not sleep toward a later slot. The frame rate and the late frames are those
	without a late start */
	{
		static const struct load loads[] = {
			{ .cpu = 0.009, .gpu_fixed = 0.003 },
			{ .cpu = 0.008, .gpu_fixed = 0.003, .cpu_noise = 0.0008 },
			{ .cpu = 0.0055, .gpu_fixed = 0.004, .tick_every = 4, .tick_cpu = 0.0035 },
			{ .cpu = 0.0055, .gpu_fixed = 0.004, .tick_every = 2, .tick_cpu = 0.0035 },
		};
		unsigned index;

		for (index = 0; index < sizeof(loads) / sizeof(loads[0]); index++)
		{
			struct load load = loads[index];
			struct sim *off = run(SIM_OFF, P120, P120, 1.0, 2, &load, 6000), *extended;
			struct sim_result before, after;

			sim_run(off, 6000);
			before = sim_measure(off, 1200, 6000);
			load = loads[index];
			extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 6000);
			sim_run(extended, 6000);
			after = sim_measure(extended, 1200, 6000);
			if (verbose)
			{
				row("CPU over a slot", SIM_OFF, off, 1200);
				row("CPU over a slot", SIM_EXTENDED, extended, 1200);
			}
			CHECK(after.rate > before.rate - 0.5);
			CHECK(after.late <= before.late);
			finish(off);
			finish(extended);
		}
	}
	/* ---- a shown notice that never comes: the count of frames in flight is made up by the next notice, and no slot
	is skipped afterward */
	{
		struct load load = { .cpu = 0.003, .gpu_fixed = 0.007, .cpu_noise = 0.0005, .gpu_noise = 0.0003 };
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 6000);
		struct sim_result result;

		extended->lose_notice = 3000;
		sim_run(extended, 6000);
		result = sim_measure(extended, 3010, 6000);
		if (verbose)
			row("a lost shown notice", SIM_EXTENDED, extended, 3010);
		CHECK(result.late == 0 && fabs(result.rate - 120.0) < 0.1);
		CHECK(result.engaged == result.frames && result.missed == 0);
		finish(extended);
	}
	/* ---- a spike every 1,500 frames: each is one frame shown late, counted as that (not as pushed), and the lead,
	which the spikes say nothing about, stays where the system's need puts it */
	/* one hitch is not a cost's tail: at 30 on a 60 Hz panel with one frame in flight and a frame that costs 22 to 28
	of its 33.3 ms, a frame 25 ms longer than the rest once (a load ending) must not keep late starts off. A margin
	the hitch's size left no frame fitting for the rest of a ten-minute run on such a device. Bug class: one sample
	sizes a margin that only the same event again could shrink */
	{
		struct load load = { .cpu = 0.012, .gpu_fixed = 0.012, .cpu_noise = 0.002, .gpu_noise = 0.002, .spike_frame = 300,
			.spike_cpu = 0.025 };
		struct sim *extended = run(SIM_EXTENDED, P120, P60, 2.0, 1, &load, 9000);
		struct sim_result result;

		sim_run(extended, 9000);
		result = sim_measure(extended, 1800, 9000);
		if (verbose)
		{
			row("30 on 60 Hz, one 25 ms hitch", SIM_EXTENDED, extended, 1800);
			printf("  misses %lu margin %.1f engaged %ld of %ld\n", sim_rules(extended)->misses, sim_rules(extended)->margin * 1e3,
				(long)result.engaged, (long)result.frames);
		}
		CHECK(result.engaged >= result.frames * 95 / 100);
		CHECK(result.late <= 1);
		finish(extended);
	}
	/* nor does a margin a load grew to a whole slot (two late frames inside a window size it to the overrun) keep
	every frame from fitting: the margin in use is no more than the GPU's time and the lead leave of the slot, so
	the frame still gets an aim. A margin that alone turned late starts off kept them off for a ten-minute run on a
	device, where the time from start to Present of frames that started at once rose to 28 to 31 ms with the GPU's
	time unchanged (the game's own hold, counted as work then: the case further down). Bug class: a safety margin that can switch off the thing it is a margin
	for */
	{
		struct frame_pacer_extended late;
		struct frame_pacer_extended_input asked;
		struct frame_pacer_extended_start start;
		const double slot = 2.0 * P60;
		unsigned long frame;

		memset(&late, 0, sizeof(late));
		for (frame = 0; frame < FRAME_PACER_LATE_WINDOW; frame++)
			frame_pacer_extended_cost(&late, 0.023, 0.018, 0.012, 0.0);
		late.margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * slot;
		late.cost_patience = FRAME_PACER_EXTENDED_COST_PATIENCE;
		asked = frame_pacer_extended_asked(400.0, 399.999, P60, P120, 2.0, 1, 9001, 9000, 399.998, 0.0, 0.0, 0.0);
		start = frame_pacer_extended_wait(&late, &asked);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && late.no_fit == 0);
		/* (a GPU time that with the lead is over the slot is still no fit, margin or none) */
		for (frame = 0; frame < FRAME_PACER_LATE_WINDOW; frame++)
			frame_pacer_extended_cost(&late, 0.040, 0.030, 0.009, 0.0);
		late.margin = 0.0;
		asked = frame_pacer_extended_asked(401.0, 400.999, P60, P120, 2.0, 1, 9031, 9030, 400.998, 0.0, 0.0, 0.0);
		start = frame_pacer_extended_wait(&late, &asked);
		CHECK(start.state == FRAME_PACER_START_NO_FIT);
	}
	{
		struct load load = { .cpu = 0.003, .gpu_fixed = 0.004, .cpu_noise = 0.0003, .spike_frame = 1500, .spike_every = 1500,
			.spike_cpu = 0.006 };
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 15000);
		struct sim_result result;

		sim_run(extended, 15000);
		result = sim_measure(extended, 1200, 15000);
		if (verbose)
		{
			row("a spike every 1,500 frames", SIM_EXTENDED, extended, 1200);
			printf("  misses %lu pushed %lu jumps %lu failed %.1f\n", sim_rules(extended)->misses, sim_rules(extended)->pushed,
				sim_rules(extended)->stops, sim_rules(extended)->lead_failed * 1e3);
		}
		/* (the first spike teaches the cost margin its size: the later ones are on time, until a shrink tries less) */
		CHECK(sim_rules(extended)->misses >= 1 && sim_rules(extended)->misses <= 4);
		CHECK(result.late <= 4);
		CHECK(sim_rules(extended)->lead_failed == 0.0);
		CHECK(frame_pacer_extended_lead(sim_rules(extended)) <= FRAME_PACER_EXTENDED_LEAD + FRAME_PACER_LATE_LEAD_STEP);
		finish(extended);
	}
	/* ---- the display shows one frame in 200 a refresh late by itself, and frames that start at once report three
	quarters of their work (both measured on a 120 Hz phone, at 120 frames a second, where only "extended_all" acts):
	the lead does not grow, because that many are the display's own on that grid. Five in 1,000 are the tier's own
	line: the budget takes in the display's own late frames only to one under it, so late starts end off and the
	late frames are those of no late start */
	{
		struct load load = { .cpu = 0.0035, .gpu_fixed = 0.0038, .cpu_noise = 0.0003, .gpu_noise = 0.0003 };
		struct load load_off = load;
		struct sim *off = run(SIM_OFF, P120, P120, 1.0, 2, &load_off, 24000);
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 1.0, 2, &load, 24000);
		struct sim_result result, baseline;

		off->latch = extended->latch = 0.0045;
		off->slip_every = extended->slip_every = 200;
		extended->unaimed_cost = 0.75;
		sim_run(off, 24000);
		sim_run(extended, 24000);
		baseline = sim_measure(off, 1200, 24000);
		result = sim_measure(extended, 1200, 24000);
		if (verbose)
			printf("slips: engaged %ld of %ld, late %ld (off %ld), misses %lu pushed %lu lead %.1f failed %.1f read %.1f (off %.1f)\n",
				result.engaged, result.frames, result.late, baseline.late, sim_rules(extended)->misses,
				sim_rules(extended)->pushed, frame_pacer_extended_lead(sim_rules(extended)) * 1e3,
				sim_rules(extended)->lead_failed * 1e3, result.read_to_shown_median * 1e3, baseline.read_to_shown_median * 1e3);
		if (verbose)
			printf("slips: stops %lu, the display's own %lu of %lu, budget %d\n", sim_rules(extended)->stops,
				sim_rules(extended)->own_late, sim_rules(extended)->own_shown, frame_pacer_extended_budget(sim_rules(extended)));
		CHECK(sim_rules(extended)->off && frame_pacer_extended_budget(sim_rules(extended)) == FRAME_PACER_EXTENDED_LATE_MOST);
		CHECK(result.late <= baseline.late + 8);
		CHECK(frame_pacer_extended_lead(sim_rules(extended)) <= 0.0075);
		finish(off);
		finish(extended);
	}
	/* ---- display.late_start = "extended" acts at 60 frames a second and under: a game at the rate of a 120 Hz
	panel is left exactly as with no late start, a 60 cap on that panel, a 60 Hz display and a 30 cap start late */
	{
		static const struct { double panel, link, share; int aimed; } rates[] =
		{
			{ P120, P120, 1.0, 0 }, { P120, P60, 1.0, 1 }, { P60, P60, 1.0, 1 }, { P60, P60, 2.0, 1 }, { P120, P120, 2.0, 1 },
		};
		int index;

		for (index = 0; index < (int)(sizeof(rates) / sizeof(rates[0])); index++)
		{
			struct load load = { .cpu = 0.003, .gpu_fixed = 0.004, .cpu_noise = 0.0003, .gpu_noise = 0.0003 }, load_off = load;
			struct sim *off = run(SIM_OFF, rates[index].panel, rates[index].link, rates[index].share, 2, &load_off, 3000);
			struct sim *extended = run(SIM_EXTENDED, rates[index].panel, rates[index].link, rates[index].share, 2, &load, 3000);
			struct sim_result result, baseline;

			extended->slot_least = frame_pacer_extended_slot_least(FRAME_PACER_EXTENDED_RATE);
			sim_run(off, 3000);
			sim_run(extended, 3000);
			baseline = sim_measure(off, 600, 3000);
			result = sim_measure(extended, 600, 3000);
			if (rates[index].aimed)
				CHECK(result.engaged > result.frames * 99 / 100 && result.read_to_shown_median < 0.6 * baseline.read_to_shown_median);
			else
				CHECK(result.engaged == 0 && result.read_to_shown_median == baseline.read_to_shown_median &&
					result.late == baseline.late && result.waited_mean == baseline.waited_mean);
			finish(off);
			finish(extended);
		}
	}
	/* ---- a 60 Hz display that needs a frame a little earlier than the starting lead (5.2 to 7 ms against 5 ms): the
	lead grows once, to the lead that failed plus the margin, late starts stay on, and the only late frames left are
	the display's own (one in 1,000 here) */
	{
		static const double latches[] = { 0.0052, 0.0055, 0.007 };
		int index;

		for (index = 0; index < (int)(sizeof(latches) / sizeof(latches[0])); index++)
		{
			struct load load = { .cpu = 0.004, .gpu_fixed = 0.004, .cpu_noise = 0.001, .gpu_noise = 0.001 }, load_off = load;
			struct sim *off = run(SIM_OFF, P60, P60, 1.0, 2, &load_off, 36000);
			struct sim *extended = run(SIM_EXTENDED, P60, P60, 1.0, 2, &load, 36000);
			struct sim_result result, baseline;
			double lead;

			off->latch = extended->latch = latches[index];
			off->slip_every = extended->slip_every = 1000;
			extended->slot_least = frame_pacer_extended_slot_least(FRAME_PACER_EXTENDED_RATE);
			sim_run(off, 36000);
			sim_run(extended, 36000);
			baseline = sim_measure(off, 3600, 36000);
			result = sim_measure(extended, 3600, 36000);
			lead = frame_pacer_extended_lead(sim_rules(extended));
			if (verbose)
				printf("60 Hz latch %.1f: engaged %ld of %ld, late %ld (off %ld), lead %.1f failed %.1f read %.1f (off %.1f)\n",
					latches[index] * 1e3, result.engaged, result.frames, result.late, baseline.late, lead * 1e3,
					sim_rules(extended)->lead_failed * 1e3, result.read_to_shown_median * 1e3, baseline.read_to_shown_median * 1e3);
			CHECK(lead >= latches[index] && lead <= latches[index] + FRAME_PACER_LATE_LEAD_STEP);
			CHECK(fabs(lead - (sim_rules(extended)->lead_failed + FRAME_PACER_EXTENDED_LEAD_MARGIN)) < 1e-9);
			CHECK(result.engaged == result.frames);
			CHECK(result.late <= result.frames / 1000);
			CHECK(result.read_to_shown_median < 0.5 * baseline.read_to_shown_median);
			finish(off);
			finish(extended);
		}
	}
	/* ---- the heavy 60 class on a 120 Hz panel (7 ms of game, 15 ms of GPU: 22 of the 33.3 ms between the start of
	one frame and the refresh two slots on): every frame is aimed, the rate holds at 60, and the display's own late
	frames are the only ones */
	{
		struct load load = { .cpu = 0.007, .gpu_fixed = 0.015, .cpu_noise = 0.0008, .gpu_noise = 0.0008 }, load_off = load;
		struct sim *off = run(SIM_OFF, P120, P120, 2.0, 2, &load_off, 36000);
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 2.0, 2, &load, 36000);
		struct sim_result result, baseline;

		off->latch = extended->latch = 0.0045;
		off->slip_every = extended->slip_every = 1000;
		extended->unaimed_cost = 0.75;
		extended->slot_least = frame_pacer_extended_slot_least(FRAME_PACER_EXTENDED_RATE);
		sim_run(off, 36000);
		sim_run(extended, 36000);
		baseline = sim_measure(off, 3600, 36000);
		result = sim_measure(extended, 3600, 36000);
		if (verbose)
			printf("heavy 60 class: engaged %ld of %ld, late %ld (off %ld), lead %.1f read %.1f (off %.1f) fps %.1f\n",
				result.engaged, result.frames, result.late, baseline.late, frame_pacer_extended_lead(sim_rules(extended)) * 1e3,
				result.read_to_shown_median * 1e3, baseline.read_to_shown_median * 1e3, result.rate);
		CHECK(result.engaged == result.frames && fabs(result.rate - 60.0) < 0.1);
		CHECK(result.late <= result.frames / 1000);
		CHECK(fabs(frame_pacer_extended_lead(sim_rules(extended)) - FRAME_PACER_EXTENDED_LEAD) < 1e-12);
		CHECK(result.read_to_shown_median < 0.65 * baseline.read_to_shown_median);
		finish(off);
		finish(extended);
	}
	/* ---- a cost with a long tail and room under the slot, as measured on an iPad Air 4 at 60 (GPU 9.5 ms; a frame
	passed the worst of the 32 before it by over 4 ms four times in 1,000 and by over 8 ms twice): one frame in 250
	takes 10 ms longer. With the cost margin held to a quarter of a slot every such frame was shown late, the late
	budget stopped late starts seven times and then for good, and the read was no nearer the screen. The margin takes
	the size of the tail: nothing stops, the late frames stay inside the budget, and the read is a slot nearer. Bug
	class: a learned allowance with a cap under what it has to learn */
	{
		struct load load = { .cpu = 0.002, .gpu_fixed = 0.0095, .cpu_noise = 0.0005, .gpu_noise = 0.001, .spike_frame = 250,
			.spike_every = 250, .spike_cpu = 0.010 };
		struct sim *off, *extended;
		struct sim_result baseline, result;

		pair(P60, P60, 1.0, 2, load, 36000, &off, &extended, &baseline, &result);
		if (verbose)
			pair_row("60 Hz, a +10 ms frame every 250th", off, extended, &baseline, &result);
		CHECK(sim_rules(extended)->stops == 0 && !sim_rules(extended)->off);
		CHECK(result.late <= baseline.late + (FRAME_PACER_EXTENDED_LATE_BUDGET * result.frames) / 1000);
		CHECK(result.engaged >= result.frames * 95 / 100 && sim_rules(extended)->below <= 2);
		CHECK(result.read_to_shown_median < baseline.read_to_shown_median - 0.010);
		CHECK(sim_rules(extended)->margin > 0.006 && sim_rules(extended)->margin <= P60);
		finish(off);
		finish(extended);
	}
	/* ---- the GPU as the limit, where dynamic resolution keeps it (85 to 96% of a slot) and a little over: the
	frame rate and the late frames of no late start, an aim on nearly every frame, and the read a quarter or more
	nearer the screen. Bug classes: a cost that includes time spent waiting for what the start itself moves (the
	wait for the GPU, which made the budget climb), and a decision about a sustained state made from the worst single
	frame (one GPU time over a slot in 32 turned late starts off) */
	{
		static const struct { const char *name; double panel, share; struct load load; int over; } cases[] = {
			{ "60 Hz, GPU 84 to 96%", P60, 1.0, { .cpu = 0.007, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.002 }, 0 },
			{ "60 Hz, GPU 84 to 96% and a tail", P60, 1.0,
				{ .cpu = 0.007, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.002, .gpu_tail = 0.0005 }, 0 },
			{ "60 Hz, light and a tail", P60, 1.0,
				{ .cpu = 0.005, .gpu_fixed = 0.009, .cpu_noise = 0.001, .gpu_noise = 0.001, .gpu_tail = 0.0008 }, 0 },
			{ "60 on 120 Hz, GPU 84 to 96%", P120, 2.0, { .cpu = 0.007, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.002 }, 0 },
			{ "60 Hz, a +4 ms GPU spike every 97th", P60, 1.0,
				{ .cpu = 0.007, .gpu_fixed = 0.014, .cpu_noise = 0.001, .gpu_noise = 0.002, .spike_frame = 97, .spike_every = 97,
				.spike_gpu = 0.004 }, 0 },
			{ "30 on 60 Hz, GPU 84 to 96%", P60, 2.0, { .cpu = 0.014, .gpu_fixed = 0.028, .cpu_noise = 0.002, .gpu_noise = 0.004 }, 0 },
			{ "60 Hz, GPU 90 to 105%", P60, 1.0, { .cpu = 0.007, .gpu_fixed = 0.015, .cpu_noise = 0.001, .gpu_noise = 0.0025 }, 1 },
			{ "60 on 120 Hz, GPU 90 to 105%", P120, 2.0, { .cpu = 0.007, .gpu_fixed = 0.015, .cpu_noise = 0.001, .gpu_noise = 0.0025 }, 1 },
		};
		unsigned place;

		for (place = 0; place < sizeof(cases) / sizeof(cases[0]); place++)
		{
			struct sim *off, *extended;
			struct sim_result baseline, result;
			const struct frame_pacer_extended *rules;

			pair(cases[place].panel, cases[place].panel, cases[place].share, 2, cases[place].load, 36000, &off, &extended,
				&baseline, &result);
			rules = sim_rules(extended);
			if (verbose)
				pair_row(cases[place].name, off, extended, &baseline, &result);
			CHECK(fabs(result.rate - baseline.rate) < 0.005 * baseline.rate);
			CHECK(result.read_to_shown_median < 0.75 * baseline.read_to_shown_median);
			/* (the cost's own window never holds more than the frame's work: the wait for the GPU is not in it) */
			CHECK(frame_pacer_extended_worst(rules->work, rules->count) < cases[place].load.cpu + cases[place].load.cpu_noise +
				cases[place].load.gpu_fixed + cases[place].load.gpu_noise + cases[place].load.spike_gpu +
				20.0 * cases[place].load.gpu_tail + 0.001);
			if (!cases[place].over)
			{
				/* within one late frame in 1,000 of no late start, and nothing stopped */
				/* the display's own late frames (which a line of two frames sometimes hides) and one more in 2,000 */
				CHECK(result.late <= (baseline.late > result.frames / 1000 ? baseline.late : result.frames / 1000) +
					result.frames / 2000);
				CHECK(result.engaged >= result.frames * 99 / 100 && rules->stops == 0 && rules->below == 0);
			}
			else
			{
				/* at the edge of the rate a long frame now and then costs a refresh that a line of two frames would
				have hidden: the late budget holds them to its number over the display's own */
				CHECK(result.late <= baseline.late + (FRAME_PACER_EXTENDED_LATE_BUDGET * result.frames) / 1000);
				CHECK(result.engaged >= result.frames * 90 / 100 && !rules->off);
			}
			finish(off);
			finish(extended);
		}
	}
	/* ---- below its rate, the GPU the limit throughout: the frame rate of no late start, because every frame's
	Present meets the GPU becoming free, and the read a quarter or more nearer the screen, because none waits in line
	for it. Bug class: a start timed for a refresh alone leaves the GPU idle below the frame rate */
	{
		static const struct { const char *name; double panel, share; int limit; struct load load; long report_late_every; } cases[] = {
			{ "60 Hz, GPU 108 to 126%", P60, 1.0, 2, { .cpu = 0.007, .gpu_fixed = 0.018, .cpu_noise = 0.001, .gpu_noise = 0.003 }, 0 },
			{ "60 on 120 Hz, GPU 108 to 126%", P120, 2.0, 2, { .cpu = 0.007, .gpu_fixed = 0.018, .cpu_noise = 0.001, .gpu_noise = 0.003 }, 0 },
			{ "30 on 60 Hz, GPU 102 to 120%", P60, 2.0, 2, { .cpu = 0.014, .gpu_fixed = 0.034, .cpu_noise = 0.002, .gpu_noise = 0.006 }, 0 },
			/* (a report of the GPU's end that comes 20 ms late, every seventh frame: the GPU is taken for busy longer
			than it is, and the measured waits bring the start back) */
			{ "60 on 120 Hz, GPU 108 to 126%, late reports", P120, 2.0, 2,
				{ .cpu = 0.007, .gpu_fixed = 0.018, .cpu_noise = 0.001, .gpu_noise = 0.003 }, 7 },
			/* (one frame in flight: the GPU's time and the lead pass the one slot, so no start helps and every frame
			starts at once, as with no late start) */
			{ "60 Hz, GPU 108 to 126%, one in flight", P60, 1.0, 1, { .cpu = 0.007, .gpu_fixed = 0.018, .cpu_noise = 0.001, .gpu_noise = 0.003 }, 0 },
		};
		unsigned place;

		for (place = 0; place < sizeof(cases) / sizeof(cases[0]); place++)
		{
			static struct load loads[2];
			struct sim *off, *extended;
			struct sim_result baseline, result;

			loads[0] = loads[1] = cases[place].load;
			off = run(SIM_OFF, cases[place].panel, cases[place].panel, cases[place].share, cases[place].limit, &loads[0], 36000);
			extended = run(SIM_EXTENDED, cases[place].panel, cases[place].panel, cases[place].share, cases[place].limit, &loads[1], 36000);
			off->latch = extended->latch = 0.0045;
			extended->unaimed_cost = 0.75;
			extended->slot_least = frame_pacer_extended_slot_least(FRAME_PACER_EXTENDED_RATE);
			extended->report_late_every = cases[place].report_late_every;
			extended->report_late = 0.020;
			sim_run(off, 36000);
			sim_run(extended, 36000);
			baseline = sim_measure(off, 3600, 36000);
			result = sim_measure(extended, 3600, 36000);
			if (verbose)
				pair_row(cases[place].name, off, extended, &baseline, &result);
			CHECK(fabs(result.rate - baseline.rate) < (cases[place].report_late_every ? 0.01 : 0.005) * baseline.rate);
			CHECK(sim_rules(extended)->stops == 0 && !sim_rules(extended)->off);
			if (cases[place].limit == 1)
				CHECK(result.engaged == 0 && fabs(result.read_to_shown_median - baseline.read_to_shown_median) < 0.0005);
			else
			{
				CHECK(result.engaged >= result.frames * 99 / 100);
				CHECK(extended->gpu_idle < 0.02 * (extended->now - 100.0));
				CHECK(result.read_to_shown_median < 0.75 * baseline.read_to_shown_median);
				CHECK(result.waited_mean < 0.001);
			}
			finish(off);
			finish(extended);
		}
	}
	/* ---- a display that shows a frame with an aim a whole slot late eight times in 1,000, whatever its lead (a
	120 Hz phone at 60 frames a second did; with no late start it does not): on that grid so few are no reason to
	grow the lead, which did not help on the phone either. They are the late budget's: each stop is longer, and late
	starts end off. Over the run the late frames stay within the budget's number of no late start. Bug class: a stop rule that measures something other than the
	bar the feature is judged by */
	{
		struct load load = { .cpu = 0.0035, .gpu_fixed = 0.0038, .cpu_noise = 0.0003, .gpu_noise = 0.0003 }, load_off = load;
		struct sim *off = run(SIM_OFF, P120, P120, 2.0, 2, &load_off, 72000);
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 2.0, 2, &load, 72000);
		struct sim_result result, baseline;

		off->latch = extended->latch = 0.0045;
		extended->slip_aimed_every = 125;
		extended->slip_aimed_refreshes = 2;
		sim_run(off, 72000);
		sim_run(extended, 72000);
		baseline = sim_measure(off, 600, 72000);
		result = sim_measure(extended, 600, 72000);
		if (verbose)
			pair_row("aimed frames late 8 in 1,000", off, extended, &baseline, &result);
		CHECK(sim_rules(extended)->off && sim_rules(extended)->stops == 7);
		CHECK(fabs(frame_pacer_extended_lead(sim_rules(extended)) - FRAME_PACER_EXTENDED_LEAD) < 1e-12);
		CHECK(result.late <= baseline.late + (FRAME_PACER_EXTENDED_LATE_BUDGET * result.frames) / 1000);
		/* and the last frames are those of no late start */
		result = sim_measure(extended, 66000, 72000);
		CHECK(result.engaged == 0 && result.late == 0);
		finish(off);
		finish(extended);
	}
	/* ---- 30 frames a second on a 120 Hz panel, where a frame can be shown one, two or three panel refreshes late:
	41.7, 50.0 and 58.3 ms after the frame before. The tier's line is one and a half slots, 50.0 ms. One refresh late
	is on time by it and nothing stops. Three is late: eight of those in 1,000 aimed frames stop late starts for
	good, with the late frames inside the budget's number. (With the late budget's line fixed at 1.75 slots, 58.3 ms,
	three refreshes late was the line itself and counted about half the time.) Two refreshes late is the tier's line
	exactly and not over it: the late budget does not count it, as it does not count one panel refresh at 60. Bug
	class: a threshold in units of one thing for events that come in units of another */
	{
		int refreshes;

		/* (a change of display.late_start forgets what the rules learned and keeps a stop for good, at each share of
		the display: the setting changes with the workload, and a display that shows aimed frames late whatever the
		lead was tried again at every map) */
		{
			struct frame_pacer_extended_set set;

			memset(&set, 0, sizeof(set));
			set.shares[1].off = 1;
			set.shares[1].lead = 0.011;
			set.shares[1].margin = 0.004;
			set.shares[0].lead = 0.009;
			set.shares[0].stops = 3;
			frame_pacer_extended_set_reset(&set);
			CHECK(set.shares[1].off && set.shares[1].lead == 0.0 && set.shares[1].margin == 0.0);
			CHECK(!set.shares[0].off && set.shares[0].lead == 0.0 && set.shares[0].stops == 0);
		}
		CHECK(fabs(frame_pacer_extended_late_line(P60, P60) - 1.5 * P60) < 1e-12);
		CHECK(fabs(frame_pacer_extended_late_line(P60, P120) - 1.75 * P60) < 1e-12);
		CHECK(fabs(frame_pacer_extended_late_line(2.0 * P60, P60) - 3.5 * P60) < 1e-12);
		CHECK(fabs(frame_pacer_extended_late_line(4.0 * P120, P120) - 6.5 * P120) < 1e-12);
		CHECK(fabs(frame_pacer_extended_late_line(1.0 / 80.0, 1.0 / 80.0) - 1.5 / 80.0) < 1e-12);
		for (refreshes = 1; refreshes <= 3; refreshes++)
		{
			struct load load = { .cpu = 0.006, .gpu_fixed = 0.012, .cpu_noise = 0.0005, .gpu_noise = 0.0005 }, load_off = load;
			struct sim *off = run(SIM_OFF, P120, P120, 4.0, 2, &load_off, 36000);
			struct sim *extended = run(SIM_EXTENDED, P120, P120, 4.0, 2, &load, 36000);
			struct sim_result result, baseline;
			long index, over = 0;

			off->latch = extended->latch = 0.0045;
			extended->slip_aimed_every = 125;
			extended->slip_aimed_refreshes = refreshes;
			sim_run(off, 36000);
			sim_run(extended, 36000);
			baseline = sim_measure(off, 600, 36000);
			result = sim_measure(extended, 600, 36000);
			/* (judged at the tier's one and a half slots, with a tenth of a millisecond for the clock) */
			for (index = 600; index < 36000; index++)
				over += extended->frames[index].interval > 1.5 * 4.0 * P120 + 0.0001;
			if (verbose)
			{
				char name[64];

				snprintf(name, sizeof(name), "30 on 120 Hz, slips of %d refreshes", refreshes);
				pair_row(name, off, extended, &baseline, &result);
				printf("  over one and a half slots %ld, stops %lu%s\n", over, sim_rules(extended)->stops,
					sim_rules(extended)->off ? " (off)" : "");
			}
			if (refreshes == 3)
			{
				CHECK(sim_rules(extended)->off);
				CHECK(over <= baseline.late + (FRAME_PACER_EXTENDED_LATE_BUDGET * result.frames) / 1000);
			}
			else
			{
				CHECK(sim_rules(extended)->stops == 0 && over <= baseline.late);
				CHECK(result.read_to_shown_median < 0.75 * baseline.read_to_shown_median);
			}
			finish(off);
			finish(extended);
		}
	}
	/* ---- the same display, and for ten minutes a fight every 30 s that takes the GPU to 180% of a slot for 6 s, then
	fifty calm minutes. The frames the fights make late fall in the stops too; counted as the display's own they
	raised the budget for good, and late starts went on at 8 late frames in 1,000 for the rest of the hour. They are
	not counted while the device is under its rate, and what was counted fades: late starts still end off, and the
	calm minutes at the end have the late frames of no late start. Bug class: a baseline measured while the thing it
	is a baseline for is not holding */
	{
		struct load load = { .cpu = 0.0035, .gpu_fixed = 0.0038, .cpu_noise = 0.0003, .gpu_noise = 0.0003, .heavy_every = 30.0,
			.heavy_for = 6.0, .heavy_gpu = 0.030, .heavy_until = 600.0 }, load_off = load;
		struct sim *off = run(SIM_OFF, P120, P120, 2.0, 2, &load_off, 216000);
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 2.0, 2, &load, 216000);
		struct sim_result result, baseline;

		off->latch = extended->latch = 0.0045;
		extended->slip_aimed_every = 125;
		extended->slip_aimed_refreshes = 2;
		sim_run(off, 216000);
		sim_run(extended, 216000);
		baseline = sim_measure(off, 180000, 216000);
		result = sim_measure(extended, 180000, 216000);
		if (verbose)
		{
			pair_row("the same with fights for ten minutes", off, extended, &baseline, &result);
			printf("  the display's own %lu of %lu, budget %d\n", sim_rules(extended)->own_late, sim_rules(extended)->own_shown,
				frame_pacer_extended_budget(sim_rules(extended)));
		}
		CHECK(sim_rules(extended)->off && frame_pacer_extended_budget(sim_rules(extended)) == FRAME_PACER_EXTENDED_LATE_BUDGET);
		CHECK(result.engaged == 0 && result.late <= baseline.late);
		/* (and through the fights the frame rate of no late start, to half a percent) */
		baseline = sim_measure(off, 600, 36000);
		result = sim_measure(extended, 600, 36000);
		CHECK(fabs(result.rate - baseline.rate) < 0.005 * baseline.rate);
		finish(off);
		finish(extended);
	}
	/* ---- a 120 Hz panel at 60 frames a second that shows a frame with an aim one panel refresh late ten times in
	1,000 (a 120 Hz tablet did, fewer than with no late start): those are steps, 25 ms since the frame before, not
	late frames by the tier's rule, and the display's own on that grid. Nothing stops and the lead stays */
	{
		struct load load = { .cpu = 0.0035, .gpu_fixed = 0.0038, .cpu_noise = 0.0003, .gpu_noise = 0.0003 };
		struct sim *extended = run(SIM_EXTENDED, P120, P120, 2.0, 2, &load, 36000);
		struct sim_result result;

		extended->latch = 0.0045;
		extended->slip_aimed_every = 100;
		extended->slip_aimed_refreshes = 1;
		sim_run(extended, 36000);
		result = sim_measure(extended, 600, 36000);
		if (verbose)
			printf("steps: engaged %ld of %ld, late %ld, stops %lu, lead %.1f\n", result.engaged, result.frames, result.late,
				sim_rules(extended)->stops, frame_pacer_extended_lead(sim_rules(extended)) * 1e3);
		CHECK(result.engaged == result.frames && sim_rules(extended)->late == 0 && sim_rules(extended)->stops == 0);
		CHECK(fabs(frame_pacer_extended_lead(sim_rules(extended)) - FRAME_PACER_EXTENDED_LEAD) < 1e-12);
		finish(extended);
	}
	/* ---- a game that goes between a scene class at 30 and one at 60 every ten seconds, on a display that needs a
	frame 5.5 ms early: each share of the display keeps its own lead, found once, and going back to a share finds it
	as it was left */
	{
		struct load load = { .cpu = 0.004, .gpu_fixed = 0.005, .cpu_noise = 0.0003, .gpu_noise = 0.0003 };
		struct sim *extended = run(SIM_EXTENDED, P60, P60, 1.0, 2, &load, 36000);
		struct frame_pacer_extended *at_60 = frame_pacer_extended_of(&extended->extended, frame_pacer_extended_share(1.0));
		struct frame_pacer_extended *at_30 = frame_pacer_extended_of(&extended->extended, frame_pacer_extended_share(2.0));
		double lead_60, lead_30;
		unsigned long stops;
		long span;

		extended->latch = 0.0055;
		for (span = 0; span < 12; span++)
		{
			extended->share = span & 1 ? 2.0 : 1.0;
			sim_run(extended, span & 1 ? 300 : 600);
		}
		CHECK(at_60->lead > FRAME_PACER_EXTENDED_LEAD && at_30->lead > FRAME_PACER_EXTENDED_LEAD);
		CHECK(at_60->lead_failed > 0.0 && at_30->lead_failed > 0.0);
		lead_60 = at_60->lead;
		lead_30 = at_30->lead;
		/* (finding a lead on a 60 Hz grid takes four late frames, one more than the budget lets by: a stop of
		the first length each) */
		stops = at_60->stops + at_30->stops;
		CHECK(stops <= 2);
		for (span = 0; span < 20; span++)
		{
			extended->share = span & 1 ? 2.0 : 1.0;
			sim_run(extended, span & 1 ? 300 : 600);
		}
		if (verbose)
			printf("30 and 60 by turns: lead %.1f then %.1f at 60, %.1f then %.1f at 30; misses %lu at 60, %lu at 30; stops %lu then %lu and %lu, late %lu and %lu, cost misses %lu and %lu, margin %.1f %.1f\n",
				lead_60 * 1e3, at_60->lead * 1e3, lead_30 * 1e3, at_30->lead * 1e3, at_60->misses, at_30->misses, stops, at_60->stops, at_30->stops, at_60->late, at_30->late, at_60->cost_misses, at_30->cost_misses, at_60->margin * 1e3, at_30->margin * 1e3);
		CHECK(at_60->lead == lead_60 && at_30->lead == lead_30 && at_60->stops + at_30->stops == stops);
		finish(extended);
	}
	/* ---- a load that rises by half over two seconds, with no jump rule: the window has each new cost for the
	next start, a late frame on the way grows the cost margin, and nothing stops */
	{
		struct load load = { .cpu = 0.004, .gpu_fixed = 0.001, .gpu_pixels = 0.006, .cpu_noise = 0.0005, .gpu_noise = 0.0005,
			.rise_from = 20.0, .rise_to = 22.0, .fall_from = 1e9, .fall_to = 2e9, .risen = 1.5, .full_pixels = 1.0 };
		struct sim *extended = run(SIM_EXTENDED, P60, P60, 1.0, 2, &load, 3000);
		struct sim_result result;

		extended->latch = 0.0045;
		sim_run(extended, 3000);
		result = sim_measure(extended, 600, 3000);
		if (verbose)
			row("a load rising by half in 2 s", SIM_EXTENDED, extended, 600);
		CHECK(result.engaged == result.frames && sim_rules(extended)->stops == 0);
		CHECK(result.late <= FRAME_PACER_EXTENDED_LATE_BUDGET);
		finish(extended);
	}
	/* ---- the game's own hold (frame_pacer.h): a game that keeps its frame rate by itself holds every frame that
	starts at once for the refresh its share after the last, and one refresh in eight is told a quarter of a 60 Hz
	refresh late (measured on a 120 Hz tablet at 30 frames a second); or it holds by a timer of its own off the
	display's grid and a little slower than it, as a frame rate cap's sleep is. The class: late starts that are off,
	at the run's start, from a cost margin grown to its most, or after a long frame (frame 900), come back within a
	bounded time whatever the display, the frame rate, the frames in flight or the load. Told of a hold on the
	display's grid they are back within two seconds every time, nothing stops, and a frame is shown sooner after its
	input than with no late start. With that hold counted as the frame's work, as it was, no row has one late start
	before the long frame; after it the heavy rows with one frame in flight come back, as the tablet did after a
	hitch: the long frame moves the hold a refresh earlier, and the frame then waits for its slot in Present, which
	was never counted.

	The timer's rows are held to less: a timer slower than the display slides against its refreshes and holds even
	a frame the late start aimed, by a little more each frame, until one is shown late. Told, late starts are back
	within fifteen seconds with nothing stopped; untold, the slide can bring them back by itself, so those rows do
	not show the fault. Only the Mac app holds by a timer (host_frame_rate_limit), and no Mac has a profile that
	turns the extended late start on */
	{
		static const struct { const char *name; double panel, link, share; int limit; double timer, seconds; } displays[] = {
			{ "120 Hz panel, 60 Hz link, 30, one in flight", P120, P60, 2.0, 1, 0.0, 2.0 },
			{ "120 Hz panel, 60 Hz link, 30, two in flight", P120, P60, 2.0, 2, 0.0, 2.0 },
			{ "60 Hz, 30, one in flight", P60, P60, 2.0, 1, 0.0, 2.0 },
			{ "60 Hz, 30, two in flight", P60, P60, 2.0, 2, 0.0, 2.0 },
			{ "120 Hz link, 30, one in flight", P120, P120, 4.0, 1, 0.0, 2.0 },
			{ "120 Hz link, 60, two in flight", P120, P120, 2.0, 2, 0.0, 2.0 },
			{ "60 Hz, 20, one in flight", P60, P60, 3.0, 1, 0.0, 2.0 },
			{ "60 Hz, 60, one in flight", P60, P60, 1.0, 1, 0.0, 2.0 },
			{ "60 Hz, 60, two in flight", P60, P60, 1.0, 2, 0.0, 2.0 },
			{ "60 Hz, 30 by a timer, two in flight", P60, P60, 2.0, 2, 2.0 * P60 + 0.00001, 15.0 },
			{ "60 Hz, 30 by a timer, one in flight", P60, P60, 2.0, 1, 2.0 * P60 + 0.00001, 15.0 },
		};
		static const struct { const char *name; double cpu, gpu; } loads[] = {
			{ "light", 0.004, 0.009 }, { "heavy", 0.007, 0.017 },
		};
		enum { HOLD_TOLD, HOLD_UNTOLD, HOLD_OFF, HOLD_RUNS };
		unsigned display, weight;
		int grown, kind;

		for (display = 0; display < sizeof(displays) / sizeof(displays[0]); display++)
			for (weight = 0; weight < sizeof(loads) / sizeof(loads[0]); weight++)
				for (grown = 0; grown < 2; grown++)
				{
					double slot = displays[display].share * displays[display].link, median[HOLD_RUNS] = { 0.0 };
					/* (a load the rate holds: the heavy one scaled to the slot) */
					double scale = slot < 2.0 * P60 ? slot / (2.0 * P60) : 1.0;
					long bound = (long)(displays[display].seconds / slot);

					for (kind = 0; kind < HOLD_RUNS; kind++)
					{
						struct load load = { .cpu = loads[weight].cpu * scale, .gpu_fixed = loads[weight].gpu * scale,
							.cpu_noise = 0.0005 * scale, .gpu_noise = 0.001 * scale, .spike_frame = 900, .spike_cpu = 0.12 };
						struct sim *sim = run(kind == HOLD_OFF ? SIM_OFF : SIM_EXTENDED, displays[display].panel,
							displays[display].link, displays[display].share, displays[display].limit, &load, 1800);
						struct sim_result result;
						long index, off = 0, longest = 0, engaged = 0, before = 0;

						sim->latch = 0.0045;
						sim->game_hold = 1;
						sim->hold_untold = kind == HOLD_UNTOLD;
						sim->hold_timer = displays[display].timer;
						sim->hold_late_every = 8;
						sim->hold_late = 0.25 * P60;
						if (grown)
						{
							sim_rules(sim)->margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * slot;
							sim_rules(sim)->cost_patience = 3;
						}
						sim_run(sim, 1800);
						for (index = 0; index < 1800; index++)
						{
							off = sim->frames[index].aim > 0.0 ? 0 : off + 1;
							engaged += sim->frames[index].aim > 0.0;
							before += index < 900 && sim->frames[index].aim > 0.0;
							if (off > longest)
								longest = off;
						}
						result = sim_measure(sim, 100, 1800);
						median[kind] = result.read_to_shown_median;
						if (verbose)
							printf("the game's hold, %s: %s, %s%s: engaged %ld of 1800 (%ld before the long frame), longest "
								"spell off %ld frames (bound %ld), stops %lu, late %lu, missed %ld, median %.1f ms\n",
								kind == HOLD_TOLD ? "told" : kind == HOLD_UNTOLD ? "untold" : "no late start",
								displays[display].name, loads[weight].name, grown ? ", margin grown" : "", engaged, before, longest,
								bound, sim_rules(sim)->stops, sim_rules(sim)->late, result.missed,
								result.read_to_shown_median * 1e3);
						if (kind == HOLD_TOLD)
						{
							CHECK(longest <= bound && engaged >= 1800 - 2 * bound);
							CHECK(sim_rules(sim)->stops == 0 && result.missed <= HOLD_MISSED_MOST);
						}
						/* (the fault this class had. Not at a frame every refresh with one frame in flight under the
						heavy load: there a frame's work and the display's latch fill the slot, so the next frame finds
						the one before still in flight and waits for its slot in Present, with no hold to count) */
						else if (kind == HOLD_UNTOLD && displays[display].timer <= 0.0 &&
							!(displays[display].share == 1.0 && displays[display].limit == 1 && weight))
							CHECK(before == 0);
						finish(sim);
					}
					CHECK(median[HOLD_TOLD] < median[HOLD_OFF] - 0.001);
				}
	}
	/* ---- the plain late start (display.late_start = "true", a frame every refresh) keeps the game's hold in its
	cost: a game that holds itself to every refresh lets a frame go at the very refresh a late start would aim to
	show it at. With the hold in the cost, as the host has it, no late start is tried and frames are shown as with no
	late start; with the hold left out, every late start tried is shown after its aim */
	{
		double median[3] = { 0.0 };
		int kind;

		for (kind = 0; kind < 3; kind++)
		{
			struct load load = { .cpu = 0.003, .gpu_fixed = 0.004, .cpu_noise = 0.0003, .gpu_noise = 0.0003 };
			struct sim *sim = run(kind == 2 ? SIM_OFF : SIM_CLASSIC, P60, P60, 1.0, 2, &load, 1800);
			struct sim_result result;

			sim->game_hold = 1;
			sim->hold_untold = kind == 1 ? -1 : 0;
			sim_run(sim, 1800);
			result = sim_measure(sim, 100, 1800);
			median[kind] = result.read_to_shown_median;
			if (verbose)
				printf("the game's hold, plain late start, %s: late starts %lu, shown after their aim %lu, median %.1f ms\n",
					kind == 0 ? "hold in the cost" : kind == 1 ? "hold left out" : "no late start", sim->classic.late_starts,
					sim->classic.misses, result.read_to_shown_median * 1e3);
			if (kind == 0)
				CHECK(sim->classic.late_starts == 0);
			else if (kind == 1)
				CHECK(sim->classic.late_starts > 0 && sim->classic.misses == sim->classic.late_starts);
			finish(sim);
		}
		CHECK(fabs(median[0] - median[2]) < 1e-9);
	}
	/* ---- the rules alone */
	{
		struct frame_pacer_extended late;
		struct frame_pacer_extended_input in = { 10.0, 10.0, P60, P120, 1.0, 2, 0, 0.0, 0.0, 0.0, 0.0 };
		struct frame_pacer_extended_start start;
		int index;

		memset(&late, 0, sizeof(late));
		/* too little history */
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_NO_FIT && start.wait == 0.0 && start.aim == 0.0 && !start.counted);
		for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
			frame_pacer_extended_cost(&late, 0.010, 0.006, 0.004, 0.0);
		/* nothing shown lately: the first refresh of the panel the frame can make */
		in.now = 10.001;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && fabs(start.aim - (10.0 + 2.0 * P120)) < 1e-9);
		CHECK(fabs(start.wait - (start.aim - 0.010 - FRAME_PACER_EXTENDED_LEAD - in.now)) < 1e-9 && fabs(start.allowed - 0.010) < 1e-12);
		CHECK(start.counted && !start.chained);
		/* shown on a panel refresh between the link's (a 60 cap on a 120 Hz panel): a frame one panel refresh late
		missed its aim, though that is half a link period and no late frame by the tier's rule (25 ms since the frame
		before is a step). It cost too much (its GPU work ended under a lead before its aim): the cost margin grows,
		and nothing stops */
		frame_pacer_extended_shown(&late, start.aim, start.aim + P120, 0.001, frame_pacer_extended_step(P60, P120), P60,
			P60 + P120, 1, 10.03);
		CHECK(late.misses == 1 && late.cost_misses == 1 && late.holdoff_until == 0.0 && late.late == 0);
		/* (by what it was late for its cost by, its GPU work having ended 1 ms before its aim where the lead asks 5, and the step) */
		CHECK(fabs(late.margin - (FRAME_PACER_EXTENDED_COST_STEP + FRAME_PACER_EXTENDED_LEAD - 0.001)) < 1e-12 && late.lead_failed == 0.0);
		in.now = 10.04;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && fabs(start.allowed - 0.010 - late.margin) < 1e-12);
		/* the frames behind it, pushed late with it, are the same event */
		frame_pacer_extended_shown(&late, 10.04, 10.04 + P60, 0.006, P120, P60, P60, 1, 10.03 + 3.0 * P60);
		CHECK(late.misses == 1 && late.pushed == 1 && fabs(late.margin - (FRAME_PACER_EXTENDED_COST_STEP + FRAME_PACER_EXTENDED_LEAD - 0.001)) < 1e-12);
		/* a margin that is as long as it may be answers for no more late frames: they are the late budget's */
		late.margin = 0.0;
		/* frames shown late whose GPU end is not known say nothing about the lead: however many, it does not grow */
		{
			struct frame_pacer_extended unknown;
			int late_frames;

			memset(&unknown, 0, sizeof(unknown));
			for (late_frames = 0; late_frames < 3 * FRAME_PACER_EXTENDED_LEAD_MISSES; late_frames++)
				frame_pacer_extended_shown(&unknown, 50.0 + 2.0 * late_frames, 50.0 + 2.0 * late_frames + P60, (double)NAN,
					P120, P60, 2.0 * P60, 0, 50.1 + 2.0 * late_frames);
			CHECK(unknown.misses == 3 * FRAME_PACER_EXTENDED_LEAD_MISSES && unknown.lead_misses == 0);
			CHECK(unknown.lead_failed == 0.0 && fabs(frame_pacer_extended_lead(&unknown) - FRAME_PACER_EXTENDED_LEAD) < 1e-12);
			CHECK(unknown.cost_misses == unknown.misses && unknown.stops == 0);
		}
		/* the late budget: frames with an aim on a device that holds its rate, shown late by the tier's rule (an
		interval over one and a half slots) with neither the lead nor the margin left to answer for them. The budget's
		number among a window change nothing; one more stops late starts, for longer each time the next stop comes
		within a window of starting again, and after the longest stop twice they stay off */
		{
			struct frame_pacer_extended budget;
			struct frame_pacer_extended_input asked = { 0.0, 0.0, P60, 0.0, 1.0, 2, 0, 0.0, 0.0, 0.0, 0.0 };
			double now = 100.0, stop = FRAME_PACER_EXTENDED_STOP;
			int stops = 0;

			memset(&budget, 0, sizeof(budget));
			budget.margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * P60;
			for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
				frame_pacer_extended_cost(&budget, 0.006, 0.003, 0.003, 0.0);
			/* (a frame not the budget's is not counted, however late; nor is a load) */
			frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 3.0 * P60, 0, now);
			frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 0.3, 1, now);
			CHECK(budget.late == 0 && budget.counted == 1);
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
			{
				now += 1.0;
				frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 2.0 * P60, 1, now);
			}
			CHECK(budget.late == FRAME_PACER_EXTENDED_LATE_BUDGET && budget.stops == 0 && budget.holdoff_until == 0.0);
			/* (a window of frames on time later, the budget is whole again) */
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_WINDOW; index++)
				frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, P60, 1, now);
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
			{
				now += 1.0;
				frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 2.0 * P60, 1, now);
			}
			CHECK(budget.stops == 0);
			while (!budget.off && stops < 20)
			{
				/* one more: over the budget */
				now += 1.0;
				frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 2.0 * P60, 1, now);
				stops++;
				CHECK(budget.stops == (unsigned long)stops && fabs(budget.holdoff_until - (now + stop)) < 1e-9);
				asked.now = now + 0.5 * stop;
				CHECK(frame_pacer_extended_wait(&budget, &asked).state == FRAME_PACER_START_HELD);
				/* (frames shown during a stop are not counted) */
				frame_pacer_extended_shown(&budget, 0.0, asked.now, (double)NAN, P60, P60, 2.0 * P60, 1, asked.now);
				CHECK(budget.stops == (unsigned long)stops);
				now += stop;
				if (budget.off)
					break;
				asked.now = now + 0.001;
				CHECK(frame_pacer_extended_wait(&budget, &asked).state == FRAME_PACER_START_ENGAGED);
				/* the budget again, at once */
				for (index = 0; index < FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
				{
					now += 1.0;
					frame_pacer_extended_shown(&budget, 0.0, now, (double)NAN, P60, P60, 2.0 * P60, 1, now);
				}
				stop = stop * 2.0 > FRAME_PACER_EXTENDED_STOP_MAXIMUM ? FRAME_PACER_EXTENDED_STOP_MAXIMUM : stop * 2.0;
			}
			/* 2, 4, 8, 16, 32, 64 and 64 seconds */
			CHECK(budget.off && stops == 7 && stop == FRAME_PACER_EXTENDED_STOP_MAXIMUM);
			asked.now = now + 1000.0;
			CHECK(frame_pacer_extended_wait(&budget, &asked).state == FRAME_PACER_START_HELD);
			/* a stop that comes a window or more after late starts began again is the first length again */
			memset(&budget, 0, sizeof(budget));
			budget.margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * P60;
			for (index = 0; index <= FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
				frame_pacer_extended_shown(&budget, 0.0, 200.0 + index, (double)NAN, P60, P60, 2.0 * P60, 1, 200.0 + index);
			CHECK(budget.stops == 1 && budget.stop == FRAME_PACER_EXTENDED_STOP);
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_WINDOW; index++)
				frame_pacer_extended_shown(&budget, 0.0, 300.0, (double)NAN, P60, P60, P60, 1, 300.0);
			for (index = 0; index <= FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
				frame_pacer_extended_shown(&budget, 0.0, 400.0 + index, (double)NAN, P60, P60, 2.0 * P60, 1, 400.0 + index);
			CHECK(budget.stops == 2 && budget.stop == FRAME_PACER_EXTENDED_STOP);
			/* the display's own late frames, seen while late starts are stopped: one in a window of 1,000 makes the
			budget three; however many, it stays one under the tier's five; frames shown while the device is under
			its rate are not the display's; and what was seen fades as more is */
			memset(&budget, 0, sizeof(budget));
			for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
				frame_pacer_extended_cost(&budget, 0.006, 0.003, 0.003, 0.0);
			budget.off = 1;
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_WINDOW; index++)
				frame_pacer_extended_shown(&budget, 0.0, 600.0 + index, (double)NAN, P60, P60, index == 500 ? 2.0 * P60 : P60, 0,
					600.0 + index);
			CHECK(budget.own_shown == FRAME_PACER_EXTENDED_LATE_WINDOW && budget.own_late == 1);
			CHECK(frame_pacer_extended_budget(&budget) == FRAME_PACER_EXTENDED_LATE_BUDGET + 1);
			budget.own_late = 900;
			CHECK(frame_pacer_extended_budget(&budget) == FRAME_PACER_EXTENDED_LATE_MOST);
			budget.own_late = 1;
			for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
				frame_pacer_extended_cost(&budget, 0.024, 0.019, 0.003, 0.0);
			for (index = 0; index < 100; index++)
				frame_pacer_extended_shown(&budget, 0.0, 2000.0 + index, (double)NAN, P60, P60, 2.0 * P60, 0, 2000.0 + index);
			CHECK(budget.own_shown == FRAME_PACER_EXTENDED_LATE_WINDOW && budget.own_late == 1);
			for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
				frame_pacer_extended_cost(&budget, 0.006, 0.003, 0.003, 0.0);
			for (index = 0; index < 3 * FRAME_PACER_EXTENDED_LATE_WINDOW; index++)
				frame_pacer_extended_shown(&budget, 0.0, 3000.0 + index, (double)NAN, P60, P60, P60, 0, 3000.0 + index);
			CHECK(budget.own_late == 0 && budget.own_shown <= 2 * FRAME_PACER_EXTENDED_LATE_WINDOW);
			/* a late frame that found the cost margin with less than a step left to grow is the budget's: a growth
			cut short answers for nothing */
			memset(&budget, 0, sizeof(budget));
			budget.margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * P60 - 0.5 * FRAME_PACER_EXTENDED_COST_STEP;
			frame_pacer_extended_shown(&budget, 450.0, 450.0 + P60, 0.001, P60, P60, 2.0 * P60, 1, 450.0 + P60);
			CHECK(budget.late == 1 && budget.cost_misses == 1 && budget.margin == FRAME_PACER_EXTENDED_COST_MAXIMUM * P60);
			/* the margin shrinks after frames on time since it last grew, whatever else was shown late meanwhile (a
			display's own late frame among them used to hold it where it was) */
			/* (twice the calm frames: the growth before doubled the wait) */
			for (index = 0; index < 2 * FRAME_PACER_LATE_CALM; index++)
			{
				if (index == 300)
					frame_pacer_extended_shown(&budget, 455.0, 455.0 + P60, 0.006, P120, P60, 2.0 * P60, 0, 455.0 + P60);
				frame_pacer_extended_shown(&budget, 460.0, 460.0, 0.006, P60, P60, P60, 0, 460.0);
			}
			CHECK(fabs(budget.margin - (1.0 - FRAME_PACER_EXTENDED_COST_DECAY) * FRAME_PACER_EXTENDED_COST_MAXIMUM * P60) < 1e-12);
			/* a late frame that grew the cost margin is not the budget's: the margin is the answer to it. The next
			ones within a window are (bug class: an answer that excuses every failure it is given; on an iPad Air 4 a
			frame passed the worst of its window by over 4 ms four times in 1,000) */
			memset(&budget, 0, sizeof(budget));
			frame_pacer_extended_shown(&budget, 500.0, 500.0 + P60, 0.004, P60, P60, 2.0 * P60, 1, 500.0 + P60);
			CHECK(budget.late == 0 && budget.cost_misses == 1 && fabs(budget.margin - 0.0015) < 1e-12);
			for (index = 1; index < 2 * FRAME_PACER_EXTENDED_LATE_BUDGET; index++)
				frame_pacer_extended_shown(&budget, 500.0 + index, 500.0 + index + P60, 0.004, P60, P60, 2.0 * P60, 1,
					500.0 + index + P60);
			CHECK(budget.late == 2 * FRAME_PACER_EXTENDED_LATE_BUDGET - 1 && budget.cost_misses == 2 * FRAME_PACER_EXTENDED_LATE_BUDGET);
			CHECK(budget.stops == 1);
			/* and a late frame a window of counted frames after the growth that was let go is let go again */
			memset(&budget, 0, sizeof(budget));
			frame_pacer_extended_shown(&budget, 600.0, 600.0 + P60, 0.004, P60, P60, 2.0 * P60, 1, 600.0 + P60);
			for (index = 0; index < FRAME_PACER_EXTENDED_LATE_WINDOW; index++)
				frame_pacer_extended_shown(&budget, 601.0 + index, 601.0 + index, 0.006, P60, P60, P60, 1, 601.0 + index);
			frame_pacer_extended_shown(&budget, 2000.0, 2000.0 + P60, 0.004, P60, P60, 2.0 * P60, 1, 2000.0 + P60);
			CHECK(budget.late == 0 && budget.cost_misses == 2);
		}
		/* each frame's GPU sum by its slot's tag: a late buffer of a frame whose slot went to the frame eight later is
		counted toward nothing, and a take for a frame that never added is 0 */
		{
			_Atomic uint64_t slot;
			unsigned long frame = 13, later = frame + FRAME_PACER_EXTENDED_FRAMES;

			atomic_init(&slot, 0);
			frame_pacer_gpu_add(&slot, frame, 3000000);
			frame_pacer_gpu_add(&slot, frame, 2000000);
			CHECK(frame_pacer_gpu_take(&slot, frame) == 5000000 && frame_pacer_gpu_take(&slot, frame) == 0);
			frame_pacer_gpu_add(&slot, frame, 1000000);
			frame_pacer_gpu_add(&slot, later, 4000000);
			frame_pacer_gpu_add(&slot, frame, 7000000);
			CHECK(frame_pacer_gpu_take(&slot, frame) == 0 && frame_pacer_gpu_take(&slot, later) == 4000000);
			CHECK(frame_pacer_gpu_take(&slot, later + FRAME_PACER_EXTENDED_FRAMES) == 0);
			frame_pacer_gpu_add(&slot, frame + 2 * FRAME_PACER_EXTENDED_FRAMES, 0xffffffffu);
			frame_pacer_gpu_add(&slot, frame + 2 * FRAME_PACER_EXTENDED_FRAMES, 5);
			CHECK(frame_pacer_gpu_take(&slot, frame + 2 * FRAME_PACER_EXTENDED_FRAMES) == 0xffffffffu);
			/* the frame number's low 32 bits wrap: a late buffer of the frame before the wrap is still dropped */
			{
				unsigned long before = 0xfffffff8ul, after = before + FRAME_PACER_EXTENDED_FRAMES;

				atomic_init(&slot, 0);
				frame_pacer_gpu_add(&slot, before, 1000000);
				frame_pacer_gpu_add(&slot, after, 6000000);
				frame_pacer_gpu_add(&slot, before, 9000000);
				CHECK(frame_pacer_gpu_take(&slot, after) == 6000000 && frame_pacer_gpu_take(&slot, before) == 0);
			}
		}
		/* the frames between Present and shown, by number (what the host keeps): a place goes to the frame
		FRAME_PACER_EXTENDED_FRAMES later, after which the earlier frame's reports are a frame that is gone */
		{
			struct frame_pacer_extended_set set;
			struct frame_pacer_extended *rules = frame_pacer_extended_of(&set, 0);
			struct frame_pacer_extended_frames frames;
			unsigned long first = 5, wrapped = first + FRAME_PACER_EXTENDED_FRAMES;
			double expected, soonest;

			memset(&set, 0, sizeof(set));
			memset(&frames, 0, sizeof(frames));
			CHECK(!frame_pacer_extended_frames_find(&frames, first) && !frame_pacer_extended_frames_find(&frames, 0));
			frame_pacer_extended_gpu_free(rules, &frames, &expected, &soonest);
			CHECK(expected == 0.0 && soonest == 0.0);
			/* (a report for a frame never added counts nothing) */
			frame_pacer_extended_frame_finished(&set, &frames, first, 60.008, 0.004, 0.0);
			CHECK(rules->count == 0);
			frame_pacer_extended_frames_add(&frames, first, 60.0, 0.003, 0.0, 60.0 + P60, 0.008, 0, 1, 0);
			CHECK(frame_pacer_extended_frames_find(&frames, first) && !frame_pacer_extended_frames_find(&frames, wrapped));
			/* the shown notice before the GPU's report (the handlers are on different threads): the frame was late, and
			with its GPU end unknown that says nothing about the lead */
			frame_pacer_extended_frame_shown(&set, frame_pacer_extended_frames_find(&frames, first), 60.0 + P60,
				60.0 + 2.0 * P60, 2.0 * P60, P60, P60, 1.0, 60.04);
			CHECK(rules->misses == 1 && rules->lead_misses == 0);
			/* the frame before it is not known: its wait for the GPU cannot be told from its work, and its report
			counts nothing but its GPU end */
			frame_pacer_extended_frame_finished(&set, &frames, first, 60.008, 0.004, 0.001);
			CHECK(rules->count == 0 && fabs(frame_pacer_extended_frames_find(&frames, first)->gpu_end - 60.008) < 1e-12);
			/* a frame shown late whose GPU ended a full lead before its aim is the lead's failure */
			frame_pacer_extended_frame_shown(&set, frame_pacer_extended_frames_find(&frames, first), 60.008 + 0.006,
				60.008 + 0.006 + P60, 2.0 * P60, P60, P60, 1.0, 62.0);
			CHECK(rules->misses == 2 && rules->lead_misses == 1);
			/* the next frame, handed to the GPU after the first one's end: its work is its own, 8 ms from its start
			less a millisecond waiting for the display. Until its report the GPU is expected free its Present and
			the mean GPU time on (none known yet: its Present) */
			frame_pacer_extended_frames_add(&frames, first + 1, 60.010, 0.003, 0.0, 0.0, 0.0, 0, 0, 0);
			frame_pacer_extended_gpu_free(rules, &frames, &expected, &soonest);
			CHECK(fabs(expected - 60.013) < 1e-12 && fabs(soonest - 60.013) < 1e-12);
			frame_pacer_extended_frame_finished(&set, &frames, first + 1, 60.018, 0.004, 0.001);
			CHECK(rules->count == 1 && fabs(rules->work[0] - 0.007) < 1e-12 && fabs(rules->gpu[0] - 0.004) < 1e-12 &&
				fabs(rules->cpu[0] - 0.003) < 1e-12);
			frame_pacer_extended_gpu_free(rules, &frames, &expected, &soonest);
			CHECK(fabs(expected - 60.018) < 1e-12);
			/* the one after was handed over 5 ms before the GPU finished that one: the 5 ms are its wait for the GPU,
			not its work (bug class: a cost that includes time spent waiting for what the start itself moves). It was
			a chained start, which the wait trims later by a twentieth of what is over the wait it holds */
			frame_pacer_extended_frames_add(&frames, first + 2, 60.010, 0.003, 0.0, 0.0, 0.0, 0, 0, 1);
			frame_pacer_extended_gpu_free(rules, &frames, &expected, &soonest);
			CHECK(fabs(expected - 60.022) < 1e-12 && fabs(soonest - 60.022) < 1e-12);
			frame_pacer_extended_frame_finished(&set, &frames, first + 2, 60.023, 0.005, 0.0);
			CHECK(rules->count == 2 && fabs(rules->work[1] - 0.008) < 1e-12 && fabs(rules->gpu_wait - 0.005) < 1e-12);
			CHECK(fabs(rules->trim - 0.05 * (0.005 - FRAME_PACER_EXTENDED_GPU_WAIT)) < 1e-12);
			/* and the GPU waited 2 ms for the next chained one: its start comes earlier by twice that at once */
			rules->trim = 0.0;
			frame_pacer_extended_frames_add(&frames, first + 3, 60.022, 0.003, 0.0, 0.0, 0.0, 0, 0, 1);
			frame_pacer_extended_frame_finished(&set, &frames, first + 3, 60.030, 0.005, 0.0);
			CHECK(fabs(rules->work[2] - 0.008) < 1e-12 && fabs(rules->trim + 0.004) < 1e-12);
			/* (one that waited in its Present was not kept from the GPU by its start: no trim) */
			frame_pacer_extended_frames_add(&frames, first + 4, 60.030, 0.003, 0.0, 0.0, 0.0, 0, 0, 1);
			frame_pacer_extended_frame_finished(&set, &frames, first + 4, 60.045, 0.005, 0.004);
			CHECK(fabs(rules->trim + 0.004) < 1e-12);
			/* a frame started by another share's rules reports to them */
			frame_pacer_extended_frames_add(&frames, first + 5, 60.040, 0.003, 0.0, 0.0, 0.0, 1, 0, 0);
			frame_pacer_extended_frame_finished(&set, &frames, first + 5, 60.052, 0.005, 0.0);
			CHECK(rules->count == 4 && frame_pacer_extended_of(&set, 1)->count == 1);
			CHECK(frame_pacer_extended_share(1.0) == 0 && frame_pacer_extended_share(2.0) == 1 &&
				frame_pacer_extended_share(9.0) == FRAME_PACER_EXTENDED_SHARES - 1 && frame_pacer_extended_share(0.2) == 0);
			/* its place taken by the frame eight later, its own reports find nothing */
			frame_pacer_extended_frames_add(&frames, wrapped, 61.0, 0.003, 0.0, 0.0, 0.0, 0, 0, 0);
			CHECK(!frame_pacer_extended_frames_find(&frames, first));
			CHECK(frame_pacer_extended_frames_find(&frames, wrapped)->began == 61.0 &&
				frame_pacer_extended_frames_find(&frames, wrapped)->gpu_end == 0.0);
			frame_pacer_extended_frame_finished(&set, &frames, first, 61.5, 0.004, 0.0);
			CHECK(rules->count == 4);
		}
		/* the frames in flight the rules are asked about: those handed to the display less the highest shown */
		{
			struct frame_pacer_extended_input asked = frame_pacer_extended_asked(70.0, 69.99, P120, P120, 2.0, 2, 1002, 1000,
				69.98, frame_pacer_extended_slot_least(60), 70.004, 70.002);

			CHECK(asked.in_flight == 2 && asked.limit == 2 && asked.share == 2.0 && asked.shown_last == 69.98 &&
				asked.slot_least == 0.98 / 60.0 && asked.now == 70.0 && asked.refresh == 69.99 && asked.gpu_free == 70.004 &&
				asked.gpu_soonest == 70.002);
			CHECK(frame_pacer_extended_slot_least(0) == 0.0 && frame_pacer_extended_slot_least(30) == 0.98 / 30.0);
		}
		/* frames shown late with their GPU work done a lead ahead: a few among many aimed frames are the display's
		own, and the lead stays */
		for (index = 0; index < FRAME_PACER_EXTENDED_LEAD_MISSES - 1; index++)
			frame_pacer_extended_shown(&late, 12.0 + index, 12.0 + index + P60, 0.0051, P60, P60, 2.0 * P60, 0, 12.1 + index);
		CHECK(late.misses == 1 + FRAME_PACER_EXTENDED_LEAD_MISSES - 1 && late.lead_failed == 0.0);
		for (index = 0; index < FRAME_PACER_EXTENDED_LEAD_WINDOW; index++)
			frame_pacer_extended_shown(&late, 30.0, 30.0, 0.0051, P60, P60, P60, 1, 30.1);
		frame_pacer_extended_shown(&late, 31.0, 31.0 + P60, 0.0051, P60, P60, 2.0 * P60, 0, 31.1);
		CHECK(late.lead_failed == 0.0 && late.lead_misses == 1);
		/* a ready frame shown half a panel refresh after its aim (a phone at 60 on its 120 Hz panel: 4.173 ms against
		the 4.167 ms line for a late frame): the display's timing, however many there are. They are not lead misses,
		nothing stops and the lead stays; a whole refresh late with the same slack still counts */
		{
			struct frame_pacer_extended wobble = { 0 };

			for (index = 0; index < 4 * FRAME_PACER_EXTENDED_LEAD_MISSES; index++)
				frame_pacer_extended_shown(&wobble, 40.0 + index, 40.0 + index + 0.004173, 0.013, P120, P60, P60 + 0.004173, 1,
					40.1 + index);
			CHECK(wobble.misses == 4 * FRAME_PACER_EXTENDED_LEAD_MISSES && wobble.wobbles == wobble.misses);
			CHECK(wobble.lead_misses == 0 && wobble.lead_failed == 0.0 && wobble.holdoff_until == 0.0 && wobble.stops == 0);
			CHECK(frame_pacer_extended_lead(&wobble) == FRAME_PACER_EXTENDED_LEAD && wobble.late == 0);
			frame_pacer_extended_shown(&wobble, 90.0, 90.0 + 0.004160, 0.013, P120, P60, P60, 1, 90.1);
			CHECK(wobble.misses == 4 * FRAME_PACER_EXTENDED_LEAD_MISSES);
			frame_pacer_extended_shown(&wobble, 91.0, 91.0 + P120, 0.013, P120, P60, P60 + P120, 1, 91.1);
			CHECK(wobble.lead_misses == 1 && wobble.wobbles == 4 * FRAME_PACER_EXTENDED_LEAD_MISSES);
		}
		/* enough of them among a window of aimed frames: the lead is too short. It grows, and the shrink stops a
		margin over the one that failed. (These frames are passed as not the budget's, to show the lead's rule alone;
		the display that keeps showing aimed frames late, below, has both) */
		for (index = 0; index < FRAME_PACER_EXTENDED_LEAD_MISSES - 1; index++)
			frame_pacer_extended_shown(&late, 32.0 + index, 32.0 + index + P60, 0.0051, P60, P60, 2.0 * P60, 0, 32.1 + index);
		CHECK(late.holdoff_until == 0.0 && late.stops == 0);
		CHECK(fabs(late.lead_failed - 0.005) < 1e-12 && fabs(frame_pacer_extended_lead(&late) - 0.007) < 1e-12);
		for (index = 0; index < 8; index++)
			frame_pacer_extended_shrink(&late);
		CHECK(fabs(frame_pacer_extended_lead(&late) - (0.005 + FRAME_PACER_EXTENDED_LEAD_MARGIN)) < 1e-12);
		late.lead = late.lead_failed = 0.0;
		late.margin = 0.0;
		memset(late.late_at, 0, sizeof(late.late_at));
		/* frames with a late start measured more than the ones that start at once: the next start allows for the
		worst of the last of them */
		frame_pacer_extended_cost(&late, 0.012, 0.006, 0.004, 0.010);
		for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
			frame_pacer_extended_cost(&late, 0.010, 0.006, 0.004, 0.0);
		in.now = 14.0;
		in.refresh = 14.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && fabs(start.allowed - 0.012) < 1e-12);
		memset(late.aimed, 0, sizeof(late.aimed));
		/* frames in flight own the next slots: with the last frame shown at 20.0 and two in flight, the frame's
		slot is the third after it, whatever it could make */
		in.now = 20.001;
		in.refresh = 20.0;
		in.panel = 0.0;
		in.in_flight = 2;
		in.shown_last = 20.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && fabs(start.aim - (20.0 + 3.0 * P60)) < 1e-9);
		/* the next frame's is the one after its aim, though the shown notices have not caught up */
		in.now = start.aim - 0.012;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(fabs(start.aim - (20.0 + 4.0 * P60)) < 1e-9);
		/* a share of two: every second refresh, counted from the last frame shown, and a refresh between is not
		taken even when the frame could make it */
		in.share = 2.0;
		in.in_flight = 0;
		in.shown_last = 30.0 + P60;
		in.now = 30.0 + P60 + 0.001;
		in.refresh = 30.0 + P60;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(fabs(start.aim - (30.0 + 3.0 * P60)) < 1e-9);
		/* display.late_start_rate: a frame whose share of the display is shorter than the rate's slot starts at once
		and is not the late budget's; at the rate's slot or longer it has its aim */
		in.slot_least = frame_pacer_extended_slot_least(30);
		late.last_aim = 0.0;
		CHECK(frame_pacer_extended_wait(&late, &in).state == FRAME_PACER_START_ENGAGED);
		in.share = 1.0;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_NO_FIT && start.wait == 0.0 && !start.counted);
		in.slot_least = 0.0;
		/* frames in flight that are never shown must not hold the game: a guess over the limit's slots and one away
		starts at once */
		in.in_flight = 6;
		in.limit = 0;
		in.shown_last = in.now - 0.001;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_NO_FIT && start.wait == 0.0);
		/* with a limit, no more frames count as in flight than it lets be: a count that is wrong cannot push the aim
		past the limit's slots */
		in.limit = 2;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && start.aim < in.shown_last + 3.5 * P60);
		/* behind for its own work: with the last slot spoken for a refresh ago and a budget of 15 ms, the frame cannot
		make the slot after it and the GPU is free. It does not sleep toward a later one: it starts at once with no
		aim */
		in.in_flight = 0;
		in.shown_last = in.now - 0.010;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_NO_FIT && start.wait == 0.0 && start.aim == 0.0 && late.behind == 1);
		/* behind for the GPU's: the frame could make its own slot, the next after one shown 2 ms ago, but the GPU is
		busy until 9 ms from now and needs 6 more and the lead. It gets the first refresh the GPU can finish it for,
		and starts so that its Present meets the soonest the GPU can be free (bug class: a start timed for a refresh
		alone leaves the GPU idle below the frame rate). The device holds its rate on the mean, so this is behind one
		long frame: the frame is not the late budget's, and the cost margin does not grow for it (the long frame grows
		it by its own size if it is shown late; grown here by a step a time, with the margin counted in the GPU's
		time too, each growth made more frames look too late) */
		in.shown_last = in.now - 0.002;
		in.refresh = in.shown_last;
		in.gpu_free = in.now + 0.009;
		in.gpu_soonest = in.now + 0.008;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && start.chained && !start.counted && late.below == 1);
		CHECK(fabs(start.aim - (in.shown_last + 2.0 * P60)) < 1e-9 && late.chain == FRAME_PACER_EXTENDED_CHAIN);
		CHECK(fabs(start.wait - (0.008 - 0.004)) < 1e-9 && late.margin == 0.0);
		/* the frames after it keep the chained start while it helps, each on its own slot and the budget's again */
		in.gpu_free = in.gpu_soonest = 0.0;
		in.shown_last = in.now - 0.001;
		in.refresh = in.shown_last;
		late.last_aim = 0.0;
		late.margin = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && start.chained && start.counted && start.wait == 0.0);
		CHECK(late.chain == FRAME_PACER_EXTENDED_CHAIN - 1);
		late.chain = 0;
		/* an 80 Hz link on a 120 Hz panel: the link's refreshes are not all the panel's, so the grid is the link's */
		CHECK(frame_pacer_extended_step(1.0 / 80.0, P120) == 1.0 / 80.0);
		CHECK(frame_pacer_extended_step(P60, P120) == P120 && frame_pacer_extended_step(P120, P120) == P120);
		/* the display's own late frames go with the grid's rate: 4 in 1,000 on a 60 Hz grid, 16 on a 120 Hz one */
		CHECK(frame_pacer_extended_lead_misses(P60) == FRAME_PACER_EXTENDED_LEAD_MISSES &&
			frame_pacer_extended_lead_misses(P120) == FRAME_PACER_EXTENDED_LEAD_MISSES_MOST &&
			frame_pacer_extended_lead_misses(1.0 / 30.0) == FRAME_PACER_EXTENDED_LEAD_MISSES_LEAST);
		/* more pixels: the GPU's part of every cost in the window grows by the ratio; fewer change nothing */
		frame_pacer_extended_scale(&late, 1.5);
		CHECK(fabs(frame_pacer_extended_worst(late.gpu, late.count) - 0.009) < 1e-12);
		CHECK(fabs(frame_pacer_extended_worst(late.work, late.count) - 0.013) < 1e-12);
		frame_pacer_extended_scale(&late, 0.5);
		CHECK(fabs(frame_pacer_extended_worst(late.gpu, late.count) - 0.009) < 1e-12);
		/* one frame's GPU time over a slot while the mean is under: the device holds its rate, and the frame still has
		its aim (bug class: a decision about a sustained state made from the worst single frame) */
		frame_pacer_extended_cost(&late, 0.022, 0.017, 0.004, 0.0);
		in.shown_last = 0.0;
		late.last_aim = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && start.counted);
		/* with one frame in flight that GPU time and the lead pass the one slot: whatever its start the frame's
		Present waits for the frame before to be shown. No fit */
		in.limit = 1;
		late.last_aim = 0.0;
		CHECK(frame_pacer_extended_wait(&late, &in).state == FRAME_PACER_START_NO_FIT);
		in.limit = 2;
		/* the mean over a slot: below its rate. The frame has its aim and is not the late budget's, and a frame late
		for its cost there grows no margin */
		for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
			frame_pacer_extended_cost(&late, 0.024, 0.019, 0.004, 0.0);
		late.last_aim = 0.0;
		late.margin = 0.0;
		start = frame_pacer_extended_wait(&late, &in);
		CHECK(start.state == FRAME_PACER_START_ENGAGED && !start.counted);
		frame_pacer_extended_shown(&late, 95.0, 95.0 + P60, 0.001, P60, P60, 2.0 * P60, 0, 95.1);
		if (verbose && !(late.margin == 0.0 && late.late == 0))
			printf("below rate: margin %.4f late %lu\n", late.margin * 1e3, late.late);
		CHECK(late.margin == 0.0 && late.late == 0);
		/* a load is not a frame */
		{
			struct frame_pacer_extended loads;

			memset(&loads, 0, sizeof(loads));
			frame_pacer_extended_cost(&loads, 0.0074, 0.003, 0.003, 0.005);
			frame_pacer_extended_cost(&loads, 0.5, 0.003, 0.003, 0.005);
			CHECK(loads.count == 1);
		}
	}
	if (failures)
		return 1;
	printf("frame_pacer_sim_probe: ok\n");
	return 0;
}
