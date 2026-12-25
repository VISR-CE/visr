"""An index the AI keeps must not outlive what it names (shipped builds halt on a stale one).

Each probe compiles the game's own functions with getters that end the program on an index that names nothing:

- the unit a player last aimed at, read when a friend hears a shot from the vehicle the player rides.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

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
