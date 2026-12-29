#include "host_duo_dual_policy.h"
#include "host_posture.h"
#include "duo_view_bounds.h"
#include "halo_display.h"
#include <assert.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(struct host_duo_dual_input input, int want, const char *reason)
{
    struct host_duo_dual_decision result = host_duo_dual_decide(input);
    if (result.want_camera_session != want || strcmp(result.reason, reason))
        fprintf(stderr, "decide: got %d \"%s\", want %d \"%s\"\n",
            result.want_camera_session, result.reason, want, reason);
    assert(result.want_camera_session == want);
    assert(!strcmp(result.reason, reason));
}

static void check_decisions(void)
{
    struct host_duo_dual_input laptop = {HOST_DUO_AUTO, 1, 1, HOST_POSTURE_LAPTOP_L, 1, 2, HOST_DUO_PERMISSION_GRANTED, HOST_DUO_UNANSWERED, 0, 0};
    struct host_duo_dual_input input = laptop;
    check(input, 1, "laptop L");
    input.mode = HOST_DUO_OFF; check(input, 0, "setting off"); input = laptop;
    input.other_output = 1; check(input, 0, "another presentation output active"); input = laptop;
    input.strained = 1; check(input, 0, "Low Power Mode or heat");
    input.mode = HOST_DUO_ON; check(input, 1, "laptop L"); input = laptop;
    input.has_cover = 0; check(input, 0, "no outer display to show"); input = laptop;
    input.app_active = 0; check(input, 0, "app in the background"); input = laptop;
    input.cover_upright = 0; check(input, 0, "laptop L, cover facing the table"); input = laptop;
    input.posture = HOST_POSTURE_FLAT; check(input, 0, "flat: whole inner screen");
    input.posture = HOST_POSTURE_BOOK_L; check(input, 0, "book L: whole inner screen");
    input.posture = HOST_POSTURE_CLOSED; check(input, 0, "closed");
    input.posture = (enum host_posture)99; check(input, 0, "posture unknown");
    check((struct host_duo_dual_input){0}, 0, "no outer display to show");
    static const struct { const char *text; enum host_duo_mode mode; } modes[] = {{"auto", HOST_DUO_AUTO},
        {"on", HOST_DUO_ON}, {"true", HOST_DUO_ON}, {"off", HOST_DUO_OFF}, {"false", HOST_DUO_OFF}, {"", HOST_DUO_AUTO}};
    for (unsigned i = 0; i < sizeof(modes) / sizeof(modes[0]); i++)
        assert(host_duo_dual_mode(modes[i].text) == modes[i].mode);
    /* the simulated layout plays, asks and is refused by the same decision, with two players only */
    static const struct { const char *text; enum host_duo_answer answer; unsigned players; int session, asks, tells; } simulated[] = {
        {"granted", HOST_DUO_UNANSWERED, 2, 1, 0, 0}, {"granted", HOST_DUO_UNANSWERED, 1, 0, 0, 0},
        {"unasked", HOST_DUO_UNANSWERED, 2, 0, 1, 0}, {"unasked", HOST_DUO_YES, 2, 1, 0, 0},
        {"unasked", HOST_DUO_NOT_NOW, 2, 0, 0, 0}, {"refused", HOST_DUO_YES, 2, 0, 0, 1}};
    for (unsigned i = 0; i < sizeof(simulated) / sizeof(simulated[0]); i++) {
        struct host_duo_dual_input bare = {.mode = HOST_DUO_ON, .app_active = 1, .strained = 1,
            .local_players = simulated[i].players, .answer = simulated[i].answer};
        struct host_duo_dual_decision d = host_duo_dual_decide(host_duo_dual_simulated(bare, simulated[i].text));
        assert(d.want_camera_session == simulated[i].session && d.ask_question == simulated[i].asks &&
            d.notice == simulated[i].tells && !d.ask_permission);
    }
    /* a simulated closing or lying flat: always, from a time on, or for a span of the time since the first picture */
    static const struct { const char *text; double shown; int now; } spans[] = {
        {"true", -1, 1}, {"false", 100, 0}, {"", 100, 0}, {"25", -1, 0}, {"25", 24.9, 0}, {"25", 25, 1}, {"25", 1e6, 1},
        {"25-40", 24.9, 0}, {"25-40", 25, 1}, {"25-40", 39.9, 1}, {"25-40", 40, 0}, {"0", 10, 0}};
    for (unsigned i = 0; i < sizeof(spans) / sizeof(spans[0]); i++)
        assert(host_duo_dual_simulated_now(spans[i].text, spans[i].shown) == spans[i].now);
    /* the notice: due until it is shown, kept only then, and a simulated one keeps nothing. A wanted notice nobody could
       read (the lobby) is still due in the next game and the next launch */
    for (int bits = 0; bits < 8; bits++) {
        int simulate = bits & 1, kept = bits >> 1 & 1, wanted = bits >> 2 & 1;
        struct host_duo_notice notice = {0};
        for (int poll = 0; poll < 4; poll++) {
            assert(!host_duo_notice_step(&notice, wanted, kept, simulate, 0));
            assert(notice.due == (wanted && (simulate || !kept)));
        }
        assert(host_duo_notice_step(&notice, wanted, kept, simulate, 1) == !simulate);
        assert(!notice.due);
        assert(!host_duo_notice_step(&notice, wanted, kept || !simulate, simulate, 0) && !notice.due);
    }
    /* a device that does not fold has none of it, whatever the setting; nothing is asked where it is not able */
    for (int mode = HOST_DUO_AUTO; mode <= HOST_DUO_OFF; mode++) {
        assert(!host_duo_dual_device((enum host_duo_mode)mode, 0, 0));
        assert(host_duo_dual_device((enum host_duo_mode)mode, 1, 0) == (mode != HOST_DUO_OFF));
        assert(host_duo_dual_device((enum host_duo_mode)mode, 0, 1) == (mode != HOST_DUO_OFF));
    }
    /* closed with two players: player 1 has the cover whatever else is so, with no camera and no notice, and nothing
       but the setting, the background or another count of players shows the split there */
    for (int mode = HOST_DUO_AUTO; mode <= HOST_DUO_OFF; mode++)
    for (int bits = 0; bits < 32; bits++)
    for (int posture = 0; posture < 5; posture++)
    for (unsigned players = 0; players < 5; players++)
    for (int permission = HOST_DUO_PERMISSION_UNASKED; permission <= HOST_DUO_PERMISSION_RESTRICTED; permission++) {
        struct host_duo_dual_input any = {(enum host_duo_mode)mode, bits & 1, bits >> 1 & 1, (enum host_posture)posture,
            bits >> 2 & 1, players, (enum host_duo_permission)permission, HOST_DUO_YES, bits >> 4 & 1, bits >> 3 & 1, 1};
        struct host_duo_dual_decision d = host_duo_dual_decide(any);
        assert(d.closed == (mode != HOST_DUO_OFF && any.app_active && players == 2 && !any.other_output));
        assert(!d.closed || (!d.want_camera_session && !d.notice));
        any.closed = 0;
        assert(!host_duo_dual_decide(any).closed);
    }
    /* one change of heat at a time, up and down: off at critical, back at fair, never both ways at serious */
    for (int low_power = 0; low_power < 2; low_power++)
        for (int was = 0; was < 2; was++)
            for (int thermal = 0; thermal < 4; thermal++)
                assert(host_duo_dual_strained(was, low_power, thermal) ==
                    (low_power || thermal == 3 || (was && thermal == 2)));
}

/* The class of bug: the dual layout and the posture picture disagreeing about
   the fold. Drive main's classifier through a session of hinge readings (the
   Duo's inner display in a portrait scene, 669 x 951 pt, a horizontal division
   across the middle) and require the camera session to follow LAPTOP_L
   exactly, including the classifier's own angle hysteresis. */
static void check_posture_sequence(void)
{
    struct host_posture_state state = {0};
    struct host_posture_inputs in = {0};
    in.view_width = 669;
    in.view_height = 951;
    in.hinge.available = 1;
    in.hinge.division_active = 1;
    in.hinge.division_x = 0;
    in.hinge.division_y = 470;
    in.hinge.division_width = 669;
    in.hinge.division_height = 11;
    const struct { enum host_hinge_status status; double angle; int division; int want; } steps[] = {
        {HOST_HINGE_FULLY_OPEN, 3.14159, 0, 0},       /* flat on the table */
        {HOST_HINGE_PARTIALLY_OPEN, 2.9, 1, 0},       /* nearly flat */
        {HOST_HINGE_PARTIALLY_OPEN, 2.7, 1, 0},       /* above the enter angle */
        {HOST_HINGE_PARTIALLY_OPEN, 1.7, 1, 1},       /* laptop L */
        {HOST_HINGE_PARTIALLY_OPEN, 2.7, 1, 1},       /* held until the exit angle */
        {HOST_HINGE_PARTIALLY_OPEN, 2.85, 1, 0},      /* past it */
        {HOST_HINGE_PARTIALLY_OPEN, 1.2, 1, 1},
        {HOST_HINGE_PARTIALLY_OPEN, 1.2, 0, 0},       /* the division went away */
        {HOST_HINGE_CLOSED, 0, 0, 0},
        {HOST_HINGE_PARTIALLY_OPEN, 1.5, 1, 1},       /* reopened */
    };
    for (unsigned i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
        in.hinge.status = steps[i].status;
        in.hinge.angle = steps[i].angle;
        in.hinge.division_active = steps[i].division;
        enum host_posture posture = host_posture_update(&state, &in);
        struct host_duo_dual_decision d = host_duo_dual_decide((struct host_duo_dual_input){1, 1, 1, posture, 1, 2, HOST_DUO_PERMISSION_GRANTED});
        if (d.want_camera_session != steps[i].want)
            fprintf(stderr, "posture step %u: posture %d want %d\n", i, posture, steps[i].want);
        assert(d.want_camera_session == steps[i].want);
        /* The upright half the player-2 picture fills is the posture's upper half. */
        if (steps[i].want) assert(state.upper_half.width == 669 && state.upper_half.height == 470);
    }
    /* A vertical fold is a book, never two-screen play. */
    struct host_posture_state book = {0};
    in.hinge.status = HOST_HINGE_PARTIALLY_OPEN;
    in.hinge.angle = 1.5;
    in.hinge.division_active = 1;
    in.view_width = 951; in.view_height = 669;
    in.hinge.division_x = 470; in.hinge.division_y = 0;
    in.hinge.division_width = 11; in.hinge.division_height = 669;
    assert(host_posture_update(&book, &in) == HOST_POSTURE_BOOK_L);
    check((struct host_duo_dual_input){1, 1, 1, HOST_POSTURE_BOOK_L, 1, 2, HOST_DUO_PERMISSION_GRANTED}, 0, "book L: whole inner screen");
}

/* Turning the laptop around stands the other half up and lays the cover face
   down: the cover half follows the scene's orientation, never gravity. */
static void check_cover_half(void)
{
    assert(host_duo_dual_cover_upright(2, 0));      /* upside-down portrait: native bottom on top */
    assert(!host_duo_dual_cover_upright(1, 0));     /* turned around: the cover half is flat */
    assert(host_duo_dual_cover_upright(1, 1));      /* debug.duo_cover_half=top */
    assert(!host_duo_dual_cover_upright(2, 1));
    for (int orientation = -1; orientation <= 5; orientation++)
        if (orientation != 1 && orientation != 2) assert(!host_duo_dual_cover_upright(orientation, 0) &&
            !host_duo_dual_cover_upright(orientation, 1));
    struct host_duo_dual_input input = {1, 1, 1, HOST_POSTURE_LAPTOP_L, host_duo_dual_cover_upright(2, 0), 2,
        HOST_DUO_PERMISSION_GRANTED, HOST_DUO_UNANSWERED, 0};
    check(input, 1, "laptop L");
    input.cover_upright = host_duo_dual_cover_upright(1, 0);
    check(input, 0, "laptop L, cover facing the table");
}

static void check_stacking(void)
{
    const double shapes[][2] = {{678.0 / 466, 466.0 / 339}, {1.45, 2.84}};
    const int frames[][2] = {{960, 480}, {480, 960}, {1921, 1081}, {111, 77}, {20, 34}};
    for (unsigned a = 0; a < sizeof(shapes) / sizeof(shapes[0]); a++) {
        for (unsigned f = 0; f < sizeof(frames) / sizeof(frames[0]); f++) {
            int w = frames[f][0], h = frames[f][1];
            struct duo_view_bounds views[2];
            assert(duo_view_bounds_stack(1, w, h, shapes[a][0], shapes[a][1], views));
            int span = views[0].x1 - views[0].x0;
            double ideal = fmin(w, h / (1 / shapes[a][0] + 1 / shapes[a][1]));
            assert(span <= ideal && ideal - span < 1);
            assert(views[0].y1 == views[1].y0);
            assert(abs(views[0].x0 - (w - views[0].x1)) <= 1);
            assert(abs(views[0].y0 - (h - views[1].y1)) <= 1);
            float crops[8];
            for (int i = 0; i < 2; i++) {
                struct duo_view_bounds r = views[i];
                assert(r.x0 >= 0 && r.y0 >= 0 && r.x1 <= w && r.y1 <= h);
                assert(r.x1 - r.x0 == span);
                double ideal_height = span / shapes[a][i];
                assert(ideal_height >= r.y1 - r.y0 && ideal_height - (r.y1 - r.y0) < 1);
                crops[4*i] = (float)r.x0 / w;
                crops[4*i+1] = (float)r.y0 / h;
                crops[4*i+2] = (float)(r.x1-r.x0) / w;
                crops[4*i+3] = (float)(r.y1-r.y0) / h;
                /* Integer rounding can leave less than one source pixel of fit margin. */
                struct host_duo_rect destination = {0, 0, span, ideal_height};
                struct host_duo_rect fit = host_duo_dual_fit(destination, span, r.y1-r.y0);
                assert(destination.width - fit.width < 1e-8);
                assert(destination.height - fit.height < 1.000001);
            }
            assert(host_duo_dual_viewports_valid(2, crops));
        }
    }
    struct duo_view_bounds views[2] = {{1, 2, 3, 4}, {5, 6, 7, 8}}, saved[2];
    memcpy(saved, views, sizeof(views));
    assert(!duo_view_bounds_stack(0, 960, 480, 1.455, 1.375, views));
    assert(!memcmp(saved, views, sizeof(views)));
    assert(!duo_view_bounds_stack(1, 0, 480, 1.455, 1.375, views));
    assert(!duo_view_bounds_stack(1, 960, 1, 1.455, 1.375, views));
    assert(!duo_view_bounds_stack(1, 960, 480, NAN, 1.375, views));
    assert(!duo_view_bounds_stack(1, 960, 480, 1.455, 0, views));
    assert(!duo_view_bounds_stack(1, 960, 480, 1.455, INFINITY, views));
    assert(!duo_view_bounds_stack(1, 960, 480, 1.455, 1.375, NULL));
    assert(!memcmp(saved, views, sizeof(views)));
}

static void check_presentation(void)
{
    /* Nonoverlapping crops prevent either destination from showing the other
       player's view. Keep actual insets and gaps rather than assuming halves. */
    const float halves[8] = {0, 0, 1, 0.5, 0, 0.5, 1, 0.5};
    const float insets[8] = {0.1, 0.05, 0.8, 0.4, 0.2, 0.6, 0.6, 0.3};
    assert(host_duo_dual_viewports_valid(2, halves));
    assert(host_duo_dual_viewports_valid(2, insets));
    assert(!host_duo_dual_viewports_valid(0, halves));
    assert(!host_duo_dual_viewports_valid(1, halves));
    assert(!host_duo_dual_viewports_valid(3, halves));
    assert(!host_duo_dual_viewports_valid(2, NULL));
    const float bad_crops[][8] = {
        {0, 0, 1, 0, 0, 0.5, 1, 0.5},
        {0, 0, 0, 0.5, 0, 0.5, 1, 0.5},
        {0, 0, 1, -0.5, 0, 0.5, 1, 0.5},
        {-0.1, 0, 1, 0.5, 0, 0.5, 1, 0.5},
        {0, -0.1, 1, 0.5, 0, 0.5, 1, 0.5},
        {0.1, 0, 1, 0.5, 0, 0.5, 1, 0.5},
        {0, 0, 1, 0.5, 0, 0.6, 1, 0.5},
        {0, 0, 1, 0.6, 0, 0.5, 1, 0.5},
        {0, 0.5, 1, 0.5, 0, 0, 1, 0.5},
        {NAN, 0, 1, 0.5, 0, 0.5, 1, 0.5},
        {0, INFINITY, 1, 0.5, 0, 0.5, 1, 0.5},
        {0, 0, NAN, 0.5, 0, 0.5, 1, 0.5},
        {0, 0, 1, 0.5, 0, 0.5, 1, INFINITY}
    };
    for (unsigned i = 0; i < sizeof(bad_crops) / sizeof(bad_crops[0]); i++)
        assert(!host_duo_dual_viewports_valid(2, bad_crops[i]));

    /* a view's rounded shape is trimmed to its display's, for any display the layout can have; a movie keeps all of it */
    for (double cover = 1.2; cover < 2.4; cover += 0.013)
    for (double upright = 1.2; upright < 2.4; upright += 0.017)
    for (int frame = 640; frame <= 1040; frame += 50) {
        struct duo_view_bounds shaped[2];
        if (!duo_view_bounds_stack(1, frame, 480, cover, upright, shaped)) continue;
        for (int view = 0; view < 2; view++) {
            double aspect = view ? upright : cover;
            struct host_duo_rect display = {0, 0, 1400 * aspect, 1400};
            float crop[4] = {(float)shaped[view].x0 / frame, shaped[view].y0 / 480.0f,
                (float)(shaped[view].x1 - shaped[view].x0) / frame, (shaped[view].y1 - shaped[view].y0) / 480.0f}, out[4];
            host_duo_dual_trim(crop, frame * 2.0, 960, display, out);
            struct host_duo_rect filled = host_duo_dual_fit(display, frame * 2.0 * out[2], 960 * out[3]);
            assert(fabs(filled.width - display.width) < 0.1 && fabs(filled.height - display.height) < 0.1);
            assert(out[2] > crop[2] * 0.99f && out[3] > crop[3] * 0.99f);
            for (int side = 0; side < 2; side++) {
                assert(out[side] >= crop[side] - 1e-6f && out[side] + out[side + 2] <= crop[side] + crop[side + 2] + 1e-6f);
                assert(fabsf(out[side] + out[side + 2] * 0.5f - (crop[side] + crop[side + 2] * 0.5f)) < 1e-5f);
            }
        }
    }
    /* the stacked frame: every line and nearly every column of it is a view's, neither display's picture is enlarged at
       the display size, and the taller view has at least the lines asked for */
    for (double cover = 1.1; cover < 2.4; cover += 0.013)
    for (double upright = 1.1; upright < 2.4; upright += 0.017)
    for (int lines = 0; lines <= 1080; lines += 360) {
        const double aspect[2] = {cover, upright}, high[2] = {1383, 1278};
        long columns = duo_view_frame_columns(480, cover, upright), frame_lines;
        struct halo_display_size display;
        struct duo_view_bounds shaped[2];
        assert(columns > 240 && columns <= 640 && !(columns & 1));
        assert(duo_view_bounds_stack(1, (int)columns, 480, cover, upright, shaped));
        assert(shaped[0].x1 - shaped[0].x0 >= columns - 2 && shaped[1].y1 - shaped[0].y0 >= 477);
        assert(halo_display_two_views(columns, aspect, high, lines, &display, &frame_lines));
        assert(display.width >= cover * 1383 - 1 && display.width >= upright * 1278 - 1);
        struct halo_display_size drawn = halo_display_render_size(display.width, display.height, columns, 0, frame_lines, 16384, 1);
        double most = fmax(shaped[0].y1 - shaped[0].y0, shaped[1].y1 - shaped[1].y0);
        if (lines) assert(drawn.height * most / 480 > fmin(lines, display.height * most / 480) * 0.99 && drawn.height * most / 480 < lines * 1.01);
        else assert(drawn.height == display.height);
        assert(fabs((double)drawn.width / drawn.height - (double)display.width / display.height) < 0.002);
    }
    {
        const double aspect[2] = {1.47, 1.47}, unknown[2] = {1383, 0};
        struct halo_display_size display;
        long frame_lines;
        assert(!halo_display_two_views(352, aspect, unknown, 720, &display, &frame_lines));
        assert(!duo_view_frame_columns(480, NAN, 1.47));
    }
    /* the cover's lens and the block around it (as the Duo reports them in landscape): only the lens is kept, in any
       order and on any side; disjoint holes all stay; one hole stays */
    {
        const float lens[4] = {0.0433f, 0.0636f, 0.0978f, 0.1439f}, block[4] = {0, 0, 0.2886f, 0.1822f},
            other[4] = {0.8f, 0.8f, 0.9f, 0.9f};
        for (int order = 0; order < 2; order++) {
            float holes[3][4];
            memcpy(holes[order], block, sizeof(block)); memcpy(holes[!order], lens, sizeof(lens));
            memcpy(holes[2], other, sizeof(other));
            assert(host_duo_dual_innermost(holes, 3) == 2);
            assert(!memcmp(holes[0], lens, sizeof(lens)) && !memcmp(holes[1], other, sizeof(other)));
        }
        float one[1][4];
        memcpy(one[0], block, sizeof(block));
        assert(host_duo_dual_innermost(one, 1) == 1 && !memcmp(one[0], block, sizeof(block)));
    }
    /* a whole frame on the cover: inside the cover's own safe area, the frame's layout untouched (its insets) */
    {
        const struct host_duo_rect cover = {0, 0, 2034, 1383};
        const float hole_left[4] = {0.1822f, 0, 0, 0.0501f};
        struct host_duo_rect safe = host_duo_dual_safe(cover, hole_left);
        assert(fabs(safe.x - 2034 * 0.1822f) < 1e-3 && safe.y == 0);
        assert(fabs(safe.x + safe.width - 2034) < 1e-3 && fabs(safe.height - 1383 * (1 - 0.0501f)) < 1e-3);
        const float none[4] = {0, 0, 0, 0}, all[4] = {0.6f, 0.6f, 0, 0}, wrong[4] = {NAN, 0, 0, 0};
        safe = host_duo_dual_safe(cover, none);
        assert(safe.x == 0 && safe.y == 0 && safe.width == 2034 && safe.height == 1383);
        safe = host_duo_dual_safe(cover, all);
        assert(safe.width == 2034 && safe.height == 1383);
        safe = host_duo_dual_safe(cover, wrong);
        assert(safe.width == 2034 && safe.height == 1383);
    }
    const float movie[4] = {0, 0, 1, 1};
    float untouched[4];
    host_duo_dual_trim(movie, 1920, 1080, (struct host_duo_rect){0, 0, 2034, 1398}, untouched);
    assert(!memcmp(movie, untouched, sizeof(movie)));
    struct host_duo_rect result = host_duo_dual_fit(
        (struct host_duo_rect){10, 20, 800, 600}, 1920, 1080);
    assert(result.x == 10 && result.y == 95 && result.width == 800 && result.height == 450);
    result = host_duo_dual_fit((struct host_duo_rect){10, 20, 450, 800}, 1920, 1080);
    assert(result.x == 10 && fabs(result.y - (20 + (800 - 253.125) / 2)) < 1e-9 && result.width == 450);
    result = host_duo_dual_fit((struct host_duo_rect){10, 20, 800, 600}, 4, 3);
    assert(result.x == 10 && result.y == 20 && result.width == 800 && result.height == 600);
    const double bad_sizes[] = {0, -1, NAN, INFINITY};
    for (unsigned i = 0; i < sizeof(bad_sizes) / sizeof(bad_sizes[0]); i++) {
        result = host_duo_dual_fit((struct host_duo_rect){0, 0, 800, 600}, bad_sizes[i], 1080);
        assert(result.width == 0 && result.height == 0);
        result = host_duo_dual_fit((struct host_duo_rect){0, 0, 800, 600}, 1920, bad_sizes[i]);
        assert(result.width == 0 && result.height == 0);
    }
    const struct host_duo_rect bad_destinations[] = {
        {NAN, 0, 800, 600}, {0, INFINITY, 800, 600}, {0, 0, 0, 600},
        {0, 0, 800, -1}, {0, 0, INFINITY, 600}, {DBL_MAX, 0, DBL_MAX, 600}
    };
    for (unsigned i = 0; i < sizeof(bad_destinations) / sizeof(bad_destinations[0]); i++) {
        result = host_duo_dual_fit(bad_destinations[i], 1920, 1080);
        assert(result.width == 0 && result.height == 0);
    }
}

/* The class of bug: the camera started, or asked for, by something other than two players who need two screens. Every
   combination of inputs, the session and the prompt apart. */
static void check_every_input(void)
{
    static const enum host_posture postures[] = {HOST_POSTURE_FLAT, HOST_POSTURE_LAPTOP_L, HOST_POSTURE_BOOK_L,
        HOST_POSTURE_CLOSED, (enum host_posture)99};
    for (int mode = HOST_DUO_AUTO; mode <= HOST_DUO_OFF; mode++)
    for (int bits = 0; bits < 32; bits++)
        for (unsigned p = 0; p < sizeof(postures) / sizeof(postures[0]); p++)
            for (unsigned players = 0; players <= 5; players++)
                for (int permission = 0; permission <= 4; permission++)
                for (int answered = HOST_DUO_UNANSWERED; answered <= HOST_DUO_NOT_NOW; answered++) {
                    struct host_duo_dual_input in = {(enum host_duo_mode)mode, bits >> 1 & 1, bits >> 2 & 1, postures[p], bits >> 3 & 1,
                        players, (enum host_duo_permission)permission, (enum host_duo_answer)answered, bits >> 4 & 1, bits & 1};
                    struct host_duo_dual_decision d = host_duo_dual_decide(in);
                    int joined = mode != HOST_DUO_OFF && in.has_cover && in.app_active && players == 2 && !in.other_output &&
                        (mode == HOST_DUO_ON || !in.strained);
                    int unasked = joined && permission == HOST_DUO_PERMISSION_UNASKED;
                    assert(d.ask_question == (unasked && answered == HOST_DUO_UNANSWERED));
                    assert(d.ask_permission == (unasked && answered == HOST_DUO_YES));
                    assert(d.notice == (joined && permission == HOST_DUO_PERMISSION_REFUSED &&
                        in.posture == HOST_POSTURE_LAPTOP_L && in.cover_upright));
                    assert(d.want_camera_session == (joined && permission == HOST_DUO_PERMISSION_GRANTED &&
                        in.posture == HOST_POSTURE_LAPTOP_L && in.cover_upright));
                    assert(d.reason && d.ask_permission + d.ask_question + d.notice + d.want_camera_session <= 1);
                }
}

static void check_pacing(void)
{
    static struct host_duo_pacing pacing;
    struct host_duo_pacing_report report = {0};
    for (int i = 0; i < HOST_DUO_PACING_FRAMES - 1; i++) {
        int skipped = i == 100;
        assert(!host_duo_pacing_frame(&pacing, !skipped, &report));
        if (!skipped) host_duo_pacing_shown(&pacing, i == 200 ? 0 : 10 + i / 60.0);
    }
    assert(host_duo_pacing_frame(&pacing, 1, &report));
    assert(report.frames == HOST_DUO_PACING_FRAMES && report.missing == 1 && report.unshown == 1);
    assert(report.shown == HOST_DUO_PACING_FRAMES - 2);
    /* the frame with no drawable and the one given up each leave one double interval */
    assert(report.late == 2 && fabs(report.median - 1 / 60.0) < 1e-4 && fabs(report.longest - 2 / 60.0) < 1e-4);
    /* the next window starts clean and counts the gap from the last shown frame */
    for (int i = 0; i < HOST_DUO_PACING_FRAMES; i++) {
        int done = host_duo_pacing_frame(&pacing, 0, &report);
        assert(done == (i == HOST_DUO_PACING_FRAMES - 1));
        if (i == 0) host_duo_pacing_shown(&pacing, 10 + 598 / 60.0 + 0.5);
    }
    assert(report.missing == HOST_DUO_PACING_FRAMES && report.shown == 0 && fabs(report.longest - 0.5) < 1e-3);
    /* out-of-order or repeated times never make an interval */
    memset(&pacing, 0, sizeof(pacing));
    host_duo_pacing_shown(&pacing, 5); host_duo_pacing_shown(&pacing, 5); host_duo_pacing_shown(&pacing, 4);
    assert(pacing.intervals == 0 && pacing.last == 5);
    /* the lag between the displays: either may report first, a frame only one showed counts for nothing */
    static struct host_duo_pacing paired;
    for (uint64_t frame = 1; frame <= 100; frame++) {
        int first = frame & 1;
        double inner = 20 + frame / 60.0, cover = inner + 0.004;
        host_duo_pacing_pair(&paired, frame, first, first ? cover : inner);
        host_duo_pacing_pair(&paired, frame, !first, frame % 10 ? first ? inner : cover : 0);
    }
    for (int i = 0; i < HOST_DUO_PACING_FRAMES; i++) host_duo_pacing_frame(&paired, 1, &report);
    assert(report.lags == 90 && fabs(report.lag - 0.004) < 1e-5 && fabs(report.lag_longest - 0.004) < 1e-5);
    host_duo_pacing_pair(&paired, 700, 0, 40); host_duo_pacing_pair(&paired, 708, 1, 41);   /* (a reused slot) */
    host_duo_pacing_pair(&paired, 709, 1, 41.03); host_duo_pacing_pair(&paired, 709, 0, 41);
    for (int i = 0; i < HOST_DUO_PACING_FRAMES; i++) host_duo_pacing_frame(&paired, 1, &report);
    assert(report.lags == 1 && fabs(report.lag - 0.03) < 1e-5);
}

int main(void)
{
    check_decisions();
    check_posture_sequence();
    check_cover_half();
    check_stacking();
    check_presentation();
    check_every_input();
    check_pacing();
    puts("duo dual policy: passed");
    return 0;
}
