/*
FRAME_HOLD.H

The game's hold of a frame for its frame rate, as d3d8_device.c keeps it. Two holds bracket a wait between a frame's
start and its present (halo_frame_hold_begin and _end): main.c's main_rasterizer_throttle, which waits for the vertical
blank, and the 33 ms Sleep when that throttle is off. Only the first waits on the blank (frame_hold_on_blank), and
only it: sleeps for real under debug.fixed_timestep (xbox_kernel.c's SleepEx: the blank runs in real time, and a
Sleep(1) that returned at once spun the core for the hold's length), and gives a render capture the blanks since the
hold before (a replay waits as many: vertical_blank_clock.h). The other hold keeps the fixed timestep's virtual sleep.
Header-only, so a test builds it alone.
*/

#ifndef FRAME_HOLD_H
#define FRAME_HOLD_H

struct frame_hold
{
	int on_blank;              /* inside a hold that waits on the vertical blank */
	int started;               /* a hold on the blank has ended before */
	unsigned long last_blank;  /* the vertical blank count when it did */
};

/* the hold that has begun waits on the vertical blank */
static inline void frame_hold_on_blank(struct frame_hold *hold)
{
	hold->on_blank = 1;
}

/* whether a sleep now is the blank hold's, which sleeps for real */
static inline int frame_hold_sleeps(const struct frame_hold *hold)
{
	return hold->on_blank;
}

/* a hold ends at vertical blank COUNT: the blanks since the blank hold before (0 for the first), or -1 for a hold
not on the blank */
static inline int frame_hold_ended(struct frame_hold *hold, unsigned long count)
{
	int blanks;

	if (!hold->on_blank)
		return -1;
	hold->on_blank = 0;
	blanks = hold->started ? (int)(count - hold->last_blank) : 0;
	hold->started = 1;
	hold->last_blank = count;
	return blanks;
}

#endif
