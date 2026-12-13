/* SPDX-License-Identifier: Apache-2.0 */
#ifndef TURN_WARP_H
#define TURN_WARP_H

/* The game draws 30 frames a second; the picture is re-aimed by the
stick's yaw at every refresh of the display. The stick's turn is integrated at the display's rate on the display link's
thread, the game takes the same integral as its facing's turn, and a finished frame is re-drawn turned about the world's
up by what the integral gained since the game took it. A rotation alone, so it is exact for the world as the frame saw
it; the frame is drawn TURN_WARP_OVERSCAN wider than it is shown so a turn has something to show at the edge. */
#include <math.h>
#include <stddef.h>

#define TURN_WARP_OVERSCAN 1.5f /* main.c widens the view by the same */
/* ...and of its height only this much is drawn: a turn of the stick is some 780 degrees a second at its fastest, a tilt
a fraction of that, so the rows past this margin are never shown and the renderer leaves them out (gpu_metal.m) */
#define TURN_WARP_OVERSCAN_TALL 1.15f
#define TURN_WARP_DEAD_ZONE 0.22f

#define TURN_WARP_PITCH_LIMIT 1.4923f /* the game's, 85.5 degrees */

#define TURN_WARP_FALLBACK_RATE 120.0f /* refreshes a second, where the display does not say */

/* radians a second, left positive, for a raw stick (-1 left to 1 right): the game's look curve at the rate asked for */
static inline float turn_warp_rate(float stick, float degrees_per_second)
{
	static const float curve[6] = { 0.0f, 0.05f, 0.1f, 0.25f, 0.58f, 1.0f };
	float over = (fabsf(stick) - TURN_WARP_DEAD_ZONE) / (1.0f - TURN_WARP_DEAD_ZONE), x, value;
	int low;

	if (over <= 0.0f)
		return 0.0f;
	x = fminf(over, 1.0f) * 5.0f;
	low = (int)x < 4 ? (int)x : 4;
	value = curve[low] + (curve[low + 1] - curve[low]) * (x - (float)low);
	return (stick > 0.0f ? -value : value) * degrees_per_second * 3.14159265f / 180.0f;
}

/* The game's own look, for the stick's integral: what player_control.c applies a tick, so the turn the presenter shows
between frames is the turn the game then makes, never more. yaw_rate and pitch_rate are radians a second at full
deflection with everything the game scales the look by already in them (the sensitivity's rate, doubled spin, the zoom's
magnification, stun; pitch_rate negative for an inverted stick); curve is the globals' look function; the yaw alone
speeds up while the stick is pegged (look acceleration). A look the game has not reported yet is not known */
#define TURN_WARP_CURVE_MOST 16

struct turn_warp_look
{
	float yaw_rate, pitch_rate;
	float acceleration_time, acceleration_scale, pegging_threshold;
	float curve[TURN_WARP_CURVE_MOST];
	int points, known;
};

/* (evaluate_piecewise_linear_function, player_control.c) */
static inline float turn_warp_curve(const struct turn_warp_look *look, float input)
{
	float x = fabsf(input) * (float)(look->points - 1), value;
	int low, high;

	if (look->points < 2)
		return input;
	x = x < 0.0f ? 0.0f : x > (float)(look->points - 1) ? (float)(look->points - 1) : x;
	low = (int)x > look->points - 1 ? look->points - 1 : (int)x;
	high = low + 1 < look->points ? low + 1 : look->points - 1;
	value = (look->curve[high] - look->curve[low]) * (x - (float)low) + look->curve[low];
	return input < 0.0f ? -value : value;
}

/* radians a second for the look stick at X (right positive) and Y (up positive), each -1 to 1 past its dead zone: yaw
left positive in rates[0], pitch up positive in rates[1]. *PEGGED is the seconds the yaw has been pegged, carried on by
SECONDS (the time since the sample before) as the game's look_acceleration_time is by a tick */
static inline void turn_warp_look_rates(const struct turn_warp_look *look, float x, float y, double seconds, double *pegged,
	float rates[2])
{
	float absolute_yaw = fabsf(x), absolute_pitch = fabsf(y), scale = 1.0f, yaw, pitch, speed = 1.0f;

	/* (a diagonal is brought out to the square's edge, as the game does) */
	if (absolute_pitch > 0.1f && absolute_yaw > 0.1f)
	{
		if (absolute_pitch > absolute_yaw) { absolute_yaw /= absolute_pitch; absolute_pitch = 1.0f; }
		else { absolute_pitch /= absolute_yaw; absolute_yaw = 1.0f; }
		scale = sqrtf(absolute_pitch * absolute_pitch + absolute_yaw * absolute_yaw);
	}
	yaw = x * scale < -1.0f ? -1.0f : x * scale > 1.0f ? 1.0f : x * scale;
	pitch = y * scale < -1.0f ? -1.0f : y * scale > 1.0f ? 1.0f : y * scale;
	if (fabsf(yaw) >= look->pegging_threshold && look->acceleration_time > 0.0f)
	{
		double held = *pegged / (double)look->acceleration_time;

		speed = (look->acceleration_scale - 1.0f) * (float)(held < 0.0 ? 0.0 : held > 1.0 ? 1.0 : held) + 1.0f;
		*pegged += seconds > 0.0 ? seconds : 0.0;
	}
	else
		*pegged = 0.0;
	rates[0] = -turn_warp_curve(look, yaw) * look->yaw_rate * speed;
	rates[1] = turn_warp_curve(look, pitch) * look->pitch_rate;
}

