#!/usr/bin/env python3
"""A script that names a HUD message or a nav point arrow the map does not have shows nothing.

The class: a map's compiled scripts are data the map supplies. A HUD message index is read from the messages of the
scenario's HUD message tag, and a nav point's arrow index from the arrows of the HUD globals, neither of which is a
scenario block the script runtime can check. The compiler only writes the index of a name it found, so only a damaged
map holds one outside its block, and reading the element with it halts the game.

The probe runs the real `scripted_hud_set_state_message` and `scripted_hud_set_objective` of
`source/interface/hud_messaging.c` and `hud_activate_nav_point` of `source/interface/hud_nav_points.c`. Reading an
element outside its block ends the probe the way the game's block accessor ends the game.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

MESSAGING = "source/interface/hud_messaging.c"
NAV_POINTS = "source/interface/hud_nav_points.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define MAXIMUM_NUMBER_OF_NAV_POINTS 4
struct tag_block { long count; void *address; };
struct tag_reference { long index; };
static void *block_element(struct tag_block *block, long index, unsigned size)
{
    if (index < 0 || index >= block->count) { puts("halt: element outside its block"); exit(3); }
    return (char *)block->address + (size_t)index * size;
}
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)block_element((block), (index), sizeof(type)))

enum { _hud_message_type_text, _hud_message_type_icon };
enum { _coop_hud_help_text, _coop_hud_objective };
enum { _hud_nav_point_type_flag, _hud_nav_point_type_object };
struct hud_state_message_element { short type; };
struct hud_state_message_definition { short element_start_index, element_count; };
struct hud_message_text_definition { struct tag_block messages, elements; };
struct scenario { struct tag_reference hud_messages; struct tag_block cutscene_flags; };
struct hud_color_definition { struct { struct { long up_ticks, fade_ticks; } objective; } custom; };
enum { _error_silent };
struct hud_waypoint_arrow { int unused; };
static struct
{
    struct { struct hud_color_definition objective_color; } messaging;
    struct { struct tag_block arrows; } waypoint;
} hud_globals_storage, *hud_globals = &hud_globals_storage;
static struct { boolean show_hud_help_text; } scripted_storage = { TRUE }, *hud_scripted_globals = &scripted_storage;
static struct
{
    struct hud_state_message_definition *help_message;
    struct { struct hud_state_message_definition *message; long uptime; } objective;
} messaging_storage,
    *hud_messaging_globals = &messaging_storage;

static struct hud_state_message_element elements[2];
static struct hud_state_message_definition messages[2] = { { 0, 1 }, { 1, 1 } };
static struct hud_message_text_definition message_text = { { 2, messages }, { 2, elements } };
static struct scenario scenario = { { 0 }, { 2, NULL } };
static struct scenario *global_scenario_get(void) { return &scenario; }
#define HUD_MESSAGE_TEXT_DEFINITION_GET(index) (&message_text)
static int noted;
static void network_coop_note_hud(short kind, short index) { (void)kind; (void)index; noted++; }

struct hud_nav_point_datum { short type; long reference_index; short nav_index; float z_offset; };
struct hud_nav_point_player_datum { struct hud_nav_point_datum nav_points[MAXIMUM_NUMBER_OF_NAV_POINTS]; };
static struct hud_nav_point_player_datum nav_points;
static struct hud_nav_point_player_datum *get_nav_point_datum(short local_player_index)
{
    (void)local_player_index;
    return &nav_points;
}
static struct { short local_player_index; } the_player;
#define player_get(index) (&the_player)
static void error(int priority, const char *text, ...) { (void)priority; (void)text; }
'''

TESTS = r'''
static void expect(const char *what, int got, int expected)
{
    if (got != expected) { printf("%s: got %d, expected %d\n", what, got, expected); exit(1); }
}

static int nav_points_used(void)
{
    int index, used = 0;
    for (index = 0; index < MAXIMUM_NUMBER_OF_NAV_POINTS; index++) used += nav_points.nav_points[index].type != NONE;
    return used;
}

static int activate(short nav_index, short type, long reference_index)
{
    memset(&nav_points, 0xff, sizeof(nav_points));
    hud_activate_nav_point(nav_index, 0, type, reference_index, 0.f);
    return nav_points_used();
}

int main(int argc, char **argv)
{
    static struct hud_waypoint_arrow arrows[2];
    static const short damaged[] = { 2, NONE, 0x7fff, -0x8000 };
    unsigned index;
    (void)argc;
    hud_globals->waypoint.arrows.count = 2;
    hud_globals->waypoint.arrows.address = arrows;
    if (strcmp(argv[1], "valid") == 0)
    {
        scripted_hud_set_state_message(1);
        expect("help message shown", messaging_storage.help_message == &messages[1], 1);
        scripted_hud_set_objective(0);
        expect("objective shown", messaging_storage.objective.message == &messages[0], 1);
        expect("both sent to other players", noted, 2);
        /* a message with no elements has no first one, whichever it names: it is no objective, and nothing is read */
        messages[1].element_start_index = 9;
        messages[1].element_count = 0;
        scripted_hud_set_objective(1);
        expect("objective kept", messaging_storage.objective.message == &messages[0], 1);
        messages[1].element_start_index = 1;
        messages[1].element_count = 1;
        noted = 2;
        expect("a flag's nav point", activate(1, _hud_nav_point_type_flag, 1), 1);
        expect("an object's nav point", activate(0, _hud_nav_point_type_object, 0x12340005), 1);
    }
    else
    {
        for (index = 0; index < sizeof(damaged) / sizeof(damaged[0]); index++)
        {
            messaging_storage.help_message = NULL;
            scripted_hud_set_state_message(damaged[index]);
            expect("help message left alone", messaging_storage.help_message == NULL, 1);
            scripted_hud_set_objective(damaged[index]);
            expect("nothing sent to other players", noted, 0);
            if (damaged[index] != NONE)
            {
                expect("an arrow the HUD does not have", activate(damaged[index], _hud_nav_point_type_flag, 0), 0);
                expect("a flag the scenario does not have", activate(0, _hud_nav_point_type_flag, damaged[index]), 0);
            }
        }
        /* a scenario without messages reads none, whatever the index */
        scenario.hud_messages.index = NONE;
        scripted_hud_set_state_message(5);
        scripted_hud_set_objective(5);
        /* no HUD globals: no arrow is one of theirs */
        hud_globals = NULL;
        expect("no HUD globals", activate(0, _hud_nav_point_type_object, 0x12340005), 0);
    }
    return 0;
}
'''


def probe() -> str:
    messaging = probe_source.read(MESSAGING)
    checked = [name for name in ("scripted_hud_message_index_valid",) if probe_source.defined_in(messaging, name)]
    return "\n".join((
        PRELUDE,
        *(probe_source.function(MESSAGING, name)
          for name in (*checked, "scripted_hud_set_state_message", "scripted_hud_set_objective")),
        probe_source.function(NAV_POINTS, "hud_activate_nav_point"),
        TESTS,
    ))


@pytest.fixture(scope="module")
def binary():
    with tempfile.TemporaryDirectory(prefix="script-hud-indexes-") as tmp:
        path = Path(tmp) / "test.c"
        output = Path(tmp) / "test"
        path.write_text(probe(), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True,
                 relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_messages_and_nav_points_the_map_has_are_shown(binary):
    result = run(binary, "valid")
    assert result.returncode == 0, result.stdout + result.stderr


def test_messages_and_nav_points_the_map_does_not_have_are_skipped(binary):
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
