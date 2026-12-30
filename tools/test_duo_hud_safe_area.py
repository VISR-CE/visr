"""Catch a split screen view's HUD laid out against a display other than its own (Duo two-screen play): for any
insets on any side of either view, every anchor and the scope stay inside that view's safe rectangle, the reticle stays
on the view's center, and a view that shares its display keeps the layout it had. The HUD's size is the class's other
half: views with a display each take two-screen play's size (`debug.two_screens_hud_scale`), and split screen's views on
one display take split screen's (`debug.split_hud_scale`), whatever the other is set to, and the crosshairs' measured
reach (what a view's notice line keeps clear of) is their bitmap at that size."""
from pathlib import Path
import subprocess

from probekit import cc
from harness import function

ROOT = Path(__file__).resolve().parents[1]


def test_view_hud_follows_its_own_display(tmp_path):
    hud = (ROOT / "source/interface/hud_draw.c").read_text()
    names = ["hud_view_holes", "hud_split_small_views", "hud_split_view_inset", "hud_split_view_insets", "hud_split_scale_setting",
             "hud_split_hud_scale", "hud_full_layout_apply", "hud_full_layout_active", "hud_window_reach", "hud_zoomed_layout_begin",
             "hud_calculate_point", "hud_reticle_view_valid", "hud_reticle_note", "hud_reticle_frame_begin",
             "hud_reticle_frame_end", "hud_reticle_reach"]
    functions = "\n".join(function(hud, name) for name in names)
    displays = (ROOT / "port/linux/src/halo_view_display.c").read_text().replace(
        '#include "../include/halo_view_display.h"', "").replace('#include "port_config.h"', "")
    header = (ROOT / "port/linux/include/halo_view_display.h").read_text()
    program = r'''
#define HALO_ILP32 1
#define HALO_IOS 1
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* SURFACE_HEADER */
/* HEADER */
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#define TRUE 1
#define FALSE 0
#define STACK_BUFFER_LENGTH 4
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(value, bit) ((value) & FLAG(bit))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define PIN(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))
#define _hud_anchor_right_bit 0
#define _hud_anchor_bottom_bit 1
#define csmemset memset
#define match_assert(...) ((void)0)
#define match_assert_stack_frame(...) ((void)0)
typedef int boolean;
typedef float real;
typedef struct { short x, y; } point2d;
typedef struct { real x, y; } real_point2d;
typedef struct { real x0, x1, y0, y1; } real_rectangle2d;
typedef struct { real i, j; } real_vector2d;
typedef union { struct { short y0, x0, y1, x1; }; short v[4]; } rectangle2d;
enum { _hud_anchor_top_left, _hud_anchor_top_right, _hud_anchor_bottom_left,
       _hud_anchor_bottom_right, _hud_anchor_center };
struct hud_absolute_placement_definition { short corner; };
struct hud_placement_definition { point2d offset; };
struct bitmap_data { point2d registration_point; short width, height; };
struct cameras { rectangle2d viewport_bounds, window_bounds; };
static struct { short local_player_index, window_index; struct cameras camera; } render;
static struct { struct cameras camera; } global_window_parameters;
static struct { struct { rectangle2d frame_bounds; } reserved04; } rasterizer_globals;
static boolean hud_full_layout_held, hud_portrait_layout_held;
static real hud_full_layout_scale = 1;
static struct { rectangle2d render_viewport_bounds, render_window_bounds, rasterizer_viewport_bounds,
    rasterizer_window_bounds; } hud_full_layout_saved;
static int host_separate, players;
/* fake: a view for each player, as each case sets them */
short main_get_window_count(void) { return (short)players; }
static struct halo_view_display shown[2];
/* fake: the host's answer, as each case sets it */
_Bool host_duo_dual_view_displays(struct halo_view_display *out)
{ if (host_separate) memcpy(out, shown, sizeof(shown)); return host_separate != 0; }
static int host_cover;
static float shown_cover[4];
/* fake: the host's answer, as each case sets it */
_Bool host_duo_dual_cover_insets(float *out)
{ if (host_cover) memcpy(out, shown_cover, sizeof(shown_cover)); return host_cover != 0; }
/* fake: the game's own picture */
unsigned char halo_screen_of_views(void) { return 0; }
/* fake: an open Duo */
_Bool host_duo_dual_closed(void) { return 0; }
/* fake: no hole the system names, the insets alone */
int host_duo_dual_holes(float *out) { (void)out; return 0; }
static long get_return_eip(void) { return 0; }
static long fast_ftol(real x) { return (long)x; }
short halo_viewed_player_count(void) { return (short)players; }
static short local_player_count(void) { return (short)players; }
static long halo_screen_width(void) { return 705; }
static real hud_globals_get_scale(boolean multiplayer) { (void)multiplayer; return 1; }
static void halo_hud_group_corner(short corner) { (void)corner; }
/* fake: hud_clear.c is its own test's (test_hud_clear.py) */
static void halo_hud_clear_centered(int centered) { (void)centered; }
static boolean hud_split_screen_layout(void) { return FALSE; }
static double tested_scale;
static unsigned long changes = 1;
/* fake: the settings' change count, which a case steps */
static unsigned long config_changes(void) { return changes; }
/* fake: two-screen play is on */
static const char *config_string(const char *name) { (void)name; return "auto"; }
static double tested_two_screens_scale;
/* fake: automatic margin, and the HUD sizes under test: split screen's and two-screen play's */
static double config_real(const char *name)
{ return strstr(name, "margin") ? -1.0 : strstr(name, "two_screens") ? tested_two_screens_scale : tested_scale; }
static void rasterizer_hud_layout_viewport(rectangle2d const *viewport) { (void)viewport; }
/* DISPLAYS */
/* (hud_draw.c's: each view's crosshair reach this frame and the last that drew one) */
static real hud_reticle_now[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS], hud_reticle_kept[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
/* FUNCTIONS */
/* a crosshair bitmap rows tall, drawn about the view's center as hud_draw_bitmap_with_meter draws it at the HUD's size,
   measured; how many of the view's rows it reaches from the center */
static real reticle_rows(rectangle2d const *view, real rows) {
    struct hud_absolute_placement_definition absolute = {_hud_anchor_center};
    struct hud_placement_definition placement = {{0, 0}};
    point2d point;
    real_rectangle2d bounds = {0, 0, -rows / 2, rows / 2};
    real_vector2d scale = {1, 1};
    hud_calculate_point(0, &absolute, &placement, NULL, FALSE, 0, &point);
    hud_reticle_frame_begin();
    hud_reticle_note(&point, &bounds, &scale);
    hud_reticle_frame_end();
    return hud_reticle_reach(render.window_index) * (view->y1 - view->y0);
}
static point2d anchor(short corner) {
    struct hud_absolute_placement_definition absolute = {corner};
    struct hud_placement_definition placement = {{0, 0}};
    point2d point;
    hud_calculate_point(0, &absolute, &placement, NULL, FALSE, 0, &point);
    return point;
}
/* a whole frame is laid out for the game's own screen: the cover showing it never changes its insets (the cover fits it
   clear of its own cutout, host_duo_dual_safe), while views with displays of their own keep clear of theirs */
static void check_whole_frames(void) {
    for (int bits = 0; bits < 4; bits++)
    for (int side = 0; side < 4; side++) {
        float own[4] = {0.02f, 0.02f, 0.02f, 0.02f};
        host_separate = bits & 1; host_cover = bits >> 1;
        memset(shown_cover, 0, sizeof(shown_cover)); memset(shown, 0, sizeof(shown));
        shown[0].insets[side] = 0.1f; shown_cover[side] = 0.1239f;
        halo_view_displays_latch();
        host_separate = host_cover = 0;   /* (one answer for the frame) */
        halo_view_frame_insets(own);
        for (int i = 0; i < 4; i++)
            CHECK(own[i] == (i != side ? 0.02f : bits & 1 ? 0.1f : 0.02f));
    }
    halo_view_displays_latch();
}
/* ordinary split screen is where it was before views had displays of their own: for two to four players, in views of
   even and odd sizes at any position, the HUD's window is its margin in from every side, the centered anchor (the
   reticle's) is the middle of that window, and nav points circle a window of that size, to the unit */
static void check_ordinary_split(void) {
    halo_view_displays_latch();
    CHECK(!halo_views_separate());
    hud_full_layout_held = TRUE;
    for (players = 2; players <= 4; players++)
    for (int size = 0; size < 64; size++)
    for (int place = 0; place < 4; place++) {
        rectangle2d v = {.x0 = (short)(52 + place * 101), .y0 = (short)(36 + place * 67)};
        v.x1 = (short)(v.x0 + 290 + size); v.y1 = (short)(v.y0 + 200 + size / 2);
        render.window_index = (short)(place % players);
        hud_full_layout_saved.render_viewport_bounds = hud_full_layout_saved.rasterizer_viewport_bounds = v;
        real scale = hud_split_hud_scale();
        hud_full_layout_apply(scale);
        rectangle2d outer = render.camera.viewport_bounds, window = render.camera.window_bounds;
        long margin = MAX(1, (long)((players == 2 ? 0.03f : 0.05f) * (v.y1 - v.y0)));
        margin = (long)(margin / scale);
        CHECK(window.x0 == outer.x0 + margin && window.x1 == outer.x1 - margin);
        CHECK(window.y0 == outer.y0 + margin && window.y1 == outer.y1 - margin);
        point2d center = anchor(_hud_anchor_center);
        CHECK(center.x == (short)((window.x1 + window.x0) / 2) - outer.x0);
        CHECK(center.y == (short)((window.y1 + window.y0) / 2) - outer.y0);
        short reach_x, reach_y;
        hud_window_reach(&reach_x, &reach_y);
        CHECK(reach_x == window.x1 - window.x0 && reach_y == window.y1 - window.y0);
    }
    hud_full_layout_held = FALSE;
}
int main(int argc, char **argv) {
    (void)argc;
    check_whole_frames();
    /* the size is live (the knob chord steps it): a changed setting is the next frame's */
    players = 3;
    tested_scale = 0.5; CHECK(fabs(hud_split_hud_scale() - 0.5) < 1e-6);
    tested_scale = 0.65; CHECK(fabs(hud_split_hud_scale() - 0.5) < 1e-6);
    changes++; CHECK(fabs(hud_split_hud_scale() - 0.65) < 1e-6);
    changes++;
    tested_scale = atof(argv[1]);
    tested_two_screens_scale = atof(argv[2]);
    check_ordinary_split();
    const rectangle2d views[2] = {{.x0=200, .y0=36, .x1=505, .y1=240}, {.x0=200, .y0=240, .x1=505, .y1=444}};
    rasterizer_globals.reserved04.frame_bounds = (rectangle2d){.x0=52, .y0=36, .x1=653, .y1=444};
    unsigned seed = 7;
    for (int round = 0; round < 4000; round++) {
        /* round 0: none; 1-4: the cover's hole on each side; then generated, the two displays always differing */
        memset(shown, 0, sizeof(shown));
        shown[0].aspect = shown[1].aspect = 1.47f;
        if (round >= 1 && round <= 4) shown[0].insets[round - 1] = 0.1239f;
        else if (round > 4)
            for (int i = 0; i < 8; i++) { seed = seed * 1103515245u + 12345u; shown[i / 4].insets[i % 4] = ((seed >> 16) % 1500) / 10000.0f; }
        for (int view = 0; view < 2; view++) {
            rectangle2d v = views[view];
            players = 2; host_separate = 1; halo_view_displays_latch();
            /* a presenter that changes its mind mid-frame does not change the frame */
            host_separate = 0; CHECK(halo_views_separate());
            render.window_index = (short)view;
            hud_full_layout_saved.render_viewport_bounds = hud_full_layout_saved.rasterizer_viewport_bounds = v;
            hud_full_layout_held = TRUE;
            /* views with a display each: two-screen play's size, never split screen's */
            real scale = hud_split_hud_scale();
            CHECK(fabs(scale - tested_two_screens_scale) < 1e-6);
            hud_full_layout_apply(scale);
            /* the crosshair's reach is its bitmap at the HUD's size: 40 rows at 65% reach 13 of the view's rows */
            CHECK(fabs(reticle_rows(&v, 40) - 20 * scale) <= 1.5f);
            rectangle2d layout = render.camera.viewport_bounds;
            real w = layout.x1 - layout.x0, h = layout.y1 - layout.y0;
            point2d corner[5];
            for (int i = 0; i < 5; i++) {
                corner[i] = anchor((short)i);
                /* (a layout unit of slack: the layout rounds to whole units) */
                CHECK(corner[i].x >= shown[view].insets[0] * w - 1.5f && corner[i].x <= (1 - shown[view].insets[1]) * w + 1.5f);
                CHECK(corner[i].y >= shown[view].insets[2] * h - 1.5f && corner[i].y <= (1 - shown[view].insets[3]) * h + 1.5f);
            }
            /* the split margin stays where the display covers less */
            CHECK(render.camera.window_bounds.x0 - layout.x0 >= 6 / scale - 1 && layout.x1 - render.camera.window_bounds.x1 >= 6 / scale - 1);
            CHECK(render.camera.window_bounds.y0 - layout.y0 >= 6 / scale - 1 && layout.y1 - render.camera.window_bounds.y1 >= 6 / scale - 1);
            /* nav points circle the view's center, clear of every side */
            short reach_x, reach_y;
            hud_window_reach(&reach_x, &reach_y);
            CHECK(layout.x0 + layout.x1 - reach_x >= 2 * render.camera.window_bounds.x0 && layout.x0 + layout.x1 + reach_x <= 2 * render.camera.window_bounds.x1);
            CHECK(layout.y0 + layout.y1 - reach_y >= 2 * render.camera.window_bounds.y0 && layout.y0 + layout.y1 + reach_y <= 2 * render.camera.window_bounds.y1);
            CHECK(corner[4].x == (layout.x1 - layout.x0) / 2 || abs(corner[4].x - (layout.x0 + layout.x1) / 2 + layout.x0) <= 1);
            CHECK(abs(2 * corner[4].y - (layout.y1 - layout.y0)) <= 2);
            /* the scope: suspends the held layout, at the view's own size, centered, in the safe rectangle */
            hud_full_layout_held = FALSE;
            render.camera.viewport_bounds = v;
            render.camera.window_bounds = (rectangle2d){.x0=v.x0+4, .y0=v.y0+4, .x1=v.x1-4, .y1=v.y1-4};
            rectangle2d saved, zoom;
            hud_zoomed_layout_begin(&saved);
            zoom = render.camera.window_bounds;
            CHECK(zoom.x0 + zoom.x1 == v.x0 + v.x1 && zoom.y0 + zoom.y1 == v.y0 + v.y1);
            CHECK(zoom.x0 - v.x0 >= shown[view].insets[0] * 305 && v.x1 - zoom.x1 >= shown[view].insets[1] * 305);
            CHECK(zoom.y0 - v.y0 >= shown[view].insets[2] * 204 && v.y1 - zoom.y1 >= shown[view].insets[3] * 204);
            /* one display for all the views: the insets are not read, whatever was shown before */
            halo_view_displays_latch();
            CHECK(!halo_views_separate());
            for (players = 2; players <= 4; players++) {
                hud_full_layout_held = TRUE;
                real shared = hud_split_hud_scale();
                CHECK(fabs(shared - (players == 2 ? 1.0 : tested_scale)) < 1e-6);
                hud_full_layout_apply(shared);
                CHECK(fabs(reticle_rows(&v, 40) - 20 * shared) <= 1.5f);
                rectangle2d window = render.camera.window_bounds, outer = render.camera.viewport_bounds;
                hud_window_reach(&reach_x, &reach_y);
                CHECK(abs(reach_x - (window.x1 - window.x0)) <= 1 && abs(reach_y - (window.y1 - window.y0)) <= 1);
                short inset = (short)(MAX(1, (long)((players == 2 ? 0.03f : 0.05f) * 204)) / shared);
                CHECK(window.x0 == outer.x0 + inset && window.x1 == outer.x1 - inset);
                CHECK(window.y0 == outer.y0 + inset && window.y1 == outer.y1 - inset);
                hud_full_layout_held = FALSE;
                render.camera.viewport_bounds = v;
                render.camera.window_bounds = (rectangle2d){.x0=v.x0+4, .y0=v.y0+4, .x1=v.x1-4, .y1=v.y1-4};
                hud_zoomed_layout_begin(&saved);
                short columns = (short)((297 - 297 * 640 / 705) / 2);
                CHECK(render.camera.window_bounds.x0 == v.x0 + 4 + columns && render.camera.window_bounds.y0 == v.y0 + 4);
            }
        }
    }
    return 0;
}
'''
    source = tmp_path / "probe.c"
    binary = tmp_path / "probe"
    program = program.replace("/* SURFACE_HEADER */", (ROOT / "port/linux/include/halo_ui_surface.h").read_text())
    source.write_text(program.replace("/* HEADER */", header).replace("/* DISPLAYS */", displays).replace("/* FUNCTIONS */", functions))
    cc.build([source], output=binary, relaxed=["unused-variable", "unused-function"], port_stubs=True)
    # (split screen's size, two-screen play's size: the defaults, and others, always different from each other)
    for split, two_screens in (("0.75", "0.65"), ("1.0", "0.5"), ("0.85", "1.0"), ("0.5", "0.75")):
        subprocess.run([str(binary), split, two_screens], check=True)
