"""The blended camera: its kept pair is judged once, stays one tick apart after a frame that runs two ticks, and a
cut is drawn as the observer stands. Drives the real `render_interpolation_blended_camera`."""
from test_camera_carrier import run_camera

# (the camera here rides nothing: a camera flown by hand, judged and drawn in the world; `test_camera_carrier.py` has
# the camera on a carrier)
PROGRAM = r'''
static int failures;
static void check(int ok, char const *what, double value)
{
    if (!ok) { printf("FAIL %s (%g)\n", what, value); failures++; }
}
static struct observer_result observer;
/* a frame drawn at tick, t of the way to the next: the camera it draws */
static struct observer_result const *frame(long tick, real t, real x, real yaw)
{
    interpolation_rendering = TRUE;
    camera_kind = _director_camera_kind_flying;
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
    return run_camera(tmp_path, PROGRAM, ("source",) + tuple(mutate) if mutate else None)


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


def test_each_camera_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (old, new, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run(folder, (old, new))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]
