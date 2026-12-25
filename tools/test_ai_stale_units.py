"""An index the AI keeps must not outlive what it names (shipped builds halt on a stale one).

Each probe compiles the game's own functions with getters that end the program on an index that names nothing:

- the unit a player last aimed at, read when a friend hears a shot from the vehicle the player rides;
- a unit several conversations address, deleted while they run.

A map's data is covered too, where a path reads it:

- a collision edge with no surface on one side (an open edge), whose surface index names no pathfinding surface;
- a bsp with fewer pathfinding surfaces than surfaces, where a line starts outside its surface;
- an edge whose next edge around a vertex does not touch that vertex.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from probekit import cc
from probekit import source as probe_source

COMMON = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
"""


def run_probe(code: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(COMMON + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


def functions(path: str, *names: str) -> str:
    return "\n".join(probe_source.function(path, name) for name in names)


STIMULUS = "source/ai/actor_stimulus.c"

HEARD_SHOOTING = r"""
enum { UNITS = 4, PLAYER_UNIT = 0, ENEMY_UNIT = 1, FRIEND_UNIT = 2, DELETED_UNIT = 3,
	_actor_combat_status_certain = 6, _direction_specification_prop = 1,
	_secondary_look_shooting_prop = 3, _secondary_look_priority_default = 1 };
struct unit_datum { struct { word owner_team_index; } object; struct { long player_index, actor_index; } unit; };
struct player_datum { long aim_assist_unit_index, aim_assist_timestamp; };
struct prop_datum { boolean enemy; long unit_index; };
struct actor_datum { struct { short team_index; } meta; struct { short combat_status; } state; };
struct direction_specification { short type; long prop_index; };
static struct unit_datum units[UNITS];
static boolean unit_exists[UNITS];
static struct player_datum player_;
static struct prop_datum prop_;
static struct actor_datum actor_;
static long now, orphan_unit_index, orphans, looks;
/* fake: the object table, where a deleted unit's index names nothing */
static struct unit_datum *unit_try_and_get(long i) { return i >= 0 && i < UNITS && unit_exists[i] ? &units[i] : NULL; }
static struct unit_datum *unit_get(long i)
{ struct unit_datum *unit = unit_try_and_get(i); check(unit != NULL, "a unit", (int)i); return unit; }
static struct player_datum *player_get(long i) { check(i == 0, "a player", (int)i); return &player_; }
static struct prop_datum *prop_get(long i) { check(i == 0, "a prop", (int)i); return &prop_; }
static struct actor_datum *actor_get(long i) { check(i == 0, "an actor", (int)i); return &actor_; }
static long game_time_get(void) { return now; }
static boolean game_team_is_enemy(word a, word b) { return a != b; }
static void actor_stimulus_enter_combat_perceived_enemy(long a, long p) { (void)a; (void)p; }
static void actor_stimulus_enter_combat_friend_in_combat(long a, long p) { (void)a; (void)p; }
static void actor_derive_target_information(long a, long o) { (void)a; (void)o; }
static void actor_perception_create_orphan_from_friend(long a, long unit_index, long x, long y)
{ (void)a; (void)x; (void)y; (void)unit_get(unit_index); orphan_unit_index = unit_index; orphans++; }
static void actor_look_secondary(long a, short type, short priority, struct direction_specification *direction)
{ (void)a; (void)priority; EXPECT(type == _secondary_look_shooting_prop && direction->prop_index == 0); looks++; }
PRODUCTION
static long hear(long aimed_at, long age)
{
	long before = orphans;
	now = 1000;
	player_.aim_assist_unit_index = aimed_at;
	player_.aim_assist_timestamp = now - age;
	looks = 0;
	actor_stimulus_heard_shooting(0, 0);
	EXPECT(looks == 1);
	return orphans - before;
}
int main(void)
{
	long i;
	for (i = 0; i < UNITS; i++) { unit_exists[i] = i != DELETED_UNIT; units[i].unit.player_index = units[i].unit.actor_index = NONE; }
	units[PLAYER_UNIT].unit.player_index = 0;
	units[ENEMY_UNIT].object.owner_team_index = 1;
	prop_.unit_index = PLAYER_UNIT;
	/* as before: a friend learns of the enemy the player aimed at within three seconds, and of nothing else */
	EXPECT(hear(ENEMY_UNIT, 90) == 1 && orphan_unit_index == ENEMY_UNIT);
	EXPECT(hear(ENEMY_UNIT, 91) == 0);
	EXPECT(hear(FRIEND_UNIT, 0) == 0);
	EXPECT(hear(NONE, 0) == 0);
	/* the unit the player aimed at is gone (nothing clears the player's index): the shot is heard all the same */
	EXPECT(hear(DELETED_UNIT, 0) == 0);
	EXPECT(hear(DELETED_UNIT, 91) == 0);
	puts("ok");
	return 0;
}
"""


def test_a_shot_is_heard_after_the_unit_the_player_aimed_at_is_deleted():
    run_probe(HEARD_SHOOTING.replace("PRODUCTION", functions(STIMULUS, "actor_stimulus_heard_shooting")))


COMMUNICATION = "source/ai/ai_communication.c"

CONVERSATIONS = r"""
enum { CONVERSATIONS = 3, PARTICIPANTS = 2, UNIT = 7, OTHER_UNIT = 8, _ai_conversation_stop_if_anyone_dies_bit = 0,
	_actor_action_converse = 5 };
struct ai_conversation { char name[32]; unsigned flags; };
struct conversation_datum { short scenario_conversation_index; long line_unit_index, line_address_unit_index,
	triggering_player_unit_index; boolean line_advance; unsigned participant_bitmask; long actor_indices[PARTICIPANTS]; };
struct actor_datum { struct { long unit_index; } meta;
	struct { short action; struct { struct { long run_to_unit_index; } converse; } action_data; } state;
	struct { long conversation_attention_unit_index; } external_orders; };
struct data_iterator { long next, datum_index; };
static struct ai_conversation definitions[CONVERSATIONS];
static struct conversation_datum conversations[CONVERSATIONS];
static boolean running[CONVERSATIONS];
static struct actor_datum actors[CONVERSATIONS];
static int conversation_data;
static boolean ai_print_conversations = FALSE;
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&definitions[index])
#define global_scenario_get() 0
static void data_iterator_new(struct data_iterator *iterator, int data) { (void)data; iterator->next = 0; }
static void *data_iterator_next(struct data_iterator *iterator)
{
	while (iterator->next < CONVERSATIONS)
	{
		iterator->datum_index = iterator->next++;
		if (running[iterator->datum_index]) return &conversations[iterator->datum_index];
	}
	return NULL;
}
static long ai_conversation_participant_count(struct ai_conversation *definition) { (void)definition; return PARTICIPANTS; }
static struct actor_datum *actor_get(long i) { check(i >= 0 && i < CONVERSATIONS, "an actor", (int)i); return &actors[i]; }
static void console_printf(boolean clear, char const *format, ...) { (void)clear; (void)format; }
static void ai_conversation_finish(long i, boolean unable_to_begin, boolean success)
{ EXPECT(running[i] && !unable_to_begin && !success); running[i] = FALSE; }
PRODUCTION
static void make(unsigned flags_of_second)
{
	long i;
	memset(actors, 0, sizeof(actors));
	for (i = 0; i < CONVERSATIONS; i++)
	{
		definitions[i].flags = i == 1 ? flags_of_second : 0;
		running[i] = TRUE;
		conversations[i].scenario_conversation_index = (short)i;
		conversations[i].line_unit_index = OTHER_UNIT;
		conversations[i].line_address_unit_index = conversations[i].triggering_player_unit_index = UNIT;
		conversations[i].participant_bitmask = 1;
		conversations[i].actor_indices[0] = i;
		conversations[i].actor_indices[1] = NONE;
		actors[i].meta.unit_index = OTHER_UNIT;
		actors[i].external_orders.conversation_attention_unit_index = UNIT;
	}
}
/* what the update would hand to the actors that listen: the unit a running conversation still addresses */
static boolean addressed(long i)
{ return running[i] && (conversations[i].line_address_unit_index == UNIT || conversations[i].triggering_player_unit_index == UNIT); }
int main(void)
{
	long i;
	/* as before: a death without the flag takes the unit out of every conversation and ends none */
	make(0);
	ai_conversation_unit_died(UNIT, FALSE);
	for (i = 0; i < CONVERSATIONS; i++) EXPECT(running[i] && !addressed(i));
	/* as before: a death ends the first conversation that stops when anyone dies, and looks no further */
	make(FLAG(_ai_conversation_stop_if_anyone_dies_bit));
	ai_conversation_unit_died(UNIT, FALSE);
	EXPECT(running[0] && !addressed(0) && !running[1] && running[2] && addressed(2));
	/* the unit is deleted: no conversation that goes on may still address it, nor an actor look at it */
	make(0);
	ai_conversation_unit_died(UNIT, TRUE);
	for (i = 0; i < CONVERSATIONS; i++)
	{
		EXPECT(!addressed(i));
		EXPECT(actors[i].external_orders.conversation_attention_unit_index == NONE);
	}
	/* as before: the first that named it ends, and one that never named it goes on */
	EXPECT(!running[0]);
	make(0);
	conversations[2].line_address_unit_index = conversations[2].triggering_player_unit_index = OTHER_UNIT + 1;
	ai_conversation_unit_died(UNIT, TRUE);
	EXPECT(!running[0] && !running[1] && running[2]);
	puts("ok");
	return 0;
}
"""


def test_a_deleted_unit_leaves_every_conversation_that_addresses_it():
    run_probe(CONVERSATIONS.replace("PRODUCTION", functions(COMMUNICATION, "ai_conversation_unit_died")))


PATH = "source/ai/path.c"
SMOOTHING = "source/ai/path_smoothing.c"
STRUCTURE = "source/ai/path_structure_bsp.c"

# a bsp of two surfaces, each a ring of three edges; edge 0 lies between them and the other edges are open
BSP = r"""
enum { SURFACES = 2, EDGES = 5, VERTICES = 4, MAXIMUM_PATH_EDGES_PER_COLLISION_SURFACE = 64, _error_silent = 0,
	_pathfinding_surface_walkable_bit = 6, _pathfinding_surface_breakable_bit = 7, _collision_surface_breakable_bit = 3 };
#define VALID_INDEX(index, count) (index>=0 && index<count)
#define BIT_VECTOR_TEST_FLAG(bit_vector, bit) (TEST_FLAG((bit_vector)[(bit) >> 5], ((bit) & 31)))
struct tag_block { long count; void *address; };
struct collision_surface { long first_edge_index; byte flags, breakable_surface_index; };
struct collision_edge { long vertex_indices[2], edge_indices[2], surface_indices[2]; };
struct collision_vertex { real_point3d point; };
struct collision_bsp { struct tag_block surfaces, edges, vertices; };
struct structure_bsp { struct tag_block collision_bsp, pathfinding_surfaces; };
struct path_edge { long adjacent_surface_index; byte adjacent_pathfinding_surface; byte pad05[3];
	real_point3d base_point; real_vector3d edge_vector; };
static struct collision_surface surfaces[SURFACES] = {{0, 0, 0}, {3, 0, 0}};
static struct collision_edge edges[EDGES] = {
	{{0, 1}, {1, 3}, {0, 1}}, {{1, 2}, {2, 0}, {0, NONE}}, {{2, 0}, {0, 0}, {0, NONE}},
	{{1, 3}, {4, 0}, {1, NONE}}, {{3, 0}, {0, 0}, {1, NONE}}};
static struct collision_vertex vertices[VERTICES];
static struct collision_bsp bsp_ = {{SURFACES, surfaces}, {EDGES, edges}, {VERTICES, vertices}};
/* the byte before the pathfinding surfaces, which an index of NONE reads: a walkable, breakable surface's */
static byte pathfinding_bytes[1 + SURFACES] = {0xC0, 0x40, 0x40};
static struct structure_bsp structure_ = {{1, &bsp_}, {SURFACES, pathfinding_bytes + 1}};
static boolean warned_about_pathfinding_surface_index;
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
static void error(int priority, char const *format, ...) { (void)priority; (void)format; }
static boolean collision_bsp_valid_surface_index(struct collision_bsp const *bsp, long i) { return VALID_INDEX(i, bsp->surfaces.count); }
static boolean collision_surface_edge_ring_continues(struct collision_bsp const *bsp, long edge_index, long count)
{ return VALID_INDEX(edge_index, bsp->edges.count) && count < 8; }
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v)
{ v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z; }
PRODUCTION
int main(void)
{
PROBE
	puts("ok");
	return 0;
}
"""

OPEN_EDGES = {
    PATH: ("build_path_edges_for_surface", r"""
	struct path_edge path_edges[MAXIMUM_PATH_EDGES_PER_COLLISION_SURFACE];
	short i, count = build_path_edges_for_surface(&structure_, 0, path_edges);
	EXPECT(count == 3);
	/* as before: the edge to the other surface leads to a walkable one */
	EXPECT(path_edges[0].adjacent_surface_index == 1 && path_edges[0].adjacent_pathfinding_surface == 0x40);
	/* an open edge leads nowhere, whatever lies before the bsp's pathfinding surfaces */
	for (i = 1; i < count; i++)
		EXPECT(path_edges[i].adjacent_surface_index == NONE && path_edges[i].adjacent_pathfinding_surface == 0);
"""),
    SMOOTHING: ("surface_is_walkable", r"""
	long breakable_surface_flags[1] = {0};
	EXPECT(surface_is_walkable(pathfinding_bytes + 1, SURFACES, &bsp_, (byte const *)breakable_surface_flags, 0, FALSE));
	EXPECT(surface_is_walkable(pathfinding_bytes + 1, SURFACES, &bsp_, (byte const *)breakable_surface_flags, 1, TRUE));
	EXPECT(!surface_is_walkable(pathfinding_bytes + 1, SURFACES, &bsp_, (byte const *)breakable_surface_flags, SURFACES, FALSE));
	EXPECT(!surface_is_walkable(pathfinding_bytes + 1, SURFACES, &bsp_, (byte const *)breakable_surface_flags, NONE, TRUE));
	EXPECT(!surface_is_walkable(pathfinding_bytes + 1, SURFACES, &bsp_, (byte const *)breakable_surface_flags, NONE, FALSE));
"""),
    STRUCTURE: ("path_pathfinding_surface", r"""
	EXPECT(path_pathfinding_surface(&structure_, 0) == 0x40 && path_pathfinding_surface(&structure_, 1) == 0x40);
	EXPECT(path_pathfinding_surface(&structure_, SURFACES) == 0);
	EXPECT(path_pathfinding_surface(&structure_, NONE) == 0);
"""),
}


@pytest.mark.parametrize("path", sorted(OPEN_EDGES))
def test_an_open_collision_edge_leads_to_no_pathfinding_surface(path):
    name, probe = OPEN_EDGES[path]
    run_probe(BSP.replace("PRODUCTION", functions(path, name)).replace("PROBE", probe))


LINE2D = r"""
typedef struct { real x, y; } real_point2d;
typedef struct { real i, j; } real_vector2d;
enum { _z = 2 };
struct path_collision_result { real_point3d point; long surface_index, edge_index; boolean collision; real t; };
static real_point3d const origin_ = {0.f, 0.f, 0.f};
static real_point3d const *global_origin3d = &origin_;
static long breakable_flags[1];
static void *breakable_surface_flags_get(void) { return breakable_flags; }
static void vector_from_points2d(real_point2d const *a, real_point2d const *b, real_vector2d *v) { v->i = b->x - a->x; v->j = b->y - a->y; }
static real cross_product2d(real_vector2d const *a, real_vector2d const *b) { return a->i * b->j - a->j * b->i; }
static real magnitude2d(real_vector2d const *v) { return v->i * v->i + v->j * v->j; }
static void point_from_line2d(real_point2d const *p, real_vector2d const *v, real t, real_point2d *out)
{ out->x = p->x + v->i * t; out->y = p->y + v->j * t; }
static real_point3d *collision_surface_project_point2d(struct collision_bsp const *bsp, long surface_index, short axis,
	boolean positive, real_point2d const *point, real_point3d *out)
{ (void)bsp; (void)axis; (void)positive; check(surface_index >= 0 && surface_index < SURFACES, "a surface", (int)surface_index);
	out->x = point->x; out->y = point->y; out->z = 0.f; return out; }
static boolean path_collision_edge_vertices_valid(struct collision_bsp const *bsp, long edge_index) { (void)bsp; (void)edge_index; return TRUE; }
"""

LINE2D_PROBE = r"""
	static real const at[] = {-2.f, -0.75f, -0.25f, 0.25f, 0.75f, 2.f};
	long a, b, c, d, surface, blocked = 0, clear = 0;
	real_point2d const places[VERTICES] = {{0.f, 0.f}, {1.f, 0.f}, {0.f, 1.f}, {0.5f, -1.f}};
	for (a = 0; a < VERTICES; a++) { vertices[a].point.x = places[a].x; vertices[a].point.y = places[a].y; }
	/* a map with a pathfinding surface for the first surface only */
	structure_.pathfinding_surfaces.count = 1;
	for (surface = 0; surface < SURFACES; surface++)
	for (a = 0; a < 6; a++) for (b = 0; b < 6; b++) for (c = 0; c < 6; c++) for (d = 0; d < 6; d++)
	{
		real_point2d p0 = {at[a], at[b]}, p1 = {at[c], at[d]};
		struct path_collision_result result;
		/* wherever the line starts and ends, it is blocked or clear: the game goes on */
		if (structure_test_line2d(&structure_, FALSE, &p0, surface, &p1, NONE, &result)) blocked++; else clear++;
	}
	EXPECT(blocked > 0 && clear > 0);
"""


def test_a_line_on_a_surface_with_no_pathfinding_surface_is_blocked():
    production = LINE2D + functions(STRUCTURE, "path_pathfinding_surface", "structure_test_line2d")
    run_probe(BSP.replace("PRODUCTION", production).replace("PROBE", LINE2D_PROBE))


TURNING = r"""
static boolean warned_about_collision_edge;
static void set_real_vector2d(real_vector2d *v, real i, real j) { v->i = i; v->j = j; }
static real normalize2d(real_vector2d *v)
{ real m = sqrtf(v->i * v->i + v->j * v->j); if (m > 0.f) { v->i /= m; v->j /= m; } return m; }
"""

TURNING_PROBE = r"""
	static real const at[] = {-0.5f, 0.3f, 1.2f};
	static struct collision_edge const good[EDGES] = {
		{{0, 1}, {1, 3}, {0, 1}}, {{1, 2}, {2, 0}, {0, NONE}}, {{2, 0}, {0, 0}, {0, NONE}},
		{{1, 3}, {4, 0}, {1, NONE}}, {{3, 0}, {0, 0}, {1, NONE}}};
	long a, b, edge, side, other, first, clockwise, found = 0, none = 0;
	real_point2d const places[VERTICES] = {{0.f, 0.f}, {1.f, 0.f}, {0.f, 1.f}, {0.5f, -1.f}};
	for (a = 0; a < VERTICES; a++) { vertices[a].point.x = places[a].x; vertices[a].point.y = places[a].y; }
	/* every way one edge's link to its next edge can be wrong, and the map as it should be (other == its own) */
	for (edge = 0; edge < EDGES; edge++) for (side = 0; side < 2; side++) for (other = 0; other < EDGES; other++)
	{
		memcpy(edges, good, sizeof(edges));
		edges[edge].edge_indices[side] = other;
		for (first = 0; first < EDGES; first++) for (clockwise = 0; clockwise < 2; clockwise++)
		for (a = 0; a < 3; a++) for (b = 0; b < 3; b++)
		{
			real_point2d point = {at[a], at[b]}, result;
			/* there is a turning point or there is none: the game goes on */
			if (find_turning_point(&structure_, &point, 0.2f, first, (boolean)clockwise, TRUE, &result)) found++; else none++;
		}
	}
	EXPECT(found > 0 && none > 0);
"""


def test_an_edge_whose_next_edge_misses_the_vertex_has_no_turning_point():
    production = "#include <math.h>\n" + LINE2D + TURNING + functions(
        SMOOTHING, "path_smoothing_edge_valid", "surface_is_walkable", "find_turning_point")
    run_probe(BSP.replace("PRODUCTION", production).replace("PROBE", TURNING_PROBE))
