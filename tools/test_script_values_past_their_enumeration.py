#!/usr/bin/env python3
"""A script function given a team or a HUD corner past its enumeration does what it always did, inside its own memory.

The class: such a value has a meaning (a corner is pinned to the nearest one, a team is stored and compared), so a check
in front of the call would change what a map does and part two builds in co-op. What has to hold is that nothing indexes
with the value: the allegiance bits and the debug names of teams.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

CSERIES = "source/cseries/cseries.h"
ALLEGIANCE = "source/game/game_allegiance.c"
ALLEGIANCE_HEADER = "source/game/game_allegiance.h"
MESSAGING = "source/interface/hud_messaging.c"

PRELUDE = r'''
#include <stdio.h>
#include <string.h>
/* the game's long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
typedef union { short n[2]; struct { short x, y; } p; } point2d;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define LONG_BITS 32
#define LONG_BITS_BITS 5
#define csmemset memset
#define match_assert(file, line, condition) ((void)(condition))
#define error(...) ((void)0)
enum { _error_silent, _error_message, _error_log };
#define ai_handle_allegiance_status_changed(...) ((void)0)
'''

STATE = r'''
static struct { unsigned long before[8]; struct game_allegiance_globals globals; unsigned long after[8]; } memory;
static game_allegiance_globals_type *game_allegiance_globals = &memory.globals;
struct hud_messaging_globals_definition { struct hud_timer_data_definition timer; };
static struct hud_messaging_globals_definition hud;
static struct hud_messaging_globals_definition *hud_messaging_globals = &hud;
'''

TESTS = r'''
#define expect(name, got, wanted) \
    do { long value = (got); if (value != (wanted)) \
        { printf("%s: %d, expected %d\n", name, value, (long)(wanted)); return 1; } } while (0)
static long bits_set(void)
{
    long count = 0;
    unsigned long index;
    for (index = 0; index < GAME_ALLEGIANCE_BITVECTOR_LONGS; index++)
        count += memory.globals.ally_bitvector[index] != 0 || memory.globals.friendly_bitvector[index] != 0;
    for (index = 0; index < 8; index++) count += memory.before[index] != 0 || memory.after[index] != 0;
    return count;
}
int main(void)
{
    static short const teams[] = { -2, -9, -32768, 10, 32767 };
    unsigned long index;
    scripted_hud_set_timer_position(12, 34, NONE);
    expect("the corner of no corner", hud.timer.corner, 0);
    expect("the timer's x with no corner", hud.timer.position.n[0], 12);
    expect("the timer's y with no corner", hud.timer.position.n[1], 34);
    scripted_hud_set_timer_position(56, 78, 9);
    expect("the corner past the last", hud.timer.corner, 4);
    expect("the timer's x past the last corner", hud.timer.position.n[0], 56);
    expect("the timer's y past the last corner", hud.timer.position.n[1], 78);

    for (index = 0; index < sizeof(teams) / sizeof(teams[0]); index++)
    {
        struct game_allegiance_record record;
        memset(&record, 0, sizeof(record));
        record.team1_index = 1;
        record.team2_index = teams[index];
        record.currently_broken = TRUE;
        game_allegiance_broken(&record, FALSE, FALSE);
        expect("the allegiance with a team past the table", record.currently_broken, FALSE);
        expect("the memory an allegiance with such a team wrote", bits_set(), 0);
        expect("the name of such a team", strcmp(game_team_get_name(teams[index]), "<unknown>"), 0);
    }
    expect("the name of no team", strcmp(game_team_get_name(NONE), "none"), 0);
    expect("the name of the last team", strcmp(game_team_get_name(9), "unused9"), 0);
    {
        struct game_allegiance_record record;
        memset(&record, 0, sizeof(record));
        record.team1_index = 1;
        record.team2_index = 2;
        record.currently_broken = TRUE;
        game_allegiance_broken(&record, FALSE, FALSE);
        expect("the bits of an allegiance of two teams", bits_set() != 0, TRUE);
    }
    return 0;
}
'''


def test_a_value_past_its_enumeration_keeps_its_meaning(tmp_path):
    program = "\n".join((
        PRELUDE,
        *(probe_source.macro(CSERIES, name) for name in
            ("FLAG", "SET_FLAG", "BIT_VECTOR_SET_FLAG", "VALID_INDEX", "CEILING", "PIN")),
        probe_source.macro(ALLEGIANCE_HEADER, "GAME_ALLEGIANCE_BITVECTOR_LONGS"),
        probe_source.enumeration(ALLEGIANCE, "NUMBER_OF_GAME_TEAMS"),
        probe_source.structure(ALLEGIANCE, "game_allegiance_record"),
        probe_source.structure(ALLEGIANCE, "game_allegiance_globals"),
        "typedef struct game_allegiance_globals game_allegiance_globals_type;",
        probe_source.structure(MESSAGING, "hud_timer_data_definition"),
        STATE,
        probe_source.block(ALLEGIANCE, "char const *global_game_team_names[NUMBER_OF_GAME_TEAMS]") + ";",
        probe_source.function(ALLEGIANCE, "game_team_get_name"),
        probe_source.function(ALLEGIANCE, "game_allegiance_broken"),
        probe_source.function(MESSAGING, "scripted_hud_set_timer_position"),
        TESTS,
    ))
    path, output = tmp_path / "test.c", tmp_path / "test"
    path.write_text(program, encoding="latin-1")
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
    result = subprocess.run([str(output)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
