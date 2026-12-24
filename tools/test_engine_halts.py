"""Data the game can hold must not trip its own assertions (shipped builds halt on a failed one).

Each probe compiles the game's own functions with assertions that end the program:

- a sound a script plays on a dead unit, which does not speak it;
- a glow whose markers are in one place, and a particle's time at the end of its glow;
- a swarm that became active with the swarm components used up, so some of its units have none;
- a look set outside the look's limits (a script's flag may face straight up).
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

COMMON = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define _pi ((real)3.14159265358979323846f)
#define DEGREES_TO_RADIANS(angle) ((real)(((real)angle) * ((real)M_PI) / 180.f))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define CEILING(n,ceiling) ((n)>(ceiling)?(ceiling):(n))
#define PIN(n,floor,ceiling) ((n)<(floor) ? (floor) : CEILING((n),(ceiling)))
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
#define valid_real(n) (isfinite(n))
#define csmemset memset
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define match_assert_valid_real(file, line, n) check(valid_real(n), #n, line)
#undef assert
#define assert(condition) check(!!(condition), #condition, __LINE__)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real yaw, pitch; } real_euler_angles2d;
"""


def run_probe(code: str, *arguments: str, halts: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(COMMON + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe), *arguments], capture_output=True, text=True)
    if halts:
        assert out.returncode == 3 and "HALT" in out.stdout, out.stdout + out.stderr
        return
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


def functions(path: str, *names: str) -> str:
    return "\n".join(probe_source.function(path, name) for name in names if probe_source.defined(path, name))


DIALOGUE = "source/units/unit_dialogue.c"

SPEECH = r"""
#define TICKS_PER_SECOND 30
OBJECT_DAMAGE_FLAGS
enum { _unit_play_speech_none, _unit_play_speech_queue, _unit_play_speech_immediate, _unit_play_speech_immediate_dequeue };
SPEECH_PRIORITIES
struct ai_information_packet { long marker; };
struct unit_speech_item { short priority, vocalization_type; long sound_definition_index;
	short delay_time, pause_time, ai_notification_delay; struct ai_information_packet ai; };
struct unit_datum { struct { unsigned long damage_flags; } object; struct { struct {
	struct unit_speech_item current, queued;
	short pre_delay_timer, post_delay_timer, ai_delay_timer, sound_timer;
	boolean played, notified_ai, finished;
	long impulse_sound_index; } speech; } unit; };
struct sound_definition { long longest_permutation_length; };
static struct unit_datum the_unit;
static struct sound_definition the_sound = {1000};
static int heard;
static struct unit_datum *unit_get(long i) { (void)i; return &the_unit; }
static struct sound_definition *sound_definition_get(long i) { (void)i; return &the_sound; }
static void unit_lose_speech(long u, short t, struct unit_speech_item const *s) { (void)u; (void)t; (void)s; }
static void ai_communication_packet_new(struct ai_information_packet *p) { p->marker = 1; }
static void ai_communication_started(long u, short p, short v, struct ai_information_packet *i)
{ (void)u; (void)p; (void)v; (void)i; heard++; }
static void network_actors_note_speech(long u, long s) { (void)u; (void)s; }
#define AI_BEHAVIOR(x) FALSE
/* the test it makes first decides nothing here: the sound plays whatever it says */
static short unit_test_speech(long u, short p, boolean a, boolean b, long *t, short *v, long *s)
{ (void)u; (void)p; (void)a; (void)b; (void)t; (void)v; (void)s; return _unit_play_speech_none; }
PRODUCTION
int main(void)
{
	the_unit.unit.speech.current.sound_definition_index = NONE;
	unit_notify_impulse_sound(1, 42, 7);
	EXPECT(the_unit.unit.speech.current.sound_definition_index == 42 && the_unit.unit.speech.played && heard == 1);
	/* the unit dies; the script's next line plays on its body */
	the_unit.object.damage_flags = FLAG(_object_dead_bit);
	unit_notify_impulse_sound(1, 43, 8);
	EXPECT(the_unit.unit.speech.current.sound_definition_index == 42 && heard == 1);
	puts("ok");
	return 0;
}
"""


def test_a_script_may_play_a_sound_on_a_dead_unit():
    priorities = probe_source.enumeration("source/units/units.h", "_unit_speech_scripted")
    flags = probe_source.enumeration("source/objects/objects.h", "_object_dead_bit")
    run_probe(SPEECH.replace("SPEECH_PRIORITIES", priorities).replace("OBJECT_DAMAGE_FLAGS", flags).replace(
        "PRODUCTION", functions(DIALOGUE, "unit_speak", "unit_notify_impulse_sound")))


GLOW = "source/objects/widgets/glow.c"

GLOW_PROBE = r"""
struct matrix { real_vector3d forward, left, up; real_point3d position; };
struct object_marker { struct matrix matrix; };
enum { MAXIMUM_GLOW_MARKERS = 5 };
struct glow_particle { short parent_marker_index; real initial_angle, distance_to_object, t; real_point3d position; };
struct glow_datum { short number_of_markers; struct object_marker markers[MAXIMUM_GLOW_MARKERS];
	short marker_order[MAXIMUM_GLOW_MARKERS]; real total_time; real marker_time_index[MAXIMUM_GLOW_MARKERS]; };
static void cross_product3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *r)
{ real_vector3d o = {a->j*b->k - a->k*b->j, a->k*b->i - a->i*b->k, a->i*b->j - a->j*b->i}; *r = o; }
PRODUCTION
static struct glow_datum glow;
static void make(short count, real const *x)
{
	short i;
	memset(&glow, 0, sizeof(glow));
	glow.number_of_markers = count;
	for (i = 0; i < count; i++)
	{
		glow.markers[i].matrix.forward.i = 1.f;
		glow.markers[i].matrix.up.k = 1.f;
		glow.markers[i].matrix.position.x = x[i];
		glow.marker_order[i] = i;
		glow.marker_time_index[i] = x[i] - x[0];
	}
	glow.total_time = x[count - 1] - x[0];
}
/* the game's spline through the points the engine picks for a time, for markers apart */
static real spline(real t)
{
	real const *x = glow.marker_time_index;
	short count = glow.number_of_markers, pair = 0, first;
	real k[4], v[4];
	short i;
	while (pair < count - 2 && x[pair + 1] <= t && !(count > 3 && x[pair + 1] == t)) pair++;
	if (count == 2)
	{
		k[0] = x[0]; k[3] = x[1];
		k[1] = (k[3] - k[0]) * 0.25f + k[0]; k[2] = (k[3] - k[0]) * 0.75f + k[0];
		v[0] = glow.markers[0].matrix.position.x; v[3] = glow.markers[1].matrix.position.x;
		v[1] = (v[3] - v[0]) * 0.25f + v[0]; v[2] = (v[3] - v[0]) * 0.75f + v[0];
	}
	else if (count == 3)
	{
		short middle = pair ? 2 : 1, between = pair ? 1 : 2;
		k[0] = x[0]; k[3] = x[2]; k[middle] = x[1];
		v[0] = glow.markers[0].matrix.position.x; v[3] = glow.markers[2].matrix.position.x;
		v[middle] = glow.markers[1].matrix.position.x;
		k[between] = (k[between + 1] - k[between - 1]) * 0.5f + k[between - 1];
		v[between] = (v[between + 1] - v[between - 1]) * 0.5f + v[between - 1];
	}
	else
	{
		first = count == 4 || pair < 2 ? 0 : 1;
		for (i = 0; i < 4; i++) { k[i] = x[first + i]; v[i] = glow.markers[first + i].matrix.position.x; }
	}
	return nonuniform_cubic_spline(v[0], v[1], v[2], v[3], k[0], k[1], k[2], k[3], t);
}
static real place(real t)
{
	struct glow_particle particle = {0};
	particle.t = t;
	get_particle_world_position(&glow, &particle, 0.f);
	EXPECT(isfinite(particle.position.x) && isfinite(particle.position.y) && isfinite(particle.position.z));
	EXPECT(particle.parent_marker_index >= 0 && particle.parent_marker_index < glow.number_of_markers);
	return particle.position.x;
}
int main(void)
{
	static real const apart[5] = {10.f, 11.f, 13.f, 14.f, 16.f};
	static real const together[5] = {10.f, 10.f, 10.f, 10.f, 10.f};
	static real const touching[5] = {10.f, 11.f, 11.f, 14.f, 16.f};
	short count;
	for (count = 2; count <= 5; count++)
	{
		int step;
		make(count, apart);
		EXPECT(fabs(place(0.f) - 10.f) < 1e-3f);
		/* the middle is still the spline's */
		for (step = 0; step < 4096; step++)
		{
			real t = glow.total_time * step / 4096.f;
			EXPECT(place(t) == spline(t));
		}
		/* the whole length, where glow_time_wrap_up leaves a time a rounding below 0 */
		EXPECT(glow_time_wrap_up(-1e-9f, glow.total_time) == glow.total_time);
		EXPECT(fabs(place(glow_time_wrap_up(-1e-9f, glow.total_time)) - apart[count - 1]) < 1e-3f);
		/* a trailing particle's upper bound past the end */
		EXPECT(fabs(place(glow.total_time * 1.5f) - apart[count - 1]) < 1e-3f);
		make(count, together);
		EXPECT(place(0.f) == 10.f);
		make(count, touching);
		for (step = 0; step <= 64; step++) place(glow.total_time * step / 64.f);
	}
	/* fewer than two markers: no pair, and nothing read before the table */
	for (count = 0; count < 2; count++)
	{
		struct glow_particle particle = {0};
		glow.number_of_markers = count;
		particle.t = 0.25f;
		EXPECT(glow_particle_marker_pair(&glow, &particle) == 0 && particle.t == 0.25f);
	}
	puts("ok");
	return 0;
}
"""


