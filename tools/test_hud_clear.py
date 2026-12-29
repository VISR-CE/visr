"""Class: a HUD element moved for a hole in the display that it does not meet. For the cover's camera hole and for
holes anywhere, every element clear of the holes keeps the place it has without them, every element that meets one moves
the shortest way off all of them and stays in its view, and nothing anchored to the view's center (the crosshairs) moves.
Each element moves by what it drew the frame before, where it would be without a hole, so a move does not feed back."""
import subprocess

from probekit import cc

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <stdarg.h>
static char noted[256];
/* fake: keeps the last line logged */
void platform_log(char const *format, ...) { va_list a; va_start(a, format); vsnprintf(noted, sizeof(noted), format, a); va_end(a); }
#include "../port/linux/game/hud_group.c"
#include "../port/linux/game/hud_clear.c"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static int meets_any(float const e[4], float const (*h)[4], int n) {
    for (int i = 0; i < n; i++) if (meets(e, h[i])) return 1;
    return 0;
}
static float rnd(unsigned *seed, float lo, float hi) {
    *seed = *seed * 1103515245u + 12345u;
    return lo + (hi - lo) * ((*seed >> 8) & 0xffff) / 65535.0f;
}
int main(void) {
    unsigned seed = 11;
    float bounds[4] = {0, 0, 706, 480};
    /* the cover's camera hole as the system's inset reports it (left, 12.39%), as a hole, then anywhere */
    for (int round = 0; round < 20000; round++) {
        float holes[3][4], element[4], shift[2];
        int n = round < 10 ? 1 : 1 + (int)rnd(&seed, 0, 2.99f);
        if (round < 10) { holes[0][0] = 0; holes[0][1] = 190; holes[0][2] = 87.5f; holes[0][3] = 290; }
        else for (int i = 0; i < n; i++) {
            float x = rnd(&seed, 0, 680), y = rnd(&seed, 0, 460);
            holes[i][0] = x; holes[i][1] = y; holes[i][2] = x + rnd(&seed, 4, 120); holes[i][3] = y + rnd(&seed, 4, 120);
        }
        float x = rnd(&seed, 0, 600), y = rnd(&seed, 0, 420);
        element[0] = x; element[1] = y; element[2] = x + rnd(&seed, 2, 200); element[3] = y + rnd(&seed, 2, 100);
        if (element[2] > 706 || element[3] > 480) continue;
        halo_hud_clear_shift(element, bounds, (float const (*)[4])holes, n, shift);
        if (!meets_any(element, (float const (*)[4])holes, n)) { CHECK(shift[0] == 0 && shift[1] == 0); continue; }
        CHECK(shift[0] == 0 || shift[1] == 0);
        float moved[4] = {element[0] + shift[0], element[1] + shift[1], element[2] + shift[0], element[3] + shift[1]};
        if (shift[0] == 0 && shift[1] == 0) continue;  /* (nowhere to go: it stays) */
        CHECK(!meets_any(moved, (float const (*)[4])holes, n));
        CHECK(moved[0] >= bounds[0] && moved[1] >= bounds[1] && moved[2] <= bounds[2] && moved[3] <= bounds[3]);
        /* the shortest: no smaller move along either axis clears every hole */
        float d = fabsf(shift[0]) + fabsf(shift[1]);
        for (int axis = 0; axis < 2; axis++)
        for (float by = -d + 0.5f; by < d - 0.5f; by += 0.5f) {
            float t[4] = {element[0] + (axis ? 0 : by), element[1] + (axis ? by : 0), element[2] + (axis ? 0 : by), element[3] + (axis ? by : 0)};
            if (t[0] >= bounds[0] && t[1] >= bounds[1] && t[2] <= bounds[2] && t[3] <= bounds[3])
                if (!meets_any(t, (float const (*)[4])holes, n)) {
                    fprintf(stderr, "n %d e %g %g %g %g shift %g %g axis %d by %g\n", n, element[0], element[1], element[2], element[3], shift[0], shift[1], axis, by);
                    for (int i = 0; i < n; i++) fprintf(stderr, " h %g %g %g %g\n", holes[i][0], holes[i][1], holes[i][2], holes[i][3]);
                    exit(1);
                }
        }
    }
    /* through a frame: a view with a hole at its left (the cover's), the weapon's corner meeting it and the motion
       sensor below it not; the other view has none */
    {
        float hole[1][4] = {{0, 0.25f, 0.12f, 0.6f}}, view0[4] = {0, 0, 706, 480}, s[2];
        for (int frame = 0; frame < 3; frame++) {
            halo_hud_group_frame_begin();
            halo_hud_clear_begin(0, view0, (float const (*)[4])hole, 1, NULL);
            halo_hud_group_begin(HALO_HUD_GROUP_WEAPON);
            halo_hud_clear_centered(0);
            CHECK(halo_hud_clear_drawing(s));
            CHECK(frame == 0 ? s[0] == 0 && s[1] == 0 : s[0] > 0 && s[1] == 0);
            halo_hud_clear_drew(30, 150, 160, 200);   /* where it is without the hole */
            /* the crosshairs, anchored to the center, in the weapon's group: neither moved nor measured */
            halo_hud_clear_centered(1);
            CHECK(!halo_hud_clear_drawing(s) && s[0] == 0 && s[1] == 0);
            halo_hud_clear_drew(0, 0, 706, 480);
            halo_hud_group_end();
            halo_hud_group_begin(HALO_HUD_GROUP_TRACKER);
            halo_hud_clear_centered(0);
            CHECK(halo_hud_clear_drawing(s) && s[0] == 0 && s[1] == 0);
            halo_hud_clear_drew(30, 330, 130, 440);
            halo_hud_group_end();
            /* the screen flash, measured off, is no element */
            halo_hud_group_measure(0);
            CHECK(!halo_hud_clear_drawing(s));
            halo_hud_group_measure(1);
            halo_hud_clear_element(HALO_HUD_CLEAR_SCORE);
            CHECK(halo_hud_clear_drawing(s) && s[0] == 0 && s[1] == 0);
            halo_hud_clear_drew(300, 440, 400, 460);
            halo_hud_clear_element(-1);
            halo_hud_clear_end();
            if (frame) CHECK(fabsf(s[0]) < 1e-4f);
            halo_hud_clear_begin(1, view0, NULL, 0, NULL);
            CHECK(!halo_hud_clear_drawing(s));
            halo_hud_clear_end();
        }
        /* moved off the hole by its right edge: 0.12 * 706 - 30 */
        halo_hud_clear_begin(0, view0, (float const (*)[4])hole, 1, NULL);
        halo_hud_group_begin(HALO_HUD_GROUP_WEAPON);
        halo_hud_clear_centered(0);
        CHECK(halo_hud_clear_drawing(s) && fabsf(s[0] - (0.12f * 706 - 30)) < 0.01f);
        halo_hud_group_end();
        halo_hud_clear_end();
    }
    puts("ok");
    return 0;
}
'''


def run_probe(tmp_path, text, *arguments):
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    probe = tools / "probe.c"
    probe.write_text(text.replace("../port/", str(cc.ROOT / "port") + "/"))
    binary = tmp_path / "probe"
    cc.build([probe], output=binary, relaxed=["unused-variable", "unused-function"])
    return subprocess.run([binary, *arguments], capture_output=True, text=True)


def test_hud_elements_keep_clear_of_holes_and_only_they_move(tmp_path):
    out = run_probe(tmp_path, PROBE)
    assert out.returncode == 0, out.stderr


ROWS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdarg.h>
static char noted[256];
/* fake: keeps the last line logged */
void platform_log(char const *format, ...) { va_list a; va_start(a, format); vsnprintf(noted, sizeof(noted), format, a); va_end(a); }
#include "../port/linux/game/hud_group.c"
#include "../port/linux/game/hud_clear.c"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d round %d rule %s: %s\n", __LINE__, round_now, rule_names[rule_now], #x); exit(1); } } while (0)
static int round_now, rule_now;
static float rnd(unsigned *seed, float lo, float hi) {
    *seed = *seed * 1103515245u + 12345u;
    return lo + (hi - lo) * ((*seed >> 8) & 0xffff) / 65535.0f;
}
static void set(float e[4], float x0, float y0, float w, float h) { e[0] = x0; e[1] = y0; e[2] = x0 + w; e[3] = y0 + h; }
static int meets_any(float const e[4], float const (*h)[4], int n) {
    for (int i = 0; i < n; i++) if (meets(e, h[i])) return 1;
    return 0;
}
static int inside(float const e[4], float const s[4]) {
    return e[0] >= s[0] - 0.01f && e[1] >= s[1] - 0.01f && e[2] <= s[2] + 0.01f && e[3] <= s[3] + 0.01f;
}
enum { WEAPON, HEALTH, TRACKER, PROMPT, MESSAGES, SCORE, N };
int main(int argc, char **argv) {
    unsigned seed = 23;
    int only = argc > 1 ? halo_hud_clear_rule_named(argv[1]) : -1, moved_rows = 0, sideways = 0;
    const float sizes[] = {0.75f, 0.65f, 0.55f, 0.5f};
    for (round_now = 0; round_now < 40000; round_now++)
    for (rule_now = only < 0 ? HALO_HUD_CLEAR_DOWN : only; rule_now < (only < 0 ? HALO_HUD_CLEAR_RULES : only + 1); rule_now++) {
        struct halo_hud_clear_layout layout;
        float size = sizes[round_now % 4], bounds[4], holes[2][4], e[N][4], shift[N][2], moved[N][4];
        float x = round_now % 3 ? 0 : rnd(&seed, 0, 300), y = round_now % 5 ? 0 : 720, w = rnd(&seed, 900, 1100), h = 720, margin;
        int n = 1 + (round_now & 1), rows[N];
        set(bounds, x, y, w, h);
        layout.rule = rule_now;
        layout.gap = margin = (float)(int)(0.05f * h);
        /* what the display covers at each edge: a camera hole's band at either side, a home bar */
        layout.safe[0] = x + (round_now % 7 < 3 ? rnd(&seed, 0, 0.15f) * w : 0);
        layout.safe[2] = x + w - (round_now % 7 > 4 ? rnd(&seed, 0, 0.2f) * w : 0);
        layout.safe[1] = y;
        layout.safe[3] = y + h - rnd(&seed, 0, 0.08f) * h;
        if (round_now < 8) {
            /* a cover as its system reports it: the lens, and the block around it at the top left (mirrored: right) */
            float lens[4] = {0.0433f, 0.0636f, 0.0978f, 0.1439f}, block[4] = {0, 0, 0.2886f, 0.1822f};
            n = 2;
            layout.safe[0] = x + (round_now & 1 ? 0 : 0.1239f * w);
            layout.safe[2] = x + w - (round_now & 1 ? 0.1239f * w : 0);
            for (int side = 0; side < 4; side++) { holes[0][side] = lens[side]; holes[1][side] = block[side]; }
            if (round_now & 1) for (int i = 0; i < 2; i++) { float x0 = 1 - holes[i][2]; holes[i][2] = 1 - holes[i][0]; holes[i][0] = x0; }
            for (int i = 0; i < 2; i++) for (int side = 0; side < 4; side++)
                holes[i][side] = bounds[side & 1] + holes[i][side] * (side & 1 ? h : w);
        } else for (int i = 0; i < n; i++) {
            /* anywhere on either side, at an edge or off it */
            float hw = rnd(&seed, 0.03f, 0.3f) * w, hh = rnd(&seed, 0.03f, 0.25f) * h;
            float hx = round_now % 4 == 0 ? 0 : round_now % 4 == 1 ? w - hw : rnd(&seed, 0, w - hw), hy = rnd(&seed, 0, h - hh);
            set(holes[i], x + hx, y + hy, hw, hh);
        }
        /* the HUD at this size, as hud_full_layout_apply lays it out: each corner's elements at its corner of the
           safe rectangle less the margin */
        float l = layout.safe[0] + margin, r = layout.safe[2] - margin, t = layout.safe[1] + margin, b = layout.safe[3] - margin;
        memset(e, 0, sizeof(e));
        set(e[WEAPON], l, t, rnd(&seed, 150, 300) * size, rnd(&seed, 60, 130) * size);
        { float hw = rnd(&seed, 150, 260) * size; set(e[HEALTH], r - hw, t, hw, rnd(&seed, 50, 90) * size); }
        { float ts = rnd(&seed, 100, 140) * size; set(e[TRACKER], l, b - ts, ts, ts); }
        if (round_now % 3 == 0) { float pw = rnd(&seed, 100, 400) * size; set(e[PROMPT], (l + r - pw) / 2, t + rnd(&seed, 0, 0.3f) * h, pw, 24 * size); }
        if (round_now % 4 == 0) set(e[MESSAGES], l, y + 0.4f * h, rnd(&seed, 100, 300) * size, rnd(&seed, 20, 120) * size);
        if (round_now % 5 == 0) { float sw = rnd(&seed, 80, 200) * size; set(e[SCORE], r - sw, b - 40 * size, sw, 40 * size); }
        halo_hud_clear_shifts(&layout, (float const (*)[4])e, N, bounds, (float const (*)[4])holes, n, shift);
        for (int i = 0; i < N; i++) {
            rows[i] = drawn(e[i]) ? row_of(e[i], bounds) : -1;
            move(e[i], shift[i], moved[i]);
            if (!drawn(e[i])) CHECK(shift[i][0] == 0 && shift[i][1] == 0);
            /* the HUD stays inside its view's safe rectangle */
            else CHECK(inside(moved[i], layout.safe));
        }
        for (int row = 0; row < ROW_COUNT; row++) {
            int met = 0, still = 0, any = 0;
            float dy = 0;
            for (int i = 0; i < N; i++) if (rows[i] == row) {
                /* level: every element of a row moves up or down by the same */
                if (!any) dy = shift[i][1];
                if (fabsf(shift[i][1] - dy) > 0.001f) { fprintf(stderr, "level: round %d rule %s row %d: %g and %g\n", round_now, rule_names[rule_now], row, dy, shift[i][1]); exit(2); }
                any = 1;
                met |= meets_any(e[i], (float const (*)[4])holes, n);
                still |= meets_any(moved[i], (float const (*)[4])holes, n);
            }
            /* a row no element of which meets a hole keeps its place */
            if (!met) for (int i = 0; i < N; i++) if (rows[i] == row) CHECK(shift[i][0] == 0 && shift[i][1] == 0);
            if (met && !still) { moved_rows++; sideways += dy == 0; }
            /* none meets a hole, unless the row has nowhere level to go: no move toward the middle clears it all */
            if (still) for (float d = 0.5f; d < h; d += 0.5f) {
                float by[2] = {0, row == ROW_TOP ? d : -d};
                int fits = 1;
                for (int i = 0; fits && i < N; i++) if (rows[i] == row) {
                    float m[4], grown[2][4];
                    move(e[i], by, m);
                    for (int k = 0; k < n; k++) set(grown[k], holes[k][0] - margin - 0.5f, holes[k][1] - margin - 0.5f, holes[k][2] - holes[k][0] + 2 * margin + 1, holes[k][3] - holes[k][1] + 2 * margin + 1);
                    fits = inside(m, layout.safe) && !meets_any(m, (float const (*)[4])grown, n);
                }
                CHECK(!fits);
            }
        }
    }
    /* the rules do move rows, and side and in along the row */
    if (only != HALO_HUD_CLEAR_EACH) { rule_now = 0; CHECK(moved_rows > 10000 && sideways > 3000); }
    /* through a frame, on the cover as reported: the weapon's corner and the health keep one line under every rule,
       and what was measured in another rectangle (the overlays') is not laid out with them */
    for (rule_now = HALO_HUD_CLEAR_DOWN; only < 0 && rule_now < HALO_HUD_CLEAR_RULES; rule_now++) {
        struct halo_hud_clear_layout layout = {rule_now, 36, {131, 720, 1059, 1440}};
        float holes[2][4] = {{0.0433f, 0.0636f, 0.0978f, 0.1439f}, {0, 0, 0.2886f, 0.1822f}}, view[4] = {0, 720, 1059, 1440};
        float other[4] = {0, 0, 706, 480}, weapon[2], health[2], s[2];
        for (int frame = 0; frame < 3; frame++) {
            halo_hud_group_frame_begin();
            halo_hud_clear_begin(HALO_VIEW_COVER, view, (float const (*)[4])holes, 2, &layout);
            halo_hud_group_begin(HALO_HUD_GROUP_WEAPON);
            halo_hud_clear_centered(0);
            CHECK(halo_hud_clear_drawing(weapon));
            halo_hud_clear_drew(167, 756, 367, 846);
            halo_hud_group_end();
            halo_hud_group_begin(HALO_HUD_GROUP_UNIT);
            halo_hud_clear_centered(0);
            CHECK(halo_hud_clear_drawing(health));
            halo_hud_clear_drew(843, 756, 1023, 816);
            halo_hud_group_end();
            halo_hud_clear_end();
            CHECK(weapon[1] == health[1]);
            if (frame) CHECK(weapon[0] != 0 || weapon[1] != 0);
            if (frame && rule_now == HALO_HUD_CLEAR_DOWN) CHECK(weapon[0] == 0 && health[0] == 0 && fabsf(weapon[1] - (0.1822f * 720 + 36 - 36)) < 0.01f);
            if (frame && rule_now == HALO_HUD_CLEAR_SIDE) CHECK(weapon[1] == 0 && health[0] == 0 && fabsf(weapon[0] - (0.2886f * 1059 + 36 - 167)) < 0.01f);
            if (frame == 1) CHECK(strstr(noted, "hud hole: view 1 rule ") && strstr(noted, rule_names[rule_now]));
            if (frame && rule_now == HALO_HUD_CLEAR_IN) CHECK(weapon[1] == 0 && weapon[0] > 0 && fabsf(weapon[0] + health[0]) < 0.001f);
            halo_hud_clear_begin(HALO_VIEW_COVER, other, (float const (*)[4])holes, 2, &layout);
            halo_hud_clear_element(HALO_HUD_CLEAR_TITLES);
            CHECK(halo_hud_clear_drawing(s) && s[0] == 0 && s[1] == 0);
            halo_hud_clear_drew(300, 200, 400, 230);
            halo_hud_clear_element(-1);
            halo_hud_clear_end();
        }
    }
    puts("ok");
    return 0;
}
'''


