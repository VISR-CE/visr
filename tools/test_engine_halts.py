"""Data the game can hold must not trip its own assertions (shipped builds halt on a failed one).

Each probe compiles the game's own functions with assertions that end the program:

- a sound a script plays on a dead unit, which does not speak it;
- a glow whose markers are in one place, and a particle's time at the end of its glow.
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


def run_probe(code: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(COMMON + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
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