/* the stick past its dead zone, -1 to 1 */
static inline float turn_warp_stick(float stick)
{
	float over = (fabsf(stick) - TURN_WARP_DEAD_ZONE) / (1.0f - TURN_WARP_DEAD_ZONE);

	return over <= 0.0f ? 0.0f : stick < 0.0f ? -fminf(over, 1.0f) : fminf(over, 1.0f);
}

/* Which input looks: the mouse, once it has moved and the stick has not been deflected since. The mouse's look is never
re-aimed (a flick can turn the view further in a frame than any margin drawn round it), so while it looks a frame is
shown as it was drawn, at the game's rate; the stick's turn is re-aimed whichever input a frame was made under, because
that is exact (the stick's integral since the frame's take), so a change of input turns nothing by itself. The place's
prediction is eased in and out over TURN_WARP_INPUT_EASE seconds, so the change does not step the view along its path */
#define TURN_WARP_INPUT_EASE 0.1

static inline int turn_warp_mouse_looks(double mouse_moved_at, double stick_moved_at)
{
	return mouse_moved_at > 0.0 && mouse_moved_at >= stick_moved_at;
}

/* the share of the place's prediction shown, 0 to 1, SECONDS on from WEIGHT */
static inline double turn_warp_input_ease(double weight, int mouse_looks, double seconds)
{
	double step = seconds > 0.0 ? seconds / TURN_WARP_INPUT_EASE : 0.0;

	weight += mouse_looks ? -step : step;
	return weight < 0.0 ? 0.0 : weight > 1.0 ? 1.0 : weight;
}

/* the yaw shown for a frame: where it was drawn (DRAWN, with ADDED of it drawn ahead of the game's facing), turned by the
stick's integral since the frame's take. The mouse's turn since the take is not in it */
static inline double turn_warp_shown_yaw(double drawn, double added, double integral_at_take, double integral_now)
{
	return drawn + (integral_now - integral_at_take - added);
}

enum { TURN_WARP_OPTION_WORST, TURN_WARP_OPTION_GAME_LOOK, TURN_WARP_OPTION_YAW_LOG };
/* (the engine's own source asks by number, without this header: `player_control.c` asks 1, held to it with the look's slots by tools/test_turn_warp_look_mirror.py) */
_Static_assert(TURN_WARP_OPTION_WORST == 0 && TURN_WARP_OPTION_GAME_LOOK == 1, "the options asked by number keep their numbers");

/* how far ahead of the game's facing a frame is drawn: the turn the stick's rate makes by the frame's showing, which the
re-aim takes back at every refresh for the turn the stick really made. Only a frame that is re-aimed (turn_warp_frame_
reaimed) may be drawn ahead: one shown as drawn would show a turn nobody made, and give it back when the stick is let
go (a snap back, largest when zoomed, where the game turns slower than the stick's rate says) */
static inline double turn_warp_drawn_ahead(int reaimed, double rate, double seconds)
{
	return reaimed ? rate * seconds : 0.0;
}

/* the stick's turn so far: exact at each sample, and between two carried on at the earlier one's rate, which the later
sample then agrees with */
struct turn_warp_integral
{
	double yaw, time; /* radians, seconds */
	float rate;
};

static inline double turn_warp_at(const struct turn_warp_integral *integral, double time)
{
	return integral->yaw + (double)integral->rate * (time - integral->time);
}

static inline void turn_warp_sample(struct turn_warp_integral *integral, double time, float rate)
{
	if (integral->time != 0.0)
		integral->yaw = turn_warp_at(integral, time);
	integral->time = time;
	integral->rate = rate;
}

/* the camera's position at the refresh. The game's moves a tick at a time, 30 a second: AHEAD carries the last tick's
velocity on from when the frame was first shown. The position shown never jumps: what a new tick corrects is let go over TURN_WARP_PATH_EASE. A jump no
player makes (a teleport, a respawn) is taken as it is */
#define TURN_WARP_PATH_EASE 0.04
#define TURN_WARP_TICK (1.0 / 30.0)
#define TURN_WARP_FASTEST_TICK 0.5 /* world units */

/* The position shown runs AHEAD, never carried on into the level, nor across a jump. The game traces the move the
prediction would carry on (TURN_WARP_MOST_AHEAD ticks of the last tick's) against the level's collision, from the body
that moves (the player's pill, or the vehicle the player rides); the prediction stops where that body would, its own
size and TURN_WARP_WALL_MARGIN short of what the trace hits. A tick that is not one move on from the last (the first, a gap or a
step back in ticks, a move faster than anything moves, another unit or seat, a camera that was not the player's) is
shown where the game has it, and the prediction resumes from there */
#define TURN_WARP_MOST_AHEAD 2.0 /* ticks */
#define TURN_WARP_WALL_MARGIN 0.06 /* world units, about 18 cm */

/* whether a frame is handed to the re-aim, and so drawn wider: the one decision both follow. The re-aim's picture is
the whole frame turned, gun and HUD with it; a menu or the pause over the game covers the scene, so such a frame is shown
as drawn. So is every frame of a map that is not one of the game's own (CUSTOM_MAP: turn_warp_map_unvetted), and every
zoomed frame (ZOOMED: a scope's mask is fixed to the screen and would turn with the scene), and every frame in the
Hardcore graphics mode (HARDCORE: the original game's look, which has no SMOOTH VIEW). MADE: the frame's camera is
one the player aims, in the only window */
static inline int turn_warp_frame_reaimed(int made, int first_player, int zoomed, int menu_up, int paused, int custom_map,
	int hardcore)
{
	return made && first_player && !zoomed && !menu_up && !paused && !custom_map && !hardcore;
}

/* whether a map is content the re-aim was not checked against: one loaded from a cache file other than the disc's
whose content is not one of the game's own maps' (CONTENT_IS_STOCK: the content hashes of port/runtime/stock_maps.h,
never the name) */
static inline int turn_warp_map_unvetted(int custom_cache, int content_is_stock)
{
	return custom_cache && !content_is_stock;
}

/* the margin a re-aim has before the drawn frame's edge shows, in degrees, for a view FOV degrees across at
MAGNIFICATION (the game narrows the view by it): the frame is drawn TURN_WARP_OVERSCAN times as wide in tangents.
And how many ticks of a full turn at RATE degrees a second (which the game divides by the magnification too) fit in it */
static inline double turn_warp_margin_degrees(double fov, double magnification)
{
	double half = fov / magnification * 0.5 * 3.14159265358979323846 / 180.0;

	return (atan((double)TURN_WARP_OVERSCAN * tan(half)) - half) * 180.0 / 3.14159265358979323846;
}

static inline double turn_warp_margin_ticks(double fov, double magnification, double rate)
{
	return turn_warp_margin_degrees(fov, magnification) / (rate / magnification / 30.0);
}

/* why a frame whose camera was made is not re-aimed, for the log; NULL when it is */
static inline const char *turn_warp_frame_reason(int first_player, int zoomed, int menu_up, int paused, int custom_map,
	int hardcore)
{
	return hardcore ? "the graphics mode is Hardcore" : custom_map ? "the map is not one of the game's own" : !first_player ? "it is another player's view" :
		menu_up ? "a menu is over the game" : paused ? "the game is paused" :
		zoomed ? "the view is zoomed" : NULL;
}

/* the presenter's side of that decision, at every refresh. A frame handed to the re-aim (HANDED) is always composed
again: the return. What may be withheld is only the turn (*TURNED): none for a frame too old to turn (STALE), one made
and shown while the mouse looks (MOUSE_PLAIN: the mouse's turn is the game's own, at its rate), or a turn too far for
the drawn frame (YAW, PITCH, radians). A frame not handed over is shown as drawn */
static inline int turn_warp_present_composed(int handed, int stale, int mouse_plain, double yaw, double pitch, int *turned)
{
	*turned = handed && !stale && !mouse_plain && yaw > -1.0 && yaw < 1.0 && pitch > -1.0 && pitch < 1.0;
	return handed;
}

static inline int turn_warp_guard_cut(long ticks, double step_length, int same_body)
{
	return ticks < 1 || ticks > 4 || step_length > TURN_WARP_FASTEST_TICK || !same_body;
}

/* how many ticks of a move STEP_LENGTH long the prediction may carry on, when a trace TURN_WARP_MOST_AHEAD ticks and
MARGIN long hit (HIT) at HIT_DISTANCE; MARGIN is the body's size along the move and TURN_WARP_WALL_MARGIN */
static inline double turn_warp_free_ticks(double step_length, int hit, double hit_distance, double margin)
{
	double free;

	if (!hit || step_length <= 0.0)
		return TURN_WARP_MOST_AHEAD;
	free = (hit_distance - margin) / step_length;
	return free < 0.0 ? 0.0 : free > TURN_WARP_MOST_AHEAD ? TURN_WARP_MOST_AHEAD : free;
}

struct turn_warp_path
{
	double previous[3], position[3], correction[3], time;
	double most; /* ticks the prediction may carry on (turn_warp_free_ticks) */
	long tick;
	int known;
};

static inline void turn_warp_path_at(const struct turn_warp_path *path, double time, double shown[3])
{
	double age = time - path->time, ticks, left;
	int axis;

	age = age > 0.0 ? age : 0.0;
	ticks = age / TURN_WARP_TICK;
	left = exp(-age / TURN_WARP_PATH_EASE);
	/* (two ticks on with no word of a third: the game has stopped) */
	ticks = ticks < path->most ? ticks : path->most;
	for (axis = 0; axis < 3; axis++)
		shown[axis] = path->position[axis] + (path->position[axis] - path->previous[axis]) * ticks + path->correction[axis] * left;
}

/* whether the position turn_warp_path_at gives still changes at time: the prediction carries a velocity on (until
path->most ticks) or a correction is still being let go. A presenter may skip a refresh only when it does not */
#define TURN_WARP_PATH_STILL 1e-4 /* world units: a correction left this small no longer moves the picture */
static inline int turn_warp_path_moving(const struct turn_warp_path *path, double time)
{
	double age = time - path->time, left, carried = 0.0, velocity = 0.0;
	int axis;

	if (!path->known)
		return 0;
	age = age > 0.0 ? age : 0.0;
	left = exp(-age / TURN_WARP_PATH_EASE);
	for (axis = 0; axis < 3; axis++)
	{
		velocity += (path->position[axis] - path->previous[axis]) * (path->position[axis] - path->previous[axis]);
		carried += path->correction[axis] * path->correction[axis];
	}
	return (velocity > 0.0 && age / TURN_WARP_TICK < path->most) || sqrt(carried) * left > TURN_WARP_PATH_STILL;
}

static inline void turn_warp_path_tick(struct turn_warp_path *path, const double position[3], long tick, double time, double most,
	int cut)
{
	double shown[3], far = 0.0;
	long ticks = tick - path->tick;
	int axis;

	if (path->known && ticks == 0)
		return;
	for (axis = 0; axis < 3; axis++)
		far += (position[axis] - path->position[axis]) * (position[axis] - path->position[axis]);
	if (!path->known || cut || ticks < 0 || ticks > 4 || sqrt(far) > TURN_WARP_FASTEST_TICK * (double)ticks)
	{
		for (axis = 0; axis < 3; axis++)
		{
			path->previous[axis] = path->position[axis] = position[axis];
			path->correction[axis] = 0.0;
		}
	}
	else
	{
		turn_warp_path_at(path, time, shown);
		for (axis = 0; axis < 3; axis++)
		{
			double step = (position[axis] - path->position[axis]) / (double)ticks;

			path->position[axis] = position[axis];
			path->previous[axis] = position[axis] - step;
			path->correction[axis] = shown[axis] - position[axis];
		}
	}
	path->most = most; /* (after the last picture's place, which the last tick's limit made) */
	path->known = 1;
	path->tick = tick;
	path->time = time;
}

/* how far, in ticks, a frame's camera is drawn from its own tick's: the middle of the refreshes it is shown for, so the
re-aim goes as far back as ahead. A frame is shown from its tick to a refresh short of one more */
static inline double turn_warp_middle(double refresh_period)
{
	double short_of = refresh_period > 0.0 ? refresh_period / TURN_WARP_TICK : 0.5;

	return (1.0 - (short_of < 1.0 ? short_of : 1.0)) * 0.5;
}

/* columns of the rotation from the shown camera's rays (x right, y up, z back) to the drawn camera's: the shown camera
is at pitch SHOWN, turned left by YAW about the world's up from the drawn one, at pitch DRAWN */
static inline void turn_warp_matrix(float drawn, float shown, float yaw, float m[3][3])
{
	float cp = cosf(drawn), sp = sinf(drawn), cs = cosf(shown), ss = sinf(shown), cy = cosf(yaw), sy = sinf(yaw);
	int column;

	for (column = 0; column < 3; column++)
	{
		float v[3] = { column == 0, column == 1, column == 2 };
		float y = v[1] * cs - v[2] * ss, z = v[1] * ss + v[2] * cs, x;

		x = v[0] * cy + z * sy;
		z = -v[0] * sy + z * cy;
		m[column][0] = x;
		m[column][1] = y * cp + z * sp;
		m[column][2] = -y * sp + z * cp;
	}
}

#endif
