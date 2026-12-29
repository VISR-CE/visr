#ifndef HOST_POSTURE_H
#define HOST_POSTURE_H

#include "host_hinge.h"
#include <math.h>

#ifndef HOST_POSTURE_L_ENTER_ANGLE
#define HOST_POSTURE_L_ENTER_ANGLE 2.6
#endif
#ifndef HOST_POSTURE_L_EXIT_ANGLE
#define HOST_POSTURE_L_EXIT_ANGLE 2.8
#endif

enum host_posture {
    HOST_POSTURE_FLAT,
    HOST_POSTURE_LAPTOP_L,
    HOST_POSTURE_BOOK_L,
    HOST_POSTURE_CLOSED
};

struct host_posture_rect { double x, y, width, height; };
struct host_posture_inputs {
    struct host_hinge_snapshot hinge;
    double view_width, view_height;
    /* Gravity points down: x right, y up the screen, z out of the screen. */
    int gravity_known;
    double gravity_x, gravity_y, gravity_z;
};
struct host_posture_state {
    enum host_posture posture;
    /* Root-view points (origin at top left); zero outside LAPTOP_L. */
    struct host_posture_rect upper_half;
    /* The last reading the posture came from, kept while the hinge gives none. */
    struct host_hinge_snapshot hinge;
    double view_width, view_height;
};

/* Whether to ask the hinge. A scene that is only inactive (a system alert, a display or orientation change under way)
   still shows its picture, and reading it as flat put the whole panel's picture up for a moment each time. A background
   scene shows nothing: its posture waits. No scene, a screen portrait is not allowed on (the cover) and an iPad app on a
   Mac have no fold: flat. */
enum host_posture_scene { HOST_POSTURE_SCENE_NONE, HOST_POSTURE_SCENE_BACKGROUND,
    HOST_POSTURE_SCENE_INACTIVE, HOST_POSTURE_SCENE_ACTIVE };
enum host_posture_ask { HOST_POSTURE_NO_FOLD, HOST_POSTURE_WAIT, HOST_POSTURE_READ };
static inline enum host_posture_ask host_posture_ask(int allows_portrait, enum host_posture_scene scene, int app_on_mac)
{
    if (scene == HOST_POSTURE_SCENE_NONE || app_on_mac) return HOST_POSTURE_NO_FOLD;
    if (scene == HOST_POSTURE_SCENE_BACKGROUND) return HOST_POSTURE_WAIT;
    return allows_portrait ? HOST_POSTURE_READ : HOST_POSTURE_NO_FOLD;
}

static inline enum host_posture host_posture_update(struct host_posture_state *state,
    const struct host_posture_inputs *in)
{
    enum host_posture next = HOST_POSTURE_FLAT;
    const struct host_hinge_snapshot *hinge = &in->hinge;
    struct host_posture_rect upper = {0};
    /* No reading is not a flat device: the posture holds until there is one or the view changes shape (a rotation, the
       other display), which its upper half would no longer fit. */
    if ((!hinge->available || hinge->status == HOST_HINGE_UNKNOWN) && in->view_width > 0 &&
        in->view_width == state->view_width && in->view_height == state->view_height)
        return state->posture;
    state->hinge = *hinge;
    state->view_width = in->view_width;
    state->view_height = in->view_height;
    if (hinge->available && hinge->status == HOST_HINGE_CLOSED) {
        next = HOST_POSTURE_CLOSED;
    } else if (hinge->available && hinge->status == HOST_HINGE_PARTIALLY_OPEN &&
        hinge->division_active && isfinite(in->view_width) && isfinite(in->view_height) &&
        in->view_width > 0 && in->view_height > 0 &&
        isfinite(hinge->division_x) && isfinite(hinge->division_y) &&
        isfinite(hinge->division_width) && isfinite(hinge->division_height) &&
        hinge->division_width > 0 && hinge->division_height > 0 &&
        hinge->division_x < in->view_width && hinge->division_y < in->view_height &&
        hinge->division_x + hinge->division_width > 0 &&
        hinge->division_y + hinge->division_height > 0) {
        if (hinge->division_height > 4 * hinge->division_width) {
            next = HOST_POSTURE_BOOK_L;
        } else if (hinge->division_width > 4 * hinge->division_height &&
            hinge->division_y > 0 && hinge->division_y + hinge->division_height < in->view_height &&
            isfinite(hinge->angle) && hinge->angle >= 0 &&
            hinge->angle < (state->posture == HOST_POSTURE_LAPTOP_L ?
                HOST_POSTURE_L_EXIT_ANGLE : HOST_POSTURE_L_ENTER_ANGLE)) {
            /* A horizontal fold in the L angle range is a laptop however the
               device lies: flat on a table reads gravity along the screen normal.
               Gravity only separates book from laptop for a vertical fold. */
            {
                next = HOST_POSTURE_LAPTOP_L;
                upper.width = in->view_width;
                upper.height = hinge->division_y;
            }
        }
    }
    state->posture = next;
    state->upper_half = upper;
    return next;
}

#ifdef __cplusplus
extern "C" {
#endif
struct host_posture_snapshot {
    enum host_posture posture;
    unsigned generation;
    struct host_posture_rect upper_half;
};
/* Attach and poll on the main thread after host_hinge_attach/poll. */
void host_posture_attach(void *root_view);
void host_posture_poll(void);
/* A coherent copy, safe to read from any thread; unsupported hosts stay FLAT. */
void host_posture_snapshot(struct host_posture_snapshot *out);
#ifdef __cplusplus
}
#endif
#endif
