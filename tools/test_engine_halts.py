"""Data the game can hold must not trip its own assertions (shipped builds halt on a failed one).

Each probe compiles the game's own functions with assertions that end the program:

- a sound a script plays on a dead unit, which does not speak it.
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
