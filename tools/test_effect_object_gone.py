"""An effect whose object was deleted must not reach a checked object lookup.

Bug class: a datum keeps the handle of an object after the object's real
deletion at the end of `objects_update`, and code that runs before the datum's
own update drops it passes the handle to a lookup that halts on a stale handle
(`object_get`, `object_get_node_matrix`). `dangerous_effects_near_player`, asked
between ticks by `game_safe_to_save`, was one: an attached effect outlives its
object until the next `effects_update`.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define FLAG(bit) (1<<(bit))
#define TEST_FLAG(flags, bit) (((flags)&FLAG(bit))!=0)
typedef unsigned char boolean;
typedef struct { float x, y, z; } real_point3d;
typedef struct { float scale; real_point3d forward, left, up, position; } real_matrix4x3;
enum { _effect_stopped_bit, _effect_location_first_person_bit = 15, _effect_camera_mode_independent_of_camera_mode = 0 };
struct effect_datum { struct { short flags; } header; long definition_index, object_index; short local_player_index;
	long location_datum_indices[1]; };
struct effect_definition { float runtime_danger_radius; };
struct effect_location_datum { short node_designator; real_matrix4x3 matrix; };
struct player_datum { long unit_index; };
struct object_datum { struct { real_point3d bounding_sphere_center; float bounding_sphere_radius; } object; };
struct data_iterator { int at; };
static void *effect_data, *player_data;
/* one effect, attached at node 0 of object 7; only object 1 (the player's unit) is alive */
static struct effect_datum the_effect = { { 0 }, 0, 7, 0, { 0 } };
static struct effect_definition the_definition = { 2.0f };
static struct effect_location_datum the_location = { 0, { 1.0f } };
static struct player_datum the_player = { 1 };
static struct object_datum the_unit;
static real_matrix4x3 the_node;
static long alive_object = 1;
static long data_next_index(void *data, long index) { (void)data; return index == NONE ? 0 : NONE; }
static struct effect_datum *effect_get(long index) { (void)index; return &the_effect; }
static struct effect_definition *effect_definition_get(long index) { (void)index; return &the_definition; }
static void data_iterator_new(struct data_iterator *iterator, void *data) { (void)data; iterator->at = 0; }
static void *data_iterator_next(struct data_iterator *iterator) { return iterator->at++ ? NULL : &the_player; }
static struct object_datum *object_try_and_get(long index) { return index == 1 || index == alive_object ? &the_unit : NULL; }
static struct object_datum *object_get(long index)
{
	if (!object_try_and_get(index)) { puts("halt: object_get of a deleted object"); exit(3); }
	return &the_unit;
}
static real_matrix4x3 *object_get_node_matrix(long index, short node) { (void)node; object_get(index); return &the_node; }
static real_matrix4x3 *first_person_weapon_get_node_matrix(short player, short node) { (void)player; (void)node; return &the_node; }
static struct effect_location_datum *effect_location_get_next_instance(struct effect_datum *effect, long *index, int mode)
{
	(void)effect; (void)mode;
	if (*index == NONE) return NULL;
	*index = NONE;
	return &the_location;
}
static void matrix4x3_transform_point(real_matrix4x3 *matrix, real_point3d *point, real_point3d *result) { (void)matrix; *result = *point; }
static boolean point_in_sphere(real_point3d *center, real_point3d *point, float radius) { (void)center; (void)point; (void)radius; return TRUE; }
PRODUCTION
int main(void)
{
	/* the effect's object is alive: the effect is near the player */
	alive_object = 7;
	if (!dangerous_effects_near_player()) { puts("live effect missed"); return 1; }
	/* the object was deleted this tick and the effect is not yet updated: no halt, and no danger from it */
	alive_object = 1;
	if (dangerous_effects_near_player()) { puts("effect of a deleted object counted"); return 1; }
	/* an effect on no object is placed by its own matrix */
	the_effect.object_index = NONE;
	the_location.node_designator = NONE;
	if (!dangerous_effects_near_player()) { puts("free effect missed"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_effect_of_a_deleted_object_is_skipped():
    body = probe_source.function(ROOT / "source/effects/effects.c", "dangerous_effects_near_player")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout
