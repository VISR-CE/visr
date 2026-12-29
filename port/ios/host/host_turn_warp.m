/* the turn-warp presenter (display.turn_warp): host_turn_warp.h */
#import <Foundation/Foundation.h>
#include <stdio.h>
#include <stdlib.h>
#include "host_turn_warp.h"

#if !HALO_TURN_WARP_HOST
int host_turn_warp_active(void) { return 0; }
int host_turn_warp_presenting(void) { return 0; }
int host_turn_warp_held_off(void) { return 0; }
void host_turn_warp_leaving(void) {}
void host_turn_warp_guard(float free_ticks, int cut, int carried) { (void)free_ticks, (void)cut, (void)carried; }
void host_turn_warp_bars(float fraction) { (void)fraction; }
float host_turn_warp_take(void) { return 0.0f; }
float host_turn_warp_rate(void) { return 0.0f; }
float host_turn_warp_take_pitch(float scale) { (void)scale; return 0.0f; }
float host_turn_warp_rate_pitch(void) { return 0.0f; }
void host_turn_warp_touch_look(int axis, float value) { (void)axis, (void)value; }
void host_turn_warp_mouse_fed(float x, float y) { (void)x, (void)y; }
void host_turn_warp_look(const float *values, int count) { (void)values, (void)count; }
float host_turn_warp_overscan_drawn(void) { return 1.0f; }
int host_turn_warp_reaims(void) { return 0; }
float host_turn_warp_rows(void) { return 1.0f; }
int host_turn_warp_option(int which) { (void)which; return 0; }
void host_turn_warp_mouse_drained(float x, float y) { (void)x, (void)y; }
void host_turn_warp_held(int held) { (void)held; }
void host_turn_warp_mouse_take(float yaw_per_pixel, float pitch_per_pixel, float unread_x, float unread_y)
{
	(void)yaw_per_pixel, (void)pitch_per_pixel, (void)unread_x, (void)unread_y;
}
void host_turn_warp_position(float x, float y, float z, float yaw, float added_pitch, int tick, float p22, float p32)
{
	(void)x; (void)y; (void)z; (void)yaw; (void)added_pitch; (void)tick; (void)p22; (void)p32;
}
void host_turn_warp_pause(void) {}
void host_turn_warp_resume(void) {}
void host_turn_warp_map_will_load(void) {}
float host_turn_warp_age(void) { return 0.0f; }
float host_turn_warp_shown_in(void) { return 0.0f; }
float host_turn_warp_middle(float x, float y, float z, int tick, float *added)
{
	(void)x, (void)y, (void)z, (void)tick, (void)added;
	return 0.0f;
}
void host_turn_warp_camera(float pitch, float added_yaw, float tangent_x, float tangent_y)
{
	(void)pitch; (void)added_yaw; (void)tangent_x; (void)tangent_y;
}
void host_turn_warp_label(char *text, size_t size) { if (size) text[0] = 0; }
#else
#if HALO_NATIVE_MAC
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif
#import <GameController/GameController.h>
#import <os/lock.h>
#include <simd/simd.h>
#include <stdatomic.h>
#include "ios_host.h"
#include "host_axis_merge.h"
#if HALO_NATIVE_MAC
#include "host_macos.h"
#endif
#include "turn_warp_encode.h"
#include "turn_warp.h"
#include "turn_warp_pacing.h"
#include "turn_warp_ladder.h"
#include "host_config.h"
#include "metal_compile_calls.h"
#include "presenter_prepare.h"
int host_development_hooks(void); /* host_benchmark.m */

#define SLOTS 5
#define MOST_HZ 120.0f /* a 240 Hz display gave drawables at 120 */

struct frame_state
{
	double integral, taken;      /* the stick's turn the frame holds, and when it took it */
	double integral_pitch, position[3]; /* (the tick's; the frame is drawn from drawn_added past it) */
	float drawn_added[3];
	float free_ticks; int cut;   /* TURN_WARP_GUARDED: the game's word on the tick (host_turn_warp_guard) */
	int carried;                 /* (and whether the camera rides something: then only the turn is re-aimed) */
	float bars;                  /* the cinematic bars' share of the view's height, top and bottom each (host_turn_warp_bars) */
	float pitch, added, tan_x, tan_y, yaw, added_pitch, p22, p32;
	float overscan, tall;        /* how much wider and taller than shown the game drew the frame (1, 1 when it did not widen) */
	BOOL mouse_look;             /* the mouse looked when the frame's tick took its input (turn_warp_mouse_looks) */
	double mouse[2];             /* the mouse's pixels (as fed) the frame's tick took, and radians a pixel */
	float mouse_scale[2];
	int held;                    /* the game holds the view from the player (host_turn_warp_held) */
	long tick;
	BOOL place;
	BOOL camera, scene;
	float content[2];
};

static struct slot
{
	id<MTLTexture> picture, scene, bare, full, depth, stencil; /* (full: the picture with the HUD at the back buffer's
		size, as bare is: the two are sampled alike, where the picture was resampled to the drawable's) */
	struct frame_state state;
	int users;                   /* re-aims in flight that read it */
	BOOL busy;                   /* the game's frame in it is not finished */
	unsigned long serial;
} slots[SLOTS];

/* the game thread's copy of pacing.fallen, set once and never cleared; host_turn_warp_presenting reads it without the lock */
static _Atomic int fallen;
/* set by stop_clock, for the presenter's thread: its loop ends when the app leaves too, not only at a fall */
static _Atomic int clock_stopped;
/* host_turn_warp_presenting's answer for the frame in hand: -1 until first asked */
static _Atomic int presenting_frame = -1;
/* the presenter's display link and the run loop that owns it, for the fall to end them from whichever
   thread latched it: a link that has stopped firing never ends itself */
static CADisplayLink *clock_link;
static _Atomic(CFRunLoopRef) clock_run_loop;
/* the presenter's layer section: held by its thread around everything it does with the layer in one refresh (the
   pacing's yes, the drawable, the re-aim, the present). A change to the layer waits it out in host_turn_warp_pause,
   so the two never use the layer at once. Taken before `lock`, never while holding it */
static os_unfair_lock layer_gate = OS_UNFAIR_LOCK_INIT;

/* the lock guards the statics from here to the next blank line, and every other static marked "under the lock": a
function that touches one takes the lock or says it is called with it held (tools/test_turn_warp_lock_contract.py) */
static os_unfair_lock lock = OS_UNFAIR_LOCK_INIT;
static struct turn_warp_integral integral, integral_pitch;
static double last_take_pitch;
static float pitch_scale = 0.5f;
static struct turn_warp_path path;
static struct frame_state making;
/* whether the renderer cropped the last re-aimed frame out of its scene and kept its picture before the HUD (the
submit's word), and the overscan the game was told for the frame it is drawing now: the game widens its view only once
a crop is confirmed, so a renderer path that shows the scene whole never shows a widened view */
static BOOL crop_confirmed;
static float drawn_latched = 1.0f;
static double last_take, refresh_last, refresh_period, camera_made, finish_average, link_target;
static int newest = -1, drawing = -1;
/* the look rate, in degrees a second, for a stick before the game hands over its own look (turn_warp_look) */
static const float stick_degrees = 120.0f;
/* when the stick was last deflected and the mouse last moved, and the share of the place's prediction shown */
static double stick_moved_at, mouse_moved_at, place_weight = 1.0, place_eased_at;
static unsigned long serial, shown_serial;
/* what the last present showed, for the debug status line (host_turn_warp_label): 0 as drawn, 1 re-aimed for the
stick, 2 as drawn for the mouse */
static _Atomic int shown_mode;
/* when drawables may be asked for (turn_warp_pacing.h): in flight, backoff, pauses */
/* (file scope cannot call turn_warp_pacing_init; this is the same starting value it sets) */
static struct turn_warp_pacing pacing = TURN_WARP_PACING_INITIAL;
/* what the log line about the fall reports; drawable_waited is the last drawable wait */
static double drawable_waited;
static struct
{
	enum turn_warp_pacing_event cause;
	int in_flight;
	unsigned long due;
	double waited, period;
} fall;

/* the display-link thread's: set at the start before that thread starts, then only by its refreshes */
static float screen_rate;
/* the rate asked of the link: the display's, or half of it on the ladder's last rung */
static float link_rate;
/* the fallback ladder (turn_warp_ladder.h): the display-link thread's after the start; the rung is read by the re-aim */
static struct turn_warp_ladder ladder;
static _Atomic int ladder_rung;
/* the rung each map starts at (the profile's display.turn_warp_rung, or debug.turn_warp_rung), and a map about to load */
static int ladder_start;
/* debug.turn_warp_force_fall: seconds of the game's frames after which the run falls, 0 never */
static double force_fall_after, force_fall_at;
static _Atomic int ladder_new_map;

/* the draw thread's, until the submit */
static id<MTLTexture> scene_source, depth_source;
static float scene_content[2];
/* the picture before the HUD: the textures go round with the slots */
static id<MTLTexture> bare_next;
static BOOL bare_made;

static dispatch_semaphore_t frame_turn;
static CAMetalLayer *window_layer;
static id<MTLCommandQueue> warp_queue;
/* the game's queue, from the renderer: the re-aim uses it in place of a queue of its own when debug.turn_warp_queue is "game" */
static id<MTLCommandQueue> game_queue;
static id<MTLLibrary> library;
static id<MTLRenderPipelineState> pipeline;
static MTLPixelFormat pipeline_format;
/* the grid mesh (display.turn_warp_mesh): its pipeline, the shown size's map of the drawn frame's places and the depth it
sorts by, and the cell size in pixels (0: the per-pixel re-aim) */
static id<MTLRenderPipelineState> mesh_pipeline;
static id<MTLDepthStencilState> mesh_nearest;
static id<MTLTexture> mesh_map, mesh_depth;
static unsigned mesh_cell;
/* debug.turn_warp_fill_marker: paint the gun-hole fill in flat marker colors */
static int fill_marker;
static id<MTLDepthStencilState> unused_depth;

static struct
{
	unsigned long refreshes, presents, frames, shown, fresh;
	unsigned long late, skipped, missed; /* missed: refreshes the display showed no new picture at, from the presented times */
	unsigned long shown_reaimed; /* of the shown, those re-aimed by the turn (the status line's RE-AIMED rate) */
	unsigned long handler_late[4]; /* handlers 1, 2, 3, and 4 or more refreshes late */
	int most_out; /* the most presents out without word */
	unsigned long not_ready;     /* refreshes passed because the presenter had no picture, layer or pipelines yet */
	double since, sample_to_shown, take_to_shown, worst_yaw, yaw, worst_pitch, worst_moved, gpu, gpu_worst;
	/* (what turned the view: seconds the stick was held, the mouse's pixels, and the turn the game's takes
	applied from the stick and from the mouse, in radians) */
	double stick_held, mouse_pixels, game_stick_turn, game_mouse_turn;
	double game_gpu_time; unsigned long game_gpu_frames; /* the game's frames' GPU time, summed */
} counts;
static BOOL stick_from_pad; /* (the last stick(): whether the pad was off center) */
/* the last log window's figures, published under lock by the run loop's log and read by the debug status line, so the
two always say the same thing: presents shown re-aimed per second, and why refreshes went without a present (the
pacing's skip counts plus the presenter's not ready) */
static struct
{
	double reaimed_per_second, shown_per_second;
	unsigned long in_flight, paused, same, wait, no_drawable, not_ready;
} published;
#define LATENCIES 1024
static float latencies[LATENCIES]; /* of the re-aim's, its commit to its GPU work's end, since the last log */
static unsigned long latency_count;
static double game_gpu; /* the game's last frame's */
static double game_gpu_span[4]; /* the GPU start and end of the game's last frame, then of the one before (slow re-aim log) */
static int by_value(const void *a, const void *b) { return *(const float *)a < *(const float *)b ? -1 : 1; }



#if TURN_WARP_PACING_FALLS
/* the launch marker: written before the presenter starts, taken away only by host_turn_warp_leaving after a clean
   stop, never by an exit handler. A launch that finds it had a last run that was killed, crashed, lost the window
   server or fell for a compositor fault, and keeps SMOOTH VIEW off for itself; the setting stays as it is */
#define TURN_WARP_MARKER @"turn_warp_run_open"
static _Atomic int marker_held_off, marker_written;

static void marker_set(BOOL open)
{
	if (open)
		[NSUserDefaults.standardUserDefaults setBool:YES forKey:TURN_WARP_MARKER];
	else
		[NSUserDefaults.standardUserDefaults removeObjectForKey:TURN_WARP_MARKER];
	CFPreferencesAppSynchronize(kCFPreferencesCurrentApplication);
}

/* once, as the setting is first read: whether the last run left its marker. Found, it is taken away, so the launch
   after this one may try again */
static int marker_found(void)
{
	if (![NSUserDefaults.standardUserDefaults boolForKey:TURN_WARP_MARKER])
		return 0;
	marker_set(NO);
	atomic_store(&marker_held_off, 1);
	host_logf(HOST_LOG_WARN, "turn warp: off for this launch: the last run with SMOOTH VIEW did not end cleanly");
	return 1;
}
#endif

int host_turn_warp_held_off(void)
{
#if TURN_WARP_PACING_FALLS
	/* (asks the setting first: the marker is looked at there) */
	if (host_turn_warp_active())
		return atomic_load(&fallen);
	return atomic_load(&marker_held_off);
#else
	return 0;
#endif
}

int host_turn_warp_active(void)
{
	static int on;
	static dispatch_once_t once;

	/* (once: marker_found takes the marker away, so a second look would answer differently) */
	dispatch_once(&once, ^{
		on = host_config_boolean("display.turn_warp", 0);
#if TURN_WARP_PACING_FALLS
		if (on && marker_found())
			on = 0;
#endif
		if (on)
		{
			/* the device profile picks the cell for its GPU; the debug setting overrides it when not negative */
			int cell = (int)host_config_real("debug.turn_warp_mesh", -1.0);
			if (cell < 0) cell = (int)host_config_real("display.turn_warp_mesh", 0.0);

			mesh_cell = cell == 8 || cell == 16 ? (unsigned)cell : 0;
			fill_marker = host_config_boolean("debug.turn_warp_fill_marker", 0);
			force_fall_after = host_config_real("debug.turn_warp_force_fall", 0.0);
			/* where the fallback ladder starts: the profile's rung for the GPU; the debug setting overrides it when not
			   negative */
			ladder_start = (int)host_config_real("debug.turn_warp_rung", -1.0);
			if (ladder_start < 0) ladder_start = (int)host_config_real("display.turn_warp_rung", 0.0);
			ladder = turn_warp_ladder_start(ladder_start);
			atomic_store(&ladder_rung, (int)ladder.rung);
			if (ladder.rung != TURN_WARP_LADDER_FULL)
				host_logf(HOST_LOG_INFO, "turn warp: the fallback ladder starts at %s", turn_warp_ladder_name(ladder.rung));
			if (mesh_cell)
				host_logf(HOST_LOG_INFO, "turn warp: on, a mesh of %u px cells", mesh_cell);
			else
				host_logf(HOST_LOG_INFO, "turn warp: on");
		}
	});
	return on;
}

static float taken_pitch; /* under the lock */

/* the game's look as its last tick applied it (host_turn_warp_look; turn_warp.h), and the seconds the yaw has been pegged */
static struct turn_warp_look game_look; /* under the lock */
static double look_pegged, look_sampled_at; /* under the lock */

static int look_said;

/* VALUES: the yaw's and the pitch's radians a second at full deflection, as this tick scales them (the zoom, stun and
doubled spin in; the pitch negative when inverted), the sensitivity's own yaw rate in degrees a second (not used here), the look
acceleration's time and scale, the pegging threshold, then the look function's points */
void host_turn_warp_look(const float *values, int count)
{
	int points = count - 6;

	if (points < 2 || points > TURN_WARP_CURVE_MOST)
	{
		static int said;

		if (!said++)
			host_logf(HOST_LOG_INFO, "turn warp: the game's look was not taken: a curve of %d points", points);
		return;
	}
	os_unfair_lock_lock(&lock);
	game_look.yaw_rate = values[0];
	game_look.pitch_rate = values[1];
	game_look.acceleration_time = values[3];
	game_look.acceleration_scale = values[4];
	game_look.pegging_threshold = values[5];
	memcpy(game_look.curve, values + 6, sizeof(float) * (size_t)points);
	game_look.points = points;
	/* (said once the rates are the game's own: they are zero until the player has control) */
	if (!look_said && values[0] != 0.0f && (look_said = 1))
		host_logf(HOST_LOG_INFO, "turn warp: the game's look: yaw %.1f and pitch %.1f degrees a second at full deflection, "
			"acceleration to %.2f times over %.2f s once past %.2f of the stick, a curve of %d points (%.3f %.3f %.3f %.3f ...)",
			values[0] * 57.29578, values[1] * 57.29578, values[4], values[3], values[5], points, values[6], values[7],
			points > 2 ? values[8] : 0.0f, points > 3 ? values[9] : 0.0f);
	game_look.known = 1;
	os_unfair_lock_unlock(&lock);
}

/* how much wider than it is shown a frame is drawn, each way: debug.turn_warp_overscan (1 to 4; TURN_WARP_OVERSCAN when
unset). Of its height only overscan_tall is drawn (debug.turn_warp_overscan_tall, 1 to the other; TURN_WARP_OVERSCAN_TALL
when unset) */
static float overscan_tall;

static float overscan_factor(void)
{
	static float factor;

	if (factor == 0.0f)
	{
		float value = host_config_real("debug.turn_warp_overscan", 0.0), tall = host_config_real("debug.turn_warp_overscan_tall", 0.0);
		float wide = value >= 1.0f && value <= 4.0f ? value : TURN_WARP_OVERSCAN;

		overscan_tall = tall >= 1.0f ? tall : TURN_WARP_OVERSCAN_TALL;
		if (overscan_tall > wide)
			overscan_tall = wide;
		host_logf(HOST_LOG_INFO, "turn warp: frames are drawn %.3f times as wide and as tall as they are shown", wide);
		host_logf(HOST_LOG_INFO, "turn warp: of a frame's height %.3f times what is shown is drawn (%.1f%% of its rows)",
			overscan_tall, 100.0 * overscan_tall / wide);
		factor = wide;
	}
	return factor;
}

/* whether the frame being made is one the presenter re-aims (making is under the lock) */
static int making_camera(void)
{
	int camera;

	os_unfair_lock_lock(&lock);
	camera = making.camera ? 1 : 0;
	os_unfair_lock_unlock(&lock);
	return camera;
}

/* the part of a re-aimed frame's rows that is drawn, about its middle: 1 when the frame being made is not re-aimed or
was drawn unwidened */
float host_turn_warp_rows(void)
{
	float rows;

	os_unfair_lock_lock(&lock);
	rows = making.camera && making.overscan > 1.0f ? making.tall / making.overscan : 1.0f;
	os_unfair_lock_unlock(&lock);
	return rows;
}

/* the game's: how much wider than shown to draw the view it is about to pass to host_turn_warp_camera; 1 until the
renderer has confirmed it crops re-aimed frames (crop_confirmed), so the view is never widened on a path that would
show it whole */
float host_turn_warp_overscan_drawn(void)
{
	float wide = overscan_factor(), drawn;

	os_unfair_lock_lock(&lock);
	drawn = crop_confirmed ? wide : 1.0f;
	drawn_latched = drawn;
	os_unfair_lock_unlock(&lock);
	return drawn;
}


/* the game's questions: TURN_WARP_OPTION_GAME_LOOK whether the stick's integral is in the game's own look (then the game
applies a take as it is), TURN_WARP_OPTION_YAW_LOG the game's line a frame beside the presenter's a refresh
(debug.turn_warp_yaw_log); the rest are off */
int host_turn_warp_option(int which)
{
	if (which == TURN_WARP_OPTION_YAW_LOG)
		return host_config_boolean("debug.turn_warp_yaw_log", 0);
	return which == TURN_WARP_OPTION_GAME_LOOK;
}

float host_turn_warp_take(void)
{
	double now = CACurrentMediaTime(), total;
	float turned;

	os_unfair_lock_lock(&lock);
	total = turn_warp_at(&integral, now);
	/* (a pause, a menu, a load: what the stick did meanwhile is dropped) */
	turned = now - making.taken < 0.25 && making.taken != 0.0 ? (float)(total - last_take) : 0.0f;
	last_take = total;
	making.integral = total;
	{
		double total_pitch = turn_warp_at(&integral_pitch, now);

		taken_pitch = turned == 0.0f && (making.taken == 0.0 || now - making.taken >= 0.25) ? 0.0f : (float)(total_pitch - last_take_pitch);
		last_take_pitch = total_pitch;
		making.integral_pitch = total_pitch;
	}
	making.taken = now;
	making.mouse_look = turn_warp_mouse_looks(mouse_moved_at, stick_moved_at);
	counts.game_stick_turn += fabs((double)turned);
	os_unfair_lock_unlock(&lock);
	return turned;
}

float host_turn_warp_take_pitch(float scale)
{
	float taken;

	os_unfair_lock_lock(&lock);
	pitch_scale = scale;
	taken = taken_pitch;
	os_unfair_lock_unlock(&lock);
	return taken;
}

float host_turn_warp_rate_pitch(void)
{
	float rate;

	os_unfair_lock_lock(&lock);
	rate = integral_pitch.rate;
	os_unfair_lock_unlock(&lock);
	return rate;
}

/* the mouse's pixels: fed by the host's events, drained by the game's polls (under the lock) */
static double mouse_fed[2], mouse_drained[2], mouse_taken_before; /* under the lock */
static float mouse_scale[2]; /* under the lock */

void host_turn_warp_mouse_fed(float x, float y)
{
	os_unfair_lock_lock(&lock);
	mouse_fed[0] += x, mouse_fed[1] += y;
	if (x != 0.0f || y != 0.0f)
		mouse_moved_at = CACurrentMediaTime();
	counts.mouse_pixels += fabs((double)x) + fabs((double)y);
	os_unfair_lock_unlock(&lock);
}

void host_turn_warp_mouse_drained(float x, float y)
{
	os_unfair_lock_lock(&lock);
	mouse_drained[0] += x, mouse_drained[1] += y;
	os_unfair_lock_unlock(&lock);
}

/* the frame being made holds every pixel drained before the game's read; the refreshes re-aim it by the pixels fed
since, through the same mapping the next tick applies, so that tick lands where they showed */
void host_turn_warp_mouse_take(float yaw_per_pixel, float pitch_per_pixel, float unread_x, float unread_y)
{
	os_unfair_lock_lock(&lock);
	counts.game_mouse_turn += fabs((mouse_drained[0] - unread_x - mouse_taken_before) * (double)yaw_per_pixel);
	mouse_taken_before = mouse_drained[0] - unread_x;
	making.mouse[0] = mouse_drained[0] - unread_x;
	making.mouse[1] = mouse_drained[1] - unread_y;
	making.mouse_scale[0] = mouse_scale[0] = yaw_per_pixel;
	making.mouse_scale[1] = mouse_scale[1] = pitch_per_pixel;
	os_unfair_lock_unlock(&lock);
}

/* where the frame being made is drawn from, past its tick's place (ADDED), and how many milliseconds past
its first showing its middle is */
static float guard_free = (float)TURN_WARP_MOST_AHEAD; /* under the lock */
static int guard_cut, guard_carried; /* under the lock */

void host_turn_warp_held(int held)
{
	os_unfair_lock_lock(&lock);
	making.held = held;
	os_unfair_lock_unlock(&lock);
}

void host_turn_warp_guard(float free_ticks, int cut, int carried)
{
	os_unfair_lock_lock(&lock);
	guard_free = free_ticks;
	guard_cut = cut;
	guard_carried = carried != 0;
	os_unfair_lock_unlock(&lock);
}

/* the cinematic bars drawn in the frame being made (cinematics.c): outside them the frame is shown as drawn, so nothing
the re-aim moves reaches into a bar, and nothing in a bar (a title) moves */
void host_turn_warp_bars(float fraction)
{
	os_unfair_lock_lock(&lock);
	making.bars = fraction > 0.0f && fraction < 0.5f ? fraction : 0.0f;
	os_unfair_lock_unlock(&lock);
}

float host_turn_warp_middle(float x, float y, float z, int tick, float *added)
{
	static double last[3], step[3];
	static long last_tick;
	double at[3] = { x, y, z }, far = 0.0, middle;
	long ticks = tick - last_tick;
	int axis;

	for (axis = 0; axis < 3; axis++)
	{
		if (ticks > 0)
			step[axis] = (at[axis] - last[axis]) / (double)ticks;
		last[axis] = at[axis];
		far += step[axis] * step[axis];
	}
	if (ticks < 0 || ticks > 4 || sqrt(far) > TURN_WARP_FASTEST_TICK)
		step[0] = step[1] = step[2] = 0.0;
	last_tick = tick;
	os_unfair_lock_lock(&lock);
	middle = turn_warp_middle(refresh_period);
	making.free_ticks = guard_free;
	making.cut = guard_cut;
	making.carried = guard_carried;
	for (axis = 0; axis < 3; axis++)
		added[axis] = making.drawn_added[axis] = making.cut || making.carried || making.mouse_look ? 0.0f :
			(float)(step[axis] * fmin(middle, making.free_ticks));
	os_unfair_lock_unlock(&lock);
	return (float)(middle * TURN_WARP_TICK * 1000.0);
}

void host_turn_warp_position(float x, float y, float z, float yaw, float added_pitch, int tick, float p22, float p32)
{
	os_unfair_lock_lock(&lock);
	making.position[0] = x - making.drawn_added[0];
	making.position[1] = y - making.drawn_added[1];
	making.position[2] = z - making.drawn_added[2];
	making.yaw = yaw;
	making.added_pitch = added_pitch;
	making.tick = tick;
	making.p22 = p22;
	making.p32 = p32;
	making.place = YES;
	os_unfair_lock_unlock(&lock);
}

float host_turn_warp_rate(void)
{
	float rate;

	os_unfair_lock_lock(&lock);
	rate = integral.rate;
	os_unfair_lock_unlock(&lock);
	return rate;
}

float host_turn_warp_age(void)
{
	double taken;

	os_unfair_lock_lock(&lock);
	taken = making.taken;
	os_unfair_lock_unlock(&lock);
	return (float)((CACurrentMediaTime() - taken) * 1000.0);
}

float host_turn_warp_shown_in(void)
{
	double now = CACurrentMediaTime(), finish, shown;

	os_unfair_lock_lock(&lock);
	camera_made = now;
	finish = now + (finish_average > 0.0 ? finish_average : 0.015);
	/* the first refresh after it is finished, shown at that refresh's target */
	shown = refresh_period > 0.0 ? refresh_last + ceil((finish - refresh_last) / refresh_period) * refresh_period +
		(link_target - refresh_last) : finish;
	os_unfair_lock_unlock(&lock);
	return (float)((shown - now) * 1000.0);
}

void host_turn_warp_camera(float pitch, float added_yaw, float tangent_x, float tangent_y)
{
	os_unfair_lock_lock(&lock);
	making.pitch = pitch;
	making.added = added_yaw;
	making.tan_x = tangent_x;
	making.tan_y = tangent_y;
	making.camera = tangent_x > 0.0f && tangent_y > 0.0f;
	making.overscan = drawn_latched;
	making.tall = drawn_latched > 1.0f ? overscan_tall : 1.0f;
	drawn_latched = 1.0f;
	os_unfair_lock_unlock(&lock);
}

void host_turn_warp_game_queue(id<MTLCommandQueue> queue) { game_queue = queue; }

/* the renderer's: how much wider than shown the frame being made was drawn (what it crops), 1 when it is not re-aimed */
float host_turn_warp_overscan(void)
{
	float overscan;

	os_unfair_lock_lock(&lock);
	overscan = making.camera && making.overscan > 1.0f ? making.overscan : 1.0f;
	os_unfair_lock_unlock(&lock);
	return overscan;
}
/* whether the frame being made is one the presenter re-aims: asked by the renderer in place of "its overscan is not 1",
which took a frame drawn with no margin for one shown as drawn */
int host_turn_warp_reaims(void) { return making_camera(); }

/* the presenter's half of the debug status line (d3d8_device.c, development builds only): what the last present
showed, the display link's rate, the presents shown re-aimed per second (the run loop's last log window, the same
figure its log prints, so an average over that 5 s window), BACKOFF while the pacing backs off, and the game's frame rate, counted from its finished frames
over half a second or more.
The game thread's only */
void host_turn_warp_label(char *text, size_t size)
{
	static const char *const shown[] = {"AS DRAWN", "RE-AIMING (STICK)", "AS DRAWN (MOUSE)"};
	static unsigned long counted_serial;
	static double counted_at;
	static float game_fps;
	double now = CACurrentMediaTime(), period, reaimed;
	unsigned long finished;
	int mode = atomic_load_explicit(&shown_mode, memory_order_relaxed), backoff;

	if (!size)
		return;
	os_unfair_lock_lock(&lock);
	finished = serial;
	period = refresh_period;
	reaimed = published.reaimed_per_second;
	backoff = pacing.backoff;
	os_unfair_lock_unlock(&lock);
	if (counted_at <= 0.0 || now - counted_at > 5.0 || finished < counted_serial)
		counted_at = now, counted_serial = finished, game_fps = 0.0f;
	else if (now - counted_at >= 0.5)
	{
		game_fps = (float)((finished - counted_serial) / (now - counted_at));
		counted_at = now, counted_serial = finished;
	}
	snprintf(text, size, "%s | SCREEN %.0f HZ | RE-AIMED %.0f/S | GAME %.0f FPS%s", shown[mode >= 0 && mode < 3 ? mode : 0],
		period > 0.0 ? 1.0 / period : (double)0.0f, reaimed, game_fps, backoff ? " | BACKOFF" : "");
}

static void fell_locked(enum turn_warp_pacing_event event);
static void pacing_log(enum turn_warp_pacing_event event);

/* the next of the game's 30 frames a second, on the display's own refreshes: an uneven sleep would put a judder into
plain 30 that the display's schedule does not have */
void host_turn_warp_wait(void)
{
	/* (every frame handed to the warp comes through here: the watchdog needs nothing from the presenter) */
	enum turn_warp_pacing_event word;
	double now = CACurrentMediaTime();

	os_unfair_lock_lock(&lock);
	word = turn_warp_pacing_game_frame(&pacing, now);
	if (force_fall_after > 0.0)
	{
		if (force_fall_at == 0.0)
			force_fall_at = now + force_fall_after;
		else if (now >= force_fall_at && word != TURN_WARP_PACING_FELL)
			word = turn_warp_pacing_force(&pacing, now);
	}
	fell_locked(word);
	os_unfair_lock_unlock(&lock);
	pacing_log(word);
	if (!frame_turn)
		return;
	while (dispatch_semaphore_wait(frame_turn, DISPATCH_TIME_NOW) == 0)
		;
	dispatch_semaphore_wait(frame_turn, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10));
}

void host_turn_warp_before_hud(id<MTLCommandBuffer> commands, id<MTLTexture> picture)
{
	id<MTLBlitCommandEncoder> blit = [commands blitCommandEncoder];

	bare_next = turn_warp_texture_like(bare_next, commands.device, picture.pixelFormat, picture.width, picture.height, MTLTextureUsageShaderRead);
	[blit copyFromTexture:picture toTexture:bare_next];
	[blit endEncoding];
	bare_made = YES;
}

void host_turn_warp_scene(id<MTLTexture> scene, id<MTLTexture> depth, float content_x, float content_y)
{
	scene_source = scene;
	depth_source = depth;
	scene_content[0] = content_x;
	scene_content[1] = content_y;
}

/* ---------- the re-aim (its shader and passes: turn_warp_encode.h) */

/* the touch controls' look stick, right and up: set on main as the finger moves, read at each sample */
static _Atomic float touch_look[2];

void host_turn_warp_touch_look(int axis, float value)
{
	atomic_store_explicit(&touch_look[axis], fmaxf(-1.0f, fminf(1.0f, value)), memory_order_relaxed);
}

/* left and right, and up; each -1 to 1: the controller's right stick */
static simd_float2 pad_stick(void);

static simd_float2 stick(void)
{
	simd_float2 pad = pad_stick();

	pad.x = host_axis_merge(atomic_load_explicit(&touch_look[0], memory_order_relaxed), pad.x);
	pad.y = host_axis_merge(atomic_load_explicit(&touch_look[1], memory_order_relaxed), pad.y);
	stick_from_pad = fabsf(pad.x) > 0.1f || fabsf(pad.y) > 0.1f;
	return pad;
}

static simd_float2 pad_stick(void)
{
	GCExtendedGamepad *pad = GCController.current.extendedGamepad;

	if (!pad)
	{
		for (GCController *controller in GCController.controllers)
		{
			if (controller.extendedGamepad) { pad = controller.extendedGamepad; break; }
		}
	}
	return pad ? simd_make_float2(pad.rightThumbstick.xAxis.value, pad.rightThumbstick.yAxis.value) : simd_make_float2(0.0f, 0.0f);
}

/* called with the lock held (from refresh:) */
static void stick_sample(double time, simd_float2 sticks)
{
	if (turn_warp_stick(sticks.x) != 0.0f || turn_warp_stick(sticks.y) != 0.0f)
		stick_moved_at = time;
	if (game_look.known)
	{
		struct turn_warp_look look = game_look;
		float rates[2];

		turn_warp_look_rates(&look, turn_warp_stick(sticks.x), turn_warp_stick(sticks.y),
			look_sampled_at > 0.0 && time - look_sampled_at < 0.25 ? time - look_sampled_at : 0.0, &look_pegged, rates);
		look_sampled_at = time;
		turn_warp_sample(&integral, time, rates[0]);
		turn_warp_sample(&integral_pitch, time, rates[1]);
		return;
	}
	turn_warp_sample(&integral, time, turn_warp_rate(sticks.x, stick_degrees));
	turn_warp_sample(&integral_pitch, time, -turn_warp_rate(sticks.y, stick_degrees) * pitch_scale);
}

/* the re-aim's pipelines, built before a frame needs them (presenter_prepare.h): at the window layer's start for its
format, and again by a present whose drawable has another one, which shows the game's own frame until they are
ready. The grid mesh's pipeline comes with them; without it the re-aim is per pixel. Nothing reads them while the
worker builds, and it clears its mark last. */
static BOOL build(id<MTLDevice> device, MTLPixelFormat color, MTLPixelFormat depth)
{
	NSError *error = nil;
	MTLRenderPipelineDescriptor *descriptor;
	MTLDepthStencilDescriptor *nearest;

	(void)depth;
	if (!library)
		library = metal_compile_library(device, turn_warp_shader_source, nil, "turn-warp", &error);
	if (!library)
	{
		host_logf(HOST_LOG_ERROR, "turn warp: no shader: %s", error.description.UTF8String);
		return NO;
	}
	descriptor = [MTLRenderPipelineDescriptor new];
	descriptor.vertexFunction = [library newFunctionWithName:@"warp_vertex"];
	descriptor.fragmentFunction = [library newFunctionWithName:@"warp_fragment"];
	descriptor.colorAttachments[0].pixelFormat = color;
	pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "turn-warp", &error);
	pipeline_format = color;
	if (!pipeline)
	{
		host_logf(HOST_LOG_ERROR, "turn warp: no pipeline: %s", error.description.UTF8String);
		return NO;
	}
	if (!mesh_pipeline)
	{
		descriptor = [MTLRenderPipelineDescriptor new];
		descriptor.vertexFunction = [library newFunctionWithName:@"mesh_vertex"];
		descriptor.fragmentFunction = [library newFunctionWithName:@"mesh_fragment"];
		descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatRG32Float;
		descriptor.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
		mesh_pipeline = metal_compile_render_pipeline(device, descriptor, MTLPipelineOptionNone, nil, "turn-warp-mesh",
			&error);
		if (!mesh_pipeline)
			host_logf(HOST_LOG_ERROR, "turn warp: no mesh pipeline: %s", error.description.UTF8String);
		nearest = [MTLDepthStencilDescriptor new];
		nearest.depthCompareFunction = MTLCompareFunctionLess;
		nearest.depthWriteEnabled = YES;
		mesh_nearest = [device newDepthStencilStateWithDescriptor:nearest];
	}
	return YES;
}

static BOOL built(MTLPixelFormat color, MTLPixelFormat depth)
{
	(void)depth;
	return pipeline && pipeline_format == color;
}

static struct presenter presenter = { .build = build, .built = built, .name = "turn warp: the re-aim's pipelines" };

static int prepare_ready(id<MTLDevice> device, MTLPixelFormat color)
{
	return presenter_prepare_ready(&presenter, gpu_metal_async_compiles(), device, color, MTLPixelFormatInvalid);
}

/* the re-aim of PICTURE into TARGET (turn_warp_encode), with this presenter's pipelines and grid mesh targets */
static void encode_warp(id<MTLCommandBuffer> commands, id<MTLTexture> target, struct turn_warp_parameters parameters,
	id<MTLTexture> picture, id<MTLTexture> scene, id<MTLTexture> stencil, id<MTLTexture> bare, id<MTLTexture> depth,
	id<MTLTexture> full)
{
	struct turn_warp_gpu gpu = { .pipeline = pipeline, .mesh_pipeline = mesh_pipeline, .mesh_nearest = mesh_nearest,
		.mesh_map = mesh_map, .mesh_depth = mesh_depth, .mesh_cell = mesh_cell };

	turn_warp_encode(&gpu, commands, target, parameters, picture, scene, stencil, bare, depth, full);
	mesh_map = gpu.mesh_map;
	mesh_depth = gpu.mesh_depth;
}

void host_turn_warp_map_will_load(void)
{
	atomic_store(&ladder_new_map, 1);
}

/* invalidate the link on the thread whose run loop holds it, and let that thread end; before the
   thread has published its run loop, its own look at `fallen` does both */
static void stop_clock(void)
{
	CFRunLoopRef loop = atomic_load(&clock_run_loop);

	atomic_store(&clock_stopped, 1);
	if (!loop)
		return;
	CFRunLoopPerformBlock(loop, kCFRunLoopCommonModes, ^{
		[clock_link invalidate];
		CFRunLoopStop(CFRunLoopGetCurrent());
	});
	CFRunLoopWakeUp(loop);
}

/* with the lock held, after any call that may latch the fall: publishes it before the lock is let go */
static void fell_locked(enum turn_warp_pacing_event event)
{
	if (event != TURN_WARP_PACING_FELL)
		return;
	fall.cause = pacing.fall_cause;
	fall.in_flight = pacing.in_flight;
	fall.due = (unsigned long)pacing.due;
	fall.waited = drawable_waited;
	fall.period = pacing.period;
	atomic_store(&fallen, 1);
	stop_clock();
}

static void pacing_log(enum turn_warp_pacing_event event)
{
	if (event == TURN_WARP_PACING_FELL)
		host_logf(HOST_LOG_WARN, "turn warp: off until VISR restarts: %s; %d presents out, %lu due, the last drawable wait "
			"%.1f ms, %.0f Hz", turn_warp_pacing_event_name(fall.cause), fall.in_flight, fall.due, fall.waited * 1000.0,
			fall.period > 0.0 ? 1.0 / fall.period : 0.0);
	else if (event != TURN_WARP_PACING_SAME)
		host_logf(HOST_LOG_INFO, "turn warp: %s", turn_warp_pacing_event_name(event));
}

/* how long a pause off the main thread waits for the presents already out, and how often it looks: about 100 ms is
   several refreshes even at 30 Hz */
#define TURN_WARP_PAUSE_WAIT 0.1
#define TURN_WARP_PAUSE_POLL_US 1000
/* how long a change to the layer waits for the presenter to leave its layer section. The section's longest call is
   nextDrawable, which gives up after a second by itself (allowsNextDrawableTimeout, set where the presenter starts),
   so a wait this long only runs out when the presenter's thread is stuck; the presenter then ends for the run */
#define TURN_WARP_GATE_WAIT 1.5

#if TURN_WARP_PACING_FALLS
/* waits until the presenter's thread is outside its layer section, on any thread, the main one included: nothing in
   the section needs another thread of ours. Called after the pacing was paused (or has fallen), so the presenter
   cannot enter the section again before the resume. Returns 0 when the wait ran out */
static int layer_gate_wait(void)
{
	double began = CACurrentMediaTime();

	while (!os_unfair_lock_trylock(&layer_gate))
	{
		if (CACurrentMediaTime() - began > TURN_WARP_GATE_WAIT)
			return 0;
		usleep(TURN_WARP_PAUSE_POLL_US);
	}
	os_unfair_lock_unlock(&layer_gate);
	return 1;
}
#endif

void host_turn_warp_pause(void)
{
	double began = CACurrentMediaTime(), waited = 0.0;
	enum turn_warp_pacing_event event = TURN_WARP_PACING_SAME;
	int out = 0, wait = 0, was_fallen = atomic_load(&fallen);

	/* never wait for the presents' words on the main thread: their handlers may be delivered there
	   (turn_warp_pacing_pause) */
	if (!was_fallen)
	{
		os_unfair_lock_lock(&lock);
		wait = turn_warp_pacing_pause(&pacing, began, [NSThread isMainThread], &event);
		out = pacing.in_flight;
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
	}
#if TURN_WARP_PACING_FALLS
	/* the layer is about to change: the presenter's thread must be outside its layer section first, after a fall as
	   well (its last refresh may still be in there). Paused or fallen, it cannot come back in */
	if (!layer_gate_wait())
	{
		os_unfair_lock_lock(&lock);
		event = turn_warp_pacing_gate_lost(&pacing, CACurrentMediaTime());
		fell_locked(event);
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
		host_logf(HOST_LOG_WARN, "turn warp: the layer changes with the presenter still in its layer section after %.0f ms",
			(CACurrentMediaTime() - began) * 1000.0);
	}
#endif
	if (was_fallen || atomic_load(&fallen))
		return;
	/* the presents already out resolve on their own threads */
	while (wait && out > 0 && waited < TURN_WARP_PAUSE_WAIT)
	{
		usleep(TURN_WARP_PAUSE_POLL_US);
		waited = CACurrentMediaTime() - began;
		os_unfair_lock_lock(&lock);
		out = pacing.in_flight;
		os_unfair_lock_unlock(&lock);
	}
	if (wait && out > 0)
	{
		host_logf(HOST_LOG_INFO, "turn warp: the layer changes with %d presents still out after %.0f ms", out,
			waited * 1000.0);
		os_unfair_lock_lock(&lock);
		event = turn_warp_pacing_layer_lost(&pacing, CACurrentMediaTime());
		fell_locked(event);
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
	}
}

#if TURN_WARP_PACING_FALLS
/* how long the leaving app gives the presents still out to resolve */
#define TURN_WARP_LEAVING_WAIT 0.5

void host_turn_warp_leaving(void)
{
	double began = CACurrentMediaTime();
	enum turn_warp_pacing_event event;
	int out, clean;

	if (!atomic_load(&marker_written))
		return;
	/* the presenter stops: no new drawable (paused, and never resumed), and its thread outside its layer section */
	os_unfair_lock_lock(&lock);
	turn_warp_pacing_pause(&pacing, began, 1, &event);
	out = pacing.in_flight;
	os_unfair_lock_unlock(&lock);
	if (!layer_gate_wait())
	{
		host_logf(HOST_LOG_WARN, "turn warp: leaving with the presenter still in its layer section; the next launch "
			"starts with SMOOTH VIEW off");
		return;
	}
	stop_clock();
	/* the presents already out get their word on other threads, or on this one's run loop */
	while (out > 0 && CACurrentMediaTime() - began < TURN_WARP_LEAVING_WAIT)
	{
		if ([NSThread isMainThread])
			CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.005, true);
		else
			usleep(TURN_WARP_PAUSE_POLL_US);
		os_unfair_lock_lock(&lock);
		out = pacing.in_flight;
		os_unfair_lock_unlock(&lock);
	}
	os_unfair_lock_lock(&lock);
	clean = turn_warp_pacing_clean_stop(&pacing);
	os_unfair_lock_unlock(&lock);
	if (clean)
		marker_set(NO);
	else
		host_logf(HOST_LOG_WARN, "turn warp: this run did not end cleanly (%d presents out); the next launch starts "
			"with SMOOTH VIEW off", out);
}
#else
void host_turn_warp_leaving(void) {}
#endif

void host_turn_warp_resume(void)
{
	os_unfair_lock_lock(&lock);
	turn_warp_pacing_resume(&pacing, CACurrentMediaTime());
	os_unfair_lock_unlock(&lock);
}

static void present(CADisplayLink *link, double sampled)
{
	struct frame_state state;
	struct turn_warp_parameters parameters = { 0 };
	struct turn_warp_integral now_integral, now_pitch;
	double pitch = 0.0, offset[3] = { 0.0, 0.0, 0.0 }, moved = 0.0;
	int index;
	BOOL fresh;
	id<CAMetalDrawable> drawable;
	id<MTLCommandBuffer> commands;
	id<MTLRenderCommandEncoder> encoder;
	MTLRenderPassDescriptor *pass;
	id<MTLTexture> picture, scene, stencil, bare, full, depth;
	double yaw = 0.0, mouse_now[2] = { 0.0, 0.0 }, mouse_yaw = 0.0, mouse_pitch = 0.0, weight = 1.0;
	BOOL mouse_looks = NO, plain_for_mouse = NO;
	float turn[3][3];
	double target_time = link.targetTimestamp;
	__block double committed_at = 0.0;

	enum turn_warp_pacing_choice choice;
	enum turn_warp_pacing_event event = TURN_WARP_PACING_SAME;
	double asked, waited;
	unsigned long epoch;
	BOOL input;
	__block BOOL resolved = NO;
	__block BOOL scheduled = NO; /* (its place freed for the next present: turn_warp_pacing_scheduled, once) */
	BOOL reaimed = NO; /* (whether this present was turned: counted as re-aimed once the compositor shows it) */

	os_unfair_lock_lock(&lock);
	index = newest;
	fresh = index >= 0 && slots[index].serial != shown_serial;
	if (index < 0 || !window_layer)
	{
		counts.not_ready++;
		os_unfair_lock_unlock(&lock);
		return;
	}
	/* a drawable is asked for only when the pacing allows it (turn_warp_pacing.h): never while the layer is being
	changed, never with more than the cap out (TURN_WARP_PACING_CAP_FAST above TURN_WARP_PACING_CAP_RATE_FAST,
	TURN_WARP_PACING_CAP at or below TURN_WARP_PACING_CAP_RATE_SLOW; a backoff probe may make it one more), once
	a second while presents go unshown, and only when the picture would change */
	asked = CACurrentMediaTime();
	input = asked - stick_moved_at < TURN_WARP_PACING_INPUT || asked - mouse_moved_at < TURN_WARP_PACING_INPUT ||
		(place_weight > 0.0 && place_weight < 1.0);
	/* walking: the predicted position moves the picture between the game's ticks, so those refreshes present too */
	choice = turn_warp_pacing_decide(&pacing, asked, fresh, input, turn_warp_path_moving(&path, asked), &event);
	fell_locked(event);
	if (choice == TURN_WARP_SKIP)
	{
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
		return;
	}
	if (pacing.in_flight > counts.most_out)
		counts.most_out = pacing.in_flight;
	/* the place just taken belongs to this epoch: its word changes nothing once stuck places were given back */
	epoch = pacing.epoch;
	slots[index].users++;
	os_unfair_lock_unlock(&lock);
	pacing_log(event);
	drawable = [window_layer nextDrawable];
	/* nextDrawable may have waited for a refresh: the newest frame, and the stick, as of now */
	sampled = CACurrentMediaTime();
	waited = sampled - asked;
	os_unfair_lock_lock(&lock);
	drawable_waited = waited;
	event = turn_warp_pacing_drawable(&pacing, sampled, waited, drawable != nil, epoch);
	fell_locked(event);
	/* nothing goes out after the fall, whoever latched it and however long the drawable took: the
	   layer is the system link's now */
	if (atomic_load(&fallen))
	{
		slots[index].users--;
		if (drawable)
		{
			turn_warp_pacing_scheduled(&pacing, epoch);
			turn_warp_pacing_release(&pacing, CACurrentMediaTime(), epoch);
		}
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
		return;
	}
	os_unfair_lock_unlock(&lock);
	pacing_log(event);
	{
		simd_float2 sticks = stick();

		os_unfair_lock_lock(&lock);
		stick_sample(sampled, sticks);
		slots[index].users--;
		index = newest;
		slots[index].users++;
		now_integral = integral;
		now_pitch = integral_pitch;
		mouse_now[0] = mouse_fed[0], mouse_now[1] = mouse_fed[1];
		/* which input looks, and the place's prediction eased out for the mouse and back in for the stick */
		mouse_looks = turn_warp_mouse_looks(mouse_moved_at, stick_moved_at);
		place_weight = turn_warp_input_ease(place_weight, mouse_looks,
			place_eased_at > 0.0 && sampled - place_eased_at < 0.25 ? sampled - place_eased_at : TURN_WARP_INPUT_EASE);
		place_eased_at = sampled;
		weight = place_weight;
		state = slots[index].state;
		picture = slots[index].picture;
		scene = slots[index].scene;
		stencil = slots[index].stencil;
		bare = slots[index].bare;
		full = slots[index].full;
		depth = stencil ? slots[index].depth : nil;
		fresh = slots[index].serial != shown_serial;
		shown_serial = slots[index].serial;
		if (fresh && state.place && state.camera)
			turn_warp_path_tick(&path, state.position, state.tick, sampled, state.free_ticks,
				state.cut || state.carried);
		else if (fresh)
			path.known = 0;
		if (path.known && state.place && depth && !state.carried && weight > 0.0)
		{
			double shown[3], x, y, z;
			float cy = cosf(state.yaw), sy = sinf(state.yaw), cp = cosf(state.pitch), sp = sinf(state.pitch);

			/* from the drawn camera to the shown one, in the drawn camera's axes: right, up, back */
			turn_warp_path_at(&path, sampled, shown);
			x = (shown[0] - state.position[0] - state.drawn_added[0]) * weight;
			y = (shown[1] - state.position[1] - state.drawn_added[1]) * weight;
			z = (shown[2] - state.position[2] - state.drawn_added[2]) * weight;
			offset[0] = x * sy - y * cy;
			offset[1] = -x * sp * cy - y * sp * sy + z * cp;
			offset[2] = -(x * cp * cy + y * cp * sy + z * sp);
			moved = sqrt(x * x + y * y + z * z);
		}
		os_unfair_lock_unlock(&lock);
	}
	if (!drawable || prepare_ready(picture.device, drawable.texture.pixelFormat) != 1)
	{
		os_unfair_lock_lock(&lock);
		slots[index].users--;
		/* (with no drawable its place was given back already) */
		if (drawable)
		{
			counts.not_ready++;
			turn_warp_pacing_scheduled(&pacing, epoch);
			turn_warp_pacing_release(&pacing, CACurrentMediaTime(), epoch);
		}
		os_unfair_lock_unlock(&lock);
		return;
	}
	parameters.scene = state.scene && scene && state.camera;
	/* (a frame made while the mouse looked, with the mouse still looking and the place's prediction eased out, is shown
	as it was drawn: there is nothing of the stick's to turn it by. The mouse's own turn is never re-aimed) */
	plain_for_mouse = state.mouse_look && mouse_looks && weight <= 0.0;
	parameters.reaim = parameters.scene;
	{
		static int logged = -1;

		if ((int)mouse_looks != logged)
		{
			static unsigned long changes;

			logged = mouse_looks;
			if (changes++ < 60)
				host_logf(HOST_LOG_INFO, "turn warp: %s looks: %s", mouse_looks ? "the mouse" : "the stick", mouse_looks ?
					"frames are shown as drawn, at the game's rate" : "frames are re-aimed at every refresh");
		}
	}
	if (parameters.reaim)
		yaw = turn_warp_shown_yaw(0.0, (double)state.added, state.integral, turn_warp_at(&now_integral, sampled));
	if (parameters.reaim)
	{
		double target = state.pitch + turn_warp_at(&now_pitch, sampled) - state.integral_pitch - (double)state.added_pitch +
			mouse_pitch;

		/* (never past the limits the facing stops at; a camera already past them stays) */
		target = fmin(target, fmax(TURN_WARP_PITCH_LIMIT, state.pitch));
		target = fmax(target, fmin(-TURN_WARP_PITCH_LIMIT, state.pitch));
		pitch = target - state.pitch;
	}
	/* whether the game turns as its input says: each new frame's facing against the frame before's and the turn the takes
	between them held (the stick's and arrows' integral, what the game added, the mouse's pixels). Where the game drops
	its input (a look held by a script, a seat's stops, a menu over the game) a re-aim by that input would show a turn the
	next frame takes back, at every tick; so it is left out until a frame turns as asked again. Only a frame whose
	takes asked for a turn is judged, and the verdict holds through the frames that asked for none: a recoil, a shove or a
	scripted turn with the stick at rest says nothing about the input. Where the game says it holds the view (host_turn_warp_held) the re-aim is left out at once, with no
	frame's wait */
	{
		static BOOL known, follows = YES, logged_as = YES;
		static double last_yaw, last_asked[2], since, missed, missed_most;
		static unsigned long frames, unfollowed;
		const double least = 0.1 * M_PI / 180.0, moving = 0.2 * M_PI / 180.0;

		if (fresh && state.camera)
		{
			double asked_yaw = state.integral + (double)state.added + state.mouse[0] * (double)state.mouse_scale[0];
			double asked_pitch = state.integral_pitch + (double)state.added_pitch + state.mouse[1] * (double)state.mouse_scale[1];

			if (state.cut)
				follows = YES;
			else if (known)
			{
				double asked = asked_yaw - last_asked[0], turned = remainder((double)state.yaw - last_yaw, 2.0 * M_PI);
				double miss = fabs(turned - asked);

				/* (judged by how much of the asked turn the game made, the asked way: a dropped input makes none of it,
				while a ride that turns under the camera, a recoil or a jump of the view adds its own and is no sign) */
				if (fabs(asked) > moving)
					follows = (asked > 0.0 ? turned : -turned) >= 0.4 * fabs(asked) - least;
				if (fabs(asked) > moving)
				{
					missed += miss;
					missed_most = fmax(missed_most, miss);
					frames++;
				}
				unfollowed += !follows || state.held;
			}
			known = !state.cut;
			last_yaw = state.yaw;
			last_asked[0] = asked_yaw, last_asked[1] = asked_pitch;
			if (follows != logged_as)
			{
				static unsigned long changes;

				logged_as = follows;
				if (changes++ < 40)
					host_logf(HOST_LOG_INFO, "turn warp: the game %s as its input says: the input's re-aim is %s",
						follows ? "turns again" : "does not turn", follows ? "back" : "left out");
			}
			if (since <= 0.0)
				since = sampled;
			else if (sampled - since >= 5.0)
			{
				if (frames || unfollowed)
					host_logf(HOST_LOG_INFO, "turn warp: follow: %lu frames asked to turn, the game's turn %.3f degrees from its input's on "
						"average, %.3f at most; %lu frames with the input's re-aim left out", frames,
						frames ? missed / (double)frames * 180.0 / M_PI : 0.0, missed_most * 180.0 / M_PI, unfollowed);
				since = sampled;
				missed = missed_most = 0.0;
				frames = unfollowed = 0;
			}
		}
		if (!follows || state.held)
			yaw = pitch = mouse_yaw = mouse_pitch = 0.0;
	}
	{
		int turned;

		parameters.reaim = turn_warp_present_composed(parameters.scene, sampled - state.taken >= 0.25, plain_for_mouse,
			yaw, pitch, &turned);
		atomic_store_explicit(&shown_mode, turned ? 1 : plain_for_mouse ? 2 : 0, memory_order_relaxed);
		reaimed = turned != 0;
		/* (a frame composed without its turn: shown where it was drawn, with its gun and its HUD) */
		if (!turned)
		{
			yaw = pitch = mouse_yaw = mouse_pitch = moved = 0.0;
			offset[0] = offset[1] = offset[2] = 0.0;
		}
	}
	/* (the mouse's share, and the shown facing's jump at each new frame past the turn the stick and the mouse made
	between the two refreshes: a tick that lands where the re-aim showed jumps 0) */
	if (state.mouse_scale[0] != 0.0f)
	{
		static double last_shown, last_turn, since, reaimed, reaimed_most, jumped, jumped_most;
		static unsigned long reaims, jumps;
		static BOOL known;
		double turn_now = turn_warp_at(&now_integral, sampled) + mouse_now[0] * (double)state.mouse_scale[0];
		double shown = (double)state.yaw + (parameters.reaim ? yaw : 0.0);

		if (parameters.reaim)
		{
			reaimed += fabs(mouse_yaw);
			reaimed_most = fmax(reaimed_most, fabs(mouse_yaw));
			reaims++;
		}
		if (fresh && known && parameters.reaim)
		{
			double jump = remainder(shown - last_shown - (turn_now - last_turn), 2.0 * M_PI);

			jumped += fabs(jump);
			jumped_most = fmax(jumped_most, fabs(jump));
			jumps++;
		}
		known = parameters.reaim;
		last_shown = shown;
		last_turn = turn_now;
		if (since <= 0.0)
			since = sampled;
		else if (sampled - since >= 5.0)
		{
			if (reaimed_most > 0.0)
				host_logf(HOST_LOG_INFO, "turn warp: mouse: re-aimed by %.2f degrees on average, %.2f at most, over %lu "
					"refreshes; new frames jumped %.3f degrees on average, %.3f at most, past the turn (%lu frames)",
					reaims ? reaimed / reaims * 180.0 / M_PI : 0.0, reaimed_most * 180.0 / M_PI, reaims,
					jumps ? jumped / jumps * 180.0 / M_PI : 0.0, jumped_most * 180.0 / M_PI, jumps);
			since = sampled;
			reaimed = reaimed_most = jumped = jumped_most = 0.0;
			reaims = jumps = 0;
		}
	}
	/* below the ladder's top rung the re-aim turns the picture only (no mesh, no move) */
	parameters.moved = parameters.reaim && moved > 1e-5 && moved < 0.75 &&
		atomic_load(&ladder_rung) == TURN_WARP_LADDER_FULL;
	/* debug.turn_warp_yaw_log: every refresh's shown facing beside the game's, for a release, a zoom, a change of input:
	seconds, the frame, the game's yaw and pitch for it, what it was drawn ahead by, the re-aim's turn, the yaw shown, the
	stick's rate, the tangents (the zoom), which input looks, and the place moved (all degrees) */
	{
		static int logging = -1;

		if (logging < 0)
			logging = host_config_boolean("debug.turn_warp_yaw_log", 0);
		if (logging && state.camera)
			host_logf(HOST_LOG_INFO, "turn warp: yaw log: %.4f f%lu game %.3f %.3f ahead %.3f reaim %.3f %.3f shown %.3f rate %.1f "
				"tan %.4f %s%s moved %.4f", sampled, shown_serial, ((double)state.yaw - (double)state.added) * 57.29578,
				(double)state.pitch * 57.29578, (double)state.added * 57.29578, yaw * 57.29578, pitch * 57.29578,
				((double)state.yaw + yaw) * 57.29578, (double)now_integral.rate * 57.29578, state.tan_x,
				mouse_looks ? "mouse" : "stick", parameters.reaim ? "" : " as-drawn", moved);
	}
	parameters.offset = simd_make_float4((float)offset[0], (float)offset[1], (float)offset[2], 0.0f);
	parameters.p22 = state.p22;
	parameters.p32 = state.p32;
	parameters.bars = state.bars;
	turn_warp_matrix(state.pitch, state.pitch + (float)pitch, (float)yaw, turn);
	parameters.turn = (simd_float3x3){{ { turn[0][0], turn[0][1], turn[0][2] }, { turn[1][0], turn[1][1], turn[1][2] },
		{ turn[2][0], turn[2][1], turn[2][2] } }};
	parameters.tangents = (simd_float2){ state.tan_x, state.tan_y };
	parameters.content = (simd_float2){ state.content[0], state.content[1] };
	/* (the frame's own: the game draws unwidened until a crop is confirmed) */
	parameters.overscan = state.overscan > 1.0f ? state.overscan : 1.0f;
	/* (what of the drawn frame holds a picture: all its width, and of its height the rows the renderer drew; a re-aim
	past them draws their edge out) */
	parameters.drawn = (simd_float2){ 0.998f, 0.998f * (state.overscan > 1.0f ? state.tall : 1.0f) / parameters.overscan };
	parameters.stencil = stencil != nil;
	parameters.mesh = mesh_cell > 0;
	parameters.fill_marker = fill_marker;
	commands = [warp_queue commandBuffer];
	commands.label = @"turn warp";
	encode_warp(commands, drawable.texture, parameters, picture, scene, stencil, bare, depth, full);
	{
		double taken = fresh ? state.taken : 0.0;

		[drawable addPresentedHandler:^(id<MTLDrawable> done) {
			enum turn_warp_pacing_event word = TURN_WARP_PACING_SAME;

			/* the compositor's word on this present, counted once: shown or not */
			os_unfair_lock_lock(&lock);
			if (!resolved)
			{
				resolved = YES;
				double now = CACurrentMediaTime();
				int late_by = turn_warp_pacing_late_refreshes(now - asked, pacing.period);
				if (late_by > 0)
					counts.handler_late[(late_by < 4 ? late_by : 4) - 1]++;
				if (done.presentedTime > 0.0)
					turn_warp_pacing_shown(&pacing, now);
				word = turn_warp_pacing_resolved(&pacing, now, done.presentedTime > 0.0, epoch);
				fell_locked(word);
								/* (the summary line stops with the presenter: a late word is said once, here) */
				if (pacing.resolved_after == 1 && atomic_load(&fallen))
					host_logf(HOST_LOG_INFO, "turn warp: a present resolved after fallback");
			}
			if (done.presentedTime <= 0.0)
			{
				os_unfair_lock_unlock(&lock);
				pacing_log(word);
				return;
			}
			{
				static double last_shown;
				double gap = done.presentedTime - last_shown;

				if (last_shown > 0.0 && refresh_period > 0.0 && gap > refresh_period * 1.5 && gap < 1.0)
					counts.missed += (unsigned long)lround(gap / refresh_period) - 1;
				last_shown = done.presentedTime;
			}
			counts.shown++;
			if (reaimed)
				counts.shown_reaimed++;
			counts.sample_to_shown += done.presentedTime - sampled;
			if (taken > 0.0) { counts.take_to_shown += done.presentedTime - taken; counts.frames++; }
			os_unfair_lock_unlock(&lock);
			pacing_log(word);
		}];
	}
	[commands addCompletedHandler:^(id<MTLCommandBuffer> completed) {
		double gpu = completed.GPUEndTime - completed.GPUStartTime;
		double game_started, game_ended, game_started_before, game_ended_before;
		enum turn_warp_pacing_event failed = TURN_WARP_PACING_SAME;
		static int slow_logged;

		os_unfair_lock_lock(&lock);
		game_started = game_gpu_span[0], game_ended = game_gpu_span[1];
		game_started_before = game_gpu_span[2], game_ended_before = game_gpu_span[3];
		latencies[latency_count++ % LATENCIES] = (float)((completed.GPUEndTime - committed_at) * 1000.0);
		/* (its refresh was when the link was called for; done after its target, it is shown a refresh late) */
		counts.late += completed.GPUEndTime > target_time;
		counts.gpu += gpu;
		counts.gpu_worst = fmax(counts.gpu_worst, gpu);
		slots[index].users--;
		/* (a buffer is scheduled before it completes; this only covers one whose scheduled handler never came) */
		if (!scheduled)
		{
			scheduled = YES;
			turn_warp_pacing_scheduled(&pacing, epoch);
		}
		/* a command buffer that failed never reaches the screen, and its presented handler may never be called */
		if (completed.error && !resolved)
		{
			resolved = YES;
			failed = turn_warp_pacing_resolved(&pacing, CACurrentMediaTime(), 0, epoch);
			fell_locked(failed);
		}
		os_unfair_lock_unlock(&lock);
		pacing_log(failed);
		/* a re-aim that took the GPU longer than a 120 Hz refresh, against the game's last two frames on the GPU (the first
		400 of a run): where it started and ended, how long it waited to start, and the phone's thermal state */
		if (gpu > 1.0 / 120.0 && slow_logged < 400)
		{
			slow_logged++;
			host_logf(HOST_LOG_INFO, "turn warp: slow re-aim: on the GPU %.2f ms from %.4f, committed %.2f ms before; the game's "
				"frames on the GPU %.2f to %.2f ms and %.2f to %.2f ms from the re-aim's start; thermal state %ld",
				gpu * 1000.0, completed.GPUStartTime, (completed.GPUStartTime - committed_at) * 1000.0,
				(game_started - completed.GPUStartTime) * 1000.0, (game_ended - completed.GPUStartTime) * 1000.0,
				(game_started_before - completed.GPUStartTime) * 1000.0, (game_ended_before - completed.GPUStartTime) * 1000.0,
				(long)NSProcessInfo.processInfo.thermalState);
		}
	}];
	/* with free_at_schedule the next present may go once this one's command buffer is scheduled: the place is free
	   then, while the present stays counted in flight until the compositor's word (turn_warp_pacing_scheduled) */
	[commands addScheduledHandler:^(id<MTLCommandBuffer> ready) {
		(void)ready;
		os_unfair_lock_lock(&lock);
		if (!scheduled)
		{
			scheduled = YES;
			turn_warp_pacing_scheduled(&pacing, epoch);
		}
		os_unfair_lock_unlock(&lock);
	}];
#if TURN_WARP_PACING_FALLS
	/* where the presenter can fall, the present is made here, by this thread, inside its layer section: not later by
	   the command buffer's scheduling thread, where a change to the layer or the fall could cross it. A present the
	   fall got ahead of is not made, and its drawable goes back to the layer unshown */
	committed_at = CACurrentMediaTime();
	[commands commit];
	[commands waitUntilScheduled];
	{
		enum turn_warp_pacing_event word = TURN_WARP_PACING_SAME;
		BOOL goes;

		os_unfair_lock_lock(&lock);
		goes = !atomic_load(&fallen);
		if (!goes && !resolved)
		{
			resolved = YES;
			word = turn_warp_pacing_resolved(&pacing, CACurrentMediaTime(), 0, epoch);
			fell_locked(word);
		}
		os_unfair_lock_unlock(&lock);
		pacing_log(word);
		if (goes)
			[drawable present];
	}
#else
	[commands presentDrawable:drawable];
	committed_at = CACurrentMediaTime();
	[commands commit];
#endif
	os_unfair_lock_lock(&lock);
	counts.presents++;
	counts.yaw += fabs(yaw);
	counts.fresh += fresh;
	counts.worst_pitch = fmax(counts.worst_pitch, fabs(pitch));
	counts.worst_moved = fmax(counts.worst_moved, parameters.moved ? moved : 0.0);
	counts.worst_yaw = fmax(counts.worst_yaw, fabs(yaw));
	os_unfair_lock_unlock(&lock);
}

/* the display's most refreshes a second, and a display link for it: the Mac's from its window's screen */
static double display_rate(void)
{
#if HALO_NATIVE_MAC
	return host_macos_refresh_rate();
#else
	return (double)UIScreen.mainScreen.maximumFramesPerSecond;
#endif
}

static CADisplayLink *display_link(id target, SEL selector)
{
#if HALO_NATIVE_MAC
	return host_macos_display_link(target, selector);
#else
	return [CADisplayLink displayLinkWithTarget:target selector:selector];
#endif
}

@interface TurnWarpClock : NSObject
- (void)refresh:(CADisplayLink *)link;
@end

/* the rate to ask of the link for the ladder's rung: the display's, or half of it (not under the game's 30) */
static float rate_for_rung(float screen)
{
	return turn_warp_ladder_link_rate((enum turn_warp_rung)atomic_load(&ladder_rung), screen);
}

/* Pins the display link to one rate (min = max = preferred). */
static void pin_link_rate(CADisplayLink *link, float rate)
{
	link.preferredFrameRateRange = CAFrameRateRangeMake(rate, rate, rate);
}

@implementation TurnWarpClock
- (void)refresh:(CADisplayLink *)link
{
	@autoreleasepool
	{
		/* the latch has fallen (host_turn_warp_presenting): the link stops on its own thread, at the first refresh
		   that sees it */
		if (atomic_load(&fallen))
		{
			[link invalidate];
			return;
		}
		double now = CACurrentMediaTime();
		simd_float2 sticks = stick();
		float screen = fminf((float)display_rate(), MOST_HZ);
		BOOL log;
		typeof(counts) taken;
		static unsigned long unshown_before;
		static struct turn_warp_pacing skips_before; /* (the pacing's skip counts at the last log) */
		unsigned long unshown = 0;
		double backoff_seconds = 0.0;
		float p50 = 0.0f, p95 = 0.0f, worst = 0.0f;
		int cap_changed, cap;
		double hz;

		if (screen > 0.0f && screen != screen_rate)
		{
			screen_rate = screen;
			host_logf(HOST_LOG_INFO, "turn warp: the display refreshes at up to %.0f Hz", screen);
		}
		if (screen_rate > 0.0f && rate_for_rung(screen_rate) != link_rate)
		{
			link_rate = rate_for_rung(screen_rate);
			pin_link_rate(link, link_rate);
		}
		os_unfair_lock_lock(&lock);
		stick_sample(now, sticks);
		if (refresh_last > 0.0 && link.timestamp - refresh_last < 0.1)
		{
			counts.stick_held += stick_from_pad ? link.timestamp - refresh_last : 0.0;
		}
		refresh_last = link.timestamp;
		link_target = link.targetTimestamp;
		refresh_period = link.targetTimestamp - link.timestamp;
		/* the presents allowed out follow the link's rate (turn_warp_pacing_cap_for_rate) */
		hz = refresh_period > 0.0 ? 1.0 / refresh_period : screen_rate;
		cap_changed = turn_warp_pacing_set_rate(&pacing, hz);
		cap = pacing.cap;
		counts.refreshes++;
		{
			/* (by the refreshes' times, not their count: one the link does not come for still passes) */
			static double due, before;

			if (link.timestamp > due - refresh_period * 0.5)
			{
				due = link.timestamp - due > TURN_WARP_TICK ? link.timestamp + TURN_WARP_TICK : due + TURN_WARP_TICK;
				dispatch_semaphore_signal(frame_turn);
			}
			if (before != 0.0 && refresh_period > 0.0)
				counts.skipped += (unsigned long)fmax(lround((link.timestamp - before) / refresh_period) - 1, 0);
			before = link.timestamp;
		}
		if (counts.since == 0.0) counts.since = now;
		log = now - counts.since >= 5.0;
		if (log)
		{
			unsigned long have = latency_count < LATENCIES ? latency_count : LATENCIES;

			qsort(latencies, have, sizeof(*latencies), by_value);
			p50 = have ? latencies[have / 2] : 0.0f;
			p95 = have ? latencies[have * 95 / 100] : 0.0f;
			worst = have ? latencies[have - 1] : 0.0f;
			latency_count = 0;
		}
		taken = counts;
		if (log)
		{
			memset(&counts, 0, sizeof(counts));
			counts.since = now;
			unshown = pacing.unshown - unshown_before;
			unshown_before = pacing.unshown;
			published.reaimed_per_second = taken.shown_reaimed / (now - taken.since);
			published.shown_per_second = taken.shown / (now - taken.since);
			published.in_flight = pacing.skip_in_flight - skips_before.skip_in_flight;
			published.paused = pacing.skip_paused - skips_before.skip_paused;
			published.same = pacing.skip_same - skips_before.skip_same;
			published.wait = pacing.skip_wait - skips_before.skip_wait;
			published.no_drawable = pacing.no_drawable - skips_before.no_drawable;
			published.not_ready = taken.not_ready;
			skips_before = pacing;
			backoff_seconds = turn_warp_pacing_take_backoff(&pacing, now);
		}
		os_unfair_lock_unlock(&lock);
		if (cap_changed)
			host_logf(HOST_LOG_INFO, "turn warp: at most %d present%s in flight at %.0f Hz", cap, cap == 1 ? "" : "s", hz);
		if (log)
			host_logf(HOST_LOG_INFO, "turn warp: the link at %.1f Hz (period %.2f ms), %.1f presents a second, %.1f game frames a "
				"second first shown; stick sample to shown %.1f ms, the game's read to the frame's first showing %.1f ms; "
				"%.1f new frames a second; re-aimed by %.2f degrees on average, %.2f at most, pitch %.2f at most, moved %.3f at most; GPU %.2f ms, %.2f at most; commit to GPU end p50 %.2f p95 %.2f worst %.2f ms; "
				"of %lu refreshes %lu re-aims ended after the target, %lu not presented, %lu skipped by the link, %lu missed on the screen; game GPU %.2f ms on average (%lu frames); "
				"input: stick %.1f s, mouse %.0f pixels; the game turned %.1f degrees by the stick, %.1f by the mouse; "
				"%lu presents not shown, %.1f s in backoff; shown %.1f a second, %.1f re-aimed",
				taken.refreshes / (now - taken.since), refresh_period * 1000.0,
				taken.presents / (now - taken.since), taken.frames / (now - taken.since),
				taken.shown ? taken.sample_to_shown / taken.shown * 1000.0 : 0.0,
				taken.frames ? taken.take_to_shown / taken.frames * 1000.0 : 0.0, 
				taken.fresh / (now - taken.since), taken.presents ? taken.yaw / taken.presents * 57.29578 : 0.0, taken.worst_yaw * 57.29578,
				taken.worst_pitch * 57.29578, taken.worst_moved, taken.presents ? taken.gpu / taken.presents * 1000.0 : 0.0,
				taken.gpu_worst * 1000.0, p50, p95, worst, taken.refreshes, taken.late,
				taken.refreshes > taken.presents ? taken.refreshes - taken.presents : 0, taken.skipped, taken.missed,
				taken.game_gpu_frames ? taken.game_gpu_time / taken.game_gpu_frames * 1000.0 : 0.0, taken.game_gpu_frames,
				taken.stick_held, taken.mouse_pixels, taken.game_stick_turn * 57.29578, taken.game_mouse_turn * 57.29578,
				unshown, backoff_seconds, published.shown_per_second, published.reaimed_per_second);
		/* why refreshes were skipped and how late the handlers ran: for development builds only */
		if (log && host_development_hooks())
			host_logf(HOST_LOG_INFO, "turn warp: refreshes skipped: %lu in flight, %lu paused, %lu nothing changed, "
				"%lu backoff wait, %lu no drawable, %lu not ready; handlers late by 1, 2, 3, 4 or more refreshes: "
				"%lu, %lu, %lu, %lu; %d out at most", published.in_flight, published.paused, published.same, published.wait,
				published.no_drawable, published.not_ready, taken.handler_late[0], taken.handler_late[1],
				taken.handler_late[2], taken.handler_late[3], taken.most_out);
		/* a new map starts the ladder again from its starting rung */
		if (atomic_exchange(&ladder_new_map, 0) && turn_warp_ladder_new_map(&ladder, ladder_start))
		{
			atomic_store(&ladder_rung, (int)ladder.rung);
			host_logf(HOST_LOG_INFO, "turn warp: a new map; the fallback ladder restarts at %s",
				turn_warp_ladder_name(ladder.rung));
		}
		/* the fallback ladder: a run of windows whose re-aim GPU is over half the period it presents at steps down one
		   rung, never back within a map */
		if (log)
		{
			/* the link's own period: at half rate the link already runs at half the display's rate */
			double ladder_period = refresh_period;

			if (turn_warp_ladder_window(&ladder, taken.gpu, taken.presents, ladder_period))
			{
				atomic_store(&ladder_rung, (int)ladder.rung);
				host_logf(HOST_LOG_INFO, "turn warp: the re-aim's GPU took %.2f ms a present against a %.2f ms period; "
					"falling back to %s", taken.gpu / taken.presents * 1000.0, ladder_period * 1000.0,
					turn_warp_ladder_name(ladder.rung));
			}
		}
		/* the layer section: a change to the layer waits for this to end (host_turn_warp_pause) */
		os_unfair_lock_lock(&layer_gate);
		present(link, now);
		os_unfair_lock_unlock(&layer_gate);
	}
}
@end

int host_turn_warp_presenting(void)
{
	int answer = atomic_load(&presenting_frame);

	if (answer < 0)
	{
		host_turn_warp_frame_end();
		answer = atomic_load(&presenting_frame);
	}
	return answer;
}

int host_turn_warp_frame_end(void)
{
	/* the game thread's own: the fall it has seen and not yet answered */
	static int draining;
	static double fell_at;
	int now = host_turn_warp_active() && !atomic_load(&fallen);
	int drained;

	if (atomic_exchange(&presenting_frame, now) == 1 && !now)
	{
		draining = 1;
		fell_at = CACurrentMediaTime();
	}
	if (!draining || now)
		return 0;
	os_unfair_lock_lock(&lock);
	drained = turn_warp_pacing_drained(&pacing, fell_at, CACurrentMediaTime());
	os_unfair_lock_unlock(&lock);
	draining = !drained;
	return drained;
}

#ifdef HALO_NATIVE_MAC
/* what the pacing is told about the window, from the main thread. A hidden, minimized or covered window is asked for
   nothing, and nothing it holds back ends the presenter */
static void window_seen(NSWindow *window)
{
	int visible = !NSApp.hidden && !window.miniaturized && (window.occlusionState & NSWindowOcclusionStateVisible) != 0;

	os_unfair_lock_lock(&lock);
	turn_warp_pacing_set_visible(&pacing, visible, CACurrentMediaTime());
	os_unfair_lock_unlock(&lock);
}

/* full screen, a resize and a change of display each hold presents back for a moment */
static void window_disturbed(void)
{
	os_unfair_lock_lock(&lock);
	turn_warp_pacing_disturbed(&pacing, CACurrentMediaTime());
	os_unfair_lock_unlock(&lock);
}

static void watch_window(void)
{
	/* not waited for: the main thread may be waiting on this one */
	dispatch_async(dispatch_get_main_queue(), ^{
		NSWindow *window = host_macos_game_window();
		NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
		NSOperationQueue *main_queue = NSOperationQueue.mainQueue;

		if (!window) {
			host_logf(HOST_LOG_WARN, "turn warp: no window to watch");
			return;
		}
		for (NSNotificationName name in @[NSWindowDidChangeOcclusionStateNotification,
				NSWindowDidMiniaturizeNotification, NSWindowDidDeminiaturizeNotification])
			[center addObserverForName:name object:window queue:main_queue usingBlock:^(NSNotification *note) {
				window_seen(window);
			}];
		for (NSNotificationName name in @[NSApplicationDidHideNotification, NSApplicationDidUnhideNotification])
			[center addObserverForName:name object:nil queue:main_queue usingBlock:^(NSNotification *note) {
				window_seen(window);
			}];
		for (NSNotificationName name in @[NSWindowWillEnterFullScreenNotification, NSWindowDidEnterFullScreenNotification,
				NSWindowWillExitFullScreenNotification, NSWindowDidExitFullScreenNotification,
				NSWindowDidResizeNotification, NSWindowDidChangeScreenNotification])
			[center addObserverForName:name object:window queue:main_queue usingBlock:^(NSNotification *note) {
				window_disturbed();
			}];
		[center addObserverForName:NSApplicationDidChangeScreenParametersNotification object:nil queue:main_queue
				usingBlock:^(NSNotification *note) {
			window_disturbed();
		}];
		window_seen(window);
	});
}
#endif

static void start(CAMetalLayer *layer)
{
	static dispatch_once_t once;

	dispatch_once(&once, ^{
		CADisplayLink *link;
		NSThread *thread;

#if TURN_WARP_PACING_FALLS
		/* before anything of the presenter's exists: a run that ends badly from here on leaves the marker behind */
		marker_set(YES);
		atomic_store(&marker_written, 1);
#endif
		link = display_link([TurnWarpClock new], @selector(refresh:));
		window_layer = layer;
#ifdef HALO_NATIVE_MAC
		/* the pacing keeps one of this pool's drawables free. 3 is also the layer's default, so the ordinary presenter,
		   which shares the layer, sees no change */
		host_turn_warp_pause();
		window_layer.maximumDrawableCount = TURN_WARP_PACING_POOL;
		/* (the default, said here because the layer section's bound rests on it: nextDrawable gives up after a second) */
		window_layer.allowsNextDrawableTimeout = YES;
		host_turn_warp_resume();
		watch_window();
#endif
		presenter_prepare_warm(&presenter, layer.device, layer.pixelFormat, MTLPixelFormatInvalid, PRESENTER_BUILD_FOR_LAUNCH);
		frame_turn = dispatch_semaphore_create(0);
		/* debug.turn_warp_queue picks the one queue the re-aim's commands go down: "own" (the default) a queue of its own,
		sharing the GPU with the game's frame as the system sees fit; "game" the game's queue, in the order they are
		committed. Only one is ever made or used: a judder a hands-on test saw on the Mac came from two queues competing,
		and with either alone the view was smooth */
		char queue_choice[8];

		host_config_string("debug.turn_warp_queue", "own", queue_choice, sizeof queue_choice);
		if (game_queue && !strcmp(queue_choice, "game"))
		{
			warp_queue = game_queue;
			host_logf(HOST_LOG_INFO, "turn warp: the re-aim's commands go down the game's queue");
		}
		else
		{
			warp_queue = [layer.device newCommandQueue];
			host_logf(HOST_LOG_INFO, "turn warp: the re-aim's commands go down a queue of its own");
		}
		screen_rate = fminf((float)display_rate(), MOST_HZ);
		if (screen_rate < 60.0f) screen_rate = 60.0f;
		host_logf(HOST_LOG_INFO, "turn warp: the display refreshes at up to %.0f Hz", screen_rate);
		thread = [[NSThread alloc] initWithBlock:^{
			link_rate = rate_for_rung(screen_rate);
			pin_link_rate(link, link_rate);
			[link addToRunLoop:NSRunLoop.currentRunLoop forMode:NSRunLoopCommonModes];
			clock_link = link;
			/* held for the life of the process and never cleared: stop_clock may still use it from the game thread
			after this thread has ended, and clearing it here would race that load */
			atomic_store(&clock_run_loop, (CFRunLoopRef)CFRetain(CFRunLoopGetCurrent()));
			/* (ends with the presenter: a run loop with no source left returns at once and would spin) */
			while (!atomic_load(&fallen) && !atomic_load(&clock_stopped))
				@autoreleasepool { [NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:NSDate.distantFuture]; }
			[link invalidate];
		}];
		thread.name = @"turn warp";
		thread.qualityOfService = NSQualityOfServiceUserInteractive;
		[thread start];
	});
}

id<MTLTexture> host_turn_warp_target(CAMetalLayer *layer)
{
	int index, chosen = -1;
	CGSize size = layer.drawableSize;

	start(layer);
	if (size.width < 1 || size.height < 1)
		return nil;
#ifdef HALO_NATIVE_MAC
	/* the presenter keeps the first layer: a different one can never be presented to */
	if (layer != window_layer)
	{
		enum turn_warp_pacing_event event;
		os_unfair_lock_lock(&lock);
		event = turn_warp_pacing_layer_lost(&pacing, CACurrentMediaTime());
		fell_locked(event);
		os_unfair_lock_unlock(&lock);
		pacing_log(event);
		return nil;
	}
#endif
	os_unfair_lock_lock(&lock);
	for (index = 0; index < SLOTS; index++)
	{
		if (index != newest && !slots[index].busy && slots[index].users == 0 &&
			(chosen < 0 || slots[index].serial < slots[chosen].serial))
			chosen = index;
	}
	if (chosen >= 0)
		slots[chosen].busy = YES;
	drawing = chosen;
	os_unfair_lock_unlock(&lock);
	if (chosen < 0)
	{
		static unsigned long dropped;
		if (dropped++ % 100 == 0) host_logf(HOST_LOG_WARN, "turn warp: no free frame (%lu so far)", dropped);
		return nil;
	}
	slots[chosen].picture = turn_warp_texture_like(slots[chosen].picture, layer.device, layer.pixelFormat, (NSUInteger)size.width,
		(NSUInteger)size.height, MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead);
	return slots[chosen].picture;
}

void host_turn_warp_submit(id<MTLCommandBuffer> commands, BOOL whole, id<MTLTexture> finished)
{
	int index = drawing;
	struct slot *slot;
	double made;

	if (index < 0)
		return;
	drawing = -1;
	slot = &slots[index];
	os_unfair_lock_lock(&lock);
	slot->state = making;
	making.camera = making.place = NO;
	making.overscan = making.tall = 1.0f;
	making.bars = 0.0f;
	made = camera_made;
	camera_made = 0.0;
	os_unfair_lock_unlock(&lock);
	slot->state.scene = NO;
	slot->stencil = nil;
	if (scene_source && bare_made && slot->state.camera && whole && finished && finished.width == bare_next.width &&
		finished.height == bare_next.height)
	{
		id<MTLTexture> bare = slot->bare;

		id<MTLBlitCommandEncoder> blit = [commands blitCommandEncoder];

		slot->scene = turn_warp_texture_like(slot->scene, commands.device, scene_source.pixelFormat, scene_source.width, scene_source.height,
			MTLTextureUsageShaderRead);
		[blit copyFromTexture:scene_source toTexture:slot->scene];
		slot->full = turn_warp_texture_like(slot->full, commands.device, finished.pixelFormat, finished.width, finished.height, MTLTextureUsageShaderRead);
		[blit copyFromTexture:finished toTexture:slot->full];
		slot->bare = bare_next;
		bare_next = bare;
		slot->state.scene = YES;
		slot->state.content[0] = scene_content[0];
		slot->state.content[1] = scene_content[1];
		if (depth_source && depth_source.sampleCount == 1 && depth_source.pixelFormat == MTLPixelFormatDepth32Float_Stencil8 &&
			depth_source.storageMode != MTLStorageModeMemoryless && depth_source.width == scene_source.width)
		{
			slot->depth = turn_warp_texture_like(slot->depth, commands.device, depth_source.pixelFormat, depth_source.width, depth_source.height,
				MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView | MTLTextureUsageRenderTarget);
			[blit copyFromTexture:depth_source toTexture:slot->depth];
			slot->stencil = [slot->depth newTextureViewWithPixelFormat:MTLPixelFormatX32_Stencil8];
		}
		[blit endEncoding];
	}
	{
		static int logged = -1;
		static BOOL warned_bare;
		int what = (slot->state.scene ? 1 : 0) + (slot->stencil ? 2 : 0);

		/* a camera frame with no bare picture is drawn but never re-aimed: the renderer skipped host_turn_warp_before_hud (an
		upscale path that went straight into the target, say), which is a bug, so it is said once at warning level */
		if (slot->state.camera && !bare_made && !warned_bare)
		{
			host_logf(HOST_LOG_WARN, "turn warp: a re-aimed frame came with no bare picture (scene %lux%lu, content %.3f x %.3f, finished "
				"%lux%lu): it is shown whole", (unsigned long)scene_source.width, (unsigned long)scene_source.height, scene_content[0],
				scene_content[1], (unsigned long)finished.width, (unsigned long)finished.height);
			warned_bare = YES;
		}
		if (what != logged)
			host_logf(slot->state.camera && !what ? HOST_LOG_WARN : HOST_LOG_INFO, "turn warp: frames come %s (scene %lux%lu, content "
				"%.3f x %.3f, finished %lux%lu, depth format %lu)", what == 3 ? "with the scene and the gun's mask" : what == 1 ? "with the "
				"scene and no gun mask: the gun turns with the world" : "whole: nothing to re-aim", (unsigned long)scene_source.width,
				(unsigned long)scene_source.height, scene_content[0], scene_content[1], (unsigned long)finished.width,
				(unsigned long)finished.height, (unsigned long)depth_source.pixelFormat);
		logged = what;
	}
	/* a re-aimed frame the renderer cropped (its scene and bare picture came) lets the next ones widen; one it showed
	whole stops them, so a widened view is never shown as drawn for more than the frame that found the path */
	if (slot->state.camera)
	{
		static int said = -1;
		BOOL cropped = slot->state.scene;

		os_unfair_lock_lock(&lock);
		crop_confirmed = cropped;
		os_unfair_lock_unlock(&lock);
		if (said != (int)cropped)
			host_logf(cropped ? HOST_LOG_INFO : HOST_LOG_WARN, "turn warp: %s", cropped ? "the renderer crops re-aimed frames: "
				"the view is drawn wider than shown" : "the renderer showed a re-aimed frame whole: the view is drawn as shown");
		said = cropped;
	}
	scene_source = depth_source = nil;
	bare_made = NO;
	[commands addCompletedHandler:^(id<MTLCommandBuffer> completed) {
		double now = CACurrentMediaTime();

		os_unfair_lock_lock(&lock);
		game_gpu = completed.GPUEndTime - completed.GPUStartTime;
		game_gpu_span[2] = game_gpu_span[0], game_gpu_span[3] = game_gpu_span[1];
		game_gpu_span[0] = completed.GPUStartTime, game_gpu_span[1] = completed.GPUEndTime;
		counts.game_gpu_time += game_gpu, counts.game_gpu_frames++;
		slot->busy = NO;
		slot->serial = ++serial;
		newest = index;
		if (made > 0.0)
			finish_average = finish_average > 0.0 ? finish_average + 0.1 * (now - made - finish_average) : now - made;
		os_unfair_lock_unlock(&lock);
	}];
}
#endif
