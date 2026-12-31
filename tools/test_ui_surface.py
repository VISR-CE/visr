"""Catch a player's screen on the wrong display, or a span that leaves its layout behind: in two-screen play a view's
span lays out in its own display's shape and puts the cameras back, only with two views that have displays wide enough
for the menus."""
from pathlib import Path
import subprocess

from probekit import cc
from harness import function

ROOT = Path(__file__).resolve().parents[1]

PROGRAM = r'''
#define HALO_IOS 1
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
typedef int boolean;
typedef union rectangle2d { struct { short y0, x0, y1, x1; }; short v[4]; } rectangle2d;
struct halo_view_display { float aspect, height_points, insets[4]; };
/* SURFACE_HEADER */
struct cameras { rectangle2d viewport_bounds, window_bounds; };
static struct { struct cameras camera; } render, global_window_parameters;
static int players, windows, separate, offset_on, set_count;
static struct halo_view_display displays[2];
static struct halo_ui_surface now;
static int own;
static rectangle2d held_viewport;
static int viewport_held;
static const rectangle2d views[2] = {{.x0=203, .y0=36, .x1=503, .y1=240}, {.x0=203, .y0=240, .x1=503, .y1=444}};
static short local_player_count(void) { return (short)players; }
static short main_get_window_count(void) { return (short)windows; }
/* fake: the latched displays each case sets, a view's own only in a frame of two views
(tools/test_duo_views_separate.py runs the real latch) */
static boolean halo_view_display(int view, struct halo_view_display *out)
{ if (!separate || windows != 2 || view < 0 || view > 1) return 0; *out = displays[view]; return 1; }
#define HALO_VIEW_HOLES 4
/* fake: no hole the system names (test_hud_clear.py has them) */
static int halo_view_display_holes(int view, float (*out)[4]) { (void)view; (void)out; return 0; }
static void compute_window_bounds(short view, short count, rectangle2d *bounds, rectangle2d *window)
{ CHECK(count == 2); *bounds = *window = views[view]; }
static short local_player_get_next(short player) { return player < 0 ? 0 : player == 0 && players > 1 ? 2 : NONE; }
static long fast_ftol(float x) { return (long)x; }
static void rasterizer_hud_layout_viewport(rectangle2d const *viewport)
{ viewport_held = viewport != NULL; if (viewport) held_viewport = *viewport; }
enum { _rasterizer_target_render_primary };
static int target_sets, target_set_held;
static void rasterizer_set_target(short target, short mipmap, unsigned color, boolean clear, boolean z)
{ CHECK(target == 0 && !mipmap && !color && !clear && z); target_sets++; target_set_held = viewport_held; }
static struct { int view, views, x0, y0, x1, y1; } menu_view;
void halo_screen_menu_view(int view, int views, int x0, int y0, int x1, int y1)
{ menu_view.view = view; menu_view.views = views; menu_view.x0 = x0; menu_view.y0 = y0; menu_view.x1 = x1; menu_view.y1 = y1; }
static void halo_screen_ui_offset(unsigned char centered) { offset_on = centered; }
void halo_ui_surface_set(struct halo_ui_surface const *surface) { own = surface != NULL; set_count++; if (surface) now = *surface; }
unsigned char halo_ui_surface_active(void) { return own != 0; }
static rectangle2d render_viewport, render_window, rasterizer_viewport, rasterizer_window;
static unsigned char held;
/* FUNCTIONS */
int main(void) {
    for (players = 1; players <= 4; players++)
    for (windows = 1; windows <= 4; windows++)
    for (separate = 0; separate < 2; separate++)
    for (int view = -1; view < 2; view++)
    for (int narrow = 0; narrow < 2; narrow++) {
        displays[0] = (struct halo_view_display){narrow ? 1.2f : 1.471f, 466, {0.12f, 0, 0, 0.07f}};
        displays[1] = (struct halo_view_display){narrow ? 1.2f : 1.469f, 470, {0, 0.1f, 0.02f, 0}};
        struct cameras before = {views[view == 1], views[view == 1]};
        render.camera = global_window_parameters.camera = before;
        rectangle2d bounds = {.x0=1, .y0=2, .x1=3, .y1=4};
        int want = windows == 2 && separate && view >= 0 && !narrow;
        CHECK(halo_screen_ui_begin((short)view, &bounds) == want && own == want && offset_on && viewport_held == want);
        if (want) {
            CHECK(now.width >= 704 && now.width <= 708 && now.width % 2 == 0 && now.lines == 204);
            CHECK(now.height_points == displays[view].height_points && !memcmp(now.insets, displays[view].insets, sizeof(now.insets)));
            CHECK(now.x == views[view].x0 && now.y == views[view].y0 && now.columns == 300 && now.rows == 204);
            CHECK(bounds.x0 == 0 && bounds.y0 == 0 && bounds.x1 == now.width && bounds.y1 == 480);
            CHECK(!memcmp(&held_viewport, &views[view], sizeof(held_viewport)) && render.camera.viewport_bounds.y1 == 480);
            /* a span inside a span changes nothing, and neither ends early */
            CHECK(!halo_screen_ui_begin((short)(1 - view), NULL) && own);
        } else CHECK(bounds.x0 == 1 && bounds.y1 == 4 && !memcmp(&render.camera, &before, sizeof(before)));
        /* the menu window fits its screens to this view, and only while the span lasts */
        CHECK(menu_view.view == view && menu_view.views == windows && menu_view.x0 == (want ? 0 : 1) && menu_view.y0 == (want ? 0 : 2) &&
            menu_view.x1 == (want ? now.width : 3) && menu_view.y1 == (want ? 480 : 4));
        halo_screen_ui_end();
        CHECK(menu_view.view == -1 && menu_view.x1 == 0 && menu_view.y1 == 0);
        CHECK(!own && !offset_on && !viewport_held && !memcmp(&render.camera, &before, sizeof(before)) &&
            !memcmp(&global_window_parameters.camera, &before, sizeof(before)));
        /* the overlays' span: the whole display, inside what the display covers, and nothing cleared */
        target_sets = 0;
        CHECK(halo_screen_overlay_begin((short)view) == want && own == want && target_sets == want);
        if (want) {
            rectangle2d const *window = &render.camera.window_bounds;
            CHECK(target_set_held && !offset_on && render.camera.viewport_bounds.x1 == now.width);
            CHECK(window->x0 >= now.insets[0] * now.width && window->x1 <= now.width - now.insets[1] * now.width);
            CHECK(window->y0 >= 36 && window->y1 <= 444 && window->x0 >= 48 && window->x1 <= now.width - 48);
            CHECK(window->y0 >= now.insets[2] * 480 && window->y1 <= 480 - now.insets[3] * 480);
            CHECK(!halo_screen_overlay_begin((short)(1 - view)));
        }
        halo_screen_overlay_end();
        CHECK(!own && !viewport_held && target_sets == 2 * want && !memcmp(&render.camera, &before, sizeof(before)) &&
            !memcmp(&global_window_parameters.camera, &before, sizeof(before)));
        if (want) CHECK(!target_set_held);
    }
    players = 2;
    CHECK(halo_ui_view_of_player(0) == 0 && halo_ui_view_of_player(2) == 1 && halo_ui_view_of_player(1) == NONE);
    CHECK(halo_ui_view_of_player(NONE) == NONE);
    /* and back: a view's player, none for a view nobody has (a shift by it was once unchecked) */
    CHECK(halo_ui_player_of_view(0) == 0 && halo_ui_player_of_view(1) == 2 && halo_ui_player_of_view(2) == NONE);
    CHECK(halo_ui_player_of_view(NONE) == NONE);
    players = 1;
    CHECK(halo_ui_player_of_view(0) == 0 && halo_ui_player_of_view(1) == NONE);
    players = 2;
    return 0;
}
'''


def test_a_views_span_is_its_own_display_and_ends_where_it_began(tmp_path):
    surface = (ROOT / "port/linux/game/ui_surface.c").read_text()
    spans = "\n".join(function(surface, name) for name in (
        "surface_of_view", "halo_ui_view_of_player", "halo_ui_player_of_view", "surface_hold", "surface_release", "surface_layout",
        "halo_screen_ui_begin", "halo_screen_ui_end", "halo_screen_overlay_begin", "halo_screen_overlay_end"))
    program = PROGRAM.replace("/* SURFACE_HEADER */", (ROOT / "port/linux/include/halo_ui_surface.h").read_text())
    program = program.replace("/* FUNCTIONS */", spans)
    source = tmp_path / "probe.c"
    binary = tmp_path / "probe"
    source.write_text(program.replace("unsigned char halo_screen_ui_begin(short view", "boolean halo_screen_ui_begin(short view")
        .replace("unsigned char halo_screen_overlay_begin(short view", "boolean halo_screen_overlay_begin(short view"))
    cc.build([source], output=binary, relaxed=["unused-function", "unused-variable"])
    subprocess.run([str(binary)], check=True)
