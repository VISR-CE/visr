#!/usr/bin/env python3
"""Script functions given an AI reference that a map does not have.

A reference names an encounter, or a platoon or squad of one. Damaged custom maps hold references past the end of any
of the three. The functions have always answered most of them: a setting of an encounter ignores the platoon or squad
part, and a vehicle given an encounter that does not exist loses the one it had. Those answers must stay, because
players in a network game can run different builds. Only the references that halted the game may do nothing instead.

This compiles the real functions against an encounter table whose readers halt on an index past its end, as the
game's do.
"""

import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

AI = "source/ai/ai_script.c"
FUNCTIONS = (
    "ai_index_to_string",
    "ai_scripting_set_respawn",
    "ai_scripting_set_deaf",
    "ai_scripting_set_blind",
    "ai_scripting_erase",
    "ai_scripting_place",
    "ai_scripting_spawn_actor",
    "ai_scripting_select",
    "ai_scripting_vehicle_encounter",
)
HELPERS = ("ai_index_valid", "ai_reference_has_encounter")

PRELUDE = r'''
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* the game's long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define UNSIGNED_CHAR_MAX 0xff
#define UNSIGNED_SHORT_MAX 0xffff
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xffff)
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index), sizeof(type)))
#define _snprintf snprintf
#define csstrncpy strncpy
enum { _error_silent };
struct tag_block { long count; void *address; };
struct platoon_definition { char name[32]; };
struct squad_definition { char name[32]; short platoon_index; };
struct encounter_definition { char name[32]; struct tag_block platoons, squads; };
struct scenario { struct tag_block ai_encounters; };
struct actor_datum { struct { long vehicle_index; } input; };
struct encounter_actor_iterator { long index; };
struct unit_datum { struct { short fake_encounter_index, fake_squad_index; } unit; };
static struct { boolean print_scripting; } ai_debug;
static struct { boolean ai_initialized_for_map; } storage = { TRUE }, *ai_globals = &storage;
static struct scenario scenario;
static struct unit_datum vehicle;
/* what the last function did to which encounter, platoon and squad */
static struct { char const *what; long encounter, platoon, squad; } done;

static void halt(char const *what, long index)
{
    printf("the game halts: %s %d\n", what, index);
    exit(1);
}
static void *element(struct tag_block const *block, long index, size_t size)
{
    if (!VALID_INDEX(index, block->count)) halt("element", index);
    return (char *)block->address + index * size;
}
static struct scenario *global_scenario_get(void) { return &scenario; }
static struct encounter_definition *encounter(long index)
{
    return TAG_BLOCK_GET_ELEMENT(&scenario.ai_encounters, index, struct encounter_definition);
}
static void note(char const *what, long encounter_index, long platoon, long squad)
{
    encounter(encounter_index);
    done.what = what;
    done.encounter = encounter_index;
    done.platoon = platoon;
    done.squad = squad;
}
static void encounter_set_respawn(long index, boolean value) { note(value ? "on" : "off", index, NONE, NONE); }
static void encounter_set_deaf(long index, boolean value) { note(value ? "on" : "off", index, NONE, NONE); }
static void encounter_set_blind(long index, boolean value) { note(value ? "on" : "off", index, NONE, NONE); }
static void ai_erase(long index, short platoon, short squad, boolean kill)
{
    (void)kill;
    note("erase", index, platoon, squad);
}
static void encounter_create(long index, short platoon, short squad) { note("place", index, platoon, squad); }
static void encounter_spawn_actor(long index, short squad)
{
    if (!VALID_INDEX(squad, encounter(index)->squads.count)) halt("squad", squad);
    note("spawn", index, NONE, squad);
}
static void ai_debug_select_encounter(short index) { done.what = "select"; done.encounter = index; }
static struct unit_datum *unit_get(long index) { (void)index; return &vehicle; }
static void encounter_actor_iterator_new(struct encounter_actor_iterator *iterator, long index)
{
    encounter(index);
    iterator->index = NONE;
}
static struct actor_datum *encounter_actor_iterator_next(struct encounter_actor_iterator *iterator)
{
    (void)iterator;
    return NULL;
}
static void actor_change_encounter(long actor, long encounter_index, long squad)
{
    (void)actor, (void)encounter_index, (void)squad;
}
static char const *hs_runtime_get_executing_thread_name(void) { return "test"; }
static void error(short priority, char const *format, ...) { (void)priority, (void)format; }
#define match_assert(file, line, expression) ((expression) ? (void)0 : halt("assert", line))
#define match_vassert(file, line, expression, message) ((expression) ? (void)0 : halt("assert", line))
#define vassert(expression, message) ((expression) ? (void)0 : halt("assert", __LINE__))
#define match_halt(file, line) halt("assert", line)
#define match_vhalt(file, line, message) halt("assert", line)
#define assert(expression) ((expression) ? (void)0 : halt("assert", __LINE__))
'''

TESTS = r'''
/* a script's reference to an encounter, or to a platoon or squad of one */
static long ai(unsigned kind, unsigned member, unsigned encounter_index)
{
    return (long)(kind << 30 | member << 16 | encounter_index);
}
static void nothing(void) { done.what = NULL; done.encounter = done.platoon = done.squad = -2; }
static void expect(char const *what, char const *wanted, long encounter_index, long platoon, long squad)
{
    boolean same = wanted && done.what ? !strcmp(wanted, done.what) : wanted == done.what;
    if (!same || (wanted && (done.encounter != encounter_index || done.platoon != platoon || done.squad != squad)))
    {
        printf("%s: %s on %d/%d/%d, not %s on %d/%d/%d\n", what, done.what ? done.what : "nothing", done.encounter,
            done.platoon, done.squad, wanted ? wanted : "nothing", encounter_index, platoon, squad);
        exit(1);
    }
    nothing();
}
static void expect_name(long ai_reference, char const *wanted)
{
    char name[64];
    ai_index_to_string(ai_reference, &scenario, name, sizeof(name));
    if (strcmp(name, wanted)) { printf("a reference is named %s, not %s\n", name, wanted); exit(1); }
}
static void expect_vehicle(char const *what, long ai_reference, short encounter_index, short squad)
{
    vehicle.unit.fake_encounter_index = 1;
    vehicle.unit.fake_squad_index = 0;
    ai_scripting_vehicle_encounter(7, ai_reference);
    if (vehicle.unit.fake_encounter_index != encounter_index || vehicle.unit.fake_squad_index != squad)
    {
        printf("a vehicle given %s: encounter %d, squad %d\n", what, vehicle.unit.fake_encounter_index,
            vehicle.unit.fake_squad_index);
        exit(1);
    }
}

enum { E = _ai_reference_type_encounter, P = _ai_reference_type_platoon, S = _ai_reference_type_squad };

int main(int argc, char **argv)
{
    /* the first encounter has one platoon and three squads, the second one squad */
    static struct platoon_definition platoons[1] = { { "platoon" } };
    static struct squad_definition squads[3] = { { "a", NONE }, { "b", 0 }, { "c", 0 } };
    static struct encounter_definition encounters[2] =
        { { "first", { 1, platoons }, { 3, squads } }, { "second", { 0, NULL }, { 1, squads } } };
    long const missing = ai(E, 0, 2), far = ai(E, 0, 0x7fff), squad_of_missing = ai(S, 0, 2);

    (void)argc, (void)argv;
    scenario.ai_encounters.count = 2;
    scenario.ai_encounters.address = encounters;
    nothing();

    /* a setting of the encounter does not look at the platoon or squad */
    ai_scripting_set_respawn(ai(S, 9, 1), TRUE);
    expect("respawn on for a missing squad", "on", 1, NONE, NONE);
    ai_scripting_set_deaf(ai(P, 9, 1), TRUE);
    expect("deaf for a missing platoon", "on", 1, NONE, NONE);
    ai_scripting_set_blind(ai(3, 9, 1), FALSE);
    expect("blind for a missing kind", "off", 1, NONE, NONE);
    ai_scripting_set_respawn(missing, TRUE);
    ai_scripting_set_deaf(far, TRUE);
    ai_scripting_set_blind(squad_of_missing, TRUE);
    ai_scripting_set_respawn(NONE, TRUE);
    expect("a setting of a missing encounter", NULL, 0, 0, 0);

    /* encounter_create and ai_erase look for the platoon or squad themselves, and find nobody */
    ai_scripting_place(ai(S, 9, 0));
    expect("placing a missing squad", "place", 0, NONE, 9);
    ai_scripting_place(ai(3, 0, 0));
    expect("placing a missing kind", "place", 0, NONE, NONE);
    ai_scripting_erase(ai(P, 9, 0));
    expect("erasing a missing platoon", "erase", 0, 9, NONE);
    ai_scripting_place(missing);
    ai_scripting_erase(far);
    ai_scripting_erase(NONE);
    expect("placing or erasing a missing encounter", NULL, 0, 0, 0);

    ai_scripting_spawn_actor(ai(S, 2, 0));
    expect("spawning from a squad", "spawn", 0, NONE, 2);
    ai_scripting_spawn_actor(ai(P, 0, 0));
    expect("spawning from a platoon", "spawn", 0, NONE, 1);
    ai_scripting_spawn_actor(ai(S, 3, 0));
    ai_scripting_spawn_actor(ai(P, 5, 0));
    ai_scripting_spawn_actor(ai(E, 0, 0));
    ai_scripting_spawn_actor(ai(P, 0, 2));
    ai_scripting_spawn_actor(squad_of_missing);
    ai_scripting_spawn_actor(NONE);
    expect("spawning from nobody", NULL, 0, 0, 0);

    ai_scripting_select(ai(S, 9, 1));
    expect("selecting a missing squad", "select", 1, -2, -2);
    ai_scripting_select(missing);
    expect("selecting a missing encounter", "select", NONE, -2, -2);
    ai_scripting_select(NONE);
    expect("selecting nothing", "select", NONE, -2, -2);

    expect_vehicle("a squad", ai(S, 2, 0), 0, 2);
    expect_vehicle("a platoon", ai(P, 0, 0), 0, 1);
    expect_vehicle("a missing platoon", ai(P, 5, 0), 0, 0);
    expect_vehicle("a missing squad", ai(S, 3, 0), NONE, NONE);
    expect_vehicle("a missing kind", ai(3, 0, 0), NONE, NONE);
    expect_vehicle("a missing encounter", missing, NONE, NONE);
    expect_vehicle("a squad of a missing encounter", squad_of_missing, NONE, NONE);
    expect_vehicle("nothing", NONE, NONE, NONE);

    expect_name(NONE, "none");
    expect_name(ai(E, 0, 1), "second");
    expect_name(ai(P, 0, 0), "first/platoon");
    expect_name(ai(S, 1, 0), "first/b");
    expect_name(missing, "<error>");
    expect_name(ai(S, 3, 0), "<error>");
    expect_name(ai(P, 0, 1), "<error>");
    expect_name(ai(3, 0, 0), "<error>");
    return 0;
}
'''


def test_functions_answer_a_reference_the_map_does_not_have(tmp_path):
    text = probe_source.read(AI)
    program = "\n".join((
        PRELUDE,
        probe_source.enumeration(AI, "_ai_reference_type_encounter"),
        *(probe_source.function(AI, name) for name in HELPERS if probe_source.defined_in(text, name)),
        *(probe_source.function(AI, name) for name in FUNCTIONS),
        TESTS,
    ))
    path, output = tmp_path / "test.c", tmp_path / "test"
    path.write_text(program, encoding="latin-1")
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
    result = subprocess.run([str(output)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
