#ifndef HOST_DUO_DUAL_H
#define HOST_DUO_DUAL_H

#include <stdint.h>
#include "host_duo_dual_policy.h"
#include "../../linux/include/halo_view_display.h"
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif
/* display.two_screens is on, as the last poll read it (any thread, a plain load): the presenter asks this before it
   calls anything else here, so a frame with the setting off takes no lock and makes no call for the feature. */
extern _Atomic bool host_duo_dual_on;
struct host_duo_dual_snapshot {
    int enabled, simulate, want_layout;
    unsigned generation;
    double cover_width, cover_height;
    double cover_points;    /* its height in points */
    float cover_insets[4];  /* left, right, top, bottom, fractions of the outer display */
    const char *reason;
};

/* The crop of the guest's two player views (xywh each, view 0 first) that a display shows: the cover's
   (HALO_VIEW_COVER, player 2's) or the game's own screen's (HALO_VIEW_INNER, player 1's). */
static inline const float *host_duo_dual_crop(const float views[8], int cover)
{
    return views + 4 * (cover ? HALO_VIEW_COVER : HALO_VIEW_INNER);
}
/* The guest's two player views (host_duo_dual_viewports, game thread), for the presenter: one whole copy a present, and
how many there are, 2 or 0. */
unsigned host_duo_dual_viewports_take(float out[8]);
/* Coherent copies for the renderer, safe to read from any thread. */
void host_duo_dual_snapshot(struct host_duo_dual_snapshot *out);
/* The renderer publishes its final eligibility, including output conflicts,
   and the shape of the player-2 picture (the drawable, which is the laptop-L
   upper half), so the guest can shape both views before it draws them. */
void host_duo_dual_local_players(uint32_t count);
/* Whether two screens can come up at all here (any thread): a folding iPhone, unless the setting is off. */
bool host_duo_dual_able(void);
/* The game's question before the camera prompt: whether to show it now, and the player's answer (game thread). */
bool host_duo_dual_question(void);
void host_duo_dual_answer(uint32_t yes);
/* The Duo is closed with two local players (any thread). */
bool host_duo_dual_closed(void);
/* True once, ever: the notice that camera access is refused. */
bool host_duo_dual_notice_take(void);
/* cover: whether the cover is given this picture, one view of it or the whole frame. */
void host_duo_dual_presenting(const struct host_duo_dual_snapshot *state, double upright_aspect, const double pixels_high[2], int cover);
/* Returns a CFRetained CAMetalLayer, or NULL when disconnected. The caller releases it.
   The generation fences drawable requests across scene disconnect/reconnect. */
void *host_duo_dual_cover_acquire(unsigned *generation);

/* Main thread, Metal only. A NULL view detaches and stops capture asynchronously. */
void host_duo_dual_attach(void *root_view);
void host_duo_dual_detach(void);
void host_duo_dual_poll(void);
#ifdef __cplusplus
}
#endif
#endif
