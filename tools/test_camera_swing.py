"""A chase camera swinging behind a vehicle is motion, never a cut: the boom's turn, the vehicle's speed and a blast that
throws it are all drawn between the two kept cameras, at every display rate. Drives the real
`render_interpolation_blended_camera` with a real object record as the carrier."""
import pytest

from test_camera_carrier import run_camera

PROGRAM = r'''
#define VEHICLE 1
static int failures;
static struct observer_result observer;

/* A vehicle turns TURN degrees a tick, reached from rest by 20 degrees a tick more each tick, driving SPEED a tick, and
is thrown THROWN a tick sideways from its sixth tick on (the largest step a blast gives is about 0.5, motion_verdict.h);
the camera is BOOM behind it and looks along it. RATE frames a second over a 30 Hz tick. Every frame must
be between the two kept cameras, and no frame may turn or move the view by more than its share of a tick */
static void swing(int rate, real boom, real turn, real speed, real thrown)
{
    struct interpolated_camera *camera = &interpolated_cameras[0];
    int per_tick = rate / 30, tick, index;
    real x = 0, y = 0, yaw = 0, turning = 0, turn_most = turn * 1.5f / (real)per_tick;
    real before = 0;
    char name[128];

    snprintf(name, sizeof name, "%d Hz, boom %g, %g degrees, speed %g, thrown %g", rate, boom, turn, speed, thrown);
    world_detach_all();
    if (!interpolated_objects)
        interpolated_objects = calloc(MAXIMUM_INTERPOLATED_OBJECTS, sizeof(*interpolated_objects));
    for (index = 0; index < MAXIMUM_INTERPOLATED_OBJECTS; index++)
        interpolated_objects[index].object_index = NONE;
    memset(interpolated_cameras, 0, sizeof interpolated_cameras);
    camera_kind = _director_camera_kind_following;
    player_unit = VEHICLE;
    dead_unit = script_object = deleted_object = NONE;
    facing_posed = FALSE;
    interpolation_rendering = TRUE;
    config_revision++;
    for (tick = 0; tick < 24; tick++)
    {
        long previous_tick = interpolation_tick++;
        real_matrix4x3 root;
        real c, s;

        if (tick > 2)
            yaw += (turning = turning + 20.0f < turn ? turning + 20.0f : turn) * 3.14159265f / 180.0f;
        c = (real)cos(yaw); s = (real)sin(yaw);
        x += speed * c; y += speed * s;
        if (tick > 5)
            y += thrown;
        memset(&root, 0, sizeof root);
        root.scale = 1; root.up.k = 1;
        root.forward.i = c; root.forward.j = s;
        root.left.i = -s; root.left.j = c;
        root.position.x = x; root.position.y = y;
        object_snapshot(&interpolated_objects[VEHICLE], VEHICLE, NONE, &root, 1, previous_tick, NULL, NONE, NULL);
        for (index = 0; index < per_tick; index++)
        {
            struct observer_result const *drawn;
            real_matrix4x3 const *nodes;
            real drawn_yaw, off;

            interpolation_fraction = (real)index / (real)per_tick;
            memset(&observer, 0, sizeof observer);
            observer.position.x = x - boom * c; observer.position.y = y - boom * s; observer.position.z = 1;
            observer.forward.i = c; observer.forward.j = s;
            observer.up.k = 1; observer.field_of_view = 1.2f;
            drawn = render_interpolation_blended_camera(0, &observer);
            if (tick < 2)
                continue;
            if (camera->step.draw != _motion_camera_draw_blend)
            {
                printf("FAIL %s: cut (%s) at tick %d\n", name, motion_camera_draw_name(camera->step.draw), tick);
                failures++;
                return;
            }
            /* the boom's length from the vehicle as this frame draws it: shorter by the chord's sagitta at most */
            nodes = render_interpolation_object_node_matrices(VEHICLE);
            off = (real)hypot(drawn->position.x - nodes[0].position.x, drawn->position.y - nodes[0].position.y);
            if (!(off <= boom * 1.001f && off >= boom * (real)cos(turn * 3.14159265f / 360.0f) * 0.999f))
            {
                printf("FAIL %s: off the vehicle as drawn by %g at tick %d\n", name, off, tick);
                failures++;
                return;
            }
            drawn_yaw = (real)(atan2(drawn->forward.j, drawn->forward.i) * 180.0 / 3.14159265);
            if (tick > 2 && fabs(remainder(drawn_yaw - before, 360.0)) > turn_most + 0.01f)
            {
                printf("FAIL %s: the view turned %g in a frame at tick %d\n", name, drawn_yaw - before, tick);
                failures++;
                return;
            }
            before = drawn_yaw;
        }
    }
}

int main(void)
{
    static const int rates[] = { 60, 90, 120 };
    static const real booms[] = { 2.0f, 4.0f, 7.0f }, turns[] = { 2.0f, 6.1f, 15.0f, 30.0f };
    int rate, boom, turn;

    for (rate = 0; rate < 3; rate++)
        for (boom = 0; boom < 3; boom++)
            for (turn = 0; turn < 4; turn++)
            {
                swing(rates[rate], booms[boom], turns[turn], 0.0f, 0.0f);
                swing(rates[rate], booms[boom], turns[turn], 1.2f, 0.0f);
                swing(rates[rate], booms[boom], turns[turn], 0.4f, 0.9f);
            }
    puts(failures ? "FAILED" : "ok");
    return failures != 0;
}
'''

# what kept the swing whole, broken, and what the harness must then say
MUTATIONS = {
    "the pair is judged by the camera's place from its vehicle": (
        "source",
        "camera->carried = camera->has_previous && carrier && camera->previous_carrier == camera->latest_carrier;",
        "camera->carried = FALSE;", "speed 1.2, thrown 0: off the vehicle"),
    "a step that goes on from the one before it is motion": (
        "header", "goes_on = by_tick || by_time;", "goes_on = 0;", "speed 0, thrown 0: cut"),
}


def test_a_swinging_chase_camera_is_never_a_cut(tmp_path):
    result = run_camera(tmp_path, PROGRAM)
    assert result.returncode == 0 and result.stdout.endswith("ok\n"), result.stdout + result.stderr


@pytest.mark.parametrize("rule", MUTATIONS)
def test_the_swing_needs_each_rule(tmp_path, rule):
    *mutate, said = MUTATIONS[rule]
    result = run_camera(tmp_path, PROGRAM, tuple(mutate))
    assert result.returncode and said in result.stdout, result.stdout + result.stderr
