/* The frame pacer's planner: what the pacer decides, with no clock, no
threads and no graphics, so a probe can drive it with made-up times
(port/ios/tests/frame_pacer_probe.c). host_frame_pacer.c is the pacer
itself: it feeds these the display's refreshes, the settings and the times
frames were shown, and does the waiting.

Three separate things, after innerhat-dev/OpenCE's native Metal host
(test-v0.3.0-net28-mac13, port/macos/host/host_metal.mm: present_acquire and
present_schedule, present_drawable, host_metal_pace_vblank; CC0):

Frames in flight. A frame is in flight from the moment its Present asks for
somewhere to show it until the display shows it. A renderer left to itself
queues finished frames behind the one on screen (a CAMetalLayer has three
drawables, so two deep): each queued frame is a refresh more between the
game drawing something and the player seeing it, and when the queue runs dry
the display repeats a frame. With a limit, a frame waits for one of that many
slots, given back as frames are shown. A limit of 1 (innerhat's) starts
nothing toward the display until the frame before has been shown: the least
delay, at the cost of frames whenever a frame's CPU and GPU work together
take longer than a refresh, since the CPU may not prepare a frame while the
GPU finishes the last. 2 allows exactly that overlap and no more.

A minimum time on screen. A frame is presented to stay up until at least
half a refresh short of its share of the display's time, so one that
finishes early can't replace the frame before it too soon: its share is one
refresh, or with a cap under the display's rate, the cap's (two refreshes
for 60 on a 120 Hz display). Only for frames that wait for the display:
drawing faster than the display, it would itself be a cap.

The game's 60 Hz vertical blank following the display. A timer of its own
drifts against the refresh, and the frames the blank paces (interpolation
off) then bunch, two in one refresh and none in the next. A blank is counted
on each refresh that comes a sixtieth of a second or more after the last one
counted: every refresh at 60 Hz, every other at 120. */
#pragma once

#include <math.h>
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>

/* ---------- frames in flight */

enum { FRAME_PACER_IN_FLIGHT_MAXIMUM = 3 };

/* frames in flight when display.frames_in_flight is empty (port/ios/README.md has the measurements behind two): with
the encode thread in force (display.encode_thread, or debug.encode_thread over it), one, the floor of the adaptive
rule (frame_pacer_in_flight_adaptive). The encode thread's game thread starts the next frame while it finishes this
one, so on a GPU-bound device a second frame in flight is a frame of queue between the controller and the screen: on the A10X iPad Pro at 128 players, two frames in flight showed gameplay 25 to 35 ms later than the
queue off, and one showed it no later, with more frames on time. */
static inline int frame_pacer_in_flight_default(int encode_thread)
{
	return encode_thread ? 1 : 2;
}

/* whether the pacer chooses between that lowest limit and two frame by frame (frame_pacer_adapt.h):
display.frames_in_flight = "auto", or empty with the encode thread, whose default is one only while it fits */
static inline int frame_pacer_in_flight_adaptive(const char *value, int encode_thread)
{
	return !strcmp(value, "auto") || (!value[0] && encode_thread);
}

/* display.frames_in_flight: "1" to "3"; "system" is 0, no limit of the
pacer's (the renderer's own queue); anything else ("auto", empty), fallback */
static inline int frame_pacer_in_flight_setting(const char *value, int fallback)
{
	if (!strcmp(value, "system"))
		return 0;
	if (value[0] >= '1' && value[0] <= '0' + FRAME_PACER_IN_FLIGHT_MAXIMUM && !value[1])
		return value[0] - '0';
	return fallback;
}

/* The frames in flight a frame starts under: display.frames_in_flight's limit (base; 0 is the system's), or while the
frame rate in force is 30 or lower (target, 0 for none) the lower of that and display.frames_in_flight_at_30's
(at_30, 1 or 2; 0 leaves base). It never goes above base, which sized the renderer's buffers when the pacer
started, and a base of 0 (no limit) keeps 0 and its own queue: the pacer's slots do not exist to resize. */
static inline int frame_pacer_in_flight_for(double target, int base, int at_30)
{
	if (!base || target <= 0.0 || target > 30.5)
		return base;
	return at_30 > 0 && at_30 < base ? at_30 : base;
}

struct frame_pacer_flight
{
	int limit; /* 0: none */
	int count; /* frames holding a slot */
};

/* whether a frame may start toward the display now: 1 and it holds a slot,
or 0 and it must wait for frame_pacer_flight_give. Without a limit, 1 and no
slot is held (see frame_pacer_flight_holds). */
static inline int frame_pacer_flight_take(struct frame_pacer_flight *flight)
{
	if (!flight->limit)
		return 1;
	if (flight->count >= flight->limit)
		return 0;
	flight->count++;
	return 1;
}

/* whether a frame that took (frame_pacer_flight_take returned 1) holds a
slot it must give back */
static inline int frame_pacer_flight_holds(const struct frame_pacer_flight *flight)
{
	return flight->limit != 0;
}

/* a frame holding a slot was shown, or had nothing to show */
static inline void frame_pacer_flight_give(struct frame_pacer_flight *flight)
{
	if (flight->count > 0)
		flight->count--;
}

/* When every slot is taken, a frame waits for one. On a Mac the window
server can hold the frame on screen for a tenth of a second at a time (a
trace of a network game showed one about every 5 seconds, its frames held
96 ms with the game's CPU and GPU idle), and waiting the whole hold stops
the game loop with it: input, the game's ticks and the network's messages.
There a frame waits its share of the display plus one refresh of grace
and 1 ms for callback delivery, then gives up its present. A 120 Hz display
link does not guarantee 120 Hz presentation: the compositor may deliver
ordinary frames at 60 Hz even without a frame-rate cap. Timing out after
one refresh would discard a present between almost every pair shown. The
grace allows that cadence while keeping a 96 ms hold out of the loop, so
the loop keeps going and the window keeps the frame it has. Elsewhere, and
once frames have been giving up for limit seconds (a presented notice that
never comes must not keep every frame off the screen), a frame waits up to
limit and then goes ahead without a slot, as before.

drops: whether frames may give up (the Mac); period: the refresh period in
seconds (0 unknown); share: the frame's share of the display in refreshes
(frame_pacer_share); backlog: how long frames have been finding every slot
taken, in seconds (0: this is the first); limit: the longest wait. Returns
the most this frame may wait, in seconds. */
static inline double frame_pacer_slot_wait(int drops, double period, double share, double backlog, double limit)
{
	double turn;

	if (!drops || backlog >= limit)
		return limit;
	turn = (period >= 1.0 / 240.0 && period <= 1.0 / 20.0 ? period : 1.0 / 60.0) *
		((share >= 1.0 ? share : 1.0) + 1.0) + 0.001;
	return turn < limit - backlog ? turn : limit - backlog;
}

/* a frame's wait for a slot ran out (backlog now counts its wait too):
1 to give up its present, 0 to go ahead without a slot */
static inline int frame_pacer_slot_give_up(int drops, double backlog, double limit)
{
	return drops && backlog < limit;
}

/* ---------- a minimum time on screen */

/* how many refreshes a frame's share of the display is: one, or under a
cap (frames a second; 0 none) below the display's rate, the cap's */
static inline double frame_pacer_share(double period, double cap)
{
	double refreshes = 1.0;

	if (cap > 0.0 && period > 0.0)
	{
		refreshes = (double)(long)(1.0 / (cap * period) + 0.5);
		if (refreshes < 1.0)
			refreshes = 1.0;
	}
	return refreshes;
}

/* how long a frame must stay up after the one before it, in seconds; 0: no
minimum (spacing is off, the frame doesn't wait for the display, or the
refresh period, in seconds, isn't a display's) */
static inline double frame_pacer_minimum_duration(int spacing, int waits_for_display, double period, double cap)
{
	if (!spacing || !waits_for_display || period < 1.0 / 240.0 || period > 1.0 / 20.0)
		return 0.0;
	return (frame_pacer_share(period, cap) - 0.5) * period;
}

/* the same where the panel refreshes faster than the display link that gives period (an iPhone, iPad or Apple TV
held under its screen's rate by display.frame_rate: the link runs at the cap, a ProMotion panel at up to 120 Hz):
half a panel refresh short of the frame's share, not half a link period, or a frame held for one 60 Hz period
shows after 8.3 ms on a 120 Hz panel. panel is the panel's refresh period, 0 for unknown */
static inline double frame_pacer_minimum_duration_panel(int spacing, int waits_for_display, double period, double cap,
	double panel)
{
	double duration = frame_pacer_minimum_duration(spacing, waits_for_display, period, cap);

	if (duration > 0.0 && panel > 0.0 && panel < period)
		duration += 0.5 * (period - panel);
	return duration;
}

/* ---------- the 60 Hz vertical blank */

struct frame_pacer_blank
{
	double next;         /* the earliest refresh that counts as the next blank; 0: none seen yet */
	unsigned long ticks; /* blanks counted */
};

#define FRAME_PACER_BLANK_PERIOD (1.0 / 60.0)

/* a refresh of the display at this time (seconds, any steady clock):
whether it counts as a blank */
static inline int frame_pacer_blank_refresh(struct frame_pacer_blank *blank, double refresh)
{
	if (blank->next == 0.0)
		blank->next = refresh;
	/* (a millisecond's grace: a 60 Hz display's refreshes come a hair early
	or late) */
	if (refresh + 0.001 < blank->next)
		return 0;
	blank->ticks++;
	blank->next += FRAME_PACER_BLANK_PERIOD;
	/* the display stopped for a while, or is slower than 60 Hz: start again
	from this refresh instead of counting the missed ones */
	if (refresh > blank->next)
		blank->next = refresh + FRAME_PACER_BLANK_PERIOD;
	return 1;
}

/* ---------- a late start

The delay a player feels is from the moment the game reads the controller to
the moment the picture made from it is on screen. Left alone, the game starts
a frame's work as soon as the last one is handed over, finishes early, and the
finished picture then waits for the display: the wait is at the wrong end.
Starting late moves it to the front: the frame's work begins just early
enough to be done for the next refresh, so the controller is read as late as
it can be. (Nvidia's Reflex and the Vision Pro's Compositor do the same.)

Just early enough is a guess, and a wrong one costs a whole refresh, which is
worse than the wait it saves. So the guess is cautious:

- a frame's cost is the worst of the last FRAME_PACER_LATE_WINDOW frames'
  (its work from the start to the GPU's end), not their average;
- on top of it goes a lead, the time the system needs between a finished
  frame and the refresh that shows it, learned: it starts at
  FRAME_PACER_LATE_LEAD, grows by FRAME_PACER_LATE_LEAD_STEP each time a
  frame is shown later than it aimed for, and shrinks slowly while none is;
- if cost and lead together take more than FRAME_PACER_LATE_FIT of a
  refresh, there is no late start: the frame starts at once, as before;
- a frame that costs more than was allowed for (a fight begins), or is shown
  late, stops late starts for FRAME_PACER_LATE_HOLDOFF frames, until the
  window holds only the new costs. */

enum
{
	FRAME_PACER_LATE_WINDOW = 32,
	FRAME_PACER_LATE_HISTORY = 8,     /* frames seen before the first late start */
	FRAME_PACER_LATE_HOLDOFF = 120
};

#define FRAME_PACER_LATE_LEAD 0.003
#define FRAME_PACER_LATE_LEAD_STEP 0.002
#define FRAME_PACER_LATE_LEAD_MINIMUM 0.002
#define FRAME_PACER_LATE_FIT 0.75
/* frames shown on time before the lead shrinks by a quarter of a step */
#define FRAME_PACER_LATE_CALM 600

struct frame_pacer_late
{
	double costs[FRAME_PACER_LATE_WINDOW];
	int count, next;
	double lead;            /* 0: FRAME_PACER_LATE_LEAD */
	double allowed;         /* the cost the last late start allowed for; 0: it started at once */
	int holdoff;            /* frames still to start at once */
	unsigned long calm;     /* frames shown on time since the lead last changed */
	unsigned long late_starts, at_once, jumps, misses;
};

static inline double frame_pacer_late_worst(const struct frame_pacer_late *late)
{
	double worst = 0.0;
	int index;

	for (index = 0; index < late->count; index++)
		if (late->costs[index] > worst)
			worst = late->costs[index];
	return worst;
}

static inline double frame_pacer_late_lead(const struct frame_pacer_late *late)
{
	return late->lead > 0.0 ? late->lead : FRAME_PACER_LATE_LEAD;
}

/* How long to wait before starting a frame's work, in seconds (0: start at
once), and through aim, the refresh the frame then aims to be shown at (0:
none). now: the clock; refresh: the time of any one refresh of the display
on that clock, and period the time between them, both from the display link. */
static inline double frame_pacer_late_wait(struct frame_pacer_late *late, double now, double refresh, double period,
	double *aim)
{
	double budget, start;

	*aim = 0.0;
	late->allowed = 0.0;
	if (late->holdoff > 0)
	{
		late->holdoff--;
		late->at_once++;
		return 0.0;
	}
	if (late->count < FRAME_PACER_LATE_HISTORY || period < 1.0 / 240.0 || period > 1.0 / 20.0)
	{
		late->at_once++;
		return 0.0;
	}
	budget = frame_pacer_late_worst(late) + frame_pacer_late_lead(late);
	if (budget > FRAME_PACER_LATE_FIT * period)
	{
		late->at_once++;
		return 0.0;
	}
	/* the first refresh the frame can still make if it starts now */
	*aim = refresh + period * (double)(long)((now + budget - refresh) / period + 1.0);
	start = *aim - budget;
	late->allowed = budget - frame_pacer_late_lead(late);
	if (start <= now)
	{
		late->at_once++;
		return 0.0;
	}
	late->late_starts++;
	return start - now;
}

/* a frame's work took this long, from its start to the GPU's end */
static inline void frame_pacer_late_cost(struct frame_pacer_late *late, double cost)
{
	/* (a quarter second or more is a load or the background, not a frame) */
	if (cost <= 0.0 || cost >= 0.25)
		return;
	late->costs[late->next] = cost;
	late->next = (late->next + 1) % FRAME_PACER_LATE_WINDOW;
	if (late->count < FRAME_PACER_LATE_WINDOW)
		late->count++;
	if (late->allowed > 0.0 && cost > late->allowed)
	{
		late->jumps++;
		late->holdoff = FRAME_PACER_LATE_HOLDOFF;
	}
}

/* a frame that aimed for a refresh was shown at this time */
static inline void frame_pacer_late_shown(struct frame_pacer_late *late, double aim, double at, double period)
{
	if (aim <= 0.0 || at <= 0.0)
		return;
	if (at > aim + 0.5 * period)
	{
		late->misses++;
		late->holdoff = FRAME_PACER_LATE_HOLDOFF;
		late->lead = frame_pacer_late_lead(late) + FRAME_PACER_LATE_LEAD_STEP;
		if (late->lead > 0.5 * period)
			late->lead = 0.5 * period;
		late->calm = 0;
	}
	else if (++late->calm >= FRAME_PACER_LATE_CALM)
	{
		late->calm = 0;
		late->lead = frame_pacer_late_lead(late) - FRAME_PACER_LATE_LEAD_STEP / 4.0;
		if (late->lead < FRAME_PACER_LATE_LEAD_MINIMUM)
			late->lead = FRAME_PACER_LATE_LEAD_MINIMUM;
	}
}

/* ---------- a late start, extended (display.late_start = "extended")

The late start above engages only when a frame's whole cost fits in three
quarters of one refresh, which leaves out most of what an iPhone, iPad or
Apple TV does: dynamic resolution keeps the GPU at 85 to 95% of a refresh by
design, a 120 Hz refresh is 8.3 ms, and caps and scene classes give a frame
two refreshes. It also stops for 120 frames whenever one frame costs more
than the worst of the last 32, which a cost with any noise in it does about
one frame in 33, and it aims at the next refresh even when frames already
handed to the display own it, so a late start that begins while two frames
are in flight is always counted as shown late. These rules replace it:

- A frame aims at its own slot: the one after the last slot already spoken
  for (the last frame shown plus one slot for each frame in flight, or the
  frame before's aim), and no earlier than it can make. Starting from frames
  in flight, the first late start therefore waits for them to be shown and
  nothing is shown late.
- A slot is the frame's share of the display: one refresh, or under a cap or
  a scene class's rate below the display link's, that many (two for 30 on a
  60 Hz link), in the phase the frames before it were shown in.
- The budget may be longer than a slot: the CPU's work on a frame overlaps
  the GPU's on the one before. What must fit is each stage: the GPU's time on
  a frame within one slot (over that the device is below its rate and no
  start can help), and the whole budget within the frames in flight's limit
  of slots, so that no frame waits for a slot.
- The CPU's time on a frame (its start to its Present) fits one slot too, and
  a frame that cannot make the slot after the last one spoken for never
  sleeps: it starts at once with no aim. Otherwise one frame whose CPU work
  passes a slot would make every frame after it wait out a slot it could
  have had.
- A frame's cost is its own: from its start to the end of its own GPU work,
  less its waits for the display and less its wait for the GPU (the time
  between its Present and the end of the GPU's work on the frame before,
  when that came later). A start that comes earlier makes that wait longer by
  as much, so a cost with the wait in it climbs by itself.
- The planner is told when the GPU will be free: the latest end among the
  frames handed to it, and the window's mean GPU time for each one not
  finished. The earliest refresh a frame can make is the later of its own
  work from now and the GPU's from then, and the lead.
- The device is below its rate for a frame when the GPU cannot finish it for
  the slot after the last one spoken for. That frame gets the first refresh
  it can make, and it and the FRAME_PACER_EXTENDED_CHAIN frames after it
  start no later than the GPU needs them: so that their Present meets the
  GPU becoming free. A start timed for a refresh alone would leave the GPU
  idle and lose frames that no late start loses. Each finished frame says
  how long it waited for the GPU (or the GPU for it), and the chained start
  is trimmed to hold that near FRAME_PACER_EXTENDED_GPU_WAIT. A frame behind
  for its CPU work starts at once with no aim.
- A frame's cost for the next start is the worst in the window or the worst
  among the last frames that had a late start, whichever is more. Frames that
  start at once measure less, because their waits for the display overlap the
  GPU's work on them: measured on a phone, 4.2 ms against 5.7 ms. Frames that
  do not fit push those remembered costs out one at a time, so one long frame
  cannot keep late starts off.
- A frame shown late because it cost more than allowed grows a cost margin
  by what it was late by and FRAME_PACER_EXTENDED_COST_STEP, to at most
  FRAME_PACER_EXTENDED_COST_MAXIMUM of a slot: the allowance is the worst of
  a window, and measured on an iPad Air 4 and an M1 iPad Pro at 60 a frame
  passed that worst by over a quarter of a slot three to four times in 1,000
  and by over 8 ms once (Air 4: twice). Steps of half a millisecond to a
  quarter of a slot never covered that tail, and the late budget turned late
  starts off. One late frame alone (a hitch, a load ending) counts for
  FRAME_PACER_EXTENDED_COST_ONCE of a slot at most; a second among the last
  FRAME_PACER_EXTENDED_LATE_WINDOW counted frames gives the margin the
  overrun's size. The margin in use is never so long that it alone keeps
  every frame from fitting (no more than the GPU's time and the lead leave
  of the slot): on an A10X iPad Pro at 30 a load grew it to a whole slot,
  no frame fit, and while frames started at once their time from start to
  Present rose to 28 to 31 ms with the GPU's time unchanged (the game's
  own hold for its frame rate, then counted as work: frame_pacer_held_of),
  so late starts stayed off for the ten minutes measured.
  The margin shrinks by FRAME_PACER_EXTENDED_COST_DECAY of
  itself while frames are on time, or while it is too long for a frame to
  fit, and waits twice as long to shrink after each growth. One late frame in FRAME_PACER_EXTENDED_LATE_WINDOW that grew it is
  not the late budget's; the next ones are, so a tail no margin covers still
  stops late starts.
- A frame shown late with its GPU work done a lead before its aim is the
  display's own unless there are frame_pacer_extended_lead_misses among
  FRAME_PACER_EXTENDED_LEAD_WINDOW aimed frames: then the lead grows, that
  lead is remembered as too short, and the slow shrink stops
  FRAME_PACER_EXTENDED_LEAD_MARGIN over it. The shrink never goes under the
  lead it started from either.
- The late budget is the backstop, and counts what a device's profile tier
  is judged by: a frame shown more than one and a half slots after the frame
  before, on the display's grid (frame_pacer_extended_late_line). More than
  FRAME_PACER_EXTENDED_LATE_BUDGET of them among the last
  FRAME_PACER_EXTENDED_LATE_WINDOW frames started with late starts on stops
  late starts for FRAME_PACER_EXTENDED_STOP seconds, doubling (to
  FRAME_PACER_EXTENDED_STOP_MAXIMUM) each time the next stop comes within a
  window of starting again. After FRAME_PACER_EXTENDED_STOPS_AT_MAXIMUM stops
  at the longest they stay off: a display that shows aimed frames late
  whatever the lead gets a steady frame, not a step in its delay every
  minute. The display's own late frames, counted while late starts are
  stopped, are added to the budget. The frames pushed late behind a late one
  (FRAME_PACER_EXTENDED_PUSHED slots) are the same event. A late frame that
  grew the lead or the cost margin is not counted: the budget is for what
  neither cures.
- A frame shown a quarter second or more after its aim is a load, not a
  frame. The lead also shrinks while frames do not fit, so a lead grown too
  long cannot keep late starts off.
- When the picture gets more pixels (dynamic resolution steps up) the costs
  in the window grow by the same ratio on their GPU part, so the step is
  allowed for before its first frame.
- All of it is kept for each share of the display a frame can have (struct
  frame_pacer_extended_set): a scene class at 30 and one at 60 each keep
  their lead, margins, budget and stop. */

enum frame_pacer_start_state
{
	FRAME_PACER_START_OFF,     /* not asked for, or frames do not wait for the display */
	FRAME_PACER_START_ENGAGED, /* the frame has an aim */
	FRAME_PACER_START_NO_FIT,  /* too little history, the CPU over a slot, or the GPU and the lead over the limit's slots */
	FRAME_PACER_START_HELD    /* stopped by the late budget */
};

/* the shortest slot display.late_start = "extended" starts late for by default: a frame's share of the display at 60
frames a second (display.late_start_rate; frame_pacer_extended_slot_least). Measured on a 120 Hz phone: at 30 frames a
second 98 ms from a frame's start to the screen became 33 ms for 0.8 more late frames in 1,000, at 60 48 ms became
20 ms for 8 more, and at 120 frames with an aim were shown late three times as often as frames without */
#define FRAME_PACER_EXTENDED_RATE 60
/* the lead it starts from (a phone's display took 4 to 5 ms from the GPU's end to the refresh) */
#define FRAME_PACER_EXTENDED_LEAD 0.005
/* frames shown late with their GPU work done a lead ahead mean a lead too short when there are this many among this
many aimed frames, on a refresh grid of 60 Hz: fewer are the display's own. Measured with no late start, a 120 Hz
phone showed 7 to 8 frames in 1,000 late at 120 frames a second, and at 60 on the same panel 15 to 25 a panel
refresh late, where a 60 Hz grid showed about 1: the number goes with the square of the grid's rate
(frame_pacer_extended_lead_misses), between these two */
#define FRAME_PACER_EXTENDED_LEAD_WINDOW 1000
#define FRAME_PACER_EXTENDED_LEAD_MISSES 4
#define FRAME_PACER_EXTENDED_LEAD_MISSES_LEAST 3
#define FRAME_PACER_EXTENDED_LEAD_MISSES_MOST 16
/* the frames behind a late one are pushed late with it for this many slots: they are the same event */
#define FRAME_PACER_EXTENDED_PUSHED 3.5
/* the slow shrink stops this far over a lead known to be too short */
#define FRAME_PACER_EXTENDED_LEAD_MARGIN 0.0015
/* allowed for a frame's shown notice to arrive after its refresh */
#define FRAME_PACER_EXTENDED_NOTICE 0.0015
/* the most the lead may grow to, in refreshes of the panel */
#define FRAME_PACER_EXTENDED_LEAD_MAXIMUM 1.5
/* frames shown on time before a lead that failed is forgotten */
#define FRAME_PACER_EXTENDED_FORGET 36000
/* a frame shown late for its cost adds what it was late by and this to the cost margin, which never passes this share
of a slot and shrinks by this share of itself (a quarter of the step at least) each FRAME_PACER_LATE_CALM frames. Each
growth doubles the frames a shrink waits for, to this many doublings, until the margin is back at nothing: a tail that
comes back is met again once in a long while, not once a shrink */
#define FRAME_PACER_EXTENDED_COST_STEP 0.0005
#define FRAME_PACER_EXTENDED_COST_MAXIMUM 1.0
#define FRAME_PACER_EXTENDED_COST_DECAY 0.125
#define FRAME_PACER_EXTENDED_COST_PATIENCE 3
/* the most of a slot one late frame alone grows the cost margin by, over its step */
#define FRAME_PACER_EXTENDED_COST_ONCE 0.25
/* the late budget: more than this many frames shown late (frame_pacer_extended_late_line) among this many started
with late starts on stop them. A device holds a profile tier at 99.5% of frames on time, five late in 1,000,
and a display shows up to one or so in 1,000 late by itself */
#define FRAME_PACER_EXTENDED_LATE_WINDOW 1000
#define FRAME_PACER_EXTENDED_LATE_BUDGET 2
/* (the most the budget and the display's own late frames together come to, one under the tier's five in 1,000:
frame_pacer_extended_budget) */
#define FRAME_PACER_EXTENDED_LATE_MOST 4
#define FRAME_PACER_EXTENDED_STOP 2.0
#define FRAME_PACER_EXTENDED_STOP_MAXIMUM 64.0
#define FRAME_PACER_EXTENDED_STOPS_AT_MAXIMUM 2
/* frames that keep the chained start after one the GPU could not finish for its own slot */
#define FRAME_PACER_EXTENDED_CHAIN 64
/* the wait for the GPU at a frame's Present that the chained start is trimmed to hold */
#define FRAME_PACER_EXTENDED_GPU_WAIT 0.001

