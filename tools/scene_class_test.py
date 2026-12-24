#!/usr/bin/env python3
"""Compile and exercise the production readers of the loaded level's name in isolation: the frame log's level=
(scene_level), a new level for the stereo film (halo_level_serial) and an automatic recording's map
(input_replay_level). Each must name the map the game loaded, however it was loaded: a network game loads a campaign
level without setting the solo map's name."""

from pathlib import Path
import re
import subprocess
import tempfile

from probekit import source as probe_source


ROOT = Path(__file__).resolve().parents[1]
SCENE_SOURCE = ROOT / "port/linux/game/scene_class.c"
SCENARIO_DEFINITIONS = ROOT / "source/scenario/scenario_definitions.h"


def enum_value(source: str, name: str) -> int:
    value = -1
    for line in source.splitlines():
        item = line.split(",", 1)[0].strip()
        match = re.match(r"(\w+)(?:\s*=\s*(-?\d+))?$", item)
        if not match:
            continue
        value = int(match.group(2)) if match.group(2) is not None else value + 1
        if match.group(1) == name:
            return value
    raise AssertionError(f"Could not find enum value: {name}")


def main() -> None:
    scene_source = SCENE_SOURCE.read_text()
    definitions = SCENARIO_DEFINITIONS.read_text()
    level_name = probe_source.function_in(scene_source, "halo_level_name", "scene_class.c")
    scene_level = probe_source.function_in(scene_source, "scene_level", "scene_class.c")
    level_serial = probe_source.function("port/linux/game/cinematic_screen.c", "halo_level_serial")
    replay_level = probe_source.function("port/linux/game/input_replay_scenario.c", "input_replay_level")
    scenario_solo = enum_value(definitions, "_scenario_type_solo")
    scenario_multiplayer = enum_value(definitions, "_scenario_type_multiplayer")
    scenario_menu = enum_value(definitions, "_scenario_type_main_menu")

    harness = f"""
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum {{ _scenario_type_solo = {scenario_solo},
       _scenario_type_multiplayer = {scenario_multiplayer},
       _scenario_type_main_menu = {scenario_menu} }};
struct scenario {{ int type; }};
struct scenario *global_scenario;
static const char *solo_map;
static const char *multiplayer_map;
char *main_get_map_name(void) {{ return (char *)solo_map; }}
static const char *loaded_map = "";
const char *game_loaded_map_name(void) {{ return loaded_map; }}
static struct {{ int local_player_count; }} *players_globals;
static unsigned long random_seed;
static long game_difficulty_level_get(void) {{ return 1; }}
static unsigned long *get_global_random_seed_address(void) {{ return &random_seed; }}
char *main_get_multiplayer_map_name(void) {{ return (char *)multiplayer_map; }}

{level_name}
{scene_level}
{level_serial}
{replay_level}

static void expect_replay_level(const char *expected)
{{
    char actual[32];
    long difficulty, players;
    unsigned long seed;

    input_replay_level(actual, sizeof(actual), &difficulty, &players, &seed);
    if (strcmp(actual, expected) != 0)
    {{
        fprintf(stderr, "expected a recording of '%s', got '%s'\\n", expected, actual);
        abort();
    }}
}}

static void expect_level(const char *expected)
{{
    char actual[32];
    memset(actual, 0xA5, sizeof(actual));
    scene_level(actual, sizeof(actual));
    if (strcmp(actual, expected) != 0)
    {{
        fprintf(stderr, "expected scene label '%s', got '%s'\\n", expected, actual);
        abort();
    }}
}}

int main(void)
{{
    struct scenario scenario = {{0}};
    char tiny[5];

    scenario.type = _scenario_type_multiplayer;
    global_scenario = &scenario;
    solo_map = "levels\\\\c10\\\\c10";
    multiplayer_map = "levels\\\\test\\\\chillout\\\\chillout";
    expect_level("chillout");

    scenario.type = _scenario_type_main_menu;
    multiplayer_map = "levels\\\\test\\\\chillout\\\\chillout";
    expect_level("ui");

    scenario.type = _scenario_type_solo;
    solo_map = "levels\\\\b30\\\\b30";
    expect_level("b30");
    solo_map = "levels/archive/a50";
    expect_level("a50");

    /* a campaign level loaded by a network game: the solo name is the last one played here */
    {{
        unsigned long serial;

        solo_map = "levels\\\\b30\\\\b30";
        multiplayer_map = "levels\\\\a30\\\\a30";
        loaded_map = "levels\\\\a30\\\\a30";
        expect_level("a30");
        expect_replay_level("a30");
        serial = halo_level_serial();
        assert(halo_level_serial() == serial);
        loaded_map = "levels\\\\a50\\\\a50";
        expect_level("a50");
        expect_replay_level("a50");
        assert(halo_level_serial() == serial + 1);
        /* the main menu is its own map, whatever was loaded */
        scenario.type = _scenario_type_main_menu;
        expect_level("ui");
        assert(halo_level_serial() == serial + 2);
        loaded_map = "";
    }}

    global_scenario = NULL;
    expect_level("");

    scenario.type = _scenario_type_multiplayer;
    global_scenario = &scenario;
    multiplayer_map = "levels\\\\custom\\\\abcdefghijklmnopqrstuv";
    memset(tiny, 0xA5, sizeof(tiny));
    scene_level(tiny, sizeof(tiny));
    assert(strcmp(tiny, "abcd") == 0);
    assert(tiny[sizeof(tiny) - 1] == '\\0');
    return 0;
}}
"""

    with tempfile.TemporaryDirectory(prefix="scene-class-test-") as temporary:
        c_file = Path(temporary) / "scene_class_test.c"
        executable = Path(temporary) / "scene_class_test"
        c_file.write_text(harness)
        subprocess.run(
            [
                "clang",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(c_file),
                f"--output={executable}",
            ],
            check=True,
        )
        subprocess.run([str(executable)], check=True)
    print("scene_level production-function checks passed")


if __name__ == "__main__":
    main()
