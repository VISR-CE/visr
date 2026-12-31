"""A looping sound that was stopped must give its record back.

Bug class: a record freed on only one of the paths that end its use. A script's looping sound that was stopped before
its first update, or stopped while nobody could hear it, kept its record until the map ended. Enough of them left no
room for a new looping sound. One still being heard gets its stop refresh first, as before, and a loop that belongs to
an object's attachment is never freed here.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/sound/game_sound.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real scale; } real_matrix4x3;
struct location { short cluster_index; };
struct sound_environment_definition { int unused; };
enum { _game_looping_sound_inactive, _game_looping_sound_active, _game_looping_sound_deactivating };
enum { _game_looping_sound_unattached_bit, _game_looping_sound_unattached_stop_bit,
	_game_looping_sound_unattached_stop_fixed_fadeout_bit, _game_looping_sound_alternate_bit };
enum { _looping_sound_refresh_start, _looping_sound_refresh_loop, _looping_sound_refresh_stop };
enum { _looping_sound_fake_impulse_sound_bit, _object_connected_to_map_bit };
enum { _sound_spatialization_mode_none, _sound_spatialization_mode_absolute };
struct sound_source { short spatialization_mode; real scale, gain; struct { real_point3d position; real_vector3d forward, translational_velocity; struct location game_location; } location; };
struct looping_sound_definition { unsigned long flags; long runtime_scripting_sound_index; };
struct game_looping_sound_datum { short state; unsigned long flags; real scale; long definition_index, object_index, last_audible_frame_index;
	short function_index, node_index; real_point3d position; real_vector3d forward; };
struct object_datum { struct { unsigned long flags; } object; };
static struct { long update_index, music_looping_sound_index; } globals_storage = { 5, NONE }, *game_sound_globals = &globals_storage;
static struct looping_sound_definition the_definition = { 0, NONE };
static struct game_looping_sound_datum record;
static struct object_datum the_object;
static boolean alive, hearable;
static int stop_refreshes;
static real_matrix4x3 matrix;
static void *game_looping_sound_data;
static long data_next_index(void *data, long index) { (void)data; return index == NONE && alive ? 0 : NONE; }
static struct game_looping_sound_datum *game_looping_sound_get(long index)
{ if (index != 0 || !alive) { puts("halt: record is gone"); exit(3); } return &record; }
static struct looping_sound_definition *looping_sound_definition_get(long index) { (void)index; return &the_definition; }
static void game_looping_sound_delete(long index) { (void)game_looping_sound_get(index); alive = FALSE; }
static struct object_datum *object_get(long index) { (void)index; return &the_object; }
static void *object_try_and_get(long index) { (void)index; return &the_object; }
static void object_get_location(long index, struct location *location) { (void)index; location->cluster_index = 0; }
static boolean location_potentially_audible(struct location *location) { (void)location; return hearable; }
static boolean object_get_function_value(long object, short function, real *value) { (void)object; (void)function; *value = 0.f; return FALSE; }
static real_matrix4x3 *object_get_node_matrix(long object, short node) { (void)object; (void)node; return &matrix; }
static void matrix4x3_transform_point(void const *m, real_point3d const *in, real_point3d *out) { (void)m; *out = *in; }
static void matrix4x3_transform_normal(void const *m, real_vector3d const *in, real_vector3d *out) { (void)m; *out = *in; }
static void object_get_velocities(long index, real_vector3d *a, real_vector3d *b) { (void)index; memset(a, 0, sizeof(*a)); memset(b, 0, sizeof(*b)); }
static boolean sound_refresh_looping(long definition, long index, struct sound_source *source, short state, boolean alternate, real fade)
{ (void)definition; (void)index; (void)source; (void)alternate; (void)fade; if (state == _looping_sound_refresh_stop) { stop_refreshes++; return TRUE; } return FALSE; }
static void scenario_get_sound_environment(long *index, struct sound_environment_definition const **environment, boolean *water)
{ *index = NONE; *environment = NULL; *water = FALSE; }
static void sound_manager_set_sound_environment(struct sound_environment_definition const *environment) { (void)environment; }
static void compute_combined_pas(void) { }
static void unattached_looping_sound_stop(long index) { (void)index; }
static long unattached_looping_sound_start(long definition, long object, real scale) { (void)definition; (void)object; (void)scale; return NONE; }
static void update_potentially_audible_looping_sound(long looping_sound_index, struct location const *location);
PRODUCTION
static void make(long object, boolean unattached)
{
	memset(&record, 0, sizeof(record));
	record.object_index = object;
	record.last_audible_frame_index = NONE;
	record.flags = unattached ? 1 << _game_looping_sound_unattached_bit : 0;
	alive = TRUE; hearable = TRUE; stop_refreshes = 0;
	the_object.object.flags = 1 << _object_connected_to_map_bit;
}
static void stop(void) { record.flags |= 1 << _game_looping_sound_unattached_stop_bit; }
#define CHECK(value) do { if (!(value)) { puts("failed: " #value); return 1; } } while (0)
int main(void)
{
	/* started and stopped before its first update, with and without an object */
	make(NONE, TRUE); stop(); game_sound_update(0.f); CHECK(!alive);
	make(1, TRUE); stop(); game_sound_update(0.f); CHECK(!alive);
	/* played, went out of hearing, then stopped there; and stopped on an object that left the map */
	make(1, TRUE); game_sound_update(0.f); hearable = FALSE; game_sound_update(0.f); CHECK(alive);
	stop(); game_sound_update(0.f); CHECK(!alive && stop_refreshes == 0);
	make(1, TRUE); game_sound_update(0.f); the_object.object.flags = 0; stop(); game_sound_update(0.f); CHECK(!alive);
	/* stopped while heard: it gets its stop refresh, as before */
	make(1, TRUE); game_sound_update(0.f); game_sound_update(0.f); CHECK(alive);
	stop(); game_sound_update(0.f); CHECK(!alive && stop_refreshes == 1);
	/* an attachment's loop stays, silent or out of hearing */
	make(1, FALSE); game_sound_update(0.f); hearable = FALSE; game_sound_update(0.f); CHECK(alive);
	puts("ok");
	return 0;
}
"""


def test_a_stopped_loop_gives_its_record_back():
    body = "\n".join(probe_source.function(SOURCE, name) for name in ("update_potentially_audible_looping_sound", "game_sound_update"))
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout
