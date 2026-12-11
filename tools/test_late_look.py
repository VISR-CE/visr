"""The look's timing (`late_look` in `render_interpolation.c`, with `presentation_turn.c`).

display.late_look carries on only a turn the stick makes: not the head's, not a snap's (the headset's default
turn, which taught it a rate of about 50 rad/s and over-turned the picture by up to 2.9 degrees on the snap frame).

display.presentation_turn shows a steady stick turn on a line in presentation time: the loop the program below runs is
the game's (the clock's read, the turn over the time since the last one, the tick, the camera, the presentation), on a
headset's 90 Hz display and on flat ones at 30, 60 and 120, under scripted loop and presentation times."""
import subprocess

import pytest

from probekit import cc, source as probe_source

SOURCE = "port/linux/game/render_interpolation.c"

PROGRAM = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "presentation_turn.h"
typedef float real;
typedef int boolean;
#define PIN(v, low, high) ((v) < (low) ? (low) : (v) > (high) ? (high) : (v))
#undef M_PI
#define M_PI 3.14159265358979f
typedef struct { real i, j, k; } real_vector3d;
struct observer_result { real_vector3d forward, up; };
static double clock_ms, read_age = 0.008;
static float head_taken, stick_read = 1.0f, stick_now = 1.0f;
static int turn_kind;
double halo_frame_trace_milliseconds(void) { return clock_ms; }
float halo_look_read_age(void) { return (float)read_age; }
int halo_look_stick_latest(float *rx, float *ry, float *nx, float *ny, float *age)
{ *rx = stick_read; *ry = 0.0f; *nx = stick_now; *ny = 0.0f; *age = (float)read_age; return 1; }
float halo_stereo_head_yaw_taken(void) { return head_taken; }
int halo_stereo_late_look_turn(void) { return turn_kind; }
/* fake: the probe's own settings */
int config_boolean(const char *name) { return name[8] == 'l'; }
int halo_look_live(void) { return 1; }
int platform_fixed_timestep(void) { return 0; }
float halo_stereo_smooth_turn_rate_take(void) { return 0.0f; }
static double loop_clock_read_milliseconds, stereo_presentation_milliseconds, next_frame_due_milliseconds;
static unsigned long loop_frame, stereo_presentation_frame;
static int stereo_leading;
extern void platform_log(const char *format, ...);
void observer_up_from_forward(real_vector3d *f, real_vector3d *u) { (void)f; u->i = u->j = 0; u->k = 1; }
/* SECTION */
/* one frame: the facing at yaw (the head's part of it moves head_taken), the late look's yaw less it */
static float frame(float yaw, float head)
{
    struct observer_result camera = {{cosf(yaw), sinf(yaw), 0.0f}, {0, 0, 1}};
    clock_ms += 11.0;
    head_taken = head;
    late_look(&camera);
    return atan2f(camera.forward.j, camera.forward.i) - yaw;
}
/* a frame with the stick at rest: the next scenario starts from this facing and head, not the last one's */
static void settle(float yaw, float head)
{
    stick_read = stick_now = 0.0f;
    frame(yaw, head);
    stick_read = stick_now = 1.0f;
}
int main(void)
{
    float yaw, extra = 0.0f;
    int f;
    /* smooth stick turn, head-driven (1) and not (0): 120 degrees a second at full stick, so 8 ms more is 0.0168 rad */
    for (turn_kind = 0; turn_kind <= 1; turn_kind++) {
        yaw = 0.0f; clock_ms = 1000.0; settle(yaw, 0.0f);
        for (f = 0; f < 6; f++) { yaw += 2.0943951f * 0.011f; extra = frame(yaw, 0.0f); }
        assert(fabsf(extra - 2.0943951f * 0.008f) < 1e-3f);
    }
    /* the head turns while the stick is over: its turn is no rate, so nothing is added */
    turn_kind = 1; yaw = 0.0f; clock_ms = 2000.0; settle(yaw, 0.0f);
    for (f = 0; f < 6; f++) { yaw += 0.02f; extra = frame(yaw, yaw); assert(fabsf(extra) < 1e-6f); }
    /* a smooth stick turn together with a head turn: the rate is the stick's alone */
    yaw = 0.0f; clock_ms = 3000.0; settle(yaw, 0.0f);
    float head = 0.0f;
    for (f = 0; f < 6; f++) { yaw += 2.0943951f * 0.011f + 0.02f; head += 0.02f; extra = frame(yaw, head); }
    assert(fabsf(extra - 2.0943951f * 0.008f) < 1e-3f);
    /* a snap lands (30 degrees in a frame) with the stick over: head-driven snap turn adds nothing, before or after */
    turn_kind = -1; yaw = 0.0f; clock_ms = 4000.0; settle(yaw, 0.0f);
    for (f = 0; f < 6; f++) { if (f == 3) yaw += 0.5235988f; extra = frame(yaw, 0.0f); assert(fabsf(extra) < 1e-6f); }
    puts("ok");
    return 0;
}
'''



TURN_PROGRAM = r"""
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "presentation_turn.h"
typedef float real;
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define PIN(v, low, high) ((v) < (low) ? (low) : (v) > (high) ? (high) : (v))
#undef M_PI
#define M_PI 3.14159265358979f
typedef struct { real i, j, k; } real_vector3d;
struct observer_result { real_vector3d forward, up; };
static double clock_ms, read_ms;
static double loop_clock_read_milliseconds, stereo_presentation_milliseconds, next_frame_due_milliseconds;
static unsigned long loop_frame, stereo_presentation_frame;
static int stereo_leading, fixed_timestep, live, pad, turn_kind;
static int late_setting, turn_setting;
static float head_taken, stick_read, stick_now, pitch_read, pitch_now, smooth_rate;
double halo_frame_trace_milliseconds(void) { return clock_ms; }
float halo_look_read_age(void) { return (float)((clock_ms - read_ms) / 1000.0); }
int halo_look_live(void) { return live; }
int halo_look_stick_latest(float *rx, float *ry, float *nx, float *ny, float *age)
{
	if (!live || !pad)
		return 0;
	*rx = stick_read; *ry = pitch_read; *nx = stick_now; *ny = pitch_now; *age = halo_look_read_age();
	return 1;
}
float halo_stereo_head_yaw_taken(void) { return head_taken; }
int halo_stereo_late_look_turn(void) { return turn_kind; }
float halo_stereo_smooth_turn_rate_take(void) { float rate = smooth_rate; smooth_rate = 0.0f; return rate; }
int platform_fixed_timestep(void) { return fixed_timestep; }
/* fake: the probe's own settings */
int config_boolean(const char *name) { return !strcmp(name, "display.late_look") ? late_setting : turn_setting; }
extern void platform_log(const char *format, ...);
void observer_up_from_forward(real_vector3d *f, real_vector3d *u) { (void)f; u->i = u->j = 0; u->k = 1; }
/* SECTION */

/* ---------- the game's loop */

#define RATE 2.0943951f          /* 120 degrees a second */
#define FRAMES 900
struct display { const char *name; int headset; double refresh; int refreshes; double tick_ms, base_ms, drop; };
/* headset: 90 Hz, a tick's frame 10 ms later, a third of the frames held for 2 or 3 refreshes. Flat: the frame rate's
own refreshes; "drops" miss the refresh on one frame in eight */
static const struct display displays[] = {
	{ "headset", 1, 1000.0 / 90.0, 1, 10.0, 3.0, 0.33 },
	{ "flat 30", 0, 1000.0 / 60.0, 2, 10.0, 12.0, 0.0 },
	{ "flat 60", 0, 1000.0 / 60.0, 1, 5.0, 4.0, 0.0 },
	{ "flat 120", 0, 1000.0 / 120.0, 1, 3.0, 2.0, 0.0 },
	{ "flat 60, drops", 0, 1000.0 / 60.0, 1, 5.0, 4.0, 0.125 },
	{ "flat 30, drops", 0, 1000.0 / 60.0, 2, 10.0, 12.0, 0.125 },
	{ "flat 120, drops", 0, 1000.0 / 120.0, 1, 3.0, 2.0, 0.125 },
};
struct shown { double clock, presentation; float yaw, facing, pitch; };
static struct shown shown[FRAMES];
static float facing, facing_pitch;
static unsigned int seed;
static double chance(void) { seed = seed * 1103515245u + 12345u; return (double)(seed >> 16 & 0x7fff) / 32768.0; }

/* the stick at a time: over from 2 s to 7 s */
static double release_ms, press_ms;
static float stick_at(double ms) { return ms >= press_ms && ms < release_ms ? 1.0f : 0.0f; }
static int sensitivity_pitch; /* the flat stick pushed on a diagonal */

static void run(const struct display *d, int presentation_turn_on, int late_on)
{
	double clock_last, ready, last_presentation = 0.0;
	int f;

	memset(&presentation_turn, 0, sizeof(presentation_turn));
	presentation_turn_setting = turn_setting = presentation_turn_on;
	late_look_setting = late_setting = late_on;
	facing = facing_pitch = 0.0f;
	seed = 7;
	clock_ms = clock_last = ready = 1000.0;
	/* (the frame before: the late look's own state starts from here) */
	{
		struct observer_result camera = {{1, 0, 0}, {0, 0, 1}};
		stick_read = stick_now = pitch_read = pitch_now = smooth_rate = 0.0f;
		loop_clock_read_milliseconds = clock_ms; loop_frame++;
		late_look(&camera);
	}
	for (f = 0; f < FRAMES; f++) {
		struct observer_result camera;
		float elapsed;
		double hold = d->refresh * d->refreshes, slot;
		int tick = fmod(clock_ms, 1000.0 / 30.0) < hold;

		/* the next loop starts once the last frame was handed over */
		clock_ms = fmax(clock_ms + 0.5, ready);
		read_ms = clock_ms;
		stick_read = stick_at(clock_ms);
		pitch_read = sensitivity_pitch ? stick_read : 0.0f;
		clock_ms += 0.3;
		loop_frame++;
		loop_clock_read_milliseconds = clock_ms;
		elapsed = (float)((clock_ms - clock_last) / 1000.0);
		clock_last = clock_ms;
		facing += RATE * stick_read * elapsed;
		facing_pitch += 0.1f * pitch_read * elapsed;
		smooth_rate = turn_kind > 0 ? RATE * stick_read : 0.0f;
		clock_ms += d->base_ms + (tick ? d->tick_ms : 0.0);
		/* shown two refreshes on (a headset's deadline), one more when it misses */
		slot = ceil((clock_ms + (d->headset ? 18.0 : 1.0)) / d->refresh) * d->refresh;
		slot = fmax(slot, last_presentation + hold);
		if (chance() < d->drop)
			slot += d->refresh * (d->headset && chance() < 0.5 ? 2 : 1);
		last_presentation = slot;
		if (d->headset) { stereo_presentation_milliseconds = slot; stereo_presentation_frame = loop_frame; }
		else next_frame_due_milliseconds = slot;
		stick_now = stick_at(clock_ms);
		pitch_now = sensitivity_pitch ? stick_now : 0.0f;
		camera.forward = (real_vector3d){ cosf(facing_pitch) * cosf(facing), cosf(facing_pitch) * sinf(facing), sinf(facing_pitch) };
		camera.up = (real_vector3d){ 0, 0, 1 };
		late_look(&camera);
		shown[f].clock = loop_clock_read_milliseconds;
		shown[f].presentation = slot;
		shown[f].facing = facing;
		shown[f].yaw = facing + remainderf(atan2f(camera.forward.j, camera.forward.i) - facing, 2.0f * M_PI);
		shown[f].pitch = asinf(camera.forward.k);
		/* the display takes the frame a refresh or more before it shows it */
		ready = slot - (d->headset ? 24.0 : d->refresh);
		clock_ms += 0.2;
	}
}

/* the worst distance, in degrees, of the yaw shown from a line through the presentation times, from FROM ms on until
the release; *lag: how far behind RATE * time the line is, in ms */
static double residual(double from, double *lag)
{
	double sum = 0.0, worst = 0.0, mean;
	int f, n = 0;

	for (f = 0; f < FRAMES; f++)
		if (shown[f].clock >= from && shown[f].clock < release_ms - 50.0) {
			sum += shown[f].presentation - shown[f].yaw / RATE * 1000.0;
			n++;
		}
	mean = sum / n;
	for (f = 0; f < FRAMES; f++)
		if (shown[f].clock >= from && shown[f].clock < release_ms - 50.0)
			worst = fmax(worst, fabs(shown[f].presentation - shown[f].yaw / RATE * 1000.0 - mean));
	*lag = mean - press_ms;
	return worst / 1000.0 * RATE * 57.29578;
}

static int failures;
static void check(int passed, const char *display, const char *what, double value)
{
	if (!passed) { printf("FAIL %s: %s (%.4f)\n", display, what, value); failures++; }
}

int main(void)
{
	unsigned int index;
	int f, mode;

	late_look_setting = presentation_turn_setting = 0;
	live = pad = 1;
	press_ms = 3000.0;
	release_ms = 6500.0;
	for (index = 0; index < sizeof(displays) / sizeof(displays[0]); index++) {
		const struct display *d = &displays[index];
		double off_lag, late_lag, timed_lag, both_lag, off, late, timed, both, longest, shortest;
		double overshoot[2];
		static struct shown as_read[FRAMES];

		turn_kind = d->headset ? 1 : 0;
		stereo_leading = d->headset;
		next_frame_due_milliseconds = 0.0;
		run(d, 0, 0); off = residual(4500.0, &off_lag); memcpy(as_read, shown, sizeof(shown));
		run(d, 0, 1); late = residual(4500.0, &late_lag);
		for (mode = 0; mode < 2; mode++) {
			float peak = -1e9f, rest = 0.0f;
			double spread;

			run(d, 1, mode);
			if (mode == 0) timed = residual(4500.0, &timed_lag); else both = residual(4500.0, &both_lag);
			longest = 0.0; shortest = 1e9;
			for (f = 0; f < FRAMES; f++) {
				double lead = shown[f].presentation - shown[f].clock;

				longest = fmax(longest, lead); shortest = fmin(shortest, lead);
				peak = fmaxf(peak, shown[f].yaw);
				/* the facing is the game's, whatever the picture does; and no frame is behind it */
				check(shown[f].facing == as_read[f].facing && shown[f].clock == as_read[f].clock, d->name, "the facing moved", f);
				check(shown[f].yaw >= as_read[f].yaw - 1e-4f, d->name, "a frame shows an older turn than as read",
					shown[f].yaw - as_read[f].yaw);
				/* at rest again: 0.6 s after the release the picture is the facing's */
				if (shown[f].clock > release_ms + 600.0)
					check(fabsf(shown[f].yaw - shown[f].facing) < 1e-3f, d->name, "not at rest", shown[f].yaw - shown[f].facing);
				rest = shown[f].facing;
			}
			overshoot[mode] = peak - rest;
			spread = fmin(PRESENTATION_TURN_MAXIMUM_MS, longest - (mode ? presentation_turn.constant : shortest) + 0.01);
			check(overshoot[mode] <= RATE * spread / 1000.0 + 1e-3, d->name, "past its rest by more than the rate times the spread",
				overshoot[mode] * 57.29578);
			/* eased, not dropped: no step back of more than a frame's turn */
			for (f = 1; f < FRAMES; f++)
				check(shown[f].yaw - shown[f - 1].yaw > -0.5f * overshoot[mode] - 1e-3f, d->name, "a step back", shown[f].yaw - shown[f - 1].yaw);
		}
		printf("%-16s lead %.1f-%.1f ms; residual off %.3f late %.3f timed %.3f timed+late %.3f deg; lag %.1f %.1f %.1f %.1f ms; "
			"past rest %.2f %.2f deg\n", d->name, shortest, longest, off, late, timed, both, off_lag, late_lag, timed_lag,
			both_lag, overshoot[0] * 57.29578, overshoot[1] * 57.29578);
		check(timed < 0.02 && both < 0.02, d->name, "the turn is off its line", fmax(timed, both));
		check(timed_lag <= off_lag + 0.01 && both_lag <= timed_lag + 0.01, d->name, "slower", timed_lag - off_lag);
		check(both_lag < timed_lag - d->base_ms + 0.01, d->name, "the stick read again is not sooner", timed_lag - both_lag);
		if (d->drop > 0.0)
			check(off > 5.0 * timed && off > 0.5, d->name, "the case has no unevenness to take out", off);
		else if (!d->headset)
			/* a steady frame rate: the same lead every frame but the tick's */
			check(fabs(off_lag - timed_lag) <= longest - shortest + 0.01, d->name, "a steady rate changed", off_lag - timed_lag);
	}

	/* a steady display whose lead never varies: the picture is the facing's to the bit */
	{
		struct display steady = { "flat 60, steady", 0, 1000.0 / 60.0, 1, 0.0, 4.0, 0.0 };
		turn_kind = 0; stereo_leading = 0;
		run(&steady, 1, 0);
		for (f = 200; f < FRAMES; f++)
			check(fabsf(shown[f].yaw - shown[f].facing) < 2e-4f, steady.name, "not a no-op", shown[f].yaw - shown[f].facing);
	}
	/* a turn the other way is not held back, a hitch's frame turns no further than the cap, a presentation that is none
	turns nothing, and a constant that has to grow moves the picture by 2% of the turn at most */
	{
		struct presentation_turn state;
		struct presentation_turn_frame frame = { 0 };
		float extra[PRESENTATION_TURN_AXES], last;
		double lead = 40.0;

		presentation_turn_reset(&state);
		for (f = 0; f < 400; f++) {
			lead = f % 3 ? 40.0 : 30.0;
			if (f == 350) lead = 150.0;
			if (f == 360) lead = -5.0;
			frame.clock_read = frame.known_until = 1000.0 + f * 11.0;
			frame.presentation = frame.clock_read + lead;
			frame.rate[0] = f < 300 ? RATE : f < 303 ? 0.0f : -RATE;
			presentation_turn_step(&state, &frame, extra);
			check(f < 303 ? extra[0] >= 0.0f : extra[0] <= 0.0f, "reversal", "the turn is held back", extra[0]);
			if (f == 350) check(fabsf(extra[0]) <= RATE * PRESENTATION_TURN_MAXIMUM_MS / 1000.0 + 1e-6, "hitch", "past the cap", extra[0]);
			if (f == 301) check(extra[0] > 0.0f, "reversal", "the release is not eased", extra[0]);
			if (f == 360) check(extra[0] == 0.0f, "no lead", "turned", extra[0]);
			check(state.constant > 29.9, "no lead", "the window took a lead that is none", state.constant);
		}
		presentation_turn_reset(&state);
		last = 0.0f;
		for (f = 0; f < 600; f++) {
			lead = f < 100 ? 30.0 : 50.0;
			frame.clock_read = frame.known_until = 1000.0 + f * 11.0;
			frame.presentation = frame.clock_read + lead;
			frame.rate[0] = RATE;
			presentation_turn_step(&state, &frame, extra);
			if (f > 101) check(fabsf(extra[0] - last) <= RATE * 0.011 * 0.021, "longer lead", "a step", extra[0] - last);
			last = extra[0];
		}
		check(fabsf(last) < 1e-4f, "longer lead", "the constant did not follow", last);
	}
	/* pitch on a flat stick, and not in the headset */
	sensitivity_pitch = 1;
	stereo_leading = 0; turn_kind = 0;
	run(&displays[4], 1, 0);
	{
		float most = 0.0f;
		for (f = 0; f < FRAMES; f++) most = fmaxf(most, shown[f].pitch - 0.1f * (shown[f].facing / RATE));
		check(most > 1e-4f, "flat pitch", "the pitch is not timed", most);
	}
	stereo_leading = 1; turn_kind = 1;
	run(&displays[0], 1, 1);
	for (f = 0; f < FRAMES; f++)
		check(fabsf(shown[f].pitch - 0.1f * (shown[f].facing / RATE)) < 1e-5f, "headset pitch", "the stick pitched the head's view",
			shown[f].pitch);
	sensitivity_pitch = 0;

	/* byte identity with the setting off, for everything that must play the same: the fixed timestep, a test's or a
	replay's input, no presentation time, a snap turn, no gamepad on a flat screen (a mouse, a finger) */
	{
		static struct shown plain[FRAMES];
		int kind;

		for (kind = 0; kind < 6; kind++) {
			const struct display *d = &displays[kind < 4 ? 0 : 4];
			static const char *const names[] = { "fixed timestep", "replay", "snap", "no presentation", "no presentation, flat", "no gamepad, flat" };

			stereo_leading = d->headset;
			turn_kind = kind == 2 ? -1 : d->headset;
			fixed_timestep = kind == 0;
			live = kind != 1;
			pad = kind != 5 && kind > 1;
			run(d, 0, 0);
			memcpy(plain, shown, sizeof(shown));
			if (kind == 3 || kind == 4) {
				/* (a schedule for no loop frame: the report never comes) */
				for (mode = 0; mode < 2; mode++) {
					struct observer_result camera = {{1, 0, 0}, {0, 0, 1}}, before = camera;

					presentation_turn_setting = 1; late_look_setting = 0;
					stereo_presentation_frame = loop_frame - 1;
					next_frame_due_milliseconds = 0.0;
					smooth_rate = RATE; stick_read = stick_now = 1.0f;
					late_look(&camera);
					check(!memcmp(&camera, &before, sizeof(camera)), names[kind], "the camera moved", 0.0);
				}
				continue;
			}
			run(d, 1, kind != 5 && kind != 0);
			check(!memcmp(plain, shown, sizeof(shown)), names[kind], "the picture differs", 0.0);
		}
		fixed_timestep = 0; live = pad = 1;
	}
	/* the Sense controllers: no gamepad to read again, and the headset's turn is timed all the same */
	{
		double lag;
		stereo_leading = 1; turn_kind = 1; pad = 0;
		run(&displays[0], 1, 1);
		check(residual(4500.0, &lag) < 0.02, "no gamepad, headset", "the turn is off its line", 0.0);
		pad = 1;
	}
	if (!failures)
		puts("ok");
	return failures != 0;
}
"""

def run_probe(program, directory):
    section = probe_source.region(SOURCE, "look timing")
    probe = directory / "look_timing_probe.c"
    probe.write_text(program.replace("/* SECTION */", section))
    binary = cc.build([probe, "port/linux/game/presentation_turn.c"], output=directory / "look-timing-probe", sanitize=True,
                      includes=["port/linux/game"], relaxed=["unused-function"], port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.endswith("ok\n")


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_late_look_carries_on_only_the_sticks_smooth_turn(tmp_path):
    run_probe(PROGRAM, tmp_path)


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_presentation_turn_follows_the_presentation_time(tmp_path):
    run_probe(TURN_PROGRAM, tmp_path)
