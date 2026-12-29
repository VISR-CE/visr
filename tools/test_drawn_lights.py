"""An attached light shines from its marker on the object as drawn, not from the object's latest tick.

A tick places an attached light. Frames between the ticks draw the object, and the light's lens
flare, between the last two ticks, so a light submitted where the tick left it runs up to a tick's
motion ahead of its object and moves 30 times a second. This runs the real placement over a moving,
turning object at 60, 90 and 120 frames a second.
"""
import pytest

from test_network_controller_aim import ROOT, run_probe
from probekit import source as probe_source

LIGHTS = ROOT / "source/objects/object_lights.c"

PROLOGUE = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#define NONE (-1)
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof((a)[0])))
typedef struct { float x, y, z; } real_point3d;
typedef struct { float i, j, k; } real_vector3d;
typedef struct { float scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
struct object_marker { short node_index; real_matrix4x3 node_matrix, matrix; };
struct light_datum { long object_index, parent_light_index; short attachment_marker_index; real_point3d position; real_vector3d forward, up; };
static real_matrix4x3 before, now, blended;
static int drawing, markers = 1;
static real_matrix4x3 *render_interpolation_object_node_matrices(long i) { assert(i == 7); return drawing ? &blended : NULL; } /* fake: the blend is this test's input */
static char const *object_get_attachment_marker_name(long i, short marker) { assert(i == 7 && marker == 3); return "headlight"; }
/* the marker sits ahead of its node */
static void marker_on(real_matrix4x3 const *node, real_matrix4x3 *marker)
{
    *marker = *node;
    marker->position.x += 1.5f * node->forward.i;
    marker->position.y += 1.5f * node->forward.j;
    marker->position.z += 1.5f * node->forward.k;
}
static short object_get_marker_by_name(long i, char const *name, struct object_marker *marker, short maximum)
{
    assert(i == 7 && !strcmp(name, "headlight") && maximum == 1);
    marker_on(drawing ? &blended : &now, &marker->matrix);
    return markers;
}
'''

EPILOGUE = r'''
static void pose(real_matrix4x3 *m, float t)
{
    float yaw = 0.15f * t;
    memset(m, 0, sizeof *m);
    m->scale = 1.f;
    m->forward.i = cosf(yaw); m->forward.j = sinf(yaw);
    m->left.i = -sinf(yaw); m->left.j = cosf(yaw);
    m->up.k = 1.f;
    m->position.x = 0.4f * t; m->position.y = 0.01f * t * t; m->position.z = 2.f;
}

int main(void)
{
    static int const frames[] = { 2, 3, 4 };
    struct light_datum light, written;
    int rate, n, f;

    memset(&light, 0, sizeof light);
    light.object_index = 7;
    light.parent_light_index = NONE;
    light.attachment_marker_index = 3;
    for (rate = 0; rate < NUMBEROF(frames); rate++)
    {
        pose(&now, 0.f);
        for (n = 1; n < 40; n++)
        {
            real_matrix4x3 marker;
            real_point3d position;
            real_vector3d forward, up;

            before = now;
            pose(&now, (float)n);
            marker_on(&now, &marker);
            light.position = marker.position;
            light.forward = marker.forward;
            light.up = marker.up;
            written = light;

#define PLACE() (position = light.position, forward = light.forward, up = light.up, \
        light_get_drawn_placement(&light, &position, &forward, &up))
#define AT_THE_TICK() (!memcmp(&position, &light.position, sizeof position) && \
        !memcmp(&forward, &light.forward, sizeof forward) && !memcmp(&up, &light.up, sizeof up))

            for (f = 0; f < frames[rate]; f++)
            {
                float fraction = (float)f / (float)frames[rate], apart;

                pose(&blended, (float)(n - 1) + fraction);
                drawing = 1;
                marker_on(&blended, &marker);
                PLACE();
                apart = hypotf(position.x - marker.position.x, position.y - marker.position.y);
                if (apart > 0.0001f || memcmp(&forward, &marker.forward, sizeof forward) || memcmp(&up, &marker.up, sizeof up))
                {
                    fprintf(stderr, "light %f from the drawn marker at tick %d + %f\n", apart, n, fraction);
                    return 4;
                }
                /* a marker the model does not have, or a light of an effect: as placed */
                markers = 0;
                PLACE();
                assert(AT_THE_TICK());
                markers = 1;
                light.parent_light_index = 12;
                PLACE();
                assert(AT_THE_TICK());
                light.parent_light_index = NONE;
                assert(!memcmp(&light, &written, sizeof light));
            }
            /* an object drawn at its tick keeps the tick's light, bit for bit */
            drawing = 0;
            PLACE();
            assert(AT_THE_TICK());
        }
    }
    return 0;
}
'''


def program(lights: str) -> str:
    return "\n".join([PROLOGUE, probe_source.function_in(lights, "light_get_drawn_placement"), EPILOGUE])


def test_an_attached_light_stays_on_its_drawn_marker(tmp_path):
    run_probe(tmp_path, "drawn_lights", program(LIGHTS.read_text()))


def test_negative_control_the_light_of_the_tick_leads_its_object(tmp_path):
    lights = LIGHTS.read_text()
    leading = lights.replace("*position = marker.matrix.position;", "*position = light->position;")
    assert leading != lights, "the placement was not found"
    with pytest.raises(AssertionError, match="from the drawn marker"):
        run_probe(tmp_path, "drawn_lights_leading", program(leading))


@pytest.mark.parametrize("name, needle", [
    ("lights_preprocess_scene", "light_get_drawn_placement"),
    ("light_visibility_for_slot", "object_get_drawn_bounding_sphere_center"),
])
def test_what_a_frame_submits_of_a_light_is_where_it_is_drawn(name, needle):
    assert needle in probe_source.called_names(probe_source.body(LIGHTS, name))
