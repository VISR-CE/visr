/* the turn warp's look (turn_warp.h): the stick's integral in the game's own terms, the frame drawn ahead only when it
   is re-aimed (letting go of the stick never turns the view back), and the mouse's look never re-aimed while a change
   of input steps nothing */
#include "turn_warp.h"
#include <assert.h>
#include <stdio.h>

#define REFRESH (1.0 / 120.0)
#define FRAME (1.0 / 30.0)
#define LATENCY 0.030 /* a frame's take to its first showing (under a frame, so one frame waits at a time) */

/* the stick held over for a second and let go, at a zoom's magnification; frames either re-aimed or shown as drawn
   (zoomed). Returns the furthest the shown yaw ever went past where the game's facing ends up, in radians. OLD: a
   frame is drawn ahead whether or not it is re-aimed, and by the unzoomed rate (the bug) */
static double release_overshoot(double zoom, int reaimed, int old) {
    struct turn_warp_look look = { 0 };
    struct turn_warp_integral integral = { 0.0, 0.0, 0.0f };
    double pegged = 0.0, time, game_yaw = 0.0, taken = 0.0, shown_frame_yaw = 0.0, shown_added = 0.0, shown_taken = 0.0;
    double next_frame = 0.0, pending_at = -1.0, pending_yaw = 0.0, pending_added = 0.0, pending_taken = 0.0, most = -1e9, final;
    float rates[2];

    look.yaw_rate = (float)(260.0 * M_PI / 180.0 / zoom);
    look.pitch_rate = look.yaw_rate * 0.5f;
    look.acceleration_time = 0.5f, look.acceleration_scale = 1.5f, look.pegging_threshold = 0.95f;
    look.curve[0] = 0.0f, look.curve[1] = 0.25f, look.curve[2] = 1.0f, look.points = 3, look.known = 1;
    final = 0.0;
    for (time = 0.0; time < 2.0; time += REFRESH) {
        float stick = time < 1.0 ? -1.0f : 0.0f; /* left: the yaw grows */
        double shown;

        turn_warp_look_rates(&look, stick, 0.0f, REFRESH, &pegged, rates);
        turn_warp_sample(&integral, time, rates[0]);
        if (pending_at >= 0.0 && time >= pending_at) {
            shown_frame_yaw = pending_yaw, shown_added = pending_added, shown_taken = pending_taken;
            pending_at = -1.0;
        }
        if (time >= next_frame) { /* the game's tick: it applies exactly the integral since its last take */
            double total = turn_warp_at(&integral, time);
            double rate = old ? (double)rates[0] * zoom : (double)rates[0];

            game_yaw += total - taken;
            taken = total;
            pending_added = old ? rate * LATENCY : turn_warp_drawn_ahead(reaimed, rate, LATENCY);
            pending_yaw = game_yaw + pending_added;
            pending_taken = total;
            pending_at = time + LATENCY;
            next_frame += FRAME;
        }
        shown = reaimed ? turn_warp_shown_yaw(shown_frame_yaw, shown_added, shown_taken, turn_warp_at(&integral, time)) : shown_frame_yaw;
        if (shown > most)
            most = shown;
        final = game_yaw;
    }
    assert(final > 0.5); /* it did turn */
    return most - final;
}

int main(void) {
    struct turn_warp_look look = { 0 };
    double pegged = 0.0, weight = 1.0, zooms[3] = { 1.0, 2.0, 8.0 };
    float rates[2];
    int zoom, step;

    /* the game's look: the curve's ends, the diagonal brought out to full rate on both axes, the yaw's acceleration */
    look.yaw_rate = 4.0f, look.pitch_rate = -2.0f;
    look.acceleration_time = 0.5f, look.acceleration_scale = 1.5f, look.pegging_threshold = 0.95f;
    look.curve[0] = 0.0f, look.curve[1] = 0.25f, look.curve[2] = 1.0f, look.points = 3, look.known = 1;
    turn_warp_look_rates(&look, 0.0f, 0.0f, 0.1, &pegged, rates);
    assert(rates[0] == 0.0f && rates[1] == 0.0f && pegged == 0.0);
    turn_warp_look_rates(&look, 0.5f, 0.0f, 0.1, &pegged, rates);
    assert(fabsf(rates[0] + 1.0f) < 1e-6f && pegged == 0.0); /* right is negative; half the stick is the curve's middle */
    turn_warp_look_rates(&look, 1.0f, 1.0f, 0.25, &pegged, rates);
    assert(fabsf(rates[0] + 4.0f) < 1e-6f && fabsf(rates[1] + 2.0f) < 1e-6f && pegged == 0.25); /* (inverted pitch) */
    turn_warp_look_rates(&look, 1.0f, 1.0f, 0.25, &pegged, rates);
    assert(fabsf(rates[0] + 5.0f) < 1e-6f && fabsf(rates[1] + 2.0f) < 1e-6f); /* half way to 1.5 times; the pitch never */
    turn_warp_look_rates(&look, 1.0f, 0.0f, 5.0, &pegged, rates);
    turn_warp_look_rates(&look, 1.0f, 0.0f, 5.0, &pegged, rates);
    assert(fabsf(rates[0] + 6.0f) < 1e-6f);
    turn_warp_look_rates(&look, 0.9f, 0.0f, 0.1, &pegged, rates);
    assert(pegged == 0.0); /* off the peg: the acceleration starts over */
    assert(turn_warp_stick(0.2f) == 0.0f && turn_warp_stick(1.0f) == 1.0f && turn_warp_stick(-1.0f) == -1.0f);

    /* letting go of the stick: the shown yaw never passes where the game's facing ends, zoomed or not, re-aimed or
       shown as drawn; the old way (drawn ahead by the unzoomed rate though shown as drawn) does, further the more it is zoomed */
    for (zoom = 0; zoom < 3; zoom++) {
        assert(release_overshoot(zooms[zoom], 1, 0) < 1e-6);
        assert(release_overshoot(zooms[zoom], 0, 0) < 1e-6);
    }
    assert(release_overshoot(8.0, 0, 1) > 0.1 && release_overshoot(2.0, 0, 1) > 0.03 &&
        release_overshoot(8.0, 0, 1) > release_overshoot(2.0, 0, 1));
    assert(turn_warp_drawn_ahead(0, 3.0, 0.1) == 0.0 && turn_warp_drawn_ahead(1, 3.0, 0.1) > 0.29);

    /* which input looks, and a change of input: the stick's turn since a frame's take is shown whichever input the
       frame was made under, the mouse's never, so the change itself turns nothing; the place's prediction eases */
    assert(!turn_warp_mouse_looks(0.0, 0.0) && turn_warp_mouse_looks(2.0, 1.0) && !turn_warp_mouse_looks(2.0, 3.0));
    assert(turn_warp_shown_yaw(1.0, 0.0, 5.0, 5.0) == 1.0);          /* a mouse frame, the stick at rest: as drawn */
    assert(fabs(turn_warp_shown_yaw(1.0, 0.0, 5.0, 5.01) - 1.01) < 1e-12); /* the stick starts: from where it was, no step */
    assert(fabs(turn_warp_shown_yaw(1.2, 0.2, 5.0, 5.0) - 1.0) < 1e-12);   /* a stick frame let go for the mouse: its lead taken back */
    for (step = 0; step < 12; step++) {
        double before = weight;

        weight = turn_warp_input_ease(weight, 1, REFRESH);
        assert(weight <= before && before - weight <= REFRESH / TURN_WARP_INPUT_EASE + 1e-12);
    }
    assert(weight == 0.0);
    for (step = 0; step < 12; step++)
        weight = turn_warp_input_ease(weight, 0, REFRESH);
    assert(weight == 1.0);
    printf("turn warp look probe ok\n");
    return 0;
}