def test_a_glow_particle_always_has_a_place():
    run_probe(GLOW_PROBE.replace("PRODUCTION", functions(
        GLOW, "nonuniform_cubic_spline", "nonuniform_cubic_spline_vector3d", "glow_particle_marker_pair",
        "get_particle_world_position", "glow_time_wrap_up")))


ACTORS = "source/ai/actors.c"
PERCEPTION = "source/ai/actor_perception.c"

SWARM = r"""
#define FLT_MAX 3.402823466e+38F
enum { UNITS = 6, MAXIMUM_NUMBER_OF_UNITS_PER_SWARM = 16, MAXIMUM_NUMBER_OF_ACTIVE_SWARMS = 32,
	_error_silent = 0, _swarm_component_attached_to_unit_bit = 1 };
struct unit_datum { struct { long swarm_actor_index, swarm_next_unit_index, swarm_prev_unit_index; } unit; };
struct actor_position_data { real_point3d body_position; long unit; };
struct actor_datum { struct { boolean swarm; long swarm_cache_index, swarm_unit_index; short swarm_unit_count; boolean erase_next_tick; } meta;
	struct { struct actor_position_data position; } input; };
struct swarm_datum { long actor_index; short unit_count; long unit_indices[16], component_indices[16]; };
struct swarm_component_datum { unsigned flags; real_point3d position; };
static struct unit_datum units[UNITS];
static struct actor_datum actor_;
static struct swarm_datum swarm_;
static struct swarm_component_datum components[UNITS];
static int swarm_data, swarm_component_data, free_components, next_component;
static int MAXIMUM_SWARM_COMPONENTS;
static struct unit_datum *unit_get(long i) { check(i >= 0 && i < UNITS, "a unit", (int)i); return &units[i]; }
static struct actor_datum *actor_get(long i) { (void)i; return &actor_; }
static struct swarm_datum *swarm_get(long i) { check(i == 0, "a swarm", (int)i); return &swarm_; }
static struct swarm_component_datum *swarm_component_get(long i) { return &components[i]; }
static long datum_new_(int *data)
{ if (data == &swarm_data) return 0; return free_components > 0 ? (free_components--, next_component++) : NONE; }
#define datum_new(data) datum_new_(&data)
static void datum_delete_(int *data, long i) { (void)data; (void)i; }
#define datum_delete(data, i) datum_delete_(&data, i)
static void error(int p, char const *f, ...) { (void)p; (void)f; }
static void object_set_automatic_deactivation(long i, boolean b) { (void)i; (void)b; }
static void unit_set_actively_controlled(long i, boolean b) { (void)i; (void)b; }
static void object_mark_function(long i) { (void)i; }
static void object_get_origin(long i, real_point3d *p) { p->x = (real)i; p->y = p->z = 0.f; }
static real distance_squared3d(real_point3d const *a, real_point3d const *b)
{ return (a->x-b->x)*(a->x-b->x) + (a->y-b->y)*(a->y-b->y) + (a->z-b->z)*(a->z-b->z); }
static void actor_input_sample_position(long a, long u, struct actor_position_data *p)
{ (void)a; (void)unit_get(u); p->unit = u; }
static void actor_swarm_component_setup(long s, long unit_index, long component_index)
{
	(void)s;
	object_get_origin(unit_index, &components[component_index].position);
	swarm_.unit_indices[swarm_.unit_count] = unit_index;
	swarm_.component_indices[swarm_.unit_count++] = component_index;
}
PRODUCTION
static void make(int components_left)
{
	long i;
	memset(&swarm_, 0, sizeof(swarm_));
	for (i = 0; i < UNITS; i++)
	{
		units[i].unit.swarm_actor_index = 0;
		units[i].unit.swarm_next_unit_index = i + 1 < UNITS ? i + 1 : NONE;
		units[i].unit.swarm_prev_unit_index = i - 1;
	}
	actor_.meta.swarm = TRUE;
	actor_.meta.swarm_cache_index = NONE;
	actor_.meta.swarm_unit_index = 0;
	actor_.meta.swarm_unit_count = UNITS;
	actor_.meta.erase_next_tick = FALSE;
	next_component = 0;
	free_components = components_left;
	actor_swarm_cache_new(0);
	EXPECT(swarm_.unit_count == (components_left < UNITS ? components_left : UNITS));
}
int main(void)
{
	int left, first;
	for (left = 0; left <= UNITS; left++) for (first = 0; first < UNITS; first++)
	{
		int i;
		make(left);
		/* becoming active without a component never halted (the swarm may sleep again and get some
		the next time), so it does not mark the swarm */
		EXPECT(!actor_.meta.erase_next_tick && actor_.meta.swarm_cache_index == 0);
		for (i = 0; i < UNITS; i++)
		{
			long dying = (first + i) % UNITS, seen;
			real_point3d point = {5.f, 0.f, 0.f};
			struct actor_position_data position = {{0}};
			actor_perception_find_sense_position(0, &point, 0, &position);
			/* where the game halted, one with units but no component is marked for erasing */
			EXPECT(actor_.meta.erase_next_tick == (swarm_.unit_count == 0));
			EXPECT(units[position.unit].unit.swarm_actor_index == 0);
			seen = actor_perception_unit_from_swarm(0, 0, dying, TRUE, &position);
			EXPECT(units[seen].unit.swarm_actor_index == 0);
			actor_swarm_detach_from_unit(0, dying);
			EXPECT(units[dying].unit.swarm_actor_index == NONE && actor_.meta.swarm_unit_count == UNITS - 1 - i);
			EXPECT(swarm_.unit_count <= actor_.meta.swarm_unit_count);
			/* a swarm with a component for every unit dies out as it did */
			if (left == UNITS) EXPECT(!actor_.meta.erase_next_tick);
		}
		EXPECT(actor_.meta.swarm_unit_index == NONE && swarm_.unit_count == 0);
	}
	puts("ok");
	return 0;
}
"""


def test_a_swarm_with_too_few_components_senses_and_dies():
    run_probe(SWARM.replace("PRODUCTION", functions(ACTORS, "actor_swarm_detach_from_unit", "actor_swarm_cache_new")
                            + "\n" + functions(PERCEPTION, "actor_perception_swarm_first_unit",
                                               "actor_perception_find_sense_position",
                                               "actor_perception_unit_from_swarm")))


CONTROL = "source/game/player_control.c"

LOOK = r"""
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block) + (index))
struct player_control
{
	long unit_index;
	real_euler_angles2d desired_angles;
	short desired_weapon_index, desired_grenade_index, zoom_level;
	boolean use_autolevel;
	long target_object_index;
	real pitch_minimum, pitch_maximum;
	unsigned long inhibited_button_bit_vector, reset_button_when_released_bit_vector;
};
struct unit_datum
{
	struct { real_vector3d up, translational_velocity; } object;
	struct { real_vector3d desired_facing_vector;
		short desired_weapon_index, desired_grenade_index, desired_zoom_level; } unit;
};
struct game_globals_player_control { real look_autolevel_scale; };
struct game_globals { struct game_globals_player_control player_control; };
struct unit_camera { real pitch_minimum, pitch_maximum, pitch_autolevel; };
struct player_control_unit_camera_info { long unit_index; short seat_index; struct unit_camera *camera; };
static struct player_control controls[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static struct unit_datum the_unit = {{{0.f, 0.f, 1.f}, {0.f, 0.f, 0.f}}, {{0.f, 0.f, 0.f}, 0, 0, 0}};
static struct game_globals globals = {{0.5f}};
static struct unit_camera camera;
static real player_control_angle_step_ticks = 1.f;
static struct player_control *player_control_get(short i) { return &controls[i]; }
static struct unit_datum *unit_get(long i) { (void)i; return &the_unit; }
static struct game_globals *scenario_get_game_globals(void) { return &globals; }
static void player_control_get_unit_camera_info(short i, struct player_control_unit_camera_info *info)
{ (void)i; info->unit_index = 1; info->seat_index = NONE; info->camera = &camera; }
/* on foot: no seat holds the look */
static boolean player_control_seat_yaw_arc(short i, real *marker, real *minimum, real *maximum)
{ (void)i; *marker = *minimum = *maximum = 0.f; return FALSE; }
static boolean halo_stereo_seat_yaw_clamp(short i, real *yaw, real before, real delta, real marker, real minimum, real maximum)
{ (void)i; (void)yaw; (void)before; (void)delta; (void)marker; (void)minimum; (void)maximum; return FALSE; }
static real player_control_yaw_in_seat_arc(real yaw, real marker, real minimum, real maximum)
{ (void)marker; (void)minimum; (void)maximum; return yaw; }
static void vector3d_from_euler_angles2d(real_vector3d *v, real_euler_angles2d const *angles)
{ (void)v; (void)angles; EXPECT(!"a seat's tilt"); }
static real angle_between_vectors3d(real_vector3d const *a, real_vector3d const *b) { (void)a; (void)b; return 0.f; }
static real magnitude3d(real_vector3d const *v) { return (real)sqrt(v->i * v->i + v->j * v->j + v->k * v->k); }
static void interpolate_scalar(real *value, real target, real step)
{ if (*value < target) *value = CEILING(*value + step, target); else *value = MAX(*value - step, target); }
#define arctangent(y, x) ((real)atan2(y, x))
#define square_root(n) ((real)sqrt(n))
PRODUCTION
#define STEEPEST DEGREES_TO_RADIANS(85.5f)
static void open_limits(short i) { controls[i].pitch_minimum = -STEEPEST; controls[i].pitch_maximum = STEEPEST; }
/* the look as set, asked for by drawing code, then turned by the player */
static void use(short i)
{
	real_euler_angles2d const set = controls[i].desired_angles;
	boolean inside = valid_euler_angles2d(&set);
	real_euler_angles2d const *asked = player_control_get_facing_angles(i);
	real_euler_angles2d const seen = *asked;
	EXPECT(valid_euler_angles2d(&seen));
	/* asking does not change the look, and one inside the limits is the look itself */
	EXPECT(!memcmp(&set, &controls[i].desired_angles, sizeof(set)));
	EXPECT(inside == (asked == &controls[i].desired_angles));
	EXPECT(fabs(sin(seen.yaw) - sin(set.yaw)) < 1e-4 && fabs(cos(seen.yaw) - cos(set.yaw)) < 1e-4);
	EXPECT(seen.pitch == PIN(set.pitch, -STEEPEST, STEEPEST));
	open_limits(i);
	player_control_modify_desired_angles(i, 0.f, 0.f);
	/* the turn starts from the look that was seen: with no turn, it is the same */
	EXPECT(!memcmp(&seen, &controls[i].desired_angles, sizeof(seen)));
	player_control_modify_desired_angles(i, 0.25f, -0.125f);
	EXPECT(valid_euler_angles2d(&controls[i].desired_angles));
	EXPECT(controls[i].desired_angles.pitch == PIN(seen.pitch + -0.125f, -STEEPEST, STEEPEST));
}
static void both(real yaw, real pitch)
{
	real_vector3d v = {(real)cos(yaw) * (real)cos(pitch), (real)sin(yaw) * (real)cos(pitch), (real)sin(pitch)};
	player_control_set_facing(0, &v);
	use(0);
	the_unit.unit.desired_facing_vector = v;
	player_control_new_unit(0, 1);
	use(0);
}
int main(int argc, char **argv)
{
	int step;
	if (argc > 1)
	{
		/* a look that is not a number still halts, in both places */
		controls[0].desired_angles.pitch = argv[1][0] == 'p' ? (real)NAN : 0.f;
		controls[0].desired_angles.yaw = argv[1][0] == 'y' ? (real)NAN : 0.f;
		if (argv[1][1] == 'g') (void)player_control_get_facing_angles(0);
		else player_control_modify_desired_angles(0, 0.f, 0.f);
		puts("not halted");
		return 0;
	}
	/* straight up and straight down, as a flag may face */
	both(-1.570796251296997f, 1.570796251296997f);
	both(3.141592502593994f, -1.570796251296997f);
	for (step = -720; step <= 720; step++)
	{
		real yaw = step * _pi / 720.f;
		both(yaw, 0.f);
		both(yaw, step * _pi / 1440.f);
		/* the player's own steepest look, turned into a vector and back */
		both(yaw, STEEPEST);
		both(yaw, -STEEPEST);
		/* a recording's look is stored as it is */
		controls[1].desired_angles.yaw = step * 0.1f;
		controls[1].desired_angles.pitch = step * 0.01f;
		use(1);
	}
	/* two players' looks do not share the pinned copy */
	controls[2].desired_angles.pitch = 2.f; controls[3].desired_angles.pitch = -2.f;
	EXPECT(player_control_get_facing_angles(2)->pitch == STEEPEST && player_control_get_facing_angles(3)->pitch == -STEEPEST &&
		player_control_get_facing_angles(2) != player_control_get_facing_angles(3));
	puts("ok");
	return 0;
}
"""


def test_a_look_outside_the_limits_is_pinned_where_it_is_used():
    macros = "\n".join(probe_source.macro(CONTROL, name) for name in ("MAXIMUM_LOOK_PITCH", "valid_euler_angles2d"))
    body = "\n".join([macros, probe_source.function("source/math/real_math.c", "euler_angles2d_from_vector3d"),
                      functions(CONTROL, "player_control_pin_look", "player_control_set_facing", "player_control_new_unit",
                                "player_control_get_facing_angles", "player_control_modify_desired_angles")])
    code = LOOK.replace("PRODUCTION", body)
    run_probe(code)
    for bad in ("pg", "pm", "yg", "ym"):
        run_probe(code, bad, halts=True)
