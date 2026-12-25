"""A swarm actor has no unit of its own, and code that takes an actor from a script or a unit must not assume one.

The class: a swarm (the infection forms) is one actor with many units. Its `meta.unit_index` is NONE, its units hang
off `swarm_unit_index`, and its per-unit state exists only while the swarm is active. Script commands and unit events
reach every actor without asking which kind it is, so each place that then reads the actor's own unit, or sends it to
an action a swarm cannot perform, halted the game. One row per such place, with the rows beside it that show what
still happens for an individual actor and for a swarm that was fine before:

- `ai_command_list_advance` on a swarm that is not active (no per-unit command state to advance);
- the choice between charging and fighting, which sent a swarm that may not charge to the fight action;
- `ai_go_to_vehicle`, which asked whether the actor's own unit can enter the seat;
- a unit added to a swarm when the swarm components are used up;
- `ai_follow_target_ai` aimed at a swarm, which followed the actor's own unit;
- a swarm unit that spawns actors when it dies, which read the encounter of an actor it does not have.

One more row is the same kind of unchecked assumption without a swarm: a burst left pending for a strafing run, fired
later at a point (a script's shoot command, a corpse) and not at a prop.

The probe compiles the game's own code with assertions and bad indices that end the program, as they do in the game.
"""
from __future__ import annotations

import subprocess

import pytest

from probekit import cc
from probekit import source as probe_source

ACTIONS = "source/ai/actions.c"
ACTORS = "source/ai/actors.c"
COMBAT = "source/ai/actor_combat.c"
ENCOUNTERS = "source/ai/encounters.c"
FIGHT = "source/ai/action_fight.c"
OBEY = "source/ai/action_obey.c"

PROBE = r"""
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
#define SET_FLAG(f, b, v) ((v) ? ((f)|=(unsigned)FLAG(b)) : ((f)&=(unsigned)~FLAG(b)))
#define csmemset memset
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
ENUMERATIONS
enum { MAXIMUM_FOLLOW_TARGET_UNITS = 8 };

struct obey_individual_simple_control { byte current_command_index, loop_counter; short pause_timer;
	byte metadata_flags, simple_control_flags; };
struct obey_individual_complex_control { long destination_surface_index; };
struct obey_state_data { short command_list_index; struct obey_individual_simple_control simple_control;
	struct obey_individual_complex_control complex_control; };
struct charge_state_data { short goal; boolean finished_melee_attack, aborted_melee_attack, unable_to_advance; };
struct fight_state_data { long pad; };
struct vehicle_state_data { long pad; };
struct action_state_data { union { struct charge_state_data charge; struct obey_state_data obey;
	struct fight_state_data fight; struct vehicle_state_data vehicle; }; };
struct actor_datum {
	struct { boolean swarm; long swarm_cache_index, unit_index; short swarm_unit_count, encounter_index, squad_index; } meta;
	struct { short action; struct action_state_data action_data; } state;
	struct { boolean forced_to_charge; } emotions;
	struct { boolean disable_charging; } external_orders;
	struct { short vehicle_driver_type; long vehicle_index; real_vector3d facing_vector; } input;
	struct { short current_fire_target_type; long current_fire_target_prop_index;
		struct { boolean at_destination; struct { short destination_type; struct { long prop_index; } prop; }
			destination_orders; } path; } control;
	struct { long target_prop_index; } target;
};
struct prop_datum { long vehicle_index; boolean player; real_point3d body_position; real_vector3d actor_to_prop; };
struct actor_definition { unsigned long flags; };
struct unit_datum { long definition_index; struct { long swarm_actor_index, actor_index; } unit; };
struct vehicle_definition { real ai_strafing_stop_range; };
struct swarm_datum { short unit_count; long unit_indices[4], component_indices[4]; };
struct swarm_component_datum { unsigned long flags; struct obey_individual_simple_control obey; };
struct encounter_datum { short follow_target_type; long follow_target_ai_index; };
struct ai_script_actor_reference_iterator { long next; };

/* the game's tables halt on an index that names nothing; so do these */
static struct actor_datum actors[4];
static struct prop_datum props[2];
static struct unit_datum units[4];
static struct swarm_datum swarms[1];
static struct swarm_component_datum components[4];
static struct actor_definition definition_storage;
static struct vehicle_definition vehicle_definition_storage;
#define TABLE(name, type, table) static struct type *name(long index) \
	{ check(index >= 0 && index < (long)NUMBEROF(table), #name ": the index names nothing", 0); return &table[index]; }
TABLE(actor_get, actor_datum, actors)
TABLE(prop_get, prop_datum, props)
TABLE(unit_get, unit_datum, units)
TABLE(vehicle_get, unit_datum, units)
TABLE(swarm_get, swarm_datum, swarms)
TABLE(swarm_component_get, swarm_component_datum, components)
static struct vehicle_definition *vehicle_specific_definition_get(long index)
{ (void)index; return &vehicle_definition_storage; }

/* ---------- ai_command_list_advance */
typedef void (*action_obey_individual_iterator_proc)(long actor_index, long unit_index, short command_list_index,
	struct obey_individual_simple_control *simple_control, struct obey_individual_complex_control *complex_control,
	void *user_data);
static void action_obey_individuals_iterate(long actor_index, boolean initialize_structures,
	struct obey_state_data *state_data, action_obey_individual_iterator_proc iterator, void *user_data);
OBEY_FUNCTIONS

/* ---------- charge or fight */
static int charge_setups;
static boolean actor_has_ranged_weapon(long actor_index) { (void)actor_index; return FALSE; }
static boolean action_charge_setup(long actor_index, short goal, struct charge_state_data *state)
{ (void)actor_index; memset(state, 0, sizeof(*state)); state->goal = goal; charge_setups++; return TRUE; }
static boolean action_fight_setup(long actor_index, struct fight_state_data *state)
{ (void)actor_index; state->pad = 0; return TRUE; }
static void actor_action_change(long actor_index, short action, struct action_state_data *data)
{ actors[actor_index].state.action = action; actors[actor_index].state.action_data = *data; }
static real dot_product3d(real_vector3d const *a, real_vector3d const *b)
{ return a->i * b->i + a->j * b->j + a->k * b->k; }
static boolean combat_selection(long actor_index)
{
	struct actor_datum *actor = actor_get(actor_index);
	struct actor_definition *definition = &definition_storage;
	struct charge_state_data *charge = &actor->state.action_data.charge;
	boolean action_changed = FALSE;
	struct prop_datum *prop = &props[0];
	real prop_distance = 5.f;
	struct action_state_data new_action_data;

	memset(&new_action_data, 0, sizeof(new_action_data));
	SELECTION
	return action_changed;
}
/* the next thing the actor does is perform the action it chose; the fight action begins with this */
static void perform_chosen_action(long actor_index)
{
	struct actor_datum *actor = actor_get(actor_index);

	if (actor->state.action == _actor_action_fight)
	{
		FIGHT_BEGINS_WITH
	}
}

/* ---------- ai_go_to_vehicle */
static short vehicle_scripting_find_available_seats(long vehicle_index, char const *name, short desire, short *seats,
	short maximum)
{ (void)vehicle_index; (void)name; (void)desire; (void)maximum; seats[0] = 0; return 1; }
static boolean unit_has_animation_to_enter_seat(long unit_index, long vehicle_index, short seat_index)
{ (void)vehicle_index; (void)seat_index; (void)unit_get(unit_index); return TRUE; }
static boolean action_vehicle_setup_specific(long actor_index, long vehicle_index, short seat_index,
	struct vehicle_state_data *state)
{ (void)vehicle_index; (void)seat_index; state->pad = 0; return !actor_get(actor_index)->meta.swarm; }
ENTER_VEHICLE

/* ---------- a burst left pending for a strafing run */
static void actor_combat_check_collateral_damage(long actor_index, real radius, real minimum, real_point3d const *point,
	short *enemy_count)
{ (void)actor_index; (void)radius; (void)minimum; (void)point; (void)enemy_count; }
SPECIAL_FIRE

/* ---------- a unit added to a swarm */
static boolean attach_succeeds;
static int verified, deleted;
static boolean actor_swarm_attach_unit(long actor_index, long unit_index)
{ (void)actor_index; (void)unit_index; return attach_succeeds; }
static void actor_attach_unit(long actor_index, long unit_index) { (void)actor_index; (void)unit_index; }
static void actor_delete(long actor_index, boolean unused) { (void)actor_index; (void)unused; deleted++; }
static void actor_verify_activation(long actor_index) { (void)actor_get(actor_index); verified++; }
static long create_for_unit(long actor_index, long unit_index, boolean swarm)
{
	struct actor_datum *actor;

	CREATE
	return actor_index;
}

/* ---------- ai_follow_target_ai */
static void ai_index_actor_iterator_new(long ai_index, struct ai_script_actor_reference_iterator *iterator)
{ (void)ai_index; iterator->next = 0; }
static struct actor_datum *ai_index_actor_iterator_next(struct ai_script_actor_reference_iterator *iterator)
{ return iterator->next < (long)NUMBEROF(actors) ? &actors[iterator->next++] : NULL; }
static short follow_targets(struct encounter_datum *encounter, long *target_unit_indices)
{
	short target_count = 0;

	switch (encounter->follow_target_type)
	{
	FOLLOW
		break;
	}
	return target_count;
}

/* ---------- a swarm unit that spawns actors */
static short spawn_encounter(long unit_index)
{
	SPAWN
	else
	{
		encounter_index = NONE;
		squad_index = NONE;
	}
	return (short)(encounter_index * 100 + squad_index);
}

/* ---------- the rows */
static void swarm(long actor_index, boolean active)
{
	struct actor_datum *actor = &actors[actor_index];

	actor->meta.swarm = TRUE;
	actor->meta.unit_index = NONE;
	actor->meta.swarm_unit_count = 2;
	actor->meta.swarm_cache_index = active ? 0 : NONE;
	swarms[0].unit_count = 2;
	swarms[0].unit_indices[0] = 1; swarms[0].unit_indices[1] = 2;
	swarms[0].component_indices[0] = 0; swarms[0].component_indices[1] = 1;
}

static void advance(char const *who)
{
	struct obey_state_data before;
	byte told = FLAG(_obey_metadata_told_to_advance_bit);

	actors[0].meta.swarm_cache_index = NONE;
	actors[0].meta.unit_index = 1;
	if (!strcmp(who, "individual"))
	{
		action_obey_advance_command_list(0);
		EXPECT(actors[0].state.action_data.obey.simple_control.metadata_flags == told);
	}
	else if (!strcmp(who, "active swarm"))
	{
		swarm(0, TRUE);
		components[0].flags = FLAG(_swarm_component_obey_bit);
		action_obey_advance_command_list(0);
		EXPECT(components[0].obey.metadata_flags == told && components[1].obey.metadata_flags == 0);
	}
	else
	{
		swarm(0, FALSE);
		before = actors[0].state.action_data.obey;
		action_obey_advance_command_list(0);
		EXPECT(!memcmp(&before, &actors[0].state.action_data.obey, sizeof(before)));
	}
}

static void choose(char const *who)
{
	boolean is_swarm = strstr(who, "swarm") != NULL;

	actors[0].meta.unit_index = 1;
	if (is_swarm) swarm(0, TRUE);
	actors[0].state.action = NONE;
	if (strstr(who, "told not to charge"))
	{
		/* a script's (ai_allow_charge ... false) while it charges */
		definition_storage.flags = FLAG(_actor_definition_charge_in_attacking_mode_bit);
		actors[0].state.action = _actor_action_charge;
		actors[0].state.action_data.charge.goal = _charge_goal_close_range;
		actors[0].external_orders.disable_charging = TRUE;
	}
	else if (strstr(who, "charges"))
	{
		definition_storage.flags = FLAG(_actor_definition_charge_in_attacking_mode_bit);
	}
	/* otherwise: an actor whose tag does not make it charge */
	combat_selection(0);
	perform_chosen_action(0);
	if (is_swarm)
	{
		EXPECT(actors[0].state.action == _actor_action_charge);
		EXPECT(actors[0].state.action_data.charge.goal == _charge_goal_close_range);
		/* one that was charging goes on with the charge it has */
		EXPECT(charge_setups == (strstr(who, "told not to charge") ? 0 : 1));
	}
	else
	{
		EXPECT(actors[0].state.action == (strstr(who, "charges") ? _actor_action_charge : _actor_action_fight));
	}
}

static void enter(char const *who)
{
	boolean is_swarm = !strcmp(who, "swarm");

	actors[0].meta.unit_index = 1;
	if (is_swarm) swarm(0, TRUE);
	actors[0].state.action = NONE;
	EXPECT(actor_action_try_to_enter_vehicle(0, 3, "", 0, 0, NULL) == !is_swarm);
	EXPECT(actors[0].state.action == (is_swarm ? NONE : _actor_action_vehicle));
}

static void burst(char const *at)
{
	actors[0].control.current_fire_target_prop_index = NONE;
	if (!strcmp(at, "point"))
	{
		actors[0].control.current_fire_target_type = _actor_fire_target_manual_point;
		EXPECT(!actor_combat_allow_special_fire_situation(0, _actor_special_fire_situation_strafing));
		EXPECT(actor_combat_allow_special_fire_situation(0, _actor_special_fire_situation_enemy_visible));
	}
	else
	{
		actors[0].control.current_fire_target_type = _actor_fire_target_prop;
		actors[0].control.current_fire_target_prop_index = 1;
		props[1].vehicle_index = !strcmp(at, "vehicle") ? 2 : NONE;
		props[1].player = TRUE;
		EXPECT(actor_combat_allow_special_fire_situation(0, _actor_special_fire_situation_strafing)
			== !strcmp(at, "vehicle"));
	}
}

static void create(char const *who)
{
	if (!strcmp(who, "individual"))
	{
		EXPECT(create_for_unit(0, 1, FALSE) == 0 && verified == 1);
		return;
	}
	swarm(0, TRUE);
	attach_succeeds = !strcmp(who, "swarm");
	if (!strcmp(who, "first unit, no components left")) actors[0].meta.swarm_unit_count = 0;
	if (attach_succeeds)
	{
		EXPECT(create_for_unit(0, 1, TRUE) == 0 && verified == 1 && deleted == 0);
	}
	else
	{
		EXPECT(create_for_unit(0, 1, TRUE) == NONE && verified == 0);
		EXPECT(deleted == (actors[0].meta.swarm_unit_count == 0));
	}
}

static void follow(char const *who)
{
	struct encounter_datum encounter = { _follow_target_ai, 0 };
	long targets[MAXIMUM_FOLLOW_TARGET_UNITS];
	short count, index;

	actors[0].meta.unit_index = 1;
	actors[1].meta.unit_index = 2;
	actors[2].meta.unit_index = 3;
	actors[3].meta.unit_index = 0;
	if (!strcmp(who, "swarm among them")) swarm(1, TRUE);
	count = follow_targets(&encounter, targets);
	/* the encounter then takes each target's place in the world */
	for (index = 0; index < count; index++) (void)unit_get(targets[index]);
	if (!strcmp(who, "swarm among them"))
	{
		EXPECT(count == 3 && targets[0] == 1 && targets[1] == 3 && targets[2] == 0);
	}
	else
	{
		EXPECT(count == 4 && targets[0] == 1 && targets[1] == 2 && targets[2] == 3 && targets[3] == 0);
	}
}

static void spawn(char const *who)
{
	actors[1].meta.encounter_index = 7; actors[1].meta.squad_index = 2;
	actors[2].meta.encounter_index = 5; actors[2].meta.squad_index = 1;
	units[0].unit.swarm_actor_index = units[0].unit.actor_index = NONE;
	if (!strcmp(who, "swarm unit"))
	{
		units[0].unit.swarm_actor_index = 1;
		EXPECT(spawn_encounter(0) == 702);
	}
	else if (!strcmp(who, "individual"))
	{
		units[0].unit.actor_index = 2;
		EXPECT(spawn_encounter(0) == 501);
	}
	else
	{
		EXPECT(spawn_encounter(0) == NONE * 100 + NONE);
	}
}

int main(int argc, char **argv)
{
	static struct { char const *place; void (*run)(char const *); } const places[] = {
		{"advance", advance}, {"choose", choose}, {"enter", enter}, {"burst", burst}, {"create", create},
		{"follow", follow}, {"spawn", spawn} };
	size_t index;

	if (argc != 3) return 2;
	for (index = 0; index < NUMBEROF(places); index++)
	{
		if (!strcmp(argv[1], places[index].place))
		{
			places[index].run(argv[2]);
			puts("ok");
			return 0;
		}
	}
	return 2;
}
"""

