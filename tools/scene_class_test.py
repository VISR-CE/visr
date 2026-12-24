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
    map_name = probe_source.function("source/game/game.c", "game_options_map_name")
    game_globals = "\n".join(probe_source.structure("source/game/game.c", name)
                             for name in ("game_options", "game_runtime_globals_prefix"))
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
typedef int boolean;
typedef float real;
{game_globals}
static struct game_runtime_globals_prefix runtime;
static struct game_runtime_globals_prefix *game_globals = &runtime;
static struct {{ int local_player_count; }} *players_globals;
static unsigned long random_seed;
static long game_difficulty_level_get(void) {{ return 1; }}
static unsigned long *get_global_random_seed_address(void) {{ return &random_seed; }}
{map_name}

static void load(const char *name) {{ strcpy(runtime.options.map_name, name); }}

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
    load("levels\\\\test\\\\chillout\\\\chillout");
    expect_level("chillout");

    scenario.type = _scenario_type_main_menu;
    expect_level("ui");

    scenario.type = _scenario_type_solo;
    load("levels\\\\b30\\\\b30");
    expect_level("b30");
    load("levels/archive/a50");
    expect_level("a50");

    /* one level after another, as a co-op game loads them; the name holds from before the map has loaded, so a
       level counts as new once */
    {{
        unsigned long serial;

        load("levels\\\\a30\\\\a30");
        expect_level("a30");
        expect_replay_level("a30");
        serial = halo_level_serial();
        runtime.map_loaded = 1;
        assert(halo_level_serial() == serial);
        runtime.map_loaded = 0;
        load("levels\\\\a50\\\\a50");
        expect_level("a50");
        expect_replay_level("a50");
        assert(halo_level_serial() == serial + 1);
        runtime.map_loaded = 1;
        assert(halo_level_serial() == serial + 1);
        /* the main menu is its own map, whatever was loaded */
        scenario.type = _scenario_type_main_menu;
        expect_level("ui");
        assert(halo_level_serial() == serial + 2);
    }}

    global_scenario = NULL;
    expect_level("");

    scenario.type = _scenario_type_multiplayer;
    global_scenario = &scenario;
    load("levels\\\\custom\\\\abcdefghijklmnopqrstuv");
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
