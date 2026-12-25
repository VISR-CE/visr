"""A map's own data must not trip the game's assertions (shipped builds halt on a failed one).

Bug class: a value a map or a game type file can legally hold, which the retail game carried on past, halts the
checked build. Each probe compiles the game's own functions with assertions that end the program, runs them on such
data, and runs them again with the fix taken out (the negative control), where they must halt.

- a game type on a map without its flags: King with no hill 0 or no hill, Oddball with no ball spawn, a Rally race
  with fewer than two track flags;
- a loose item (a weapon on the ground) whose scale is outside 0.5 to 3;
- globals whose look function has one point, or whose look acceleration time is zero;
- a race game type whose team scoring is none of the three.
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
#define MIN(a,b) ((a)>(b)?(b):(a))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define CEILING(n,ceiling) ((n)>(ceiling)?(ceiling):(n))
#define PIN(n,floor,ceiling) ((n)<(floor) ? (floor) : CEILING((n),(ceiling)))
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define FLAG(b) (1<<(b))
#define TEST_FLAG(f, b) (((f)&(unsigned)FLAG(b))!=0)
#define SET_FLAG(f, b, v) ((v) ? ((f)|=(unsigned)FLAG(b)) : ((f)&=~(unsigned)FLAG(b)))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define csmemset memset
#define TICKS_PER_SECOND 30
#define TICKS_PER_MINUTE (60 * TICKS_PER_SECOND)
#define HALO_PORT_MAXIMUM_NETWORK_PLAYERS 128
enum { _error_silent = 2 };
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
static void error(int kind, char const *format, ...) { (void)kind; (void)format; }
typedef struct { real x, y; } real_point2d;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j; } real_vector2d;
typedef struct { real i, j, k; } real_vector3d;
static real distance_squared3d(real_point3d const *a, real_point3d const *b)
{ return (a->x - b->x) * (a->x - b->x) + (a->y - b->y) * (a->y - b->y) + (a->z - b->z) * (a->z - b->z); }
struct tag_block { long count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
@FLAG_TYPES@
@FLAG_STRUCT@
struct player_starting_location { real_point3d position; };
struct scenario { struct tag_block players; struct tag_block netgame_flags; };
static struct scenario_netgame_flag the_flags[40];
static struct player_starting_location the_starts[1] = {{{7, 8, 9}}};
static struct scenario the_scenario = {{1, the_starts}, {0, the_flags}};
static struct scenario *global_scenario_get(void) { return &the_scenario; }
static void add_flag(short type, short number, real x, real y, real z)
{
	struct scenario_netgame_flag *flag = &the_flags[the_scenario.netgame_flags.count++];
	flag->type = type; flag->team_index = number;
	flag->position.x = x; flag->position.y = y; flag->position.z = z;
}
static void add_square(short type, short number, real x)
{
	add_flag(type, number, x, 0, 0); add_flag(type, number, x + 2, 0, 0);
	add_flag(type, number, x + 2, 2, 0); add_flag(type, number, x, 2, 0);
}
/* a random number the game did not ask for before would move every later one */
static int randoms;
static short random_range(short lower, short upper) { (void)upper; randoms++; return lower; }
"""


def common() -> str:
    definitions = "source/scenario/scenario_definitions.h"
    return COMMON.replace("@FLAG_TYPES@", probe_source.enumeration(definitions, "_netgame_flag_hill")).replace(
        "@FLAG_STRUCT@", probe_source.structure(definitions, "scenario_netgame_flag"))


def run_probe(code: str, *arguments: str, halts: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "probe.c", Path(tmp) / "probe"
        src.write_text(common() + code, encoding="latin-1")
        cc.build([src], output=exe, port_stubs=True, relaxed=["unused-function", "unused-variable"])
        out = subprocess.run([str(exe), *arguments], capture_output=True, text=True)
    if halts:
        assert out.returncode == 3 and "HALT" in out.stdout, out.stdout + out.stderr
        return
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


def functions(path: str, *names: str) -> str:
    return "\n".join(probe_source.function(path, name) for name in names)


ENGINE = "source/game/game_engine.c"
GEOMETRY = "source/math/geometry.c"

# ---------- King of the Hill

KING = "source/game/game_engine_king.c"

KING_PROBE = r"""
enum { MAXIMUM_HILL_POINTS = 12, MAXIMUM_HILLS = 64, HILL_MOVE_TIME = TICKS_PER_MINUTE };
enum { king_hill_uncontrolled };
@KING_GLOBALS@
static struct king_globals king_globals;
static short king_engine_num_hills;
static short king_engine_hills[MAXIMUM_HILLS];
struct player_datum { long unit_index; };
struct unit_datum { struct { real_point3d bounding_sphere_center; } object; };
static struct player_datum the_player = {1};
static struct unit_datum the_unit;
static struct player_datum *player_get(long index) { (void)index; return &the_player; }
static struct unit_datum *unit_get(long index) { (void)index; return &the_unit; }
static void render_dynamic_quad_initialize(void) {}
static real cross_product2d(real_vector2d const *a, real_vector2d const *b) { return a->i * b->j - a->j * b->i; }
/* (the hull of the probe's hills, squares given in order: itself; of fewer than three points: none, as the game's) */
static short convex_hull2d(short count, real_point2d const *points, short *indices)
{
	short index;
	(void)points;
	if (count < 3) return 0;
	for (index = 0; index < count; index++) indices[index] = index;
	return count;
}
static void find_hill(void);
@PRODUCTION@
static boolean inside(real x, real y, real z)
{
	the_unit.object.bounding_sphere_center.x = x; the_unit.object.bounding_sphere_center.y = y;
	the_unit.object.bounding_sphere_center.z = z;
	return player_inside_hill(0);
}
int main(int argc, char **argv)
{
	char const *map = argc > 1 ? argv[1] : "";
	if (!strcmp(map, "hill0")) { add_square(_netgame_flag_hill, 3, 20); add_square(_netgame_flag_hill, 0, 10); }
	if (!strcmp(map, "hills12")) { add_square(_netgame_flag_hill, 2, 20); add_square(_netgame_flag_hill, 1, 10); }
	if (!strcmp(map, "line")) { add_flag(_netgame_flag_hill, 0, 0, 0, 0); add_flag(_netgame_flag_hill, 0, 1, 0, 0); }
	add_flag(_netgame_flag_ctf_flag, 0, 0, 0, 0);
	EXPECT(king_engine_initialize_for_new_map());
	EXPECT(randoms == 0);
	if (!strcmp(map, "hill0"))
	{
		/* a map with hill 0 starts on it, as it did */
		EXPECT(king_globals.hill_id == 0 && king_globals.hill_point_count == 4);
		EXPECT(king_globals.hill_bottom == -0.1f && king_globals.hill_top == 0.8f && king_globals.hill_center.x == 11);
		EXPECT(inside(11, 1, 0) && !inside(21, 1, 0) && !inside(11, 1, 2));
	}
	else if (!strcmp(map, "hills12"))
	{
		/* the first hill the map lists */
		EXPECT(king_globals.hill_id == 2 && king_globals.hill_point_count == 4);
		EXPECT(inside(21, 1, 0) && !inside(11, 1, 0));
	}
	else
	{
		/* no hill: nobody is ever on it, at the height a cleared hill has or any other */
		EXPECT(king_globals.hill_id == 0 && king_globals.hill_point_count == 0);
		EXPECT(!inside(0, 0, 0) && !inside(0, 0, 0.5f) && !inside(11, 1, 0));
	}
	puts("ok");
	return 0;
}
"""

KING_FIX = "\tif (king_globals.hill_point_count == 0)\n\t{\n\t\tshort hill_index;\n"
KING_BEFORE = "\tmatch_assert(\"\", 0x154, king_globals.hill_point_count != 0);\n\tif (FALSE)\n\t{\n\t\tshort hill_index;\n"


def king_probe() -> str:
    return KING_PROBE.replace("@KING_GLOBALS@", probe_source.structure("source/game/game_engine_king.h", "king_globals")).replace(
        "@PRODUCTION@", functions(ENGINE, "find_netgame_flags") + "\n" + functions(GEOMETRY, "convex_hull2d_test_point")
        + "\n" + functions(KING, "point3d_to_point2d", "find_hill", "player_inside_hill", "king_engine_initialize_for_new_map"))


def test_king_starts_on_a_map_without_hill_zero_or_any_hill():
    for map_name in ("hill0", "hills12", "none", "line"):
        run_probe(king_probe(), map_name)


def test_king_halted_on_those_maps_before():
    with probe_source.mutating(KING, KING_FIX, KING_BEFORE):
        run_probe(king_probe(), "hill0")
        for map_name in ("hills12", "none", "line"):
            run_probe(king_probe(), map_name, halts=True)


# ---------- Oddball

ODDBALL = "source/game/game_engine_oddball.c"

ODDBALL_PROBE = r"""
struct game_variant { struct { struct { boolean random_start; } oddball; } game_engine_variant; };
static struct game_variant the_variant;
static struct game_variant *game_engine_get_variant(void) { return &the_variant; }
static real_point3d const the_origin, *global_origin3d = &the_origin;
static unsigned long the_seed;
static unsigned long *get_global_random_seed_address(void) { return &the_seed; }
static short seed_random_range(unsigned long *seed, short lower, short upper)
{ (void)seed; (void)upper; randoms++; return lower; }
@PRODUCTION@
int main(int argc, char **argv)
{
	char const *map = argc > 1 ? argv[1] : "";
	int random_start;
	add_flag(_netgame_flag_ctf_flag, 0, 1, 1, 1);
	if (!strcmp(map, "spawn")) add_flag(_netgame_flag_oddball_ball_spawn, 0, 4, 5, 6);
	for (random_start = 0; random_start < 2; random_start++)
	{
		real_point3d position;
		the_variant.game_engine_variant.oddball.random_start = (boolean)random_start;
		randoms = 0;
		position = find_position_for_ball(0);
		if (!strcmp(map, "spawn"))
		{
			/* a map with a ball spawn: its place, and the random number a random start draws, as before */
			EXPECT(position.x == 4 && position.y == 5 && position.z == 6 && randoms == random_start);
		}
		else
		{
			/* none: the first starting location, and no random number */
			EXPECT(position.x == 7 && position.y == 8 && position.z == 9 && randoms == 0);
		}
	}
	puts("ok");
	return 0;
}
"""

ODDBALL_FIX = '\t\t\terror(_error_silent, "### failed to find any suitable netgame flag to create the ball");\n'
ODDBALL_BEFORE = ODDBALL_FIX + '\t\t\tmatch_assert("", 0xAD, 0 && "this map was not correctly setup for oddball");\n'


def oddball_probe() -> str:
    return ODDBALL_PROBE.replace("@PRODUCTION@", functions(ENGINE, "find_netgame_flags", "find_netgame_flag") + "\n"
                                 + functions(ODDBALL, "find_position_for_ball"))


def test_oddball_puts_the_ball_at_a_start_on_a_map_without_a_ball_spawn():
    for map_name in ("spawn", "none"):
        run_probe(oddball_probe(), map_name)


def test_oddball_halted_on_that_map_before():
    with probe_source.mutating(ODDBALL, ODDBALL_FIX, ODDBALL_BEFORE):
        run_probe(oddball_probe(), "spawn")
        run_probe(oddball_probe(), "none", halts=True)


# ---------- Race

RACE = "source/game/game_engine_race.c"

RACE_PROBE = r"""
enum { MAXIMUM_RACE_FLAGS = 32, MULTIPLAYER_MAXIMUM_PLAYERS = 128, LONG_BITS = 32 };
@RACE_TYPES@
@RACE_GLOBALS@
static struct race_globals race_globals;
struct game_variant { struct { long score_to_win; } universal_variant;
	struct { struct { long race_type; } race; } game_engine_variant; };
static struct game_variant the_variant = {{100}, {{_race_type_flag_rally}}};
static struct game_variant *game_engine_get_variant(void) { return &the_variant; }
struct player_datum { struct { struct { struct { long laps; } race_statistics; } multiplayer_statistics; } statistics; };
static struct player_datum the_player;
static struct player_datum *player_get(long index) { (void)index; return &the_player; }
static struct { long touches[MULTIPLAYER_MAXIMUM_PLAYERS]; } race_events;
enum { _multiplayer_sound_countdown_timer };
static void game_engine_play_multiplayer_sound(long sound) { (void)sound; }
static void race_complete_lap(long player_index) { (void)player_index; the_player.statistics.multiplayer_statistics.race_statistics.laps++; }
@PRODUCTION@
/* what race_engine_initialize_for_new_map does with the track flags, then the rally's first flag */
static void start(void)
{
	long index;
	for (index = 0; index < the_scenario.netgame_flags.count; index++)
		if (the_flags[index].type == _netgame_flag_race_track)
			SET_FLAG(race_globals.lap_completed_value, the_flags[index].team_index, TRUE);
	race_globals.rally_flag = new_rally_flag(NONE);
}
/* the player goes to each track flag of the map until one counts */
static void touch_all(void)
{
	long index, laps = the_player.statistics.multiplayer_statistics.race_statistics.laps;
	for (index = 0; index < the_scenario.netgame_flags.count; index++)
		if (the_flags[index].type == _netgame_flag_race_track &&
			laps == the_player.statistics.multiplayer_statistics.race_statistics.laps)
			race_touch_flag(0, index);
}
int main(int argc, char **argv)
{
	long flags = argc > 1 ? atol(argv[1]) : 0, index, tick;
	long *laps = &the_player.statistics.multiplayer_statistics.race_statistics.laps;
	add_flag(_netgame_flag_ctf_flag, 0, 0, 0, 0);
	for (index = 0; index < flags; index++) add_flag(_netgame_flag_race_track, (short)index, 0, 0, 0);
	race_globals.first_flag[0] = NONE;
	start();
	if (flags >= 2)
	{
		/* a map with its flags: a flag, another one after each touch, and a random number for each, as before */
		EXPECT(race_globals.rally_flag == 0 && randoms == 1);
		touch_all();
		EXPECT(*laps == 1 && race_globals.rally_flag == 1 && randoms == 2);
		touch_all();
		EXPECT(*laps == 2 && race_globals.rally_flag == 0 && randoms == 3);
	}
	else if (flags == 1)
	{
		/* one flag: the first touch scores, and then there is none to go to */
		EXPECT(race_globals.rally_flag == 0 && randoms == 1);
		for (tick = 0; tick < 3; tick++) touch_all();
		EXPECT(*laps == 1 && race_globals.rally_flag == NONE && randoms == 1);
	}
	else
	{
		/* none: no flag to touch, even one a map numbered -1 */
		EXPECT(race_globals.rally_flag == NONE && randoms == 0);
		add_flag(_netgame_flag_race_track, NONE, 0, 0, 0);
		touch_all();
		EXPECT(*laps == 0 && race_globals.rally_flag == NONE && randoms == 0);
	}
	puts("ok");
	return 0;
}
"""

RACE_FIX = "\tif (count <= 0)\n\t{\n"
RACE_BEFORE = '\tmatch_assert("", 0x2A8, count > 0);\n\tif (FALSE)\n\t{\n'


def race_probe() -> str:
    return RACE_PROBE.replace("@RACE_TYPES@", probe_source.enumeration("source/game/game_engine.h", "_race_type_flag_rally")).replace(
        "@RACE_GLOBALS@", probe_source.structure(RACE, "race_globals")).replace(
        "@PRODUCTION@", functions(RACE, "count_bits_32", "can_touch_team", "new_rally_flag", "race_touch_flag"))


def test_a_rally_runs_on_a_map_with_fewer_than_two_track_flags():
    for flags in ("3", "2", "1", "0"):
        run_probe(race_probe(), flags)


def test_a_rally_halted_on_those_maps_before():
    with probe_source.mutating(RACE, RACE_FIX, RACE_BEFORE):
        for flags in ("3", "2"):
            run_probe(race_probe(), flags)
        for flags in ("1", "0"):
            run_probe(race_probe(), flags, halts=True)


# ---------- a loose item's scale

ITEM_PROBE = r"""
enum { _object_mask_item = 1, _item_attached_to_unit_bit = 0 };
struct object_iterator { long index; };
struct item_datum { long definition_index; struct { real scale; } object; struct { unsigned long flags; } item; };
struct item_definition { struct { real scale; } item; };
struct weapon_datum { long unused; };
struct game_engine { void (*objective_weapon_update)(long, struct weapon_datum *); };
static struct game_engine the_engine, *game_engine = &the_engine;
static struct item_datum the_items[2];
static struct item_definition the_definition;
static void object_iterator_new(struct object_iterator *iterator, long mask, long flags)
{ (void)mask; (void)flags; iterator->index = NONE; }
static boolean object_iterator_next(struct object_iterator *iterator) { return ++iterator->index < 2; }
static struct item_datum *item_get(long index) { return &the_items[index]; }
static struct item_definition *item_definition_get(long index) { (void)index; return &the_definition; }
static struct weapon_datum *weapon_try_and_get(long index) { (void)index; return NULL; }
static boolean weapon_is_flag(long index) { (void)index; return FALSE; }
static void update_weapon_inventory(long index) { (void)index; }
@PRODUCTION@
int main(int argc, char **argv)
{
	real scale = (real)atof(argc > 1 ? argv[1] : "0");
	the_definition.item.scale = scale;
	the_items[1].item.flags = FLAG(_item_attached_to_unit_bit);
	game_engine_update_weapons();
	/* on the ground the item has its own scale (1 when it has none); in a hand, 1 */
	EXPECT(the_items[0].object.scale == (scale != 0.f ? scale : 1.f) && the_items[1].object.scale == 1.f);
	puts("ok");
	return 0;
}
"""

ITEM_FIX = "\t\t\t\t\t: 1.f;\n"
ITEM_BEFORE = ITEM_FIX + '\t\t\tmatch_assert("", 0x83E, (item->object.scale >= 0.5f) && (item->object.scale <= 3.f));\n'


def item_probe() -> str:
    return ITEM_PROBE.replace("@PRODUCTION@", functions(ENGINE, "game_engine_update_weapons"))


def test_a_loose_item_may_have_any_scale():
    for scale in ("0", "1", "0.5", "3", "0.25", "4"):
        run_probe(item_probe(), scale)


def test_a_loose_item_outside_the_old_range_halted_before():
    with probe_source.mutating(ENGINE, ITEM_FIX, ITEM_BEFORE):
        for scale in ("0", "1", "0.5", "3"):
            run_probe(item_probe(), scale)
        for scale in ("0.25", "4"):
            run_probe(item_probe(), scale, halts=True)


# ---------- the look function and the look acceleration time

CONTROL = "source/game/player_control.c"

LOOK_PROBE = r"""
struct game_globals_player_control { real look_acceleration_time; struct tag_block look_function; };
@PRODUCTION@
/* the stick look as get_local_player_input_blob computed it before, with its two assertions */
static real look_before(struct game_globals_player_control const *constants, real input)
{
	match_assert("", 0x1C8, constants->look_function.count>1);
	return evaluate_piecewise_linear_function((short)constants->look_function.count, constants->look_function.address, input);
}
static real acceleration_before(struct game_globals_player_control const *constants, real held_time)
{
	match_assert("", 0x1E3, constants->look_acceleration_time>0.0f);
	return PIN(held_time / constants->look_acceleration_time, 0.f, 1.f);
}
int main(int argc, char **argv)
{
	static real curve[4] = {0.f, 0.1f, 0.4f, 1.f}, point[1] = {0.75f};
	struct game_globals_player_control stock = {0.5f, {4, curve}}, odd = {0.f, {1, point}};
	long step;
	/* globals as the game's own are: the same bits as before, at every stick position and held time */
	for (step = -2000; step <= 2000; step++)
	{
		real input = (real)step / 2000.f, held = (real)(step + 2000) / 3000.f;
		real now = player_look_function(&stock, input), before = look_before(&stock, input);
		EXPECT(!memcmp(&now, &before, sizeof(now)));
		now = player_look_acceleration(&stock, held); before = acceleration_before(&stock, held);
		EXPECT(!memcmp(&now, &before, sizeof(now)));
	}
	if (argc > 1)
	{
		/* a look function of one point: the stick's own value, and no turn with the stick at rest */
		EXPECT(USED_FUNCTION(&odd, 0.f) == 0.f && USED_FUNCTION(&odd, -0.5f) == -0.5f && USED_FUNCTION(&odd, 1.f) == 1.f);
		/* no acceleration time: the whole acceleration, at once, and a number */
		EXPECT(USED_ACCELERATION(&odd, 0.f) == 1.f && USED_ACCELERATION(&odd, 2.f) == 1.f);
	}
	puts("ok");
	return 0;
}
"""


def look_probe(before: bool = False) -> str:
    used = ("look_before", "acceleration_before") if before else ("player_look_function", "player_look_acceleration")
    return LOOK_PROBE.replace("USED_FUNCTION", used[0]).replace("USED_ACCELERATION", used[1]).replace(
        "@PRODUCTION@", functions(CONTROL, "evaluate_piecewise_linear_function", "player_look_function", "player_look_acceleration"))


def test_a_look_function_of_one_point_and_no_acceleration_time_are_played():
    run_probe(look_probe())
    run_probe(look_probe(), "odd")


def test_those_globals_halted_before():
    run_probe(look_probe(before=True))
    run_probe(look_probe(before=True), "odd", halts=True)


def test_the_stick_look_takes_both_through_the_helpers():
    """The helpers are only a fix where the stick look uses them, with neither assertion left in front."""
    for helper in ("player_look_function(", "player_look_acceleration("):
        probe_source.assert_reaches(CONTROL, "get_local_player_input_blob", helper)
    for assertion in ("constants->look_function.count>1)", "constants->look_acceleration_time>0.0f)"):
        assert not probe_source.reach_contains(CONTROL, "get_local_player_input_blob", assertion)


# ---------- a race game type's team scoring

ENGINE_HEADER = "source/game/game_engine.h"

VARIANT_PROBE = r"""
#include <wchar.h>
typedef unsigned short word;
#define FLOOR(n,floor) ((n)<(floor)?(floor):(n))
#define VALID_INDEX(index, count) (index>=0 && index<count)
#define csmemcmp memcmp
#define csmemcpy memcpy
enum { NUMBER_OF_GAME_ENGINE_WEAPON_SETS = 16, NUMBER_OF_GAME_ENGINE_VEHICLE_SETS = 16 };
@ENGINE_TYPES@
@VARIANT_STRUCTURES@
static struct game_variant the_variant;
static struct game_variant *game_engine_get_variant(void) { return &the_variant; }
@PRODUCTION@
/* a team's score as race_complete_lap adds a player's laps to it */
static long team_score_with(long team_score, long laps)
{
	@SCORING@
	return team_score;
}
int main(int argc, char **argv)
{
	long team_scoring = atol(argv[1]), race_type;
	(void)argc;
	for (race_type = -1; race_type < 5; race_type++)
	{
		struct game_variant given;
		memset(&the_variant, 0, sizeof(the_variant));
		the_variant.game_engine_index = game_engine_race;
		the_variant.universal_variant.health = 1.f;
		the_variant.game_engine_variant.race.race_type = race_type;
		the_variant.game_engine_variant.race.team_scoring = team_scoring;
		given = the_variant;
		game_engine_variant_cleanup(&the_variant);
		team_score_with(3, 2);
		if (team_scoring >= 0 && team_scoring < 3)
			EXPECT(!memcmp(&given, &the_variant, sizeof(given)));
		else
		{
			/* only the team scoring changes: the slowest player's laps */
			EXPECT(the_variant.game_engine_variant.race.team_scoring == _race_team_scoring_minimum);
			given.game_engine_variant.race.team_scoring = _race_team_scoring_minimum;
			EXPECT(!memcmp(&given, &the_variant, sizeof(given)));
			EXPECT(team_score_with(3, 2) == 2);
		}
	}
	/* another game type's bytes in the same place are not a race's */
	memset(&the_variant, 0, sizeof(the_variant));
	the_variant.game_engine_index = game_engine_king;
	the_variant.universal_variant.health = 1.f;
	the_variant.game_engine_variant.race.team_scoring = 9;
	game_engine_variant_cleanup(&the_variant);
	EXPECT(the_variant.game_engine_variant.race.team_scoring == 9);
	puts("ok");
	return 0;
}
"""

VARIANT_FIX = "if (!VALID_INDEX(variant->game_engine_variant.race.team_scoring, NUMBER_OF_RACE_TEAM_SCORING_TYPES))"


def variant_probe() -> str:
    structures = "\n".join(
        [probe_source.enumeration(ENGINE_HEADER, "MAXIMUM_ODDBALLS"), probe_source.enumeration(ENGINE_HEADER, "_race_type_flag_rally"),
         probe_source.enumeration(ENGINE_HEADER, "_race_team_scoring_sum")]
        + [probe_source.structure(ENGINE_HEADER, name + "_variant") for name in ("universal", "ctf", "slayer", "king", "oddball", "race")]
        + [probe_source.structure(ENGINE_HEADER, "game_engine_variant", kind="union"), probe_source.structure(ENGINE_HEADER, "game_variant")])
    return VARIANT_PROBE.replace("@ENGINE_TYPES@", probe_source.enumeration(ENGINE_HEADER, "game_engine_race")).replace(
        "@VARIANT_STRUCTURES@", structures).replace(
        "@PRODUCTION@", functions(ENGINE, "game_engine_variant_cleanup")).replace(
        "@SCORING@", probe_source.block(RACE, "switch (game_engine_get_variant()->game_engine_variant.race.team_scoring)"))


def test_a_race_game_type_with_another_team_scoring_is_played_as_the_first():
    for team_scoring in ("0", "1", "2", "3", "-1", "70000"):
        run_probe(variant_probe(), team_scoring)


def test_that_game_type_halted_at_the_first_lap_before():
    with probe_source.mutating(ENGINE, VARIANT_FIX, "if (FALSE)"):
        for team_scoring in ("0", "1", "2"):
            run_probe(variant_probe(), team_scoring)
        for team_scoring in ("3", "-1", "70000"):
            run_probe(variant_probe(), team_scoring, halts=True)