struct frame_pacer_extended
{
	double work[FRAME_PACER_LATE_WINDOW]; /* start to the GPU's end, less waits for the display and for the GPU */
	double gpu[FRAME_PACER_LATE_WINDOW];  /* the GPU's time on the same frame */
	double cpu[FRAME_PACER_LATE_WINDOW];  /* its start to its Present */
	int count, next;
	double lead;            /* 0: FRAME_PACER_EXTENDED_LEAD */
	double lead_failed;     /* a lead that was too short; 0 none known */
	double margin;          /* the cost margin: over the worst cost of the window, for the cost's tail */
	double holdoff_until;   /* late starts are stopped until this time */
	double stop;            /* how long the last stop was; 0 none yet */
	int stops_at_maximum;   /* stops of FRAME_PACER_EXTENDED_STOP_MAXIMUM in a row */
	int off;                /* stopped for good (until the state is cleared) */
	unsigned long counted;  /* frames shown that had an aim on a device holding its rate */
	unsigned long resumed;  /* counted when the last stop began (frames during a stop are not counted) */
	unsigned long late_at[FRAME_PACER_EXTENDED_LATE_MOST]; /* counted at the last late frames, newest first; 0 none */
	unsigned long own_shown, own_late; /* frames shown while late starts were stopped and the device held its rate,
	                        and the late ones among them: the display's own, with no late start. Halved when
	                        own_shown reaches two windows, so what a display did an hour ago fades */
	double late_event_at;   /* when the last frame was shown late by the tier's rule; 0 none */
	double miss_at;         /* when the last aimed frame was shown after its aim (not one pushed late behind another) */
	int lead_misses;        /* frames shown late with their GPU work done a lead ahead, among the last aimed_since */
	unsigned long wobbles;  /* of those, shown under a whole refresh late: the display's timing, not counted there */
	unsigned long aimed_since; /* aimed frames shown since that count began */
	double aimed[FRAME_PACER_LATE_WINDOW]; /* the work of the last frames that had a late start (frames that start at
	                        once measure less: their waits for the display overlap the GPU's work on them) */
	int aimed_next;
	double last_aim;        /* the aim of the frame started last; 0 none */
	int chain;              /* frames left that start no later than the GPU needs them; 0: none */
	double trim;            /* what the measured waits for the GPU have added to the chained start (negative: earlier) */
	double gpu_wait;        /* the last chained frame's wait for the GPU at its Present (negative: the GPU's for it) */
	unsigned long calm;     /* frames shown on time since a frame was last shown late */
	unsigned long cost_grown_at; /* the counted frames when a growth of the cost margin last answered for a late frame */
	int cost_grown;              /* one has */
	int cost_late;               /* a frame has been late for its cost */
	unsigned long cost_late_at;  /* the counted frames at the last one */
	int cost_patience;           /* the doublings of the frames the cost margin's shrink waits for */
	unsigned long cost_idle;     /* frames that did not fit since the cost margin last grew or shrank */
	unsigned long cost_calm; /* frames shown on time since the cost margin last grew: only that keeps it from
	                        shrinking, or the display's own late frames would hold it where it is */
	unsigned long idle;     /* frames that did not fit since the lead last changed */
	double slack_least;     /* the least time between the GPU's end and the aim among frames shown on time; 0 none */
	unsigned long remembered; /* frames shown on time since lead_failed was set */
	unsigned long late_starts, no_fit, behind, held, below, misses, cost_misses, pushed, early, stops, late;
	double offset;          /* shown minus aim, summed over offsets frames */
	unsigned long offsets;
};

/* the rules' state for each share of the display a frame can have, in display link periods: one, two, three, and
four or more */
enum { FRAME_PACER_EXTENDED_SHARES = 4 };

struct frame_pacer_extended_set
{
	struct frame_pacer_extended shares[FRAME_PACER_EXTENDED_SHARES];
	double last_aim; /* the aim of the frame started last, whichever share's rules started it; 0 none */
};

static inline int frame_pacer_extended_share(double share)
{
	long whole = (long)(share + 0.5);

	return whole < 1 ? 0 : whole > FRAME_PACER_EXTENDED_SHARES ? FRAME_PACER_EXTENDED_SHARES - 1 : (int)whole - 1;
}

static inline struct frame_pacer_extended *frame_pacer_extended_of(struct frame_pacer_extended_set *set, int place)
{
	return &set->shares[place < 0 ? 0 : place >= FRAME_PACER_EXTENDED_SHARES ? FRAME_PACER_EXTENDED_SHARES - 1 : place];
}

/* 1 when the rules of the share of the display in force (slots of this many refreshes) have stopped late starts for
good */
static inline int frame_pacer_extended_set_stopped(struct frame_pacer_extended_set *set, double refreshes)
{
	return frame_pacer_extended_of(set, frame_pacer_extended_share(refreshes))->off != 0;
}

/* display.late_start in force as a performance report names it: the setting's own spelling, but "extended_stopped"
(no setting's value) where the extended rules have stopped late starts for good, since frames then start at once and
"extended" would label them with a late start they do not have. rate: display.late_start_rate's, 0 for any */
static inline const char *frame_pacer_late_start_name(int classic, int extended, int rate, int stopped)
{
	return classic ? "true" : !extended ? "false" : stopped ? "extended_stopped" : rate > 0 ? "extended" : "extended_all";
}

/* display.late_start changed to or from the extended rules: what they learned is forgotten, but a share of the
display that stopped late starts for good keeps them stopped. The setting changes with the workload and the scene
class (a profile may turn it on for multiplayer alone), so forgetting the stop tried again at every map: on a display
that shows aimed frames late whatever the lead, that is the late budget's frames and seven stops each time. A new
launch tries again. */
static inline void frame_pacer_extended_set_reset(struct frame_pacer_extended_set *set)
{
	int place, off[FRAME_PACER_EXTENDED_SHARES];

	for (place = 0; place < FRAME_PACER_EXTENDED_SHARES; place++)
		off[place] = set->shares[place].off;
	memset(set, 0, sizeof(*set));
	for (place = 0; place < FRAME_PACER_EXTENDED_SHARES; place++)
		set->shares[place].off = off[place];
}

/* the shortest slot the extended late start acts at for display.late_start_rate (0: any) */
static inline double frame_pacer_extended_slot_least(int rate)
{
	return rate > 0 ? 0.98 / (double)rate : 0.0;
}

/* ---- the extended late start's bookkeeping of one frame, the same for the host (host_frame_pacer.c) and the
simulator (tests/frame_pacer_sim.h), so what the simulator tests is what the host does: what the rules are asked,
what a frame's work is, and how long before its aim the GPU finished it */
struct frame_pacer_extended_frame
{
	double began;   /* when its work began, after its late start's wait and the game's own hold */
	double cpu;     /* seconds from there to its Present, the game's own hold left out */
	double aim;     /* the refresh its late start aimed at; 0 none */
	double allowed; /* the cost its late start allowed for; 0 none */
	double gpu_end; /* when the GPU finished it; 0: not yet */
	int place;      /* whose rules started it: frame_pacer_extended_share */
	int counted;    /* shown late, it is the late budget's (struct frame_pacer_extended_start) */
	int chained;    /* its start was the chained one */
};

/* the frames between their Present and their shown notice, by number: the GPU's report and the shown notice come
from other threads' handlers and name the frame. A place goes to the frame eight later, which is far more than are
ever in flight */
enum { FRAME_PACER_EXTENDED_FRAMES = 8 };

struct frame_pacer_extended_frames
{
	struct
	{
		unsigned long number;
		int known;
		struct frame_pacer_extended_frame frame;
	} places[FRAME_PACER_EXTENDED_FRAMES];
	unsigned long newest; /* the number of the frame added last */
	int any;
};

/* what a frame's start is decided from. now: the clock; refresh: the time of
any one refresh on that clock; period: the display link's; panel: the panel's
own period where it is shorter than the link's (0: the link's); share: the
frame's share in link periods (frame_pacer_share); limit: the frames in
flight's limit (0 none); in_flight: frames handed to the display and not yet
shown; shown_last: when the last frame was shown (0 unknown); slot_least:
frames whose share of the display is shorter than this many seconds start at
once (0: none are; frame_pacer_extended_slot_least); gpu_free, gpu_soonest:
when the GPU is expected to have finished the frames handed to it, and the
soonest it can have (frame_pacer_extended_gpu_free; 0 or in the past: it is
free) */
struct frame_pacer_extended_input
{
	double now, refresh, period, panel, share;
	int limit, in_flight;
	double shown_last;
	double slot_least;
	double gpu_free, gpu_soonest;
};

struct frame_pacer_extended_start
{
	double wait;    /* seconds to wait before the frame's work; 0 none */
	double aim;     /* when the frame aims to be shown; 0 none */
	double allowed; /* the cost allowed for; 0 none */
	enum frame_pacer_start_state state;
	int counted;    /* it has an aim on a device that holds its rate: shown late, it is the late budget's */
	int chained;    /* it starts no later than the GPU needs it */
};

static inline double frame_pacer_extended_lead(const struct frame_pacer_extended *late)
{
	return late->lead > 0.0 ? late->lead : FRAME_PACER_EXTENDED_LEAD;
}

static inline double frame_pacer_extended_worst(const double *costs, int count)
{
	double worst = 0.0;
	int index;

	for (index = 0; index < count; index++)
		if (costs[index] > worst)
			worst = costs[index];
	return worst;
}

static inline double frame_pacer_extended_least(const double *costs, int count)
{
	double least = count ? costs[0] : 0.0;
	int index;

	for (index = 1; index < count; index++)
		if (costs[index] < least)
			least = costs[index];
	return least;
}

static inline double frame_pacer_extended_mean(const double *costs, int count)
{
	double sum = 0.0;
	int index;

	for (index = 0; index < count; index++)
		sum += costs[index];
	return count ? sum / (double)count : 0.0;
}

/* a frame's bookkeeping, or NULL when it was never added or its place has gone to a later frame */
static inline struct frame_pacer_extended_frame *frame_pacer_extended_frames_find(struct frame_pacer_extended_frames *frames,
	unsigned long number)
{
	return frames->places[number % FRAME_PACER_EXTENDED_FRAMES].known &&
		frames->places[number % FRAME_PACER_EXTENDED_FRAMES].number == number ?
		&frames->places[number % FRAME_PACER_EXTENDED_FRAMES].frame : NULL;
}

/* when the GPU will have finished the frames handed to it: the latest end known, and for each frame not finished
`gpu` seconds from its Present or the end of the one before, whichever is later. A report still on its way makes this
late, never early. 0 when no frame is known */
static inline double frame_pacer_extended_gpu_free_after(struct frame_pacer_extended_frames *frames, double gpu)
{
	double free_at = 0.0;
	unsigned long number, back;

	if (!frames->any)
		return 0.0;
	for (back = FRAME_PACER_EXTENDED_FRAMES; back-- > 0;)
	{
		const struct frame_pacer_extended_frame *frame;

		if (frames->newest < back)
			continue;
		number = frames->newest - back;
		if (!(frame = frame_pacer_extended_frames_find(frames, number)))
			continue;
		if (frame->gpu_end > 0.0)
		{
			if (frame->gpu_end > free_at)
				free_at = frame->gpu_end;
		}
		else
			free_at = (frame->began + frame->cpu > free_at ? frame->began + frame->cpu : free_at) + gpu;
	}
	return free_at;
}

/* what the planner is told of the GPU: when it is expected to be free (the window's mean GPU time for each frame not
finished) and the soonest it can be (the least: what a chained start must not come after) */
static inline void frame_pacer_extended_gpu_free(const struct frame_pacer_extended *late,
	struct frame_pacer_extended_frames *frames, double *expected, double *soonest)
{
	*expected = frame_pacer_extended_gpu_free_after(frames, frame_pacer_extended_mean(late->gpu, late->count));
	*soonest = frame_pacer_extended_gpu_free_after(frames, frame_pacer_extended_least(late->gpu, late->count));
}

/* the late frames with their GPU work done a lead ahead that mean a lead too short, for the refresh grid's step in
seconds (frame_pacer_extended_step) */
static inline int frame_pacer_extended_lead_misses(double step)
{
	double rate = step > 0.0 ? 1.0 / (60.0 * step) : 1.0;
	int misses = (int)((double)FRAME_PACER_EXTENDED_LEAD_MISSES * rate * rate + 0.5);

	return misses < FRAME_PACER_EXTENDED_LEAD_MISSES_LEAST ? FRAME_PACER_EXTENDED_LEAD_MISSES_LEAST :
		misses > FRAME_PACER_EXTENDED_LEAD_MISSES_MOST ? FRAME_PACER_EXTENDED_LEAD_MISSES_MOST : misses;
}

/* the refresh grid's step: the panel's period where it is the shorter */
static inline double frame_pacer_extended_step(double period, double panel)
{
	double ratio;

	if (panel < 1.0 / 240.0 || panel >= period)
		return period;
	/* (only when the link's refreshes are refreshes of the panel: an 80 Hz link on a 120 Hz panel is one and a half
	of the panel's, and its own grid is the only one both share) */
	ratio = period / panel;
	return ratio - (double)(long)(ratio + 0.5) < 0.02 && (double)(long)(ratio + 0.5) - ratio < 0.02 ? panel : period;
}

/* the slow shrink of the lead, a quarter step at a time, never under the lead it started from or
FRAME_PACER_EXTENDED_LEAD_MARGIN over a lead known to be too short */
static inline void frame_pacer_extended_shrink(struct frame_pacer_extended *late)
{
	double lead = frame_pacer_extended_lead(late);
	double least = late->lead_failed > 0.0 ? late->lead_failed + FRAME_PACER_EXTENDED_LEAD_MARGIN :
		FRAME_PACER_EXTENDED_LEAD;

	if (least < FRAME_PACER_EXTENDED_LEAD)
		least = FRAME_PACER_EXTENDED_LEAD;
	if (lead - FRAME_PACER_LATE_LEAD_STEP / 4.0 > least)
		late->lead = lead - FRAME_PACER_LATE_LEAD_STEP / 4.0;
	else if (lead > least)
		late->lead = least;
}

/* a late frame for the late budget: shown more than this long after the frame before. The tier's line is one and a
half slots (frame_pacer_shown_add), and a frame is shown a whole number of the grid's steps after the one before: a
slot and none, one, two more. The line is halfway between the last such interval that is not over one and a half
slots and the first that is, so the clock's last digit never decides: at 60 on a 60 Hz panel one and a half slots
(16.7 ms on time, 33.3 late); at 60 on a 120 Hz panel 29.2 ms (25.0 ms, a frame one panel refresh late, is exactly
the tier's line and is not over it; 33.3 is late); at 30 on a 120 Hz panel 54.2 ms (50.0 is the tier's line, 58.3 is
late). A fixed 1.75 slots was right at 60 on 120 Hz alone: at 30 on 120 Hz it is 58.3 ms, the very interval of a
frame three refreshes late, which fell either side of it. Bug class: a threshold in units of one thing (slots) for
events that come in units of another (the grid's steps) */
static inline double frame_pacer_extended_late_line(double slot, double step)
{
	long steps;

	if (step <= 0.0 || step > slot)
		step = slot;
	/* (the steps over a slot that are still not over one and a half slots) */
	steps = (long)(0.5 * slot / step + 1e-6);
	return slot + ((double)steps + 0.5) * step;
}

/* the cost margin's shrink: a share of itself, a quarter of its step at least */
static inline void frame_pacer_extended_cost_shrink(struct frame_pacer_extended *late)
{
	double by = FRAME_PACER_EXTENDED_COST_DECAY * late->margin;

	if (by < FRAME_PACER_EXTENDED_COST_STEP / 4.0)
		by = FRAME_PACER_EXTENDED_COST_STEP / 4.0;
	late->margin = late->margin > by ? late->margin - by : 0.0;
	if (late->margin <= 0.0)
		late->cost_patience = 0;
}

/* a frame with an aim was shown on time: the cost margin's own slow shrink */
static inline void frame_pacer_extended_cost_calm(struct frame_pacer_extended *late)
{
	if (++late->cost_calm < (unsigned long)FRAME_PACER_LATE_CALM << late->cost_patience)
		return;
	late->cost_calm = 0;
	frame_pacer_extended_cost_shrink(late);
}

/* the cost margin grows by its step and by what a frame was late for its cost by (over: seconds, 0 or NAN unknown).
One late frame says little about the cost's tail (a load ending, a hitch of any size), so alone it counts for
FRAME_PACER_EXTENDED_COST_ONCE of a slot at most; when another was late for its cost among the last
FRAME_PACER_EXTENDED_LATE_WINDOW counted frames the tail is real, and the margin takes its size. 1 when it had all of
that to grow by (a growth cut short by the margin's most answers for no late frame) and no other growth has answered
for a late frame among the last FRAME_PACER_EXTENDED_LATE_WINDOW counted frames */
static inline int frame_pacer_extended_cost_grow(struct frame_pacer_extended *late, double slot, double over)
{
	double by = FRAME_PACER_EXTENDED_COST_STEP;
	int whole, again = late->cost_late && late->counted - late->cost_late_at < FRAME_PACER_EXTENDED_LATE_WINDOW;

	late->cost_late = 1;
	late->cost_late_at = late->counted;
	if (over == over && over > 0.0)
		by += again || over < FRAME_PACER_EXTENDED_COST_ONCE * slot ? over : FRAME_PACER_EXTENDED_COST_ONCE * slot;
	whole = late->margin + by <= FRAME_PACER_EXTENDED_COST_MAXIMUM * slot + 1e-9;

	if (whole && late->cost_grown && late->counted - late->cost_grown_at < FRAME_PACER_EXTENDED_LATE_WINDOW)
		whole = 0;
	else if (whole)
	{
		late->cost_grown = 1;
		late->cost_grown_at = late->counted;
	}
	if (late->cost_patience < FRAME_PACER_EXTENDED_COST_PATIENCE)
		late->cost_patience++;
	late->cost_idle = 0;
	late->margin += by;
	if (late->margin > FRAME_PACER_EXTENDED_COST_MAXIMUM * slot)
		late->margin = FRAME_PACER_EXTENDED_COST_MAXIMUM * slot;
	late->cost_calm = 0;
	return whole;
}

static inline struct frame_pacer_extended_start frame_pacer_extended_wait(struct frame_pacer_extended *late,
	const struct frame_pacer_extended_input *in)
{
	struct frame_pacer_extended_start start = { 0.0, 0.0, 0.0, FRAME_PACER_START_NO_FIT, 0, 0 };
	double lead, work, gpu, cpu, budget, slot, step, earliest, ready, occupied = 0.0, aim, begin, grant, mean, margin;
	int limit = in->limit > 0 ? in->limit : 2, below = 0;
	double before = late->last_aim;

	late->last_aim = 0.0;
	if (late->off || in->now < late->holdoff_until)
	{
		late->held++;
		start.state = FRAME_PACER_START_HELD;
		return start;
	}
	if (in->period < 1.0 / 240.0 || in->period > 1.0 / 20.0)
	{
		late->no_fit++;
		return start;
	}
	step = frame_pacer_extended_step(in->period, in->panel);
	slot = (in->share >= 1.0 ? in->share : 1.0) * in->period;
	/* (a rate it is not used at: the frame starts at once, as with no late start, and is not the late budget's) */
	if (slot < in->slot_least)
	{
		late->no_fit++;
		return start;
	}
	if (late->count < FRAME_PACER_LATE_HISTORY)
	{
		late->no_fit++;
		return start;
	}
	lead = frame_pacer_extended_lead(late);
	work = frame_pacer_extended_worst(late->work, late->count);
	if (work < frame_pacer_extended_worst(late->aimed, FRAME_PACER_LATE_WINDOW))
		work = frame_pacer_extended_worst(late->aimed, FRAME_PACER_LATE_WINDOW);
	gpu = frame_pacer_extended_worst(late->gpu, late->count);
	cpu = frame_pacer_extended_worst(late->cpu, late->count);
	mean = frame_pacer_extended_mean(late->gpu, late->count);
	/* (the cost margin is for the tail of a cost the device holds its rate at: below its rate on the mean there is
	no refresh of its own to be early for) */
	margin = mean <= slot ? late->margin : 0.0;
	/* (and never so long that it alone keeps every frame from fitting: no more than the GPU's time and the lead
	leave of the limit's slots. A margin over that turned late starts off by itself, and on one device they did not
	come back: while frames started at once their time from start to Present rose to 28 to 31 ms of a 33.3 ms slot
	with the GPU's time unchanged, because the game's own hold for its frame rate was counted in it
	(frame_pacer_held_of), and the frame's work was then over a slot. A tail the margin cannot cover inside the
	slot is the late budget's) */
	if (margin > 0.0 && gpu + margin + lead + FRAME_PACER_EXTENDED_NOTICE > (double)limit * slot)
	{
		margin = (double)limit * slot - gpu - lead - FRAME_PACER_EXTENDED_NOTICE - 1e-6;
		if (margin < 0.0)
			margin = 0.0;
	}
	budget = work + margin + lead;
	/* what no start can change: the CPU's work over a slot, and a GPU time that with the lead passes the limit's
	slots (the frame's Present waits for one of them, which comes back only when the frame that has it is shown) */
	if (cpu > slot || gpu + margin + lead + FRAME_PACER_EXTENDED_NOTICE > (double)limit * slot)
	{
		late->no_fit++;
		late->aimed[late->aimed_next] = 0.0;
		late->aimed_next = (late->aimed_next + 1) % FRAME_PACER_LATE_WINDOW;
		/* (a lead grown too long to fit comes back down by itself: frames that start at once teach it nothing) */
		if (++late->idle >= FRAME_PACER_LATE_CALM)
		{
			late->idle = 0;
			frame_pacer_extended_shrink(late);
		}
		/* (and so does a cost margin, at its own patience) */
		if (++late->cost_idle >= (unsigned long)FRAME_PACER_LATE_CALM << late->cost_patience)
		{
			late->cost_idle = 0;
			frame_pacer_extended_cost_shrink(late);
		}
		return start;
	}
	/* the earliest it can be shown: for its own work from now, and for the GPU's from when the GPU is free */
	earliest = in->now + budget;
	/* (without the cost margin: the margin is for a frame's own long work, which moves its start, and counted here
	too it made a frame behind one long frame look too late for a slot it had time for) */
	ready = in->gpu_free > in->now ? in->gpu_free + mean + lead : 0.0;
	/* the last slot spoken for */
	if (in->shown_last > 0.0 && in->now - in->shown_last < 0.25)
	{
		/* (no more frames are in flight than the limit lets be) */
		int in_flight = in->in_flight < 0 ? 0 : in->limit > 0 && in->in_flight > in->limit ? in->limit : in->in_flight;

		occupied = in->shown_last + (double)in_flight * slot;
	}
	if (in->in_flight > 0 && before > occupied)
		occupied = before;
	if (occupied > 0.0 && (earliest > ready ? earliest : ready) <= occupied + slot + 0.25 * lead)
	{
		/* the frames before keep the phase: one slot after the last one, on the nearest refresh */
		aim = occupied + slot;
		aim = in->refresh + step * (double)(long)((aim - in->refresh) / step + (aim >= in->refresh ? 0.5 : -0.5));
	}
	else if (occupied > 0.0 && ready <= occupied + slot + 0.25 * lead)
	{
		/* behind for its own work: it cannot make the slot after the last one spoken for and the GPU is not what
		keeps it. It never sleeps then (the display has a free slot it is already late for): it starts at once with
		no aim */
		late->behind++;
		return start;
	}
	else
	{
		/* nothing shown lately, or the GPU cannot finish it for its own slot: the first refresh it can make */
		double from = earliest > ready ? earliest : ready;

		aim = in->refresh + step * (double)(long)((from - in->refresh) / step + 1.0);
		if (occupied > 0.0)
		{
			below = 1;
			late->below++;
			late->chain = FRAME_PACER_EXTENDED_CHAIN;
			/* (a device that holds its rate on the mean fell behind on one long frame: the cost's tail, which the
			cost margin is for. The long frame grew the margin by its own size if it was shown late; this one, late
			behind it, is the same event and not the late budget's) */
			if (mean <= slot)
				below = 2;
		}
	}
	begin = aim - budget;
	/* chained: no later than the GPU needs it, so the GPU is never left idle for a refresh's sake */
	if (late->chain > 0)
	{
		double needed = in->gpu_soonest > in->now ? in->gpu_soonest : in->now;

		/* (nor before a slot can be had, when the frames in flight are at their limit: a Present that waits for
		one has read its input early for nothing) */
		if (in->limit > 0 && in->in_flight >= in->limit && in->shown_last > 0.0 &&
			in->shown_last + (double)(in->in_flight - in->limit + 1) * step + FRAME_PACER_EXTENDED_NOTICE > needed)
			needed = in->shown_last + (double)(in->in_flight - in->limit + 1) * step + FRAME_PACER_EXTENDED_NOTICE;
		needed += late->trim - cpu;

		if (needed < begin)
			begin = needed;
		start.chained = 1;
		if (!below)
			late->chain--;
	}
	/* (its Present no earlier than a slot can be had: the limit's slots before its own, when the shown notice of
	the frame whose slot it takes has come) */
	grant = aim - (double)limit * slot + FRAME_PACER_EXTENDED_NOTICE - cpu;
	if (begin < grant && !start.chained)
		begin = grant;
	/* (frames in flight that are never shown must not hold the game: a wait past the limit's slots and one is a
	wrong guess) */
	if (begin - in->now > ((double)limit + 1.0) * slot)
	{
		late->no_fit++;
		start.chained = 0;
		return start;
	}
	start.state = FRAME_PACER_START_ENGAGED;
	/* (the late budget's: a frame with an aim on a device that holds its rate. Below its rate on the mean the late
	frames are the load's, with or without a late start) */
	start.counted = mean <= slot && below != 2;
	start.aim = late->last_aim = aim;
	start.allowed = work + margin;
	start.wait = begin > in->now ? begin - in->now : 0.0;
	late->late_starts++;
	return start;
}

/* a frame's start by the rules of its share of the display. The slot the frame before spoke for is the same slot
whichever share's rules gave it: across a change of scene class the first frame of the new rate aims after the last
of the old */
static inline struct frame_pacer_extended_start frame_pacer_extended_start_for(struct frame_pacer_extended_set *set,
	const struct frame_pacer_extended_input *in)
{
	struct frame_pacer_extended *late = frame_pacer_extended_of(set, frame_pacer_extended_share(in->share));
	struct frame_pacer_extended_start start;

	late->last_aim = set->last_aim;
	start = frame_pacer_extended_wait(late, in);
	set->last_aim = late->last_aim;
	return start;
}

/* a frame's GPU work ended: work, from its start to that end less its waits for the display and the GPU; gpu, the
GPU's time on it; cpu, from its start to its Present; allowed, what its start allowed for (0: it started at once) */
static inline void frame_pacer_extended_cost(struct frame_pacer_extended *late, double work, double gpu, double cpu,
	double allowed)
{
	/* (a quarter second or more is a load or the background, not a frame) */
	if (work <= 0.0 || work >= 0.25)
		return;
	late->work[late->next] = work;
	late->gpu[late->next] = gpu > 0.0 && gpu < work ? gpu : 0.0;
	late->cpu[late->next] = cpu > 0.0 && cpu < work ? cpu : 0.0;
	late->next = (late->next + 1) % FRAME_PACER_LATE_WINDOW;
	if (late->count < FRAME_PACER_LATE_WINDOW)
		late->count++;
	if (allowed > 0.0)
	{
		late->aimed[late->aimed_next] = work;
		late->aimed_next = (late->aimed_next + 1) % FRAME_PACER_LATE_WINDOW;
	}
}

