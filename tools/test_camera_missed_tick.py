"""The blended camera: its kept pair is judged once, stays one tick apart after a frame that runs two ticks, and a
cut is drawn as the observer stands. Drives the real `render_interpolation_blended_camera`."""
from pathlib import Path
import subprocess

import pytest

from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "port/linux/game/render_interpolation.c"
HEADER = ROOT / "port/linux/game/motion_verdict.h"
NAMES = ["lerp", "point_lerp", "vector_length", "vector_nlerp", "correction_significant", "correction_drawn",
         "distance_squared", "trace_yaw", "trace_camera", "vector_turn_about_up", "camera_facing_at", "camera_judge",
         "camera_blends", "camera_previous_one_tick_back", "render_interpolation_blended_camera"]

PROGRAM = r'''
#include <math.h>
#include <stdio.h>
#include <string.h>
typedef float real;
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define _pi 3.14159265358979f
#define MAXIMUM_LOCAL_PLAYERS 4
#define CORRECTION_NEGLIGIBLE 0.001f
#define CORRECTION_DECAY 0.8f
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
static real_vector3d const zero_vector, *global_zero_vector3d = &zero_vector;
#include "MOTION_VERDICT_H"
struct observer_result { real_point3d position; real_vector3d forward, up; real field_of_view; };
struct interpolated_camera {
    long tick; boolean valid, has_previous;
    struct observer_result previous, latest, blended;
    real_vector3d correction, correction_pending;
    real previous_head_yaw, latest_head_yaw;
    boolean previous_facing_posed, latest_facing_posed;
    struct motion_camera_step step;
};
static struct interpolated_camera interpolated_cameras[MAXIMUM_LOCAL_PLAYERS];
static long interpolation_tick;
static real interpolation_fraction;
static boolean interpolation_rendering = TRUE;
static double frame_lead_milliseconds, frame_lead_average_milliseconds;
/* the game around the camera: the head's yaw as the look has taken it, and whether the camera is posed from the facing */
static real head_yaw;
static boolean facing_posed = TRUE;
static char const *noted;
static real halo_stereo_head_yaw_taken(void) { return head_yaw; }
static boolean camera_facing_posed(short local_player_index) { (void)local_player_index; return facing_posed; }
static void camera_noted(real yaw, char const *source, boolean holds) { (void)yaw; (void)holds; noted = source; }
static int halo_frame_trace_enabled(void) { return 0; }
static double halo_frame_trace_milliseconds(void) { return 0; }
void platform_log(char const *format, ...);
/* FUNCTIONS */
static int failures;
static void check(int ok, char const *what, double value)
{
    if (!ok) { printf("FAIL %s (%g)\n", what, value); failures++; }
}
static struct observer_result observer;
/* a frame drawn at tick, t of the way to the next: the camera it draws */
static struct observer_result const *frame(long tick, real t, real x, real yaw)
{
    interpolation_tick = tick; interpolation_fraction = t;
    memset(&observer, 0, sizeof observer);
    observer.position.x = x;
    observer.forward.i = (real)cos(yaw); observer.forward.j = (real)sin(yaw);
    observer.up.k = 1; observer.field_of_view = 1.2f;
    return render_interpolation_blended_camera(0, &observer);
}
int main(void)
{
    /* ticks run before each frame: 60 fps with a 30 Hz tick, one frame late */
    int cadence[] = {1, 0, 1, 0, 2, 0, 0, 1, 0, 3, 0, 1, 0};
    real t[] = {0.0f, 0.5f, 0.0f, 0.5f, 0.1f, 0.6f, 0.9f, 0.0f, 0.5f, 0.2f, 0.7f, 0.0f, 0.5f};
    real speed = 0.4f; /* world units a tick: a warthog at speed */
    struct interpolated_camera *camera = &interpolated_cameras[0];
    struct observer_result const *drawn;
    long tick = 10;
    int index;

    for (index = 0; index < (int)(sizeof cadence / sizeof *cadence); index++)
    {
        tick += cadence[index];
        drawn = frame(tick, t[index], tick * speed, 0);
        if (!camera->has_previous) continue;
        /* the vehicle: its two snapshots one tick apart */
        check(fabsf(lerp((tick - 1) * speed, tick * speed, t[index]) - drawn->position.x) < 1e-4f,
            "missed tick: the camera is drawn where its vehicle is, at frame", index);
        check(fabsf(drawn->forward.i - 1) < 1e-6f, "missed tick: the facing holds, at frame", index);
    }
    /* a fast camera (2 units a tick) over a frame that ran two ticks: 4 units between the two kept cameras, which
    is no cut, and the earlier is brought one tick back */
    frame(tick + 1, 0, 100, 0);
    frame(tick + 2, 0, 102, 0);
    drawn = frame(tick + 4, 0.5f, 106, 0);
    check(drawn != &observer && fabsf(drawn->position.x - 105.0f) < 1e-4f, "fast camera: blended one tick back over a two-tick frame", drawn->position.x);
    /* a cut (teleport) is drawn as the observer stands, over one tick or two, on every frame of the tick */
    drawn = frame(tick + 6, 0.5f, 200, 0);
    check(drawn == &observer, "cut: a teleport over two ticks is drawn as the observer stands", drawn->position.x);
    check(frame(tick + 6, 0.9f, 200, 0) == &observer, "cut: and on the tick's later frames", 0);
    check(frame(tick + 7, 0.5f, 203.5f, 0) == &observer, "cut: a teleport over one tick", 0);
    check(frame(tick + 8, 0.5f, 204, 0) != &observer, "cut: the tick after a cut blends again", 0);
    /* a change of posing (a respawn, a seat) on a frame that ran two ticks: held to one tick's limits, so 4 units
    is a cut there, and a pair under them is blended from where the earlier was kept */
    facing_posed = FALSE;
    drawn = frame(tick + 10, 0.5f, 208, 0);
    check(drawn == &observer, "posing: a change of posing over two ticks is held to one tick's limits", drawn->position.x);
    frame(tick + 11, 0, 208, 0);
    facing_posed = TRUE;
    drawn = frame(tick + 13, 0.5f, 210, 0);
    check(drawn != &observer && fabsf(drawn->position.x - 209.0f) < 1e-4f, "posing: under the limits the earlier stays where it was kept", drawn->position.x);
    /* the head turns 80 degrees between two kept cameras posed from the facing: the head's turn, no cut, and both
    hold the head yaw as of the frame */
    frame(tick + 14, 0, 210, 0);
    head_yaw = 1.4f;
    drawn = frame(tick + 15, 0.5f, 210, 1.4f);
    check(drawn != &observer && fabsf(drawn->forward.i - (real)cos(1.4)) < 1e-4f, "head: the head's own turn is no cut", drawn->forward.i);
    /* a camera not drawn for a while (a loading screen): what was kept is no history */
    drawn = frame(tick + 15 + MOTION_CAMERA_MAXIMUM_TICKS + 1, 0.5f, 210, 1.4f);
    check(drawn == &observer && camera->step.draw == _motion_camera_draw_no_history, "old: a camera kept long ago is no history", camera->step.draw);
    puts(failures ? "FAILED" : "ok");
    return failures != 0;
}
'''


def run(tmp_path, mutate=None):
    source = SOURCE.read_text()
    if mutate:
        old, new = mutate
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    program = PROGRAM.replace("MOTION_VERDICT_H", str(HEADER))
    program = program.replace("/* FUNCTIONS */", "\n".join(
        probe_source.function_in(source, name, which=-1 if name == "render_interpolation_blended_camera" else None)
        for name in NAMES))
    c = tmp_path / "camera.c"
    binary = tmp_path / "camera"
    c.write_text(program)
    cc.build([c], output=binary, relaxed=["unused-function"], port_stubs=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_camera_previous_is_one_tick_old(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0 and result.stdout.endswith("ok\n"), result.stdout + result.stderr


MUTATIONS = {
    "each frame reads the pair's verdict": (
        "\tif (!camera_blends(camera))\n\t{", "\tif (!camera->has_previous)\n\t{", "cut: a teleport over two ticks"),
    "the earlier sample is brought one tick back": (
        "\tcamera_previous_one_tick_back(camera);\n\t}", "\t}", "missed tick: the camera is drawn where its vehicle is"),
    "the verdict is told of a change of posing": (
        "pair.posing_changed = camera->previous_facing_posed != camera->latest_facing_posed;", "pair.posing_changed = 0;",
        "posing: a change of posing over two ticks"),
    "the verdict judges the facing with the head's turn taken out": (
        "camera_facing_at(camera->previous_facing_posed, camera->previous_head_yaw, camera->latest_head_yaw, &forward, NULL);", "",
        "head: the head's own turn is no cut"),
}


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_each_camera_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (old, new, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run(folder, (old, new))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]
