#!/usr/bin/env python3
"""A script function that answers an index its scenario does not have keeps its answer, and none of them halts.

The class: a check in front of every script call can only give the type's default, and for some functions that is not
what a call with no element gave. No camera point gives the visible area back to the camera, the line of no conversation
is 999, and no trigger volume holds a point. `test_script_index_arguments.py` covers which types reach their functions;
this covers the functions, compiled from the sources over a scenario with one camera point and one trigger volume.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

CAMERA = "source/camera/camera_scripting.c"
OBJECTS = "source/objects/objects.c"
OBJECTS_HEADER = "source/objects/objects.h"
CONVERSATIONS = "source/ai/ai_communication.c"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
/* the game's long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned short word;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real yaw, pitch, roll; } real_euler_angles3d;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define TICKS_PER_SECOND 30
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index), sizeof(type)))
struct tag_block { long count; void *address; };
struct scenario_cutscene_camera_point
{
    char name[32];
    real_point3d position;
    real_euler_angles3d orientation;
    real field_of_view;
};
struct scenario { struct tag_block cutscene_camera_points; };
static struct scenario_cutscene_camera_point camera_point = { "point", { 1, 2, 3 }, { 0, 0, 0 }, 0 };
static struct scenario scenario = { { 1, &camera_point } };
static struct scenario *global_scenario_get(void) { return &scenario; }
static void *element(struct tag_block const *block, long index, size_t size)
{
    if (index < 0 || index >= block->count) { puts("the game halts on an element past its block"); exit(1); }
    return (char *)block->address + (size_t)index * size;
}
struct location { short cluster_index; };
static void scenario_location_from_point(struct location *location, real_point3d const *point)
{
    (void)point;
    location->cluster_index = 7;
}
enum { _error_silent };
#define error(...) ((void)0)
static struct
{
    short pvs_activation_type;
    union { long object_index; short cluster_index; } pvs_activation;
} the_object_globals, *object_globals = &the_object_globals;

enum { _camera_script_mode_point, _camera_script_mode_other };
enum { _motion_camera_event_script_set };
static struct
{
    short mode, camera_point_index;
    boolean first_update;
    real_point3d point;
    real_vector3d forward, up;
    real field_of_view, timer;
    long relative_object_index;
} camera_script_globals;
static long camera_script_ticks;
static long camera_transition_seconds(word ticks) { return ticks / TICKS_PER_SECOND; }
static real camera_script_coordinate(real value) { return value; }
static real camera_map_field_of_view(real value) { return value; }
static void vectors3d_from_euler_angles3d(real_vector3d *forward, real_vector3d *up, real_euler_angles3d const *angles)
{
    (void)forward, (void)up, (void)angles;
}
static void camera_script_shot(short event) { (void)event; }
static void director_update(real seconds) { (void)seconds; }
static void observer_update(real seconds) { (void)seconds; }

struct conversation_datum { short scenario_conversation_index, line_index; };
static struct conversation_datum conversation = { 1, 4 };
struct data_iterator { int next; };
static void *conversation_data;
static void data_iterator_new(struct data_iterator *iterator, void *data) { (void)data; iterator->next = 0; }
static void *data_iterator_next(struct data_iterator *iterator) { return iterator->next++ ? NULL : &conversation; }
'''

TESTS = r'''
static void expect(char const *what, long got, long wanted)
{
    if (got != wanted) { printf("%s: %d, not %d\n", what, got, wanted); exit(1); }
}

int main(void)
{
    static short const missing[] = { 1, 0x7fff, -2, -0x7fff - 1 };
    unsigned index;

    object_pvs_set_camera_point(0);
    expect("a camera point's area", object_globals->pvs_activation_type, _pvs_activation_cluster);
    expect("a camera point's cluster", object_globals->pvs_activation.cluster_index, 7);
    for (index = 0; index < sizeof(missing) / sizeof(missing[0]); index++)
    {
        object_pvs_set_camera_point(missing[index]);
        expect("a missing camera point's area", object_globals->pvs_activation_type, _pvs_activation_cluster);
    }
    object_pvs_set_camera_point(NONE);
    expect("no camera point's area", object_globals->pvs_activation_type, _pvs_activation_normal);

    camera_script_globals.mode = _camera_script_mode_other;
    camera_script_globals.camera_point_index = 9;
    for (index = 0; index < sizeof(missing) / sizeof(missing[0]); index++) scripted_camera_set(missing[index], 30, NONE);
    scripted_camera_set(NONE, 30, NONE);
    expect("the camera after a missing point", camera_script_globals.camera_point_index, 9);
    expect("the camera's mode after a missing point", camera_script_globals.mode, _camera_script_mode_other);
    scripted_camera_set(0, 30, NONE);
    expect("the camera after a point", camera_script_globals.camera_point_index, 0);
    expect("the camera's mode after a point", camera_script_globals.mode, _camera_script_mode_point);

    expect("the line of a conversation", ai_conversation_line(1), 4);
    expect("the line of no conversation", ai_conversation_line(NONE), 999);
    expect("the line of a missing conversation", ai_conversation_line(0x7fff), 999);
    return 0;
}
'''


def test_functions_answer_an_index_the_scenario_does_not_have(tmp_path):
    program = "\n".join((
        PRELUDE,
        probe_source.enumeration(OBJECTS_HEADER, "_pvs_activation_normal"),
        probe_source.function(OBJECTS, "object_pvs_set_camera_point"),
        probe_source.function(CAMERA, "scripted_camera_set"),
        probe_source.function(CONVERSATIONS, "ai_conversation_line"),
        TESTS,
    ))
    path, output = tmp_path / "test.c", tmp_path / "test"
    path.write_text(program, encoding="latin-1")
    cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
    result = subprocess.run([str(output)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