ENUMERATIONS = [
    ("source/ai/actions.h", "_obey_metadata_told_to_advance_bit"),
    ("source/ai/actions.h", "_charge_goal_close_range"),
    ("source/ai/actors.h", "_actor_action_fight"),
    ("source/ai/actors.h", "_destination_prop"),
    ("source/ai/actors.h", "_actor_vehicle_driver_unknown"),
    ("source/ai/actors.h", "_swarm_component_obey_bit"),
    ("source/ai/actor_definitions.h", "_actor_definition_charge_in_attacking_mode_bit"),
    (COMBAT, "_actor_fire_target_prop"),
    (COMBAT, "_actor_special_fire_situation_strafing"),
    (ENCOUNTERS, "_follow_target_ai"),
]

# (place, who): what the probe sets up; the comment says what halted
ROWS = [
    ("advance", "individual"),
    ("advance", "active swarm"),
    ("advance", "inactive swarm"),                # action_obey.c: !actor->meta.swarm || swarm_cache_index != NONE
    ("choose", "individual"),
    ("choose", "individual that charges"),
    ("choose", "swarm that charges"),
    ("choose", "swarm told not to charge"),       # action_fight.c: !actor->meta.swarm
    ("choose", "swarm with another tag"),         # the same
    ("enter", "individual"),
    ("enter", "swarm"),                           # unit_has_animation_to_enter_seat: unit_get(NONE)
    ("burst", "vehicle"),
    ("burst", "player"),
    ("burst", "point"),                           # actor_combat.c: current_fire_target_type == _actor_fire_target_prop
    ("create", "individual"),
    ("create", "swarm"),
    ("create", "no components left"),             # actor_verify_activation: actor_get(NONE)
    ("create", "first unit, no components left"),  # the same
    ("follow", "individuals"),
    ("follow", "swarm among them"),               # object_get_origin: object_get(NONE)
    ("spawn", "individual"),
    ("spawn", "no actor"),
    ("spawn", "swarm unit"),                      # actors_spawn_from_unit: actor_get(NONE)
]


def program_text() -> str:
    fight_begins_with = next(line for line in probe_source.body(FIGHT, "action_fight_perform").splitlines()
                             if "match_assert" in line)
    pieces = {
        "ENUMERATIONS": "\n".join(probe_source.enumeration(path, member) for path, member in ENUMERATIONS),
        "OBEY_FUNCTIONS": "\n".join(probe_source.function(OBEY, name) for name in (
            "action_obey_individual_advance", "action_obey_advance_command_list", "action_obey_individuals_iterate")),
        "SELECTION": probe_source.block(ACTIONS, "if (!action_changed)\n\t{\n\t\tboolean desires_charge"),
        "FIGHT_BEGINS_WITH": fight_begins_with,
        "ENTER_VEHICLE": probe_source.function(ACTIONS, "actor_action_try_to_enter_vehicle"),
        "SPECIAL_FIRE": probe_source.function(COMBAT, "actor_combat_allow_special_fire_situation"),
        "CREATE": probe_source.block(ACTORS, "if (actor_index != NONE)\n\t\t\t{\n\t\t\t\tif (swarm)"),
        "FOLLOW": probe_source.block(ENCOUNTERS, "case _follow_target_ai:"),
        "SPAWN": probe_source.block(ACTORS, "struct unit_datum *source_unit = unit_get(unit_index);"),
    }
    text = PROBE
    for name, piece in pieces.items():
        assert text.count(name + "\n") == 1, name
        text = text.replace(name + "\n", piece + "\n")
    return text


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("swarm_script_halts")
    src, exe = folder / "probe.c", folder / "probe"
    src.write_text(program_text(), encoding="latin-1")
    cc.build([src], output=exe, relaxed=["unused-function", "unused-variable", "unused-parameter"])
    return exe


@pytest.mark.parametrize("place,who", ROWS, ids=[f"{place}: {who}" for place, who in ROWS])
def test_an_actor_without_a_unit_of_its_own_does_not_halt_the_game(probe, place, who):
    out = subprocess.run([str(probe), place, who], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr
