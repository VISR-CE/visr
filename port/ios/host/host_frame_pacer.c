/* The frame pacer (host_frame_pacer.h): the waiting, the settings and the
log around frame_pacer.h's rules. */
#include "host_frame_pacer.h"

#if HALO_FRAME_PACING

#include "frame_pacer.h"
#include "frame_pacer_adapt.h"
#include "host_config.h"
#include "../../linux/src/late_start_mode.h"
#include "ios_host.h"

#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

/* host_gpu.c's, which writes the guest's log */
void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));

/* a frame goes ahead without a slot after this long: the window may be
hidden, and a presented notice that never comes mustn't stop the game */
#define SLOT_WAIT_SECONDS 0.1
/* the display isn't refreshing (the background) after this long */
#define BLANK_WAIT_NANOSECONDS 50000000L

enum { LATE_START_OFF, LATE_START_CLASSIC, LATE_START_EXTENDED };

static struct
{
	int started;
	int system_wanted;               /* display.frame_source = "system", and frames wait for the display */
	int system_source;               /* the renderer's system pacer runs: no slots or spacing of ours */
	int in_flight;                   /* display.frames_in_flight (0: no limit) */
	int in_flight_at_30;             /* display.frames_in_flight_at_30 in force (host_frames_in_flight_scene); 0: none */
	int spacing;                     /* display.frame_spacing */
	int times;                       /* debug.present_times */
	double load;                     /* debug.frame_load_cpu, in seconds */
	pthread_mutex_t lock;
	pthread_cond_t shown_or_ticked;
	struct frame_pacer_flight flight;
	struct frame_pacer_blank blank;
	struct frame_pacer_shown shown;
	double period;                   /* the display's refresh period, seconds; 0 unknown */
	double panel;                    /* the panel's own period where it is shorter (frame_pacer_panel_period); 0 */
	double refresh;                  /* the time of the display's latest refresh; 0 none yet */
	int late_start;                  /* display.late_start: LATE_START_OFF, _CLASSIC or _EXTENDED */
	int late_start_asked;            /* the setting's, which frame_pacer_late_start_toggle returns to */
	double late_start_slot;          /* the extended late start's shortest slot (frame_pacer.h's slot_least); 0 none */
	int late_start_rate;             /* the frame rate that slot is for (display.late_start_rate in force); 0 none */
	int late_start_told;             /* the game handed over the value in force (host_late_start_scene) */
	int late_start_told_mode, late_start_told_rate; /* what it handed over last */
	struct frame_pacer_late late;
	struct frame_pacer_extended_set extended; /* each share of the display's rules (frame_pacer_extended_of) */
	/* frames handed to the display, and the highest of them known shown or dropped: the difference is the frames in
	flight, whatever the limit, and a shown notice that never comes is made up by the next one */
	unsigned long handed, shown_highest;
	unsigned long handed_before;     /* the frames handed to the display when the pacer last started: the run before's */
	double shown_latest;             /* the latest time a frame was shown, only ever later; 0 none */
	struct frame_pacer_extended_frames costs; /* the frames whose GPU work or shown notice is still to come */
	double frame_started;            /* when this frame's work began (frame_pacer_frame_start); 0 unknown */
	double frame_held;               /* the game's own hold of this frame so far (frame_pacer_frame_held) */
	double held_total;               /* the holds of the frames since the last log line, and how many frames had one */
	unsigned long held_frames;
	double frame_aim;                /* the refresh this frame's late start aimed at; 0 none */
	double frame_allowed;            /* the cost its late start allowed for; 0 none */
	int frame_state;                 /* frame_pacer_start_state */
	int frame_place;                 /* whose rules started it (frame_pacer_extended_share) */
	int frame_counted, frame_chained; /* struct frame_pacer_extended_start's */
	double gpu_time;                 /* the renderer's latest (frame_pacer_gpu_time) */
	int waited_for_display;          /* the last frame presented waited for the display */
	double load_every;               /* debug.frame_load_every, seconds: the made-up load is on in every other span */
	double load_from;
	unsigned long reported;          /* shown.frames at the last report */
	int drops;                       /* a frame with every slot taken may give up its present (frame_pacer_slot_wait) */
	double backlog_since;            /* when frames began finding every slot taken; 0 none */
	unsigned long given_up;          /* presents given up since the last report */
	unsigned long slot_waits;        /* frames shown since the last report that waited for a slot with a frame in flight */
	int adaptive;                    /* the limit moves between in_flight and two (frame_pacer_adapt.h) */
	struct frame_pacer_adapt adapt;
	unsigned long last_granted;      /* the number of the latest frame to take a slot */
	unsigned long drain_through;     /* frames up to this number took their slot under the limit before a change */
} pacer = { .lock = PTHREAD_MUTEX_INITIALIZER, .shown_or_ticked = PTHREAD_COND_INITIALIZER };

/* CACurrentMediaTime's clock, which a display link's and a drawable's times use */
static double now_seconds(void)
{
	return (double)clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1e9;
}

static void deadline_after(struct timespec *deadline, long nanoseconds)
{
	clock_gettime(CLOCK_REALTIME, deadline);
	deadline->tv_nsec += nanoseconds;
	if (deadline->tv_nsec >= 1000000000L)
	{
		deadline->tv_nsec -= 1000000000L;
		deadline->tv_sec++;
	}
}

/* the frames in flight rule for the encode thread mode in force: display.frames_in_flight's value, whether the adaptive
rule runs, the limit it starts from. system_wanted: the system's pacer keeps its own queue, so the limit stays fixed. */
struct in_flight_plan
{
	int fixed, limit, adaptive, start;
};

static struct in_flight_plan in_flight_plan(const char *value, int system_wanted)
{
	struct in_flight_plan plan;

	plan.fixed = frame_pacer_in_flight_setting(value, frame_pacer_in_flight_default(host_gpu_encode_thread_on()));
	plan.adaptive = frame_pacer_in_flight_adaptive(value, host_gpu_encode_thread_on());
	plan.limit = plan.adaptive ? 1 : plan.fixed;
#if TARGET_OS_SIMULATOR
	/* a simulator's drawables never say when they were shown */
	plan.limit = 0;
	plan.adaptive = 0;
#endif
	/* (adaptive: start at two, which measures what one would need, and go to one when it fits) */
	plan.start = plan.adaptive ? 2 : plan.limit;
	/* (the system's pacer keeps its own queue: the limit it is given stays fixed, as before "auto") */
	if (system_wanted && plan.adaptive)
	{
		plan.adaptive = 0;
		plan.limit = plan.start = plan.fixed;
	}
	return plan;
}

/* (the system's pacer shows one frame a refresh: no cap, no "unlimited") */
static int system_pacer_wanted(void)
{
	char value[16];

	host_config_string("display.frame_source", "", value, sizeof(value));
	return !strcmp(value, "system") && !host_frame_rate_unlimited() && host_frame_rate_cap() == 0.0;
}

/* (under the lock, or before the pacer runs) display.late_start in force: mode as frame_pacer_late_start_mode names
it, rate display.late_start_rate's. Empty is the platform's: the late start as it was in the Mac app, where it was
measured first, and none on an iPhone, iPad or Apple TV, where a device profile turns the extended one on */
static void late_start_apply(int mode, int rate)
{
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
	if (mode == FRAME_PACER_LATE_START_UNSET)
		mode = FRAME_PACER_LATE_START_CLASSIC;
#endif
	pacer.late_start = mode == FRAME_PACER_LATE_START_CLASSIC ? LATE_START_CLASSIC :
		mode == FRAME_PACER_LATE_START_EXTENDED || mode == FRAME_PACER_LATE_START_EXTENDED_ALL ? LATE_START_EXTENDED :
		LATE_START_OFF;
	/* ("extended": at display.late_start_rate frames a second and under; "extended_all": at any rate, for measuring) */
	pacer.late_start_rate = mode == FRAME_PACER_LATE_START_EXTENDED ? (rate > 0 ? rate : FRAME_PACER_EXTENDED_RATE) : 0;
	pacer.late_start_slot = frame_pacer_extended_slot_least(pacer.late_start_rate);
#if TARGET_OS_SIMULATOR
	/* (a simulator's drawables never say when they were shown: nothing to aim at) */
	if (pacer.late_start == LATE_START_EXTENDED)
		pacer.late_start = LATE_START_OFF;
#endif
	/* (after the simulator's rule, so a toggle cannot turn the extended late start on there) */
	pacer.late_start_asked = pacer.late_start;
}

static void late_start_log(const char *from)
{
	if (pacer.late_start != LATE_START_EXTENDED)
		platform_log("frame pacer: late start %s (%s)", pacer.late_start ? "on" : "off", from);
	else if (pacer.late_start_rate > 0)
		platform_log("frame pacer: late start extended, at %d frames a second and under (%s)", pacer.late_start_rate, from);
	else
		platform_log("frame pacer: late start extended, at any frame rate (%s)", from);
}

void frame_pacer_start(int fixed_timestep)
{
	char value[16];
	struct in_flight_plan plan;
	int limit, adaptive, start_limit, system;

	if (fixed_timestep)
		return;
	host_config_string("display.frames_in_flight", "", value, sizeof(value));
	system = system_pacer_wanted();
	plan = in_flight_plan(value, system);
	limit = plan.limit;
	adaptive = plan.adaptive;
	start_limit = plan.start;
	pthread_mutex_lock(&pacer.lock);
	/* (started again after frame_pacer_stop: frames from before hold no slot) */
	memset(&pacer.flight, 0, sizeof(pacer.flight));
	pacer.in_flight = limit;
	pacer.flight.limit = start_limit;
	pacer.adaptive = adaptive;
	frame_pacer_adapt_reset(&pacer.adapt, limit, adaptive ? 2 : limit);
	pacer.last_granted = pacer.drain_through = 0;
	pacer.spacing = host_config_boolean("display.frame_spacing", 1);
	pacer.system_wanted = system;
	pacer.times = host_config_boolean("debug.present_times", 0);
	pacer.load = host_config_real("debug.frame_load_cpu", 0.0) / 1e3;
	pacer.load_every = host_config_real("debug.frame_load_every", 0.0);
	pacer.load_from = now_seconds();
	/* (the base configuration's value, until the game hands over the one in force for the workload context and scene
	class, which a device profile may set: host_late_start_scene. A restart keeps what the game said last) */
	if (pacer.late_start_told)
		late_start_apply(pacer.late_start_told_mode, pacer.late_start_told_rate);
	else
	{
		host_config_string("display.late_start", "", value, sizeof(value));
		late_start_apply(frame_pacer_late_start_mode(value), host_config_integer("display.late_start_rate",
			FRAME_PACER_EXTENDED_RATE));
	}
	memset(&pacer.extended, 0, sizeof(pacer.extended));
	memset(&pacer.costs, 0, sizeof(pacer.costs));
	/* (the count goes on through a restart, so a shown notice still to come for a frame of the run before cannot be
	taken for one of this run's: none of this run's are in flight yet) */
	pacer.handed_before = pacer.shown_highest = pacer.handed;
	pacer.shown_latest = 0.0;
	/* (the hold has been seen only on the Mac, where other windows share the window server: frame_pacer_slot_wait) */
#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
	pacer.drops = 1;
#else
	pacer.drops = 0;
#endif
	pacer.backlog_since = 0.0;
	pacer.started = 1;
	pthread_mutex_unlock(&pacer.lock);
	platform_log("frame pacer: %d frame%s in flight%s, frame spacing %s%s (display.frames_in_flight, display.frame_spacing)",
		start_limit, start_limit == 1 ? "" : "s", adaptive ? ", one while it fits" : limit ? "" :
		" (no limit: the renderer's own queue)", pacer.spacing ? "on" : "off", pacer.times ? "; debug.present_times" : "");
	late_start_log("display.late_start");
	if (pacer.load > 0.0)
		platform_log("frame pacer: debug.frame_load_cpu spins %.1f ms in every frame%s", pacer.load * 1e3,
			pacer.load_every > 0.0 ? ", on and off (debug.frame_load_every)" : "");
}

/* The game handed over display.late_start and display.late_start_rate as it resolves them for the workload context
and scene class in force (a device profile may set them for either context; host_late_start_scene). mode:
frame_pacer_late_start_mode's. A value that changes switches the rules at the next frame's start, as the Mac app's
F8 does; what the extended rules have learned is kept unless the mode changes (a stop for good is kept even then:
frame_pacer_extended_set_reset), and they keep it for each share of the
display, so a scene class that comes back finds its lead as it left it. */
void frame_pacer_late_start_set(int mode, int rate)
{
	int changed, before;
	double slot_before;

	pthread_mutex_lock(&pacer.lock);
	changed = !pacer.late_start_told || pacer.late_start_told_mode != mode || pacer.late_start_told_rate != rate;
	pacer.late_start_told = 1;
	pacer.late_start_told_mode = mode;
	pacer.late_start_told_rate = rate;
	if (!changed || !pacer.started)
	{
		pthread_mutex_unlock(&pacer.lock);
		return;
	}
	before = pacer.late_start;
	slot_before = pacer.late_start_slot;
	late_start_apply(mode, rate);
	changed = before != pacer.late_start || slot_before != pacer.late_start_slot;
	if (before != pacer.late_start)
	{
		frame_pacer_extended_set_reset(&pacer.extended);
		/* (the frames in flight were aimed by the rules before: their shown notices are not the new rules', as
		across a restart) */
		pacer.handed_before = pacer.shown_highest = pacer.handed;
		pacer.shown_latest = 0.0;
	}
	pthread_mutex_unlock(&pacer.lock);
	if (changed)
		late_start_log("display.late_start, for the workload and scene now");
}

/* display.late_start and display.late_start_rate in force, as their settings spell them, for the performance report:
a profile may set them for one workload context, and a simulator turns the extended one off. "extended_stopped" is no
setting's value: the extended rules have stopped late starts for good */
const char *frame_pacer_late_start_in_force(int *rate)
{
	const char *name;

	pthread_mutex_lock(&pacer.lock);
	name = frame_pacer_late_start_name(pacer.late_start == LATE_START_CLASSIC, pacer.late_start == LATE_START_EXTENDED,
		pacer.late_start_rate, pacer.period > 0.0 && frame_pacer_extended_set_stopped(&pacer.extended,
		frame_pacer_share(pacer.period, host_frame_rate_target())));
	if (rate)
		*rate = pacer.late_start_rate;
	pthread_mutex_unlock(&pacer.lock);
	return name;
}

/* A guest import, when the workload context, the scene class or the settings change: display.frames_in_flight_at_30
as the game resolves it (1 or 2; 0 for none), which a profile may set for the variable workload alone, so the host's
own config reads could not see it. Frame_pacer_frame_start applies it while the frame rate in force is 30 or lower. */
void frame_pacer_in_flight_at_30_set(int at_30)
{
	pthread_mutex_lock(&pacer.lock);
	pacer.in_flight_at_30 = at_30 == 1 || at_30 == 2 ? at_30 : 0;
	pthread_mutex_unlock(&pacer.lock);
}

/* The encode thread was switched on or off between frames (a change of workload context): the frames in flight rule starts
again for the mode now in force. Unlike a restart, the frames in flight keep their slots: frames presented just before
the switch are still waiting to be shown, and their shown notices give the slots back. */
void frame_pacer_encode_mode_changed(void)
{
	char value[16];
	struct in_flight_plan plan;

	host_config_string("display.frames_in_flight", "", value, sizeof(value));
	pthread_mutex_lock(&pacer.lock);
	if (!pacer.started)
	{
		pthread_mutex_unlock(&pacer.lock);
		return;
	}
	plan = in_flight_plan(value, pacer.system_wanted);
	pacer.in_flight = plan.limit;
	pacer.flight.limit = plan.start;
	pacer.adaptive = plan.adaptive;
	frame_pacer_adapt_reset(&pacer.adapt, plan.limit, plan.adaptive ? 2 : plan.limit);
	/* (what the rule judges starts here: the frames handed so far ran under the old mode) */
	pacer.handed_before = pacer.shown_highest = pacer.handed;
	pacer.shown_latest = 0.0;
	pthread_mutex_unlock(&pacer.lock);
	platform_log("frame pacer: %d frame%s in flight%s after the encode thread changed", plan.start, plan.start == 1 ? "" : "s",
		plan.adaptive ? ", one while it fits" : plan.limit ? "" : " (no limit: the renderer's own queue)");
}

void frame_pacer_stop(void)
{
	pthread_mutex_lock(&pacer.lock);
	pacer.started = 0;
	pthread_cond_broadcast(&pacer.shown_or_ticked);
	pthread_mutex_unlock(&pacer.lock);
}

/* (under the lock) the limit for the frames that start now: what the adaptive rule holds (or display.frames_in_flight where
it does not run), lowered by display.frames_in_flight_at_30 while the frame rate in force is 30 or lower */
static int pacer_limit_now(void)
{
	return frame_pacer_in_flight_for(host_frame_rate_target(), pacer.adaptive ? pacer.adapt.limit : pacer.in_flight,
		pacer.in_flight_at_30);
}

void frame_pacer_frame_start(int may_wait)
{
	double now, wait = 0.0, aim = 0.0, allowed = 0.0, share;
	int state = FRAME_PACER_START_OFF, place = 0, counted = 0, chained = 0;

	if (!pacer.started)
		return;
	now = now_seconds();
	pthread_mutex_lock(&pacer.lock);
	/* (the limit follows the frame rate in force, which changes with the map's workload and the scene class; frames
	already holding a slot give it back whatever the limit is) */
	if (!pacer.system_source && pacer.flight.limit)
	{
		int limit = pacer_limit_now();

		if (limit != pacer.flight.limit)
		{
			/* (frames across a change the cap makes are transition frames, as across the rule's own switches) */
			if (pacer.adaptive)
				pacer.drain_through = pacer.last_granted;
			pacer.flight.limit = limit;
			platform_log("frame pacer: %d frame%s in flight (display.frames_in_flight%s)", limit, limit == 1 ? "" : "s",
				limit == (pacer.adaptive ? pacer.adapt.limit : pacer.in_flight) ? "" : "_at_30, for a frame rate of 30 or lower");
			pthread_cond_broadcast(&pacer.shown_or_ticked);
		}
	}
	share = frame_pacer_share(pacer.period, host_frame_rate_target());
	/* only for frames shown in step with the display, by the pacer's own
	rules: drawing faster than the display there is nothing to be in time
	for, and the system's pacer keeps its own time */
	if (!pacer.late_start || !may_wait || !pacer.waited_for_display || pacer.system_source || pacer.refresh <= 0.0)
		;
	else if (pacer.late_start == LATE_START_EXTENDED)
	{
		struct frame_pacer_extended_input in;
		struct frame_pacer_extended_start start;
		double gpu_free, gpu_soonest;

		place = frame_pacer_extended_share(share);
		frame_pacer_extended_gpu_free(frame_pacer_extended_of(&pacer.extended, place), &pacer.costs, &gpu_free, &gpu_soonest);
		in = frame_pacer_extended_asked(now, pacer.refresh, pacer.period, pacer.panel, share, pacer.flight.limit, pacer.handed,
			pacer.shown_highest, pacer.shown_latest, pacer.late_start_slot, gpu_free, gpu_soonest);
		start = frame_pacer_extended_start_for(&pacer.extended, &in);
		wait = start.wait;
		aim = start.aim;
		allowed = start.allowed;
		state = start.state;
		counted = start.counted;
		chained = start.chained;
	}
	/* (the late start as it was: only while a frame's share is one refresh; a cap or a scene class's rate below the
	display's spaces frames out, which its aim does not follow) */
	else if (share == 1.0)
	{
		wait = frame_pacer_late_wait(&pacer.late, now, pacer.refresh, pacer.period, &aim);
		state = aim > 0.0 ? FRAME_PACER_START_ENGAGED : pacer.late.holdoff > 0 ? FRAME_PACER_START_HELD :
			FRAME_PACER_START_NO_FIT;
	}
	pthread_mutex_unlock(&pacer.lock);
	/* (a tenth of a second at most, whatever the rules said: the game's loop must not stop) */
	if (wait > 0.1)
		wait = 0.1;
	if (wait > 0.0)
	{
		struct timespec duration = { 0, (long)(wait * 1e9) };

		nanosleep(&duration, NULL);
	}
	/* (read at the frame's Present, which with an encode thread is another thread) */
	pthread_mutex_lock(&pacer.lock);
	pacer.frame_aim = aim;
	pacer.frame_allowed = allowed;
	pacer.frame_state = state;
	pacer.frame_place = place;
	pacer.frame_counted = counted;
	pacer.frame_chained = chained;
	pacer.frame_started = now_seconds();
	pacer.frame_held = 0.0;
	pthread_mutex_unlock(&pacer.lock);
}

void frame_pacer_frame_held(double seconds)
{
	if (!pacer.started || !(seconds > 0.0))
		return;
	pthread_mutex_lock(&pacer.lock);
	pacer.frame_held += seconds;
	pthread_mutex_unlock(&pacer.lock);
}

const char *frame_pacer_start_state_name(int state)
{
	return state == FRAME_PACER_START_ENGAGED ? "engaged" : state == FRAME_PACER_START_NO_FIT ? "no_fit" :
		state == FRAME_PACER_START_HELD ? "holdoff" : "off";
}

void frame_pacer_frame_finished(unsigned long number, double gpu_end, double gpu_seconds, double waited)
{
	if (!pacer.started || gpu_end <= 0.0)
		return;
	pthread_mutex_lock(&pacer.lock);
	frame_pacer_extended_frame_finished(&pacer.extended, &pacer.costs, number, gpu_end, gpu_seconds, waited);
	pthread_mutex_unlock(&pacer.lock);
}

void frame_pacer_pixels(double ratio)
{
	int place;

	/* (every share's costs: the picture is the same size whatever the scene class's rate) */
	pthread_mutex_lock(&pacer.lock);
	for (place = 0; place < FRAME_PACER_EXTENDED_SHARES; place++)
		frame_pacer_extended_scale(frame_pacer_extended_of(&pacer.extended, place), ratio);
	pthread_mutex_unlock(&pacer.lock);
}

void frame_pacer_gpu_time(double seconds)
{
	pacer.gpu_time = seconds;
}

int frame_pacer_late_start_toggle(void)
{
	int now_on;

	pthread_mutex_lock(&pacer.lock);
	now_on = pacer.late_start = pacer.late_start ? LATE_START_OFF :
		pacer.late_start_asked ? pacer.late_start_asked : LATE_START_CLASSIC;
	pthread_mutex_unlock(&pacer.lock);
	platform_log("frame pacer: late start %s (toggled)", now_on ? "on" : "off");
	return now_on;
}

int frame_pacer_wants_system_source(void)
{
	return pacer.started && pacer.system_wanted;
}

void frame_pacer_system_source(void)
{
	pthread_mutex_lock(&pacer.lock);
	pacer.system_source = 1;
	pacer.flight.limit = 0;
	pacer.spacing = 0;
	pthread_mutex_unlock(&pacer.lock);
	platform_log("frame pacer: the system's pacer hands out the frames (display.frame_source = \"system\"); "
		"the frames in flight are its to keep, and frame spacing is off");
}

int frame_pacer_in_flight(void)
{
	return pacer.in_flight;
}

void frame_pacer_panel_period(double period)
{
	pthread_mutex_lock(&pacer.lock);
	pacer.panel = period;
	pthread_mutex_unlock(&pacer.lock);
}

void frame_pacer_refresh(double timestamp, double period)
{
	pthread_mutex_lock(&pacer.lock);
	pacer.period = period;
	pacer.refresh = timestamp;
	if (pacer.started && frame_pacer_blank_refresh(&pacer.blank, timestamp))
		pthread_cond_broadcast(&pacer.shown_or_ticked);
	pthread_mutex_unlock(&pacer.lock);
	/* (debug.present_times: the display's own account of its refreshes, on the present times' clock, to set beside
	when frames were shown: the refresh the link reports, the next one it expects, and how long after the first the
	call came) */
	if (pacer.times && pacer.started)
		platform_log("frame pacer: refresh at %.3f ms, the next expected at %.3f ms, told %.3f ms after",
			timestamp * 1e3, (timestamp + period) * 1e3, (now_seconds() - timestamp) * 1e3);
}

int frame_pacer_frame_begin(struct frame_pacer_frame *frame, unsigned long number, double began, int waits_for_display)
{
	int present = 1;

	memset(frame, 0, sizeof(*frame));
	frame->number = number;
	frame->began = began;
	if (!pacer.started)
		return 1;
	/* (a made-up load, to see what the settings do when a frame's work
	doesn't fit in a refresh; with debug.frame_load_every, on in every other
	span of that many seconds, as a fight coming and going) */
	if (pacer.load > 0.0 &&
		(pacer.load_every <= 0.0 || ((long)((now_seconds() - pacer.load_from) / pacer.load_every) & 1)))
	{
		double until = now_seconds() + pacer.load;

		while (now_seconds() < until)
			;
	}
	/* the frame's work so far, from the game's start of it (the delay to
	the display is counted from there, where the controllers were read) */
	if (pacer.frame_started > 0.0)
	{
		double cpu = now_seconds() - pacer.frame_started, held;

		frame->began = pacer.frame_started;
		frame->aim = pacer.frame_aim;
		frame->start_state = (uint8_t)pacer.frame_state;
		pthread_mutex_lock(&pacer.lock);
		/* (the game's own hold for its frame rate is not the frame's work: frame_pacer.h, "the game's own hold") */
		held = frame_pacer_held_of(pacer.frame_held, cpu);
		pacer.frame_held = 0.0;
		if (held > 0.0)
		{
			pacer.held_total += held;
			pacer.held_frames++;
		}
		/* (the plain late start keeps the hold in its cost. It runs only at a frame every refresh, where a game that
		holds itself lets a frame go at the very refresh the plain late start's aim is: a frame started for that aim
		is shown after it, and the hold in the cost is what keeps the plain late start from trying.
		frame_pacer_sim_probe.c has the case) */
		if (pacer.late_start != LATE_START_EXTENDED)
			frame_pacer_late_cost(&pacer.late, cpu + pacer.gpu_time);
		/* (the extended late start's cost of the frame comes when the GPU finishes it: frame_pacer_frame_finished) */
		frame_pacer_extended_frames_add(&pacer.costs, number, pacer.frame_started, cpu, held, pacer.frame_aim,
			pacer.frame_allowed, pacer.frame_place, pacer.frame_counted, pacer.frame_chained);
		frame->in_flight = (uint8_t)(pacer.handed - pacer.shown_highest > 255 ? 255 : pacer.handed - pacer.shown_highest);
		pacer.waited_for_display = waits_for_display != 0;
		pthread_mutex_unlock(&pacer.lock);
	}
	frame->waits_for_display = waits_for_display != 0;
	frame->watched = pacer.times != 0;
	if (!waits_for_display)
		return 1;
	pthread_mutex_lock(&pacer.lock);
	if (frame_pacer_flight_holds(&pacer.flight))
	{
		struct timespec deadline;
		int taken = frame_pacer_flight_take(&pacer.flight);

		if (!taken)
		{
			double now = now_seconds();

			frame->slot_waited = 1;
			frame->wait_began = now;
			double backlog = pacer.backlog_since > 0.0 ? now - pacer.backlog_since : 0.0;
			double wait = frame_pacer_slot_wait(pacer.drops, pacer.period, frame_pacer_share(pacer.period,
				host_frame_rate_target()), backlog, SLOT_WAIT_SECONDS);

			if (pacer.backlog_since <= 0.0)
				pacer.backlog_since = now;
			deadline_after(&deadline, (long)(wait * 1e9));
			while (!(taken = frame_pacer_flight_take(&pacer.flight)) && pacer.started)
				if (pthread_cond_timedwait(&pacer.shown_or_ticked, &pacer.lock, &deadline))
					break;
		}
		if (taken)
		{
			frame->slot = frame->watched = 1;
			frame->others_in_flight = (uint8_t)(pacer.flight.count - 1);
			pacer.last_granted = number;
			pacer.backlog_since = 0.0;
		}
		else if (frame_pacer_slot_give_up(pacer.drops, now_seconds() - pacer.backlog_since, SLOT_WAIT_SECONDS))
		{
			present = 0;
			pacer.given_up++;
		}
		else
			pacer.backlog_since = 0.0;
	}
	/* every frame handed to the display has its place in line, whatever the limit; the extended late start hears
	of each one shown */
	if (present)
	{
		frame->sequence = ++pacer.handed;
		if (pacer.late_start == LATE_START_EXTENDED)
			frame->watched = 1;
	}
	pthread_mutex_unlock(&pacer.lock);
	frame->granted = now_seconds();
	return present;
}

double frame_pacer_present(struct frame_pacer_frame *frame)
{
	double period, panel;

	if (!pacer.started)
		return 0.0;
	frame->presenting = now_seconds();
	pthread_mutex_lock(&pacer.lock);
	period = pacer.period;
	panel = pacer.panel;
	pthread_mutex_unlock(&pacer.lock);
	/* (a scene class's rate counts: a cutscene at 30 is spaced for 30) */
	return frame_pacer_minimum_duration_panel(pacer.spacing, frame->waits_for_display, period, host_frame_rate_target(),
		panel);
}

/* (under the lock) a presented frame for adaptive frames in flight; a switch writes its log line to line (empty:
none), which the caller logs once the lock is released */
static void adapt_frame(const struct frame_pacer_frame *frame, double at, double interval, double period, double gpu,
	char *line, size_t size)
{
	unsigned long switches = pacer.adapt.switches;
	struct frame_pacer_adapt_frame shown = {
		.at = at,
		.interval = interval,
		.period = period * frame_pacer_share(period, host_frame_rate_target()),
		.gpu = gpu,
		.grant_to_present = frame->granted > 0.0 && frame->presenting >= frame->granted ? frame->presenting - frame->granted :
			-1.0,
		/* (the late start's lead where it runs, either kind's, else its starting lead: the compositor's share
		every way) */
		.lead = pacer.late_start == LATE_START_CLASSIC ? frame_pacer_late_lead(&pacer.late) :
			pacer.late_start == LATE_START_EXTENDED ? frame_pacer_extended_lead(frame_pacer_extended_of(&pacer.extended,
			frame_pacer_extended_share(frame_pacer_share(period, host_frame_rate_target())))) : FRAME_PACER_LATE_LEAD,
		.slot_waited = frame->slot_waited,
		.waited = frame->wait_began > 0.0 && frame->granted >= frame->wait_began ? frame->granted - frame->wait_began : 0.0,
		.transition = frame->number <= pacer.drain_through,
	};
	int limit;

	/* (pinned lower by display.frames_in_flight_at_30: the frames did not run at the rule's limit, so they say nothing about it,
	and what the rule measured before the pin is not carried across it: it starts again at its ceiling when the pin ends) */
	if (pacer_limit_now() < pacer.adapt.limit)
	{
		frame_pacer_adapt_reset(&pacer.adapt, pacer.adapt.floor, pacer.adapt.ceiling);
		return;
	}
	limit = frame_pacer_adapt_frame(&pacer.adapt, &shown);
	if (pacer.adapt.switches == switches || limit == pacer.flight.limit)
		return;
	pacer.flight.limit = pacer_limit_now();
	pacer.drain_through = pacer.last_granted;
	pthread_cond_broadcast(&pacer.shown_or_ticked);
	snprintf(line, size, "frame pacer: %d frame%s in flight (%s): %.1f frames a second in the last span at two, GPU %.1f ms and grant to present "
		"%.1f ms at worst, lead %.1f ms, period %.1f ms; next try at one in %.0f s", limit, limit == 1 ? "" : "s",
		frame_pacer_adapt_reason_name(pacer.adapt.reason), pacer.adapt.rate_at_ceiling,
		frame_pacer_adapt_worst(pacer.adapt.gpu, pacer.adapt.gpu_count) * 1e3,
		frame_pacer_adapt_worst(pacer.adapt.grant, pacer.adapt.grant_count) * 1e3, shown.lead * 1e3, shown.period * 1e3,
		limit == 1 ? 0.0 : pacer.adapt.retry_at - at);
}

void frame_pacer_presented(const struct frame_pacer_frame *frame, double at)
{
	double interval, period, gpu;
	unsigned long frames = 0, intervals = 0, late = 0, given_up = 0, slot_waits = 0, switches = 0;
	char switched[320] = "";
	double gpu_before = 0.0, allowed = 0.0;
	int limit;
	enum frame_pacer_adapt_reason stay = FRAME_PACER_ADAPT_NONE;
	double longest = 0.0;
	int noticed = at <= 0.0;

	/* (no time from the system: when it told us) */
	if (noticed)
		at = now_seconds();
	pthread_mutex_lock(&pacer.lock);
	if (frame->slot)
	{
		frame_pacer_flight_give(&pacer.flight);
		pthread_cond_broadcast(&pacer.shown_or_ticked);
	}
	if (frame->sequence > pacer.shown_highest)
		pacer.shown_highest = frame->sequence;
	if (at > pacer.shown_latest)
		pacer.shown_latest = at;
	period = pacer.period;
	gpu = pacer.gpu_time;
	limit = pacer.flight.limit;
	pacer.slot_waits += frame->slot_waited;
	/* (judged against the rate in force: under a scene class's 30 a frame's share is two refreshes) */
	interval = frame_pacer_shown_add(&pacer.shown, at, period, frame_pacer_share(period, host_frame_rate_target()));
	/* (a frame of the run before a restart aimed by that run's rules) */
	if (frame->sequence && frame->sequence <= pacer.handed_before)
		;
	else if (pacer.late_start == LATE_START_EXTENDED)
	{
		/* (NULL when its place is another frame's by now: this one's GPU end is unknown) */
		const struct frame_pacer_extended_frame *known = frame_pacer_extended_frames_find(&pacer.costs, frame->number);

		if (known)
		{
			gpu_before = known->gpu_end > 0.0 ? at - known->gpu_end : 0.0;
			allowed = known->allowed;
		}
		frame_pacer_extended_frame_shown(&pacer.extended, known, frame->aim, at, interval, period, pacer.panel,
			frame_pacer_share(period, host_frame_rate_target()), now_seconds());
	}
	else
		frame_pacer_late_shown(&pacer.late, frame->aim, at, period);
	/* (a frame of the run before a restart says nothing about this run) */
	if (pacer.adaptive && !(frame->sequence && frame->sequence <= pacer.handed_before) && frame->slot && !noticed &&
		!pacer.system_source)
		adapt_frame(frame, at, interval, period, gpu, switched, sizeof(switched));
	if (pacer.shown.frames >= pacer.reported + 600)
	{
		frames = pacer.shown.frames - pacer.reported;
		intervals = pacer.shown.intervals;
		late = pacer.shown.late;
		longest = pacer.shown.longest;
		pacer.reported = pacer.shown.frames;
		given_up = pacer.given_up;
		pacer.given_up = 0;
		slot_waits = pacer.slot_waits;
		pacer.slot_waits = 0;
		switches = pacer.adapt.switches;
		stay = pacer.adapt.stay;
		pacer.shown.intervals = pacer.shown.late = 0;
		pacer.shown.longest = 0.0;
	}
	pthread_mutex_unlock(&pacer.lock);
	if (switched[0])
		platform_log("%s", switched);
	if (pacer.times)
	{
		/* (after "it began": the inputs adaptive frames in flight would read, for traces; grant to present is 0 when
		the frame had no slot asked or no hold asked, and the GPU time is the renderer's latest report) */
		platform_log("present time: frame %lu at %.3f ms, %.3f ms after the one before, %.3f ms after it began%s; "
			"limit %d, slot wait %d, others in flight %d, grant to present %.3f ms, gpu %.3f ms, waited %.3f ms; start %s, "
			"%.3f ms after its aim, %u in flight before it, its GPU work done %.3f ms before, %.3f ms of cost allowed",
			frame->number, at * 1e3, interval * 1e3, frame->began > 0.0 ? (at - frame->began) * 1e3 : 0.0,
			noticed ? " (noticed: the system gave no time)" : "", limit, frame->slot_waited, frame->others_in_flight,
			frame->granted > 0.0 && frame->presenting >= frame->granted ? (frame->presenting - frame->granted) * 1e3 : 0.0,
			gpu * 1e3, frame->wait_began > 0.0 && frame->granted >= frame->wait_began ?
			(frame->granted - frame->wait_began) * 1e3 : 0.0, frame_pacer_start_state_name(frame->start_state),
			frame->aim > 0.0 ? (at - frame->aim) * 1e3 : 0.0, (unsigned)frame->in_flight, gpu_before * 1e3, allowed * 1e3);
	}
	if (frames && pacer.late_start == LATE_START_EXTENDED)
	{
		struct frame_pacer_extended starts, *rules;
		double held_total;
		unsigned long held_frames;

		/* (the rules of the share of the display in force: a scene class at another rate has its own) */
		pthread_mutex_lock(&pacer.lock);
		rules = frame_pacer_extended_of(&pacer.extended, frame_pacer_extended_share(frame_pacer_share(period,
			host_frame_rate_target())));
		starts = *rules;
		rules->late_starts = rules->no_fit = rules->held = rules->behind = rules->below = 0;
		rules->slack_least = 0.0;
		rules->misses = rules->cost_misses = rules->pushed = rules->early = rules->offsets = rules->late = 0;
		rules->offset = 0.0;
		held_total = pacer.held_total;
		held_frames = pacer.held_frames;
		pacer.held_total = 0.0;
		pacer.held_frames = 0;
		pthread_mutex_unlock(&pacer.lock);
		platform_log("frame pacer: of the last %lu frames shown, %lu came over 1.5 times their share of the display after the "
			"one before (longest %.1f ms, of %lu intervals at %.1f Hz); extended late starts %lu, no fit %lu, behind %lu, "
			"held %lu, below rate %lu, shown late %lu (%lu for their cost), pushed late %lu, shown early %lu, shown %.2f ms "
			"after aim (mean), least slack %.2f ms, worst cost %.1f ms (GPU %.1f, mean %.1f, least CPU %.1f), lead %.1f ms "
			"(too short at %.1f), cost margin %.1f ms, GPU wait %.1f ms (trim %.1f); late budget %lu of %d, stops %lu "
			"(last %.0f s)%s, the display's own %lu of %lu; presents given up %lu; the game held %lu frames for its "
			"own rate (%.1f ms each, mean)", frames, late,
			longest * 1e3, intervals, period > 0.0 ? 1.0 / period : 0.0, starts.late_starts, starts.no_fit, starts.behind,
			starts.held, starts.below, starts.misses, starts.cost_misses, starts.pushed, starts.early,
			starts.offsets ? starts.offset / (double)starts.offsets * 1e3 : 0.0, starts.slack_least * 1e3,
			frame_pacer_extended_worst(starts.work, starts.count) * 1e3,
			frame_pacer_extended_worst(starts.gpu, starts.count) * 1e3,
			frame_pacer_extended_mean(starts.gpu, starts.count) * 1e3,
			frame_pacer_extended_least(starts.cpu, starts.count) * 1e3, frame_pacer_extended_lead(&starts) * 1e3,
			starts.lead_failed * 1e3, starts.margin * 1e3, starts.gpu_wait * 1e3, starts.trim * 1e3, starts.late,
			frame_pacer_extended_budget(&starts), starts.stops, starts.stop, starts.off ? ", stopped for good" : "",
			starts.own_late, starts.own_shown, given_up, held_frames,
			held_frames ? held_total / (double)held_frames * 1e3 : 0.0);
	}
	else if (frames)
	{
		struct frame_pacer_late starts;

		pthread_mutex_lock(&pacer.lock);
		starts = pacer.late;
		pacer.late.late_starts = pacer.late.at_once = pacer.late.jumps = pacer.late.misses = 0;
		pthread_mutex_unlock(&pacer.lock);
		platform_log("frame pacer: of the last %lu frames shown, %lu came over 1.5 times their share of the display after the "
			"one before (longest %.1f ms, of %lu intervals at %.1f Hz); late starts %lu, at once %lu, cost jumps %lu, "
			"shown late %lu, worst cost %.1f ms, lead %.1f ms; presents given up %lu; waited for a slot with a frame in flight %lu; "
			"%d in flight%s%s%s, %lu switches", frames, late, longest * 1e3, intervals, period > 0.0 ? 1.0 / period : 0.0,
			starts.late_starts, starts.at_once, starts.jumps, starts.misses, frame_pacer_late_worst(&starts) * 1e3,
			frame_pacer_late_lead(&starts) * 1e3, given_up, slot_waits, limit,
			stay != FRAME_PACER_ADAPT_NONE ? " (" : "", stay != FRAME_PACER_ADAPT_NONE ? frame_pacer_adapt_reason_name(stay) : "",
			stay != FRAME_PACER_ADAPT_NONE ? ")" : "", switches);
	}
}

void frame_pacer_frame_dropped(struct frame_pacer_frame *frame)
{
	if (!frame->slot && !frame->sequence)
		return;
	pthread_mutex_lock(&pacer.lock);
	if (frame->slot)
	{
		frame_pacer_flight_give(&pacer.flight);
		pthread_cond_broadcast(&pacer.shown_or_ticked);
	}
	if (frame->sequence > pacer.shown_highest)
		pacer.shown_highest = frame->sequence;
	frame->slot = 0;
	frame->sequence = 0;
	pthread_mutex_unlock(&pacer.lock);
}

uint32_t frame_pacer_vertical_blank_wait(void)
{
	struct timespec deadline;
	unsigned long seen;
	uint32_t came;

	pthread_mutex_lock(&pacer.lock);
	seen = pacer.blank.ticks;
	if (!seen)
	{
		pthread_mutex_unlock(&pacer.lock);
		return 0;
	}
	deadline_after(&deadline, BLANK_WAIT_NANOSECONDS);
	while (pacer.blank.ticks == seen)
		if (pthread_cond_timedwait(&pacer.shown_or_ticked, &pacer.lock, &deadline))
			break;
	came = pacer.blank.ticks != seen;
	pthread_mutex_unlock(&pacer.lock);
	return came;
}

#endif

/* A guest import, so defined whether or not the pacer is compiled in (the Vision Pro build has none: the compositor
paces frames, and the value has nothing to limit). */
void host_frames_in_flight_scene(int at_30)
{
	frame_pacer_in_flight_at_30_set(at_30);
}

/* A guest import, likewise: display.late_start (frame_pacer_late_start_mode's number) and display.late_start_rate in
force. */
void host_late_start_scene(int mode, int rate)
{
	frame_pacer_late_start_set(mode, rate);
}

/* A guest import, likewise: the game held its frame for its own frame rate (main.c's waits, through d3d8_device.c's
halo_frame_hold_end).

Only the pacer is told. The renderer's CPU time of a frame (frame_waits.h, gpu_metal.m's pacing_schedule) still counts
the hold: at 30 frames a second a frame that starts at once reads about a slot of CPU time there, in the performance
reports and the benchmark's CPU column, and dynamic resolution takes such a frame for one the CPU is late with
(dynamic_resolution.h, cpu_bound). Leaving the hold out of that too would change what dynamic resolution does at 30 on
every device, so it waits for a change measured for that. */
void host_frame_held(double seconds)
{
	frame_pacer_frame_held(seconds);
}
