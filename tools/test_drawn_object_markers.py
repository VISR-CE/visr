"""What a frame places on a drawn object is placed from the object as drawn, not from its tick state.

Frames between the ticks draw an object between its last two ticks. A waypoint or a shadow's volume
placed from the latest tick's `bounding_sphere_center` runs up to a tick's motion ahead of it. This
runs the real goal and bounding sphere functions over an accelerating, turning object, in the game's
order (the goals are set before the tick moves the objects), at 60, 90 and 120 frames a second.
"""
import pytest

from test_network_controller_aim import ROOT, run_probe
from probekit import source as probe_source

ENGINE = ROOT / "source/game/game_engine.c"
OBJECTS = ROOT / "source/objects/objects.c"

PROLOGUE = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof((a)[0])))
#define VALID_INDEX(i, n) ((i) >= 0 && (i) < (n))
#define match_assert(file, line, value) assert(value)
typedef struct { float x, y, z; } real_point3d;
typedef struct { float i, j, k; } real_vector3d;
typedef struct { float scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
struct object_datum { long definition_index; struct { real_point3d bounding_sphere_center; int node_matrices; } object; };
struct object_definition { struct { real_point3d bounding_offset; } object; };
static struct object_datum object;
static struct object_definition definition = { { { 0.1f, 0.2f, 0.4f } } };
static real_matrix4x3 before, now, blended;
static boolean drawing;
static struct object_datum *object_get(long i) { assert(i == 7); return &object; }
static struct object_definition *object_definition_get(long i) { (void)i; return &definition; }
static void *object_header_block_get(long i, int const *block) { assert(i == 7); (void)block; return &now; }
static short find_nav_point(char const *name) { (void)name; return 0; }
static real_matrix4x3 *render_interpolation_object_node_matrices(long i) { assert(i == 7); return drawing ? &blended : NULL; } /* fake: the blend is this test's input */
'''

EPILOGUE = r'''
static void pose(real_matrix4x3 *m, float t)
{
    float yaw = 0.2f * t;
    memset(m, 0, sizeof *m);
    m->scale = 1.f;
    m->forward.i = cosf(yaw); m->forward.j = sinf(yaw);
    m->left.i = -sinf(yaw); m->left.j = cosf(yaw);
    m->up.k = 1.f;
    /* falling and speeding up, as a dropped flag does */
    m->position.x = 0.3f * t; m->position.y = 0.05f * t * t; m->position.z = 50.f - 0.04f * t * t;
}

static void tick(int n)
{
    before = now;
    pose(&now, (float)n);
    matrix4x3_transform_point(&now, &definition.object.bounding_offset, &object.object.bounding_sphere_center);
}

static float apart(real_point3d a, real_point3d b)
{
    return sqrtf((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) + (a.z - b.z) * (a.z - b.z));
}

int main(void)
{
    static int const frames[] = { 2, 3, 4 };
    int rate, n, f;

    for (rate = 0; rate < NUMBEROF(frames); rate++)
    {
        drawing = FALSE;
        tick(0);
        tick(1);
        for (n = 2; n < 40; n++)
        {
            real_point3d goal, center, expected;

            /* game_update: the engine sets the goal, then the objects move */
            drawing = FALSE;
            expected = object.object.bounding_sphere_center;
            game_engine_set_goal_position(0, &expected, 0.f, "target", NONE, NONE, NONE);
            /* with no object named, the goal is where it was set */
            game_engine_get_goal_position(&goal, 0);
            expected.z += 0.63f;
            assert(apart(goal, expected) < 0.0001f);
            game_engine_set_goal_object(0, 7);
            tick(n);
            /* while a tick runs, both are the tick's own */
            game_engine_get_goal_position(&goal, 0);
            assert(apart(goal, expected) < 0.0001f);
            object_get_drawn_bounding_sphere_center(7, &center);
            assert(apart(center, object.object.bounding_sphere_center) == 0.f);

            for (f = 0; f < frames[rate]; f++)
            {
                float fraction = (float)f / (float)frames[rate];
                real_point3d drawn;

                drawing = TRUE;
                pose(&blended, (float)(n - 1) + fraction);
                blended.position.x = before.position.x + (now.position.x - before.position.x) * fraction;
                blended.position.y = before.position.y + (now.position.y - before.position.y) * fraction;
                blended.position.z = before.position.z + (now.position.z - before.position.z) * fraction;
                matrix4x3_transform_point(&blended, &definition.object.bounding_offset, &drawn);
                object_get_drawn_bounding_sphere_center(7, &center);
                assert(apart(center, drawn) < 0.0001f);
                game_engine_get_goal_position(&goal, 0);
                goal.z -= 0.63f;
                /* (the offset turns with the object by a tick at most) */
                if (apart(goal, drawn) > 0.06f)
                {
                    fprintf(stderr, "waypoint %f from the drawn object at tick %d + %f\n", apart(goal, drawn), n, fraction);
                    return 4;
                }
            }
        }
        /* a goal set again with no object forgets the last one */
        game_engine_set_goal_position(0, &before.position, 0.f, "target", NONE, NONE, NONE);
        {
            real_point3d goal;
            game_engine_get_goal_position(&goal, 0);
            assert(fabsf(goal.x - before.position.x) < 0.0001f);
        }
    }
    return 0;
}
'''


def program(engine: str) -> str:
    objects = OBJECTS.read_text()
    return "\n".join([
        PROLOGUE,
        probe_source.structure(ENGINE, "netgame_goal"),
        "static struct netgame_goal global_goal[4];",
        "static long global_goal_object_index[NUMBEROF(global_goal)];",
        "static real_vector3d global_goal_object_offset[NUMBEROF(global_goal)];",
        probe_source.inline(ROOT / "source/math/real_math.h", "point_from_line3d"),
        probe_source.inline(ROOT / "source/math/real_math.h", "vector_from_points3d"),
        probe_source.function(ROOT / "source/math/matrix_math.c", "matrix4x3_transform_point"),
        probe_source.function_in(objects, "object_get_drawn_bounding_sphere_center"),
        probe_source.function_in(engine, "game_engine_get_goal_position"),
        probe_source.function_in(engine, "game_engine_set_goal_object"),
        probe_source.function_in(engine, "game_engine_set_goal_position"),
        EPILOGUE,
    ])


def test_the_waypoint_and_the_sphere_stay_on_the_drawn_object(tmp_path):
    run_probe(tmp_path, "drawn_object_markers", program(ENGINE.read_text()))


def test_negative_control_a_correction_from_the_tick_state_lags(tmp_path):
    engine = ENGINE.read_text()
    placed = "point_from_line3d(&drawn->position, &global_goal_object_offset[index], 1.f, position);"
    lagging = engine.replace(
        placed,
        "real_matrix4x3 *tick = object_header_block_get(object_index, 0);\n"
        "position->x += drawn->position.x - tick->position.x;\n"
        "position->y += drawn->position.y - tick->position.y;\n"
        "position->z += drawn->position.z - tick->position.z;")
    assert lagging != engine, "the placement was not found"
    with pytest.raises(AssertionError, match="from the drawn object"):
        run_probe(tmp_path, "drawn_object_markers_lagging", program(lagging))


# a goal set from what an object carries: its sphere, or an item's place even in a hand
FROM_AN_OBJECT = ("object.bounding_sphere_center", "item_get_position_even_if_in_inventory")


def test_every_goal_set_from_an_object_names_it():
    found = 0
    for path in sorted((ROOT / "source/game").glob("game_engine_*.c")):
        text = path.read_text()
        for name, _, brace, end in probe_source.definitions(text):
            calls = text[brace:end].split("game_engine_set_goal_position(")
            for before, after in zip(calls, calls[1:]):
                arguments = after.split(");", 1)[0]
                from_item = "&position" in arguments and FROM_AN_OBJECT[1] in before
                if FROM_AN_OBJECT[0] in arguments or from_item:
                    found += 1
                    assert "game_engine_set_goal_object(" in after, f"{path.name}: {name}"
    assert found == 4, "the goals set from an object changed: check each names its object"


@pytest.mark.parametrize("path, name", [
    ("source/interface/hud_nav_points.c", "hud_render_nav_points"),
    ("source/interface/hud_nav_points.c", "hud_update_nav_point_local_player"),
    ("source/render/render_objects.c", "render_object"),
    ("source/render/render_objects.c", "render_object_list"),
    ("source/render/render_objects.c", "render_object_shadow_begin"),
])
def test_what_a_frame_places_on_an_object_uses_its_drawn_center(path, name):
    body = probe_source.body(ROOT / path, name)
    assert "object_get_drawn_bounding_sphere_center" in probe_source.called_names(body)
