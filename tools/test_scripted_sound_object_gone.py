"""A scripted sound on an object that was deleted must not reach a checked object lookup.

Bug class: a script holds an object's handle past the object's deletion and
gives it to a function that looks the object up with a lookup that halts on a
stale handle. `scripted_sound_new` (`sound_impulse_start`) and
`game_looping_sound_new` (`sound_looping_start`) both asked the object for a
marker first. A sound on an object that is gone is not played.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source/sound/game_sound.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TICKS_PER_SECOND 30
#define PIN(value, low, high) ((value)<(low) ? (low) : (value)>(high) ? (high) : (value))
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
struct object_marker { short node_index; real_matrix4x3 node_matrix; };
struct sound_definition { long scripting_sound_index, scripting_time; short longest_permutation_length; };
struct game_looping_sound_datum { long object_index, definition_index; short state, flags, function_index, node_index;
	long last_audible_frame_index; real_point3d position; real_vector3d forward; };
enum { _coop_sound_impulse, _game_looping_sound_inactive };
static struct sound_definition the_definition;
static struct game_looping_sound_datum the_looping_sound;
static void *game_looping_sound_data;
static real_point3d origin, *global_origin3d = &origin;
static real_vector3d ahead, *global_forward3d = &ahead;
static int sounds_started, looping_sounds_made;
/* only object 1 is alive; any other handle is a deleted object's */
static void *object_try_and_get(long index) { return index == 1 ? &origin : NULL; }
static boolean object_get_marker_by_name(long index, char const *name, struct object_marker *marker, short count)
{
	(void)name; (void)marker; (void)count;
	if (!object_try_and_get(index)) { puts("halt: object_get of a deleted object"); exit(3); }
	return TRUE;
}
static void network_coop_note_sound(int kind, long definition, long object, real scale) { (void)kind; (void)definition; (void)object; (void)scale; }
static struct sound_definition *sound_definition_get(long index) { (void)index; return &the_definition; }
static void sound_stop_impulse(long index) { (void)index; }
static long game_time_get(void) { return 100; }
static long object_impulse_sound_new(long object, long definition, short node, real_point3d *position, real_vector3d *forward, real scale)
{
	(void)definition; (void)node; (void)position; (void)forward; (void)scale;
	if (!object_try_and_get(object)) { puts("halt: sound made on a deleted object"); exit(3); }
	return ++sounds_started;
}
static boolean input_replay_sim_isolated(void) { return TRUE; }
static void object_type_notify_impulse_sound(long object, long definition, long sound)
{
	(void)definition; (void)sound;
	if (!object_try_and_get(object)) { puts("halt: deleted object told of its sound"); exit(3); }
}
static long unspatialized_impulse_sound_new(long definition, real scale) { (void)definition; (void)scale; return ++sounds_started; }
static long datum_new(void *data) { (void)data; return ++looping_sounds_made; }
static struct game_looping_sound_datum *game_looping_sound_get(long index) { (void)index; return &the_looping_sound; }
PRODUCTION
int main(void)
{
	/* a live object and no object play as before */
	scripted_sound_new(5, 1, 1.0f);
	scripted_sound_new(5, NONE, 1.0f);
	if (sounds_started != 2) { puts("live sounds not started"); return 1; }
	if (game_looping_sound_new(1, 5, "", NONE) == NONE || game_looping_sound_new(NONE, 5, "", NONE) == NONE)
	{
		puts("live looping sounds not made");
		return 1;
	}
	/* the object is gone: nothing is played and nothing halts, and the script's timing is still set */
	the_definition.scripting_time = 0;
	scripted_sound_new(5, 7, 1.0f);
	if (sounds_started != 2 || the_definition.scripting_sound_index != NONE) { puts("sound played on a deleted object"); return 1; }
	if (the_definition.scripting_time != 100) { puts("script timing not set"); return 1; }
	if (game_looping_sound_new(7, 5, "", NONE) != NONE) { puts("looping sound made on a deleted object"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_sound_on_a_deleted_object_is_not_played():
    body = probe_source.function(SOURCE, "game_looping_sound_new") + "\n" + probe_source.function(SOURCE, "scripted_sound_new")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout
