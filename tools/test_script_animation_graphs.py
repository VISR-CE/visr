#!/usr/bin/env python3
"""A script that plays an animation from a graph the map does not have gets the answer it always got, without a halt.

The class: a check in front of every script call can only give the type's default. Playing an animation over an empty
object list answers TRUE whatever the graph, so the functions that open a graph check it themselves: they are compiled
here from the sources, over a tag table that ends the test when a tag that is no animation graph is opened.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

UNITS = "source/units/units.c"
UNIT_SCRIPTING = "source/units/unit_scripting_commands.c"
SCENERY = "source/objects/scenery.c"
CAMERA = "source/camera/camera_scripting.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
/* the game's long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define TICKS_PER_SECOND 30
#define FLAG(bit) (1 << (bit))
#define SET_FLAG(flags, bit, on) ((on) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index)))
enum { GRAPH = 7, GRAPH_TAG = 'antr', UNIT = 3 };
#define ANIMATION_GRAPH_TAG GRAPH_TAG
enum { _animation_base, _animation_overlay, _unit_state_user_animation = 1, _camera_script_mode_animation,
    _motion_camera_event_script_animation,
    _unit_animation_postpone_weapon_ik_until_interpolation_ends_bit = 2 };
struct tag_block { long count; };
struct animation
{
    char name[32];
    short type, frame_count, private_key_frame_index, runtime_parent_animation_index;
};
struct animation_graph { struct tag_block nodes, animations; };
struct animation_state { short index, frame_index; };
struct object_data { long flags; struct { struct animation_state state; long animation_graph_index; } animation; };
struct unit_datum
{
    long definition_index;
    struct object_data object;
    struct { struct { short state, flags; } animation; long player_index; } unit;
};
struct scenery_datum { long flags; struct { struct object_data object; } object; };
static struct
{
    short camera_point_index, mode, animation_index;
    long relative_object_index, animation_graph_index;
    boolean first_update;
    real field_of_view, timer;
} camera_script_globals;
static long camera_script_ticks;
static struct animation_graph graph = {{1}, {1}};
static struct animation wave = {"wave", _animation_base, 60, 0, 0};
static struct unit_datum the_unit;
static struct scenery_datum the_scenery;
static long listed_unit = NONE, started;

static void *element(struct tag_block *block, long index)
{
    if (index < 0 || index >= block->count) exit(3);
    return &wave;
}
static boolean tag_index_is_group(long tag_index, long group_tag)
{
    return tag_index == GRAPH && group_tag == GRAPH_TAG;
}
static struct animation_graph *animation_graph_definition_get(long index)
{
    if (index != GRAPH) { fprintf(stderr, "opened tag %d as an animation graph\n", index); exit(2); }
    return &graph;
}
static int _stricmp(char const *a, char const *b)
{
    for (; *a && *a == *b; a++, b++) {}
    return *a - *b;
}
static short animation_graph_get_animation_by_name(long index, char const *name)
{
    (void)animation_graph_definition_get(index);
    return _stricmp(name, wave.name) ? NONE : 0;
}
static short animation_choose_random_permutation_internal(boolean local, long index, short animation_index)
{
    (void)local; (void)index;
    return animation_index;
}
static boolean unit_scripting_missing(long unit_index) { return unit_index == NONE; }
static struct unit_datum *unit_get(long unit_index) { (void)unit_index; return &the_unit; }
static struct unit_datum *unit_try_and_get(long unit_index) { return unit_index == NONE ? 0 : &the_unit; }
static void *unit_definition_get(long index) { (void)index; return 0; }
static struct scenery_datum *scenery_get(long index) { (void)index; return &the_scenery; }
static char const *tag_get_name(long index) { (void)index; return "graph"; }
static void console_warning(char const *format, ...) { (void)format; }
static void network_coop_note_scenery_animation(long object_index, long graph_index, short animation, short frame)
{
    (void)object_index; (void)graph_index; (void)animation; (void)frame;
}
static void camera_script_shot(int event) { (void)event; }
static long object_list_get_first(long list, long *reference) { (void)list; (void)reference; return listed_unit; }
static long object_list_get_next(long list, long *reference) { (void)list; (void)reference; return NONE; }
static void object_start_interpolation(long index, short ticks) { (void)index; (void)ticks; }
static void unit_set_animation(long index, long graph_index, short animation)
{
    (void)index; (void)graph_index; (void)animation;
    started++;
}
static void object_compute_node_matrices_recursive(long index) { (void)index; }
static void network_coop_note_unit_animation(long index, long graph_index, short animation, boolean interpolate)
{
    (void)index; (void)graph_index; (void)animation; (void)interpolate;
}
static void network_actors_note_user_animation(long index, long graph_index, short animation, boolean interpolate)
{
    (void)index; (void)graph_index; (void)animation; (void)interpolate;
}
'''

TESTS = r'''
static int failures;
static void expect(char const *what, long found, long wanted)
{
    if (found == wanted) return;
    fprintf(stderr, "%s: %d, not %d\n", what, found, wanted);
    failures++;
}
int main(void)
{
    /* no tag, a tag of another kind or past the table */
    static long const bad[] = {NONE, 9, 0x65660002};
    unsigned i;
    for (i = 0; i < sizeof(bad) / sizeof(bad[0]); i++)
    {
        listed_unit = NONE;
        expect("an empty list", unit_scripting_start_user_animation_list(1, bad[i], "wave", FALSE), TRUE);
        listed_unit = UNIT;
        expect("a listed unit", unit_scripting_start_user_animation_list(1, bad[i], "wave", FALSE), FALSE);
        expect("a unit", unit_start_user_animation(UNIT, bad[i], "wave", FALSE), FALSE);
        the_scenery.object.object.animation.state.index = 5;
        scenery_animation_start_private(UNIT, bad[i], "wave", 0);
        expect("the scenery's animation", the_scenery.object.object.animation.state.index, 5);
        camera_script_globals.mode = NONE;
        scripted_camera_set_animation(bad[i], "wave");
        expect("the camera's mode", camera_script_globals.mode, NONE);
    }
    expect("animations started from no graph", started, 0);
    expect("a listed unit and a graph", unit_scripting_start_user_animation_list(1, GRAPH, "wave", FALSE), TRUE);
    expect("animations started", started, 1);
    scenery_animation_start_private(UNIT, GRAPH, "wave", 0);
    expect("the scenery's animation", the_scenery.object.object.animation.state.index, 0);
    scripted_camera_set_animation(GRAPH, "wave");
    expect("the camera's mode", camera_script_globals.mode, _camera_script_mode_animation);
    return failures != 0;
}
'''


def test_an_animation_from_a_graph_the_map_does_not_have(tmp_path):
    program = "\n".join((
        PRELUDE,
        probe_source.function(UNITS, "unit_start_user_animation"),
        probe_source.function(UNIT_SCRIPTING, "unit_scripting_start_user_animation_list"),
        probe_source.function(SCENERY, "scenery_animation_start_private"),
        probe_source.function(CAMERA, "scripted_camera_set_animation"),
        TESTS,
    ))
    path, output = tmp_path / "test.c", tmp_path / "test"
    path.write_text(program, encoding="latin-1")
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True,
             relaxed=["unused-function", "multichar", "four-char-constants"])
    result = subprocess.run([str(output)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
