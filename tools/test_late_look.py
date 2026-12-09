"""The late look (`late_look` in `render_interpolation.c`, display.late_look).

It carries on only a turn the stick makes: not the head's, not a snap's (the headset's default turn, which taught it a
rate of about 50 rad/s and over-turned the picture by up to 2.9 degrees on the snap frame)."""
import subprocess

import pytest

from probekit import cc, source as probe_source

SOURCE = "port/linux/game/render_interpolation.c"

PROGRAM = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
typedef float real;
typedef int boolean;
#define PIN(v, low, high) ((v) < (low) ? (low) : (v) > (high) ? (high) : (v))
#undef M_PI
#define M_PI 3.14159265358979f
typedef struct { real i, j, k; } real_vector3d;
struct observer_result { real_vector3d forward, up; };
static double clock_ms, read_age = 0.008;
static float head_taken, stick_read = 1.0f, stick_now = 1.0f;
static int turn_kind;
double halo_frame_trace_milliseconds(void) { return clock_ms; }
float halo_look_read_age(void) { return (float)read_age; }
int halo_look_stick_latest(float *rx, float *ry, float *nx, float *ny, float *age)
{ *rx = stick_read; *ry = 0.0f; *nx = stick_now; *ny = 0.0f; *age = (float)read_age; return 1; }
float halo_stereo_head_yaw_taken(void) { return head_taken; }
int halo_stereo_late_look_turn(void) { return turn_kind; }
/* fake: the probe's own settings */
int config_boolean(const char *name) { return name[8] == 'l'; }
extern void platform_log(const char *format, ...);
void observer_up_from_forward(real_vector3d *f, real_vector3d *u) { (void)f; u->i = u->j = 0; u->k = 1; }
/* SECTION */
/* one frame: the facing at yaw (the head's part of it moves head_taken), the late look's yaw less it */
static float frame(float yaw, float head)
{
    struct observer_result camera = {{cosf(yaw), sinf(yaw), 0.0f}, {0, 0, 1}};
    clock_ms += 11.0;
    head_taken = head;
    late_look(&camera);
    return atan2f(camera.forward.j, camera.forward.i) - yaw;
}
/* a frame with the stick at rest: the next scenario starts from this facing and head, not the last one's */
static void settle(float yaw, float head)
{
    stick_read = stick_now = 0.0f;
    frame(yaw, head);
    stick_read = stick_now = 1.0f;
}
int main(void)
{
    float yaw, extra = 0.0f;
    int f;
    /* smooth stick turn, head-driven (1) and not (0): 120 degrees a second at full stick, so 8 ms more is 0.0168 rad */
    for (turn_kind = 0; turn_kind <= 1; turn_kind++) {
        yaw = 0.0f; clock_ms = 1000.0; settle(yaw, 0.0f);
        for (f = 0; f < 6; f++) { yaw += 2.0943951f * 0.011f; extra = frame(yaw, 0.0f); }
        assert(fabsf(extra - 2.0943951f * 0.008f) < 1e-3f);
    }
    /* the head turns while the stick is over: its turn is no rate, so nothing is added */
    turn_kind = 1; yaw = 0.0f; clock_ms = 2000.0; settle(yaw, 0.0f);
    for (f = 0; f < 6; f++) { yaw += 0.02f; extra = frame(yaw, yaw); assert(fabsf(extra) < 1e-6f); }
    /* a smooth stick turn together with a head turn: the rate is the stick's alone */
    yaw = 0.0f; clock_ms = 3000.0; settle(yaw, 0.0f);
    float head = 0.0f;
    for (f = 0; f < 6; f++) { yaw += 2.0943951f * 0.011f + 0.02f; head += 0.02f; extra = frame(yaw, head); }
    assert(fabsf(extra - 2.0943951f * 0.008f) < 1e-3f);
    /* a snap lands (30 degrees in a frame) with the stick over: head-driven snap turn adds nothing, before or after */
    turn_kind = -1; yaw = 0.0f; clock_ms = 4000.0; settle(yaw, 0.0f);
    for (f = 0; f < 6; f++) { if (f == 3) yaw += 0.5235988f; extra = frame(yaw, 0.0f); assert(fabsf(extra) < 1e-6f); }
    puts("ok");
    return 0;
}
'''




@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_late_look_carries_on_only_the_sticks_smooth_turn(tmp_path):
    section = probe_source.region(SOURCE, "look timing")
    probe = tmp_path / "late_look_probe.c"
    probe.write_text(PROGRAM.replace("/* SECTION */", section))
    binary = cc.build([probe], output=tmp_path / "late-look-probe", sanitize=True, includes=["port/linux/game"],
                      relaxed=["unused-function"], port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.endswith("ok\n")
