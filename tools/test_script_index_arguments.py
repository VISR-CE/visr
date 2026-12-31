#!/usr/bin/env python3
"""A script call whose function would halt on a scenario element the scenario does not have is skipped.

The class: a map's compiled scripts are data the map supplies. An argument of a type that names a scenario element (a
cutscene flag, a trigger volume, a chapter title, a recorded animation, a device group, a command list, a starting
profile, a conversation, a camera point) is an index into a scenario block, and the functions read the block with it.
The compiler only writes the index of a name it found, so only a damaged map holds one outside its block. A value of an
enumeration (a team, an AI state, an actor type, a HUD corner) comes from the map the same way, and so does a tag (a
sound, an effect, an animation graph).

A function that answers such a value itself keeps its answer: those types pass through here, and
`test_script_answers_for_no_element.py` covers the functions.

The probe runs the real `hs_macro_function_evaluate` of `source/hs/hs_runtime.c`, which every script function gets its
arguments from, over a scenario with two elements in each block.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

RUNTIME = "source/hs/hs_runtime.c"
HS_HEADER = "source/hs/hs.h"
AI = "source/ai/ai_script.c"

INDEX_TYPES = ("cutscene_flag", "cutscene_title", "starting_profile")
# the functions of these answer an index outside the block themselves, so every value reaches them
ANSWERED_TYPES = ("trigger_volume", "cutscene_camera_point", "cutscene_recording", "device_group", "ai_command_list",
                  "conversation")

PRELUDE = r'''
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* the game's long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
struct tag_block { long count; void *address; };
struct scenario
{
    struct tag_block trigger_volumes, cutscene_flags, cutscene_camera_points, cutscene_chapter_titles,
        recorded_animations, device_groups, ai_command_lists, starting_profiles, ai_conversations,
        ai_encounters;
};
struct encounter_definition { struct tag_block platoons, squads; };
static struct scenario scenario;
static boolean scenario_loaded;
static int scenario_asked;
static struct scenario *global_scenario_try_and_get(void)
{
    scenario_asked++;
    return scenario_loaded ? &scenario : NULL;
}
#define UNSIGNED_SHORT_MAX 0xffff
#define UNSIGNED_CHAR_MAX 0xff
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index), sizeof(type)))
static void *element(struct tag_block const *block, long index, size_t size)
{
    if (index < 0 || index >= block->count) { puts("an element past its block was read"); exit(1); }
    return (byte *)block->address + (size_t)index * size;
}
typedef unsigned int tag;
/* a map with one tag, an effect */
#define EFFECT_TAG 0x65660001
static boolean tag_index_is_group(long tag_index, long group_tag)
{
    return tag_index == EFFECT_TAG && group_tag == 'effe';
}
typedef boolean (*hs_function_parse_proc)(short function_index, long expression_index);
typedef void (*hs_evaluate_procedure)(short function_index, long thread_index, boolean initialize);
'''

STORE = r'''
static struct { struct hs_function_definition definition; short more_types[1]; } function;
static struct hs_function_definition *hs_function_get(short function_index)
{
    (void)function_index;
    return &function.definition;
}
static long values[2];
static boolean values_ready;
static long *hs_arguments_evaluate(long thread_index, short count, short const *types, boolean initialize)
{
    (void)thread_index, (void)count, (void)types, (void)initialize;
    return values_ready ? values : NULL;
}
#define DEFAULT_VALUE 77
static long hs_type_default_value(short type) { (void)type; return DEFAULT_VALUE; }
static int returns;
static long returned;
void hs_return(long thread_index, long value) { (void)thread_index; returns++; returned = value; }
'''

ENUM_TABLE = r'''
struct hs_enum_definition const hs_enum_table[] = { { 4, 0, NULL }, { 10, 0, NULL }, { 12, 0, NULL }, { 16, 0, NULL },
    { 5, 0, NULL } };
'''

TAG_TABLE = r'''
tag const hs_tag_reference_type_group_tags[] = { 'snd!', 'effe', 'jpt!', 'lsnd', 'antr', 'actv', 'jpt!', 'obje' };
'''

TESTS = r'''
/* 1 when the call ran (the function got its arguments), 0 when it was skipped with the type's default */
static int call(short type, long value)
{
    long *arguments;

    function.definition.return_type = _hs_type_void;
    function.definition.parameter_count = 2;
    function.definition.parameter_types[0] = _hs_type_short_integer;
    function.definition.parameter_types[1] = type;
    values[0] = 12345;
    values[1] = value;
    returns = 0;
    arguments = hs_macro_function_evaluate(0, 0, TRUE);
    if (arguments)
    {
        if (arguments != values || returns) { puts("a call that runs returns its arguments untouched"); exit(1); }
        return 1;
    }
    if (returns != 1 || returned != DEFAULT_VALUE) { puts("a skipped call returns its type's default once"); exit(1); }
    return 0;
}

static void expect(char const *what, int got, int wanted)
{
    if (got != wanted) { printf("%s: %s\n", what, wanted ? "the call was skipped" : "the call ran"); exit(1); }
}

/* a script's reference to an encounter, or to a platoon or squad of one */
static long ai(int kind, int member, int encounter)
{
    return (long)(int)((unsigned)kind << 30 | (unsigned)member << 16 | (unsigned)encounter);
}

int main(int argc, char **argv)
{
    static short const types[] = { INDEX_TYPES };
    static short const answered[] = { ANSWERED_TYPES };
    struct tag_block *blocks = (struct tag_block *)&scenario;
    /* the first encounter has one platoon and three squads, the second none */
    static struct encounter_definition encounters[2] = { { { 1, NULL }, { 3, NULL } } };
    unsigned index;

    (void)argc;
    for (index = 0; index < sizeof(scenario) / sizeof(struct tag_block); index++) blocks[index].count = 2;
    scenario.ai_encounters.address = encounters;
    scenario_loaded = TRUE;
    values_ready = TRUE;
    if (strcmp(argv[1], "valid") == 0)
    {
        for (index = 0; index < sizeof(types) / sizeof(types[0]); index++)
        {
            expect("first element", call(types[index], 0), 1);
            expect("last element", call(types[index], 1), 1);
        }
        expect("no AI", call(_hs_type_ai, NONE), 1);
        expect("an encounter", call(_hs_type_ai, ai(_ai_reference_type_encounter, 0, 1)), 1);
        expect("a platoon", call(_hs_type_ai, ai(_ai_reference_type_platoon, 0, 0)), 1);
        expect("a squad", call(_hs_type_ai, ai(_ai_reference_type_squad, 2, 0)), 1);
        for (index = _hs_type_enum_game_difficulty; index <= _hs_type_enum_hud_corner; index++)
        {
            expect("first value", call((short)index, 0), 1);
            expect("last value", call((short)index, hs_enum_table[index - _hs_type_enum_game_difficulty].count - 1), 1);
        }
        expect("an effect", call(_hs_type_effect, EFFECT_TAG), 1);
        /* a number is not an index, whatever it holds, and checking it does not ask for the scenario: most
        arguments of most calls are numbers and objects, and this runs for every one of them */
        scenario_asked = 0;
        expect("a short", call(_hs_type_short_integer, 30000), 1);
        expect("a long", call(_hs_type_long_integer, NONE), 1);
        if (scenario_asked) { puts("a number asked for the scenario"); exit(1); }
        expect("an index", call(types[0], 0), 1);
        if (scenario_asked != 1) { puts("an index asks for the scenario once"); exit(1); }
        /* arguments still being evaluated: nothing is returned yet */
        values_ready = FALSE;
        returns = 0;
        if (hs_macro_function_evaluate(0, 0, TRUE) || returns) { puts("unfinished arguments returned"); exit(1); }
    }
    else
    {
        for (index = 0; index < sizeof(answered) / sizeof(answered[0]); index++)
        {
            expect("an index the function answers", call(answered[index], 2), 1);
            expect("no element the function answers", call(answered[index], NONE), 1);
        }
        for (index = 0; index < sizeof(types) / sizeof(types[0]); index++)
        {
            expect("one past the block", call(types[index], 2), 0);
            expect("none", call(types[index], NONE), 0);
            expect("far past the block", call(types[index], 0x7fff), 0);
            /* the index is the low word, as the functions read it */
            expect("negative", call(types[index], 0x8000), 0);
        }
        for (index = _hs_type_enum_game_difficulty; index <= _hs_type_enum_hud_corner; index++)
        {
            expect("past the values",
                call((short)index, hs_enum_table[index - _hs_type_enum_game_difficulty].count), 0);
            expect("no value", call((short)index, NONE), 0);
            expect("far past the values", call((short)index, 0x7fff), 0);
        }
        for (index = _hs_type_sound; index <= _hs_type_object_definition; index++)
        {
            expect("no tag", call((short)index, NONE), 0);
            expect("a tag the map does not have", call((short)index, 0x65660002), 0);
            if (index != _hs_type_effect) expect("a tag of another kind", call((short)index, EFFECT_TAG), 0);
        }
        expect("an encounter past the block", call(_hs_type_ai, ai(_ai_reference_type_encounter, 0, 2)), 0);
        expect("an encounter far past it", call(_hs_type_ai, ai(_ai_reference_type_encounter, 0, 0xffff)), 0);
        expect("a platoon past its encounter's", call(_hs_type_ai, ai(_ai_reference_type_platoon, 1, 0)), 0);
        expect("a squad past its encounter's", call(_hs_type_ai, ai(_ai_reference_type_squad, 3, 0)), 0);
        expect("a squad of an encounter without any", call(_hs_type_ai, ai(_ai_reference_type_squad, 0, 1)), 0);
        expect("a squad of no encounter", call(_hs_type_ai, ai(_ai_reference_type_squad, 0, 2)), 0);
        expect("no kind of reference", call(_hs_type_ai, ai(3, 0, 0)), 0);
        scenario_loaded = FALSE;
        expect("an encounter without a scenario", call(_hs_type_ai, 0), 0);
        expect("no scenario", call(types[0], 0), 0);
    }
    return 0;
}
'''


def probe() -> str:
    runtime = probe_source.read(RUNTIME)
    checked = [name for name in ("hs_scenario_index_argument_valid",) if probe_source.defined_in(runtime, name)]
    ai_checked = [name for name in ("ai_index_valid",) if probe_source.defined_in(probe_source.read(AI), name)]
    types = ", ".join(f"_hs_type_{name}" for name in INDEX_TYPES)
    answered = ", ".join(f"_hs_type_{name}" for name in ANSWERED_TYPES)
    return "\n".join((
        PRELUDE,
        probe_source.enumeration(HS_HEADER, "_hs_type_trigger_volume"),
        probe_source.structure(HS_HEADER, "hs_function_definition"),
        probe_source.structure(HS_HEADER, "hs_enum_definition"),
        "#define HS_TYPE_IS_ENUM(type) ((type)>=_hs_type_enum_game_difficulty && (type)<=_hs_type_enum_hud_corner)",
        "#define HS_TYPE_IS_TAG_REFERENCE(type) ((type)>=_hs_type_sound && (type)<=_hs_type_object_definition)",
        ENUM_TABLE,
        TAG_TABLE,
        STORE,
        probe_source.enumeration(AI, "_ai_reference_type_encounter"),
        *(probe_source.function(AI, name) for name in ai_checked),
        *(probe_source.function(RUNTIME, name) for name in (*checked, "hs_macro_function_evaluate")),
        f"#define INDEX_TYPES {types}",
        f"#define ANSWERED_TYPES {answered}",
        TESTS,
    ))


@pytest.fixture(scope="module")
def binary():
    with tempfile.TemporaryDirectory(prefix="script-index-arguments-") as tmp:
        path = Path(tmp) / "test.c"
        output = Path(tmp) / "test"
        path.write_text(probe(), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True,
                 relaxed=["unused-function", "multichar", "four-char-constants"])
        yield output


def test_call_with_an_index_in_its_block_runs(binary):
    result = subprocess.run([str(binary), "valid"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


def test_call_with_an_index_outside_its_block_is_skipped(binary):
    """The original passed the index on, and the function's read of the block halted the game or read past it."""
    result = subprocess.run([str(binary), "damaged"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