def test_a_hole_keeps_each_row_of_the_hud_level(tmp_path):
    """Class: one element of a row moved off a hole by itself, leaving its row uneven (the ammunition lower than the
    health and the shield). For holes anywhere on either side, at every HUD size and under every rule
    (debug.hud_hole_rule: down, side, in), a view's upper elements move up or down only together and so do its lower
    ones, none meets a hole unless its row has nowhere level to go, a row that meets none keeps its place, and all
    stay inside the view's safe rectangle."""
    out = run_probe(tmp_path, ROWS)
    assert out.returncode == 0, out.stderr


def test_the_first_rule_left_a_row_uneven(tmp_path):
    """The same probe under "each", the rule before rows: it fails on level."""
    out = run_probe(tmp_path, ROWS, "each")
    assert out.returncode == 2 and out.stderr.startswith("level:"), out.stderr



GONE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdarg.h>
static int gone_lines;
/* fake: counts the lines that say an element is gone */
void platform_log(char const *format, ...) { gone_lines += strstr(format, " gone") != NULL; }
#include "../port/linux/game/hud_group.c"
/* HUD CLEAR */
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d round %d rule %s: %s\n", __LINE__, round_now, rule_names[rule_now], #x); exit(1); } } while (0)
static int round_now, rule_now;
static float rnd(unsigned *seed, float lo, float hi) {
    *seed = *seed * 1103515245u + 12345u;
    return lo + (hi - lo) * ((*seed >> 8) & 0xffff) / 65535.0f;
}
#define ELEMENTS 5
static const int groups[ELEMENTS] = {HALO_HUD_GROUP_WEAPON, HALO_HUD_GROUP_UNIT, HALO_HUD_GROUP_TRACKER, -1, -1};
static const int others[ELEMENTS] = {-1, -1, -1, HALO_HUD_CLEAR_SCORE, HALO_HUD_CLEAR_NOTICES};
/* one frame of a view: each element that draws says where it is without the hole; out: how far each was moved */
static void frame(float const view[4], float const (*holes)[4], int count, struct halo_hud_clear_layout const *layout,
    float const (*at)[4], int const draws[ELEMENTS], float (*out)[2]) {
    halo_hud_group_frame_begin();
    halo_hud_clear_begin(HALO_VIEW_COVER, view, holes, count, layout);
    for (int i = 0; i < ELEMENTS; i++) {
        float s[2] = {0, 0};
        if (groups[i] >= 0) halo_hud_group_begin(groups[i]); else halo_hud_clear_element(others[i]);
        halo_hud_clear_centered(0);
        CHECK(halo_hud_clear_drawing(s));
        if (draws[i]) halo_hud_clear_drew(at[i][0], at[i][1], at[i][2], at[i][3]);
        if (groups[i] >= 0) halo_hud_group_end(); else halo_hud_clear_element(-1);
        out[i][0] = s[0]; out[i][1] = s[1];
    }
    halo_hud_clear_end();
}
int main(void) {
    unsigned seed = 5;
    int held = 0, hops = 0;
    /* elements anywhere about a hole at a top corner (the cover's camera), under every rule: some stop drawing */
    for (round_now = 0; round_now < 1500; round_now++) {
        float view[4] = {0, 0, 706, 480}, holes[1][4], at[ELEMENTS][4], before[ELEMENTS][2], now[ELEMENTS][2];
        float alone[ELEMENTS][4], want[HALO_HUD_GROUP_COUNT + HALO_HUD_CLEAR_COUNT][2], absolute[1][4];
        int all[ELEMENTS] = {1, 1, 1, 1, 1}, some[ELEMENTS], any = 0;
        struct halo_hud_clear_layout layout = {HALO_HUD_CLEAR_DOWN + round_now % 3, 8, {8, 8, 698, 472}};
        rule_now = layout.rule;
        memset(kept, 0, sizeof(kept)); memset(kept_age, 0, sizeof(kept_age));
        holes[0][0] = 0; holes[0][1] = 0; holes[0][2] = rnd(&seed, 0.05f, 0.3f); holes[0][3] = rnd(&seed, 0.05f, 0.25f);
        for (int side = 0; side < 4; side++) absolute[0][side] = holes[0][side] * view[2 | (side & 1)];
        for (int i = 0; i < ELEMENTS; i++) {
            float x = rnd(&seed, 8, 500), y = rnd(&seed, 8, i < 3 ? 120 : 100);
            at[i][0] = x; at[i][1] = y; at[i][2] = x + rnd(&seed, 40, 180); at[i][3] = y + rnd(&seed, 20, 60);
            some[i] = rnd(&seed, 0, 1) < 0.6f;
            any |= !some[i];
        }
        if (!any) some[(int)rnd(&seed, 0, ELEMENTS - 0.01f)] = 0;
        frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, all, before);
        frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, all, before);
        /* what the others stop drawing counts where it was for KEPT_FRAMES of frames: nothing hops under a flash */
        for (int f = 0; f <= KEPT_FRAMES; f++) {
            frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, some, now);
            for (int i = 0; i < ELEMENTS; i++)
                if (now[i][0] != before[i][0] || now[i][1] != before[i][1]) hops++;
        }
        CHECK(!hops);
        /* then it is forgotten: the rest are laid out as if it had never drawn */
        frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, some, now);
        memset(alone, 0, sizeof(alone));
        for (int i = 0; i < ELEMENTS; i++) if (some[i]) memcpy(alone[i], at[i], sizeof(alone[i]));
        halo_hud_clear_shifts(&layout, (float const (*)[4])alone, ELEMENTS, view, (float const (*)[4])absolute, 1, want);
        for (int i = 0; i < ELEMENTS; i++) {
            if (some[i]) CHECK(fabsf(now[i][0] - want[i][0]) < 0.001f && fabsf(now[i][1] - want[i][1]) < 0.001f);
            if (some[i] && (before[i][0] != want[i][0] || before[i][1] != want[i][1])) held++;
        }
        /* and one that comes back counts again from its next frame */
        frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, all, now);
        frame(view, (float const (*)[4])holes, 1, &layout, (float const (*)[4])at, all, now);
        for (int i = 0; i < ELEMENTS; i++) CHECK(now[i][0] == before[i][0] && now[i][1] == before[i][1]);
    }
    /* (the cases do have elements that an absent one held moved, and say so in the log) */
    rule_now = 0;
    CHECK(held > 100 && gone_lines > 1000);
    puts("ok");
    return 0;
}
"""


def run_gone(tmp_path, clear):
    # (hud_clear.c's text in place, its own includes by their paths, so a negative control can change it)
    clear = clear.replace('"../src/', f'"{cc.ROOT}/port/linux/src/').replace('"../include/', f'"{cc.ROOT}/port/linux/include/')
    return run_probe(tmp_path, GONE.replace("/* HUD CLEAR */", clear))


def test_an_element_that_stops_drawing_stops_holding_its_row(tmp_path):
    """Class: a measurement kept from a frame that no later frame confirms. An element's rectangle was kept until it drew
    again, so a prompt or a message that once met the hole held its row moved after it was gone. For elements anywhere
    about a hole under every rule: what stops drawing counts where it was for a flash's length, so nothing hops, and
    after that the rest are placed as if it had never drawn; one that comes back counts again."""
    from probekit import source
    out = run_gone(tmp_path, source.read("port/linux/game/hud_clear.c"))
    assert out.returncode == 0, out.stderr


def test_the_probe_catches_an_element_kept_forever_or_dropped_at_once(tmp_path):
    from probekit import source
    text = source.read("port/linux/game/hud_clear.c")
    # the code before: nothing ages
    forever = run_gone(tmp_path, source.mutated(text, "++kept_age[clear.view][slot] > KEPT_FRAMES", "0"))
    assert forever.returncode == 1 and "want[i]" in forever.stderr, forever.stderr
    # forgotten the first frame it is not drawn: a flash makes its row hop
    at_once = run_gone(tmp_path, source.mutated(text, "++kept_age[clear.view][slot] > KEPT_FRAMES", "1"))
    assert at_once.returncode == 1 and "!hops" in at_once.stderr, at_once.stderr


def test_a_hole_leaves_the_hud_insets_alone():
    """Class: a hole changing where elements that do not meet it are drawn. The HUD keeps the display's insets, a camera
    hole's band too, so the motion sensor and the rest stay where they are without a hole; hud_clear.c moves only what
    meets the hole."""
    from probekit import source
    for path, name in (("source/interface/hud_draw.c", "hud_split_view_insets"),
                       ("source/interface/hud_draw.c", "hud_full_layout_apply"),
                       ("port/linux/src/d3d8_device.c", "halo_screen_hud_frame")):
        body = source.body(path, name)
        for call in ("hud_view_holes(", "halo_view_display_holes("):
            assert not source.calls_in_order(body, call), f"{name} reads the holes"