/* the picture has ratio times the pixels from the next frame on */
static inline void frame_pacer_extended_scale(struct frame_pacer_extended *late, double ratio)
{
	int index;

	if (!(ratio > 1.0) || ratio > 16.0)
		return;
	for (index = 0; index < FRAME_PACER_LATE_WINDOW; index++)
		if (late->aimed[index] > 0.0)
			late->aimed[index] += frame_pacer_extended_worst(late->gpu, late->count) * (ratio - 1.0);
	for (index = 0; index < late->count; index++)
	{
		late->work[index] += late->gpu[index] * (ratio - 1.0);
		late->gpu[index] *= ratio;
	}
}

/* the late frames in a window that late starts go on through: the budget, and as many as the display shows late by
itself, measured over the frames shown while late starts were stopped and the device held its rate (none until a
window of them has been seen), to FRAME_PACER_EXTENDED_LATE_MOST together. A display that shows one or two frames in
1,000 late with no late start is not stopped for those */
static inline int frame_pacer_extended_budget(const struct frame_pacer_extended *late)
{
	unsigned long own = late->own_shown >= FRAME_PACER_EXTENDED_LATE_WINDOW ?
		(late->own_late * FRAME_PACER_EXTENDED_LATE_WINDOW + late->own_shown / 2) / late->own_shown : 0;

	return own + FRAME_PACER_EXTENDED_LATE_BUDGET > FRAME_PACER_EXTENDED_LATE_MOST ? FRAME_PACER_EXTENDED_LATE_MOST :
		(int)own + FRAME_PACER_EXTENDED_LATE_BUDGET;
}

/* the late budget takes a frame shown late by the tier's rule: over the budget, late starts stop */
static inline void frame_pacer_extended_late(struct frame_pacer_extended *late, double slot, double now)
{
	int index, budget = frame_pacer_extended_budget(late);

	/* (the frames pushed late behind a late one are the same event) */
	if (late->late_event_at > 0.0 && now < late->late_event_at + FRAME_PACER_EXTENDED_PUSHED * slot)
		return;
	late->late_event_at = now;
	late->late++;
	if (!late->late_at[budget - 1] || late->counted - late->late_at[budget - 1] >= FRAME_PACER_EXTENDED_LATE_WINDOW)
	{
		for (index = FRAME_PACER_EXTENDED_LATE_MOST - 1; index > 0; index--)
			late->late_at[index] = late->late_at[index - 1];
		late->late_at[0] = late->counted;
		return;
	}
	/* over the budget */
	late->stop = late->stop > 0.0 && late->counted - late->resumed < FRAME_PACER_EXTENDED_LATE_WINDOW ? late->stop * 2.0 :
		FRAME_PACER_EXTENDED_STOP;
	if (late->stop >= FRAME_PACER_EXTENDED_STOP_MAXIMUM)
	{
		late->stop = FRAME_PACER_EXTENDED_STOP_MAXIMUM;
		if (++late->stops_at_maximum >= FRAME_PACER_EXTENDED_STOPS_AT_MAXIMUM)
			late->off = 1;
	}
	else
		late->stops_at_maximum = 0;
	late->stops++;
	late->holdoff_until = now + late->stop;
	late->resumed = late->counted;
	late->chain = 0;
	late->trim = 0.0;
	memset(late->late_at, 0, sizeof(late->late_at));
}

/* a frame was shown at this time. aim: the refresh it aimed for (0 none); slack: how long before its aim its GPU work
ended (negative: after it; NAN unknown); step: frame_pacer_extended_step; slot: the frame's share of the display, in
seconds; interval: the time since the frame shown before it (0 unknown); counted: late starts were on when it started;
now: the clock */
static inline void frame_pacer_extended_shown(struct frame_pacer_extended *late, double aim, double at, double slack,
	double step, double slot, double interval, int counted, double now)
{
	double lead = frame_pacer_extended_lead(late);
	int grew = 0, aimed = aim > 0.0 && at > 0.0 && at <= aim + 0.25;

	if (at <= 0.0)
		return;
	if (aimed)
	{
		late->offset += at - aim;
		late->offsets++;
		if (++late->aimed_since > FRAME_PACER_EXTENDED_LEAD_WINDOW)
		{
			late->aimed_since = 0;
			late->lead_misses = 0;
		}
	}
	if (aimed && at > aim + 0.5 * step)
	{
		/* (pushed late behind a late frame: the same event) */
		if (late->miss_at > 0.0 && now < late->miss_at + FRAME_PACER_EXTENDED_PUSHED * (slot > step ? slot : step))
			late->pushed++;
		else
		{
			late->misses++;
			late->calm = late->idle = 0;
			late->miss_at = now;
			/* (a frame whose GPU end is not known says nothing about the lead: it counts as one that cost too much) */
			if (slack == slack && slack >= lead - 0.0005)
			{
				/* done a lead ahead and still late: the display's own, unless there are many. Under a whole refresh
				late (a phone's panel shows a ready frame half a refresh, 4.17 ms, after its aim and the next one
				12.5 ms later) is the display's timing whatever the lead: a longer lead would not have caught the
				refresh */
				if (at < aim + 0.75 * step)
					late->wobbles++;
				else if (++late->lead_misses >= frame_pacer_extended_lead_misses(step))
				{
					late->lead_misses = 0;
					late->aimed_since = 0;
					late->lead_failed = lead;
					late->remembered = 0;
					late->lead = lead + FRAME_PACER_LATE_LEAD_STEP;
					if (late->lead > FRAME_PACER_EXTENDED_LEAD_MAXIMUM * step)
						late->lead = FRAME_PACER_EXTENDED_LEAD_MAXIMUM * step;
					/* (only a lead that did grow answers for the frame) */
					grew = late->lead > lead;
				}
			}
			else
			{
				/* it cost more than was allowed: the cost's tail */
				late->cost_misses++;
				/* (not below its rate, where every frame is late for its cost and no margin helps) */
				if (counted)
					grew = frame_pacer_extended_cost_grow(late, slot, slack == slack ? lead - slack : 0.0);
			}
		}
	}
	else if (aimed)
	{
		if (at < aim - 0.5 * step)
			late->early++;
		if (late->lead_failed > 0.0 && ++late->remembered >= FRAME_PACER_EXTENDED_FORGET)
			late->lead_failed = 0.0;
		if (slack == slack && slack > 0.0 && (late->slack_least <= 0.0 || slack < late->slack_least))
			late->slack_least = slack;
		if (++late->calm >= FRAME_PACER_LATE_CALM)
		{
			late->calm = 0;
			frame_pacer_extended_shrink(late);
		}
		frame_pacer_extended_cost_calm(late);
	}
	/* while late starts are stopped: what the display shows late by itself (not the frames pushed late behind the
	one that stopped them, and not while the load keeps the device under its rate: those late frames are the load's,
	and counted as the display's they would raise the budget for good). Bug class: a baseline measured while the
	thing it is a baseline for is not holding */
	if (late->off || now < late->holdoff_until)
	{
		if (interval > 0.0 && interval < 0.25 && late->count >= FRAME_PACER_LATE_HISTORY &&
			frame_pacer_extended_mean(late->gpu, late->count) <= slot &&
			frame_pacer_extended_worst(late->cpu, late->count) <= slot)
		{
			if (late->own_shown >= 2 * FRAME_PACER_EXTENDED_LATE_WINDOW)
			{
				late->own_shown /= 2;
				late->own_late /= 2;
			}
			late->own_shown++;
			if (interval > frame_pacer_extended_late_line(slot, step) &&
				!(late->late_event_at > 0.0 && now < late->late_event_at + FRAME_PACER_EXTENDED_PUSHED * slot))
			{
				late->late_event_at = now;
				late->own_late++;
			}
		}
		return;
	}
	/* the late budget, by the rule a device's tier is judged by */
	if (!counted)
		return;
	late->counted++;
	if (grew)
		/* (a late frame that grew the lead or the cost margin is not counted: the growth is the answer to it, and
		both have a most they grow to) */
		;
	else if (interval > frame_pacer_extended_late_line(slot, step) && interval < 0.25)
		frame_pacer_extended_late(late, slot, now);
}

/* the refreshes a frame stays up for a scene class's frame rate, rounded up so the rate is a ceiling and never
exceeded (30 on a 100 Hz display is 4 refreshes, 25 frames a second; 60 on 144 Hz is 3, 48): 1 without a rate or
when the display is no faster, at most 8. The pacer's own share of a cap (frame_pacer_share) rounds to nearest */
static inline long frame_pacer_scene_refreshes(double period, double rate)
{
	double refreshes;

	if (rate <= 0.0 || period <= 0.0)
		return 1;
	refreshes = ceil(1.0 / (period * rate) - 0.05);
	return refreshes < 1.0 ? 1 : refreshes > 8.0 ? 8 : (long)refreshes;
}

/* each frame's own GPU time, summed by the handlers of its command buffers on other threads: a slot holds the
frame's number (its low 32 bits, high half) and the nanoseconds so far (low half, saturating). A frame's first
buffer takes the slot from the frame eight earlier, and a buffer of that earlier frame completing after this is
counted toward nothing, so a late handler never lands on the frame eight later */
static inline void frame_pacer_gpu_add(_Atomic uint64_t *slot, unsigned long frame, uint64_t nanoseconds)
{
	uint32_t tag = (uint32_t)frame;
	uint64_t seen = atomic_load(slot);

	for (;;)
	{
		uint32_t held = (uint32_t)(seen >> 32);
		uint64_t sum, next;

		if (held != tag && (int32_t)(tag - held) < 0)
			return;
		sum = held == tag ? (seen & 0xffffffffu) + nanoseconds : nanoseconds;
		next = ((uint64_t)tag << 32) | (sum > 0xffffffffu ? 0xffffffffu : sum);
		if (atomic_compare_exchange_weak(slot, &seen, next))
			return;
	}
}

/* the frame's sum, and the slot's count starts again; 0 for a frame that never added */
static inline uint64_t frame_pacer_gpu_take(_Atomic uint64_t *slot, unsigned long frame)
{
	uint32_t tag = (uint32_t)frame;
	uint64_t seen = atomic_load(slot);

	while ((uint32_t)(seen >> 32) == tag)
		if (atomic_compare_exchange_weak(slot, &seen, (uint64_t)tag << 32))
			return seen & 0xffffffffu;
	return 0;
}

/* The game's own hold. A game that keeps a frame rate by itself waits inside its frame, between the frame's start
and its Present: the Xbox loop holds a frame for the blanks of its 30 frames a second (main.c's main_update_time and
main_rasterizer_throttle, which run whenever frames are not drawn between ticks), and the Mac app's cap sleeps before
Present (host_frame_rate_limit). That wait is not the frame's work. A frame the late start aimed has waited before
its start and finds nothing left to hold for, so its hold is 0; a frame that starts at once is held for about a slot
less its work. Counted as work, the hold made every frame that started at once cost a slot from start to Present,
and whenever a blank came a little late, more than a slot, which no start can change: late starts once off stayed
off (on a 120 Hz iPad at 30 frames a second, from 40 seconds to a whole 5 minute run; they came back only when a
hitch moved the hold a blank earlier, so that the frame waited for its slot in Present instead, which was never
counted). So the hold is told (frame_pacer_frame_held) and left out here.

held: the seconds of cpu that were the hold; the rest is the frame's work from start to Present. */
static inline double frame_pacer_held_of(double held, double cpu)
{
	return held > 0.0 && cpu > 0.0 ? held < cpu ? held : cpu : 0.0;
}

/* a frame at its Present: began and cpu, from its start to its Present, held: the game's own hold in that time
(frame_pacer_held_of); aim and allowed as struct frame_pacer_extended_frame; place: whose rules started it; counted,
chained: as its start said */
static inline void frame_pacer_extended_frames_add(struct frame_pacer_extended_frames *frames, unsigned long number,
	double began, double cpu, double held, double aim, double allowed, int place, int counted, int chained)
{
	struct frame_pacer_extended_frame frame = { began + frame_pacer_held_of(held, cpu),
		cpu - frame_pacer_held_of(held, cpu), aim, allowed, 0.0, place, counted, chained };

	frames->places[number % FRAME_PACER_EXTENDED_FRAMES].number = number;
	frames->places[number % FRAME_PACER_EXTENDED_FRAMES].known = 1;
	frames->places[number % FRAME_PACER_EXTENDED_FRAMES].frame = frame;
	frames->newest = number;
	frames->any = 1;
}

/* what frame_pacer_extended_wait is asked. handed, shown_highest: the frames handed to the display and the highest
of them a shown notice has come for (those between are in flight); the rest as struct frame_pacer_extended_input */
static inline struct frame_pacer_extended_input frame_pacer_extended_asked(double now, double refresh, double period,
	double panel, double share, int limit, unsigned long handed, unsigned long shown_highest, double shown_last,
	double slot_least, double gpu_free, double gpu_soonest)
{
	struct frame_pacer_extended_input in = { now, refresh, period, panel, share, limit, (int)(handed - shown_highest),
		shown_last, slot_least, gpu_free, gpu_soonest };

	return in;
}

/* the GPU finished a frame at gpu_end, after gpu seconds on it; frames: where it and the frame before it are kept,
by number (a frame that is gone counts nothing; so does one whose frame before is gone or not finished, because its
wait for the GPU cannot be told from its work); waited: the seconds of its work spent waiting for the display (0 or
less: none) */
static inline void frame_pacer_extended_frame_finished(struct frame_pacer_extended_set *set,
	struct frame_pacer_extended_frames *frames, unsigned long number, double gpu_end, double gpu, double waited)
{
	struct frame_pacer_extended_frame *frame = frame_pacer_extended_frames_find(frames, number);
	const struct frame_pacer_extended_frame *before = number ? frame_pacer_extended_frames_find(frames, number - 1) : NULL;
	struct frame_pacer_extended *late;
	double handed, wait;

	if (!frame || frame->began <= 0.0)
		return;
	frame->gpu_end = gpu_end;
	if (!before || before->gpu_end <= 0.0)
		return;
	late = frame_pacer_extended_of(set, frame->place);
	/* its wait for the GPU: from when it was handed over to the end of the frame before (negative: the GPU waited
	for it) */
	handed = frame->began + frame->cpu + (waited > 0.0 ? waited : 0.0);
	wait = before->gpu_end - handed;
	frame_pacer_extended_cost(late, gpu_end - frame->began - (waited > 0.0 ? waited : 0.0) - (wait > 0.0 ? wait : 0.0), gpu,
		frame->cpu, frame->allowed);
	/* (a frame that waited in its Present, for a slot or the display, was not kept from the GPU by its start) */
	if (frame->chained && waited < 0.0005)
	{
		/* the chained start, trimmed: twice what the GPU waited at once, a twentieth of what the frame waited too
		long, so an idle GPU is rare: it costs frames, and a frame's wait only a little of its delay */
		late->gpu_wait = wait;
		late->trim += wait < 0.0 ? 2.0 * wait : 0.05 * (wait - FRAME_PACER_EXTENDED_GPU_WAIT);
		if (late->trim < -0.05)
			late->trim = -0.05;
		if (late->trim > 0.05)
			late->trim = 0.05;
	}
}

/* a frame was shown at this time. frame: its bookkeeping, or NULL when it is gone (the GPU's end is then unknown, as
it is when its report has not come, and whose rules started it is taken from the share); aim: the refresh it aimed
at (0 none); interval: the time since the frame shown before it; period, panel, share: as
struct frame_pacer_extended_input; now: the clock */
static inline void frame_pacer_extended_frame_shown(struct frame_pacer_extended_set *set,
	const struct frame_pacer_extended_frame *frame, double aim, double at, double interval, double period, double panel,
	double share, double now)
{
	double slack = frame && frame->gpu_end > 0.0 ? aim - frame->gpu_end : (double)NAN;
	int place = frame ? frame->place : frame_pacer_extended_share(share);

	/* (its slot is the one it was started for: across a change of scene class the share in force is the next
	frame's) */
	frame_pacer_extended_shown(frame_pacer_extended_of(set, place), aim, at, slack, frame_pacer_extended_step(period, panel),
		(frame && place < FRAME_PACER_EXTENDED_SHARES - 1 ? (double)(place + 1) : share) * period, interval,
		frame ? frame->counted : 0, now);
}


/* ---------- when frames were shown */

struct frame_pacer_shown
{
	double last;         /* when the frame before was shown; 0: none yet */
	unsigned long frames, intervals, late;
	double longest;      /* seconds */
};

/* a frame was shown at this time (seconds; 0 or less: it never was, and
nothing is counted). Returns the time since the frame before it, or 0 for the
first. An interval over one and a half times the frame's share of the
display (refreshes) is late: a frame was repeated or dropped. Intervals are
whole refreshes, and at an even share one of them is exactly one and a half
times it (50.0 ms at 30 on a 120 Hz panel), which is not over it: the line
is frame_pacer_extended_late_line's, half a refresh past the last interval
that is not late, so the clock's last digit does not decide and this count
and the late budget's agree. A quarter of a second or more is a load or the
background, not a frame, and starts again. */
static inline double frame_pacer_shown_add(struct frame_pacer_shown *shown, double at, double period, double refreshes)
{
	double interval = 0.0;

	if (at <= 0.0)
		return 0.0;
	shown->frames++;
	if (shown->last > 0.0 && at > shown->last)
	{
		interval = at - shown->last;
		if (interval < 0.25)
		{
			shown->intervals++;
			if (period > 0.0 && interval > frame_pacer_extended_late_line(refreshes * period, period))
				shown->late++;
			if (interval > shown->longest)
				shown->longest = interval;
		}
	}
	shown->last = at;
	return interval;
}
