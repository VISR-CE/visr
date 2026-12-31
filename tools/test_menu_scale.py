"""The production C window preserves padded content at the largest fitting scale."""
from pathlib import Path
import subprocess

import pytest
from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("A C compiler is required for the menu scale probe")
    binary = tmp_path_factory.mktemp("menu_scale") / "probe"
    cc.build([ROOT / "port/ios/tests/menu_scale_probe.c", ROOT / "port/linux/src/menu_scale.c"], output=binary,
             std="c11", extra_warnings=True, includes=[ROOT / "port/linux/src"],
             options=["-idirafter", str(ROOT / "port/linux/include")], port_stubs=True)
    return binary


@pytest.mark.parametrize("height", [375, 402, 440, 834, 1080, 720, 900, 414, 480])
def test_menu_window(probe, height):
    top, bottom, scale = map(float, subprocess.check_output([str(probe), str(height)], text=True).split())
    padded_top, padded_bottom = 41 - 18, 443 + 4
    span = 480 if height >= 480 else max(height / 1.0, padded_bottom - padded_top)
    center = (padded_top + padded_bottom) / 2
    expected_top = min(max(center - span / 2, 0), 480 - span)
    assert top == pytest.approx(expected_top)
    assert bottom == pytest.approx(expected_top + span)
    assert scale == pytest.approx(height / span)
    assert 0 <= top <= padded_top
    assert padded_bottom <= bottom <= 480
    if height >= 480:
        assert (top, bottom) == (0, 480)
    elif height == 440:
        assert 480 - (bottom - top) == pytest.approx(40)
        assert scale == 1
    elif height in (375, 402):
        assert scale == pytest.approx(height / 424)
        assert scale < 1


@pytest.mark.parametrize("apple", [False, True])
def test_widget_viewport_and_pointer_round_trip(tmp_path, apple):
    """Execute the actual drawing coefficients and input inverse together."""
    if not cc.available():
        pytest.skip("A C compiler is required for the menu transform probe")
    helpers = (probe_source.region("port/linux/src/d3d8_device.c", "ui-surface") +
               probe_source.region("port/linux/src/d3d8_device.c", "menu-window"))
    coefficients = probe_source.region("port/linux/src/d3d8_device.c", "menu-zoom-coefficients")
    harness = r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "menu_scale.h"
#include "halo_ui_pointer.h"
#include "halo_ui_layout.h"
#include "halo_menu_screen.h"
#include "halo_ui_surface.h"
#include "halo_host_flags.h"
#define SCREEN_HEIGHT 480
#define CONFIG_SCENE_MENU 1
static int enabled = 1, scene = 1, height = 402, width = 1044;
static float insets_now[4];
int config_boolean(const char *name) { (void)name; return enabled; } /* fake: the probe switches the scale setting */
int halo_scene_class(void) { return scene; }
int halo_screen_ui_portrait(void) { return 0; }
long halo_screen_width(void) { return width; }
float halo_screen_pixel_scale(void) { return 3; }
void platform_video_window_size(int *w, int *h) { *w = width; *h = height; }
void platform_video_safe_insets(float *insets) { memcpy(insets, insets_now, sizeof(insets_now)); }
int host_sdl_menu_height_points(void) { return height; }
__HELPERS__
struct viewport { float viewport_scale[1][4], viewport_offset[1][4]; };
static void window_top(float *top, float *zoom) {
    struct menu_window window;
    menu_window_geometry(&window);
    *top = window.from[1] - window.to[1] / window.zoom; *zoom = window.zoom;
}
static void check(float x, float y) {
    float menu_from[2] = {0}, menu_to[2] = {0}, menu_zoom = 1;
    halo_screen_menu_window(1);
    menu_window_draw(menu_from, menu_to, &menu_zoom);
    halo_screen_menu_window(0);
    struct { float viewport_offset[4]; } device = { { width * 0.5f, 240 } };
    struct viewport uniforms = { { { width * 0.5f, -240 } }, { { width * 0.5f, 240 } } };
    struct viewport *converted = &uniforms;
    __COEFFICIENTS__
    float screen_x = x + (width - 640) / 2;
    float ndc_x = (screen_x - converted->viewport_offset[0][0]) / converted->viewport_scale[0][0];
    float ndc_y = (y - converted->viewport_offset[0][1]) / converted->viewport_scale[0][1];
    float drawn_x = (ndc_x + 1) * width / 2;
    float drawn_y = (1 - ndc_y) * 240;
    struct halo_ui_pointer p = {0};
    p.x = p.click_x = (short)floorf(drawn_x - (width - 640) / 2);
    p.y = p.click_y = (short)floorf(drawn_y);
    p.radius = 12;
    menu_window_pointer(&p);
    assert(fabsf(p.x - x) <= 1 && fabsf(p.y - y) <= 1);
    assert(p.click_x == p.x && p.click_y == p.y);
    assert(p.radius == (short)ceilf(12 / menu_zoom));
}
/* where a menu point is drawn in the frame, through the production coefficients, for a view's rectangle */
static void drawn(const struct halo_ui_surface *v, float x, float y, float *out_x, float *out_y) {
    float menu_from[2] = {0}, menu_to[2] = {0}, menu_zoom = 1, s = v->rows / 480;
    halo_screen_menu_window(1);
    menu_window_draw(menu_from, menu_to, &menu_zoom);
    struct { float viewport_offset[4]; } device = { { v->x + v->columns / 2, v->y + v->rows / 2 } };
    struct viewport uniforms = { { { v->columns / 2, -v->rows / 2 } }, { { v->x + v->columns / 2, v->y + v->rows / 2 } } };
    struct viewport *converted = &uniforms;
    __COEFFICIENTS__
    float frame_x = v->x + x * v->columns / halo_ui_surface_width() + halo_ui_layout_margin((int)halo_ui_surface_width()) * ui_surface_scale();
    float frame_y = v->y + y * s;
    *out_x = v->x + ((frame_x - converted->viewport_offset[0][0]) / converted->viewport_scale[0][0] + 1) * v->columns / 2;
    *out_y = v->y + (1 - (frame_y - converted->viewport_offset[0][1]) / converted->viewport_scale[0][1]) * v->rows / 2;
    halo_screen_menu_window(0);
}
/* Class: a screen laid out for the whole frame and shown on part of it. On a view's own display every answer, and every
   drawn point, is the one a screen of that display's shape would give, scaled into the view; insets differ on every side. */
static void check_surfaces(void) {
    const struct halo_ui_surface views[] = {
        {706, {0.1239f, 0.01f, 0.02f, 0.0738f}, 466, 204, 203, 36, 300, 204},
        {706, {0.03f, 0.11f, 0.05f, 0.0f}, 470, 204, 203, 240, 300, 204},
        {640, {0}, 0, 240, 10, 20, 320, 240}, {1044, {0.06f, 0.06f, 0, 0.05f}, 402, 222, 0, 0, 482, 222}};
    for (unsigned i = 0; i < sizeof(views) / sizeof(*views); i++)
    for (int content = 0; content < 2; content++) {
        struct halo_ui_surface view = views[i], whole = {views[i].width, {0}, 0, 480, 0, 0, (float)views[i].width, 480};
        struct halo_menu_screen a, b, c, d;
        float top[2], zoom[2], points[][2] = {{0, 33}, {320, 240}, {640, 447}, {17, 0}};
        scene = !content;
        halo_screen_menu_content(content ? 120 : 480, content ? 370 : 0);
        width = (int)view.width; height = (int)view.height_points;
        memcpy(insets_now, view.insets, sizeof(insets_now));
        halo_ui_surface_set(NULL);
        window_top(&top[0], &zoom[0]);
        halo_screen_menu_screen_rect(1, &a); halo_screen_menu_screen_rect(0, &c);
        float x[4], y[4];
        for (int p = 0; p < 4; p++) drawn(&whole, points[p][0], points[p][1], &x[p], &y[p]);
        /* the frame it is really shown in shares nothing with it */
        width = 1500; height = 111; insets_now[0] = insets_now[1] = insets_now[2] = insets_now[3] = 0.2f;
        halo_ui_surface_set(&view);
        window_top(&top[1], &zoom[1]);
        halo_screen_menu_screen_rect(1, &b); halo_screen_menu_screen_rect(0, &d);
        assert(top[0] == top[1] && zoom[0] == zoom[1] && !memcmp(&a, &b, sizeof(a)) && !memcmp(&c, &d, sizeof(c)));
        for (int p = 0; p < 4; p++) {
            float fx, fy;
            drawn(&view, points[p][0], points[p][1], &fx, &fy);
            /* (the view's rectangle is whole pixels: a column of its 480 lines' rounding) */
            assert(fabsf(fx - (view.x + x[p] * view.columns / view.width)) < 1.01f);
            assert(fabsf(fy - (view.y + y[p] * view.rows / 480)) < 0.01f);
        }
        halo_ui_surface_set(NULL);
        assert(halo_ui_surface_width() == 1500 && ui_surface_scale() == 1);
    }
    memset(insets_now, 0, sizeof(insets_now));
    scene = 1; width = 1044; height = 402;
    halo_screen_menu_content(480, 0);
}
int main(void) {
    check_surfaces();
    const int heights[] = {375, 402, 440, 834, 1080, 720, 900};
    for (unsigned i = 0; i < sizeof(heights) / sizeof(*heights); i++) {
        height = heights[i];
        check(0, 33); check(320, 240); check(640, 447);
        float top, zoom;
        window_top(&top, &zoom);
        float visible_top, visible_bottom;
        halo_screen_menu_visible_bounds(&visible_top, &visible_bottom);
        assert(fabsf(visible_top - top) < 0.001f);
        assert(fabsf(visible_bottom - (top + 480 / zoom)) < 0.001f);
        halo_screen_menu_window(1);
        assert(menu_window_drawing && fabsf(halo_screen_menu_pixel_scale() - 3 * zoom) < 0.001f);
        halo_screen_menu_window(0);
        assert(!menu_window_drawing);
    }
    /* Pause content has its own bounds even though the world scene is live. */
    scene = 0;
    halo_screen_menu_content(120, 370);
    for (unsigned i = 0; i < sizeof(heights) / sizeof(*heights); i++) {
        height = heights[i];
        check(0, 120); check(320, 240); check(640, 370);
        float top, zoom;
        window_top(&top, &zoom);
        assert(zoom >= 1);
    }
    /* A width cap must still contain an off-center pause layout. */
    height = 375; width = 700;
    halo_screen_menu_content(300, 460);
    float limited_top, limited_zoom;
    window_top(&limited_top, &limited_zoom);
    assert(limited_top <= 292 && limited_top + 480 / limited_zoom >= 464);
    check(320, 460);
    width = 1044;
    halo_screen_menu_content(480, 0);
    height = 375;
    for (int mode = 0; mode < 3; mode++) {
        enabled = mode != 0;
        scene = mode == 1 ? 0 : CONFIG_SCENE_MENU;
        width = mode == 2 ? 640 : 1044;
        float top, zoom;
        window_top(&top, &zoom);
        assert(top == 0 && zoom == 1);
        float visible_top, visible_bottom;
        halo_screen_menu_visible_bounds(&visible_top, &visible_bottom);
        assert(visible_top == 0 && visible_bottom == 480);
        check(320, 240);
    }
#ifdef HALO_ILP32
    enabled = 1; scene = 0; width = 1044;
    halo_screen_menu_content(120, 370);
    setenv("HALO_HOST_VISIONOS", "1", 1);
    float top, zoom;
    window_top(&top, &zoom);
    assert(top == 0 && zoom == 1);
    float visible_top, visible_bottom;
    halo_screen_menu_visible_bounds(&visible_top, &visible_bottom);
    assert(visible_top == 0 && visible_bottom == 480);
#endif
    return 0;
}
'''.replace("__HELPERS__", helpers).replace("__COEFFICIENTS__", coefficients)
    path, binary = tmp_path / "transform.c", tmp_path / "transform"
    path.write_text(harness)
    cc.build([path, ROOT / "port/linux/src/menu_scale.c"], output=binary, std="c11", extra_warnings=True,
             defines=["HALO_ILP32"] if apple else [],
             includes=[ROOT / "port/linux/src", ROOT / "port/linux/include"], port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_host_uses_window_points(tmp_path):
    if not cc.available():
        pytest.skip("A C compiler is required for the host point-height probe")
    helper = probe_source.function("port/ios/host/host_sdl.c", "host_sdl_menu_height_points")
    harness = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { int present; } SDL_Window;
static SDL_Window object;
static int present = 1, window_height = 402, external_height, pinned_height;
SDL_Window *host_sdl_window(void) { return present ? &object : NULL; }
int host_external_size(int *w, int *h) { *w = 1920; *h = external_height; return external_height != 0; }
int SDL_GetWindowSize(SDL_Window *window, int *w, int *h) {
    (void)window; *w = 874; *h = window_height; return 1;
}
__HELPER__
int main(void) {
    assert(host_sdl_menu_height_points() == 402);
    window_height = 720;
    assert(host_sdl_menu_height_points() == 720);
    external_height = 1080;
    assert(host_sdl_menu_height_points() == 1080);
    external_height = 0;
    pinned_height = 2048;
    setenv("HALO_HOST_DISPLAY", "1366x1024@2", 1);
    assert(host_sdl_menu_height_points() == 1024);
    present = 0;
    assert(host_sdl_menu_height_points() == 0);
    return 0;
}
'''.replace("__HELPER__", helper)
    path, binary = tmp_path / "host.c", tmp_path / "host"
    path.write_text(harness)
    cc.build([path], output=binary, extra_warnings=True, port_stubs=True)
    subprocess.run([str(binary)], check=True)


@pytest.mark.parametrize('content_top,content_bottom', [(120, 370), (85, 405), (41, 443), (4, 478)])
@pytest.mark.parametrize('height', [375, 402, 440, 834, 1080, 720, 900])
def test_pause_window_table(probe, content_top, content_bottom, height):
    """Pause layouts use measured title-to-hint bounds with the same padding."""
    top, bottom, scale = map(float, subprocess.check_output(
        [str(probe), str(height), str(content_top), str(content_bottom)], text=True).split())
    padded_top, padded_bottom = max(0, content_top - 18), min(480, content_bottom + 4)
    span = min(480, max(height, padded_bottom - padded_top))
    expected_top = min(max((padded_top + padded_bottom - span) / 2, 0), 480 - span)
    assert top == pytest.approx(expected_top)
    assert bottom == pytest.approx(top + span)
    assert scale == pytest.approx(height / span)
    assert top <= padded_top <= padded_bottom <= bottom


def test_pause_content_comes_from_the_active_widgets(tmp_path):
    if not cc.available():
        pytest.skip('A C compiler is required for the pause bounds probe')
    helper = '\n'.join(probe_source.function('source/interface/ui_widget.c', name)
        for name in ('ui_widget_view_fill', 'ui_widget_content_bounds'))
    harness = r'''
#include <assert.h>
#include <string.h>
#define MIN(a,b) ((a)<(b)?(a):(b))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define NONE -1
#define WINDOW_MAXIMUM_ROWS 16
#define _ui_widget_type_column_list 1
typedef int boolean;
struct ref { int index; };
struct ui_widget_definition {
    struct ref background_bitmap, text_font;
    struct { short y0, y1, x0, x1; } bounds;
};
struct widget_instance {
    int visible, definition_tag_index, vertical_offset, type;
    struct widget_instance *child, *next;
    struct { struct { struct widget_instance *extended_description; } list; } parameters;
};
static struct ui_widget_definition definitions[] = {
    {{0}, {NONE}, {0,480,0,640}}, {{1}, {NONE}, {0,256,0,640}},
    {{NONE}, {0}, {0,30,0,320}}, {{NONE}, {0}, {0,26,0,320}},
    {{NONE}, {0}, {0,30,0,320}}, {{0}, {NONE}, {0,240,0,320}}
};
/* a quarter view's form, while split */
static int split;
static int halo_screen_menu_form(long *width, long *height)
{ *width = split ? 320 : 640; *height = split ? 240 : 480; return split; }
static struct ui_widget_definition *ui_widget_definition_get(int i) { return &definitions[i]; }
static const char *tag_get_name(int i) { return i == 1 ? "pause/pausebox_center" : "dim"; }
static int pc_menu_list_window(int i) { (void)i; return 0; }
static short column_list_window_begin(struct widget_instance *w, struct ui_widget_definition *d,
    short n, boolean *saved) { (void)w; (void)d; (void)n; (void)saved; return 0; }
static void column_list_window_end(struct widget_instance *w, short n, boolean *s) {
    (void)w; (void)n; (void)s;
}
__HELPER__
int main(void) {
    struct widget_instance hidden = {0,4,470,0,0,0,{{0}}};
    struct widget_instance hints = {1,3,350,0,0,&hidden,{{0}}};
    struct widget_instance title = {1,2,100,0,0,&hints,{{0}}};
    struct widget_instance box = {1,1,80,0,0,&title,{{0}}};
    struct widget_instance root = {1,0,20,0,&box,0,{{0}}};
    long top = 480, bottom = 0, pieces[2] = {480, 0};
    ui_widget_content_bounds(&root, 0, &top, &bottom, pieces);
    assert(top == 120 && bottom == 396 && pieces[0] == 100 && pieces[1] == 396);
    hints.vertical_offset = 300;
    top = 480; bottom = 0;
    ui_widget_content_bounds(&root, 0, &top, &bottom, pieces);
    assert(top == 120 && bottom == 346);
    struct widget_instance description = {1,4,410,0,0,0,{{0}}};
    root.type = _ui_widget_type_column_list;
    root.parameters.list.extended_description = &description;
    top = 480; bottom = 0;
    ui_widget_content_bounds(&root, 0, &top, &bottom, pieces);
    assert(top == 120 && bottom == 460);
    /* a split-screen form's dim is backdrop too, and content in one view */
    struct widget_instance dim = {1,5,0,0,0,&hints,{{0}}};
    struct widget_instance form = {1,0,0,0,&dim,0,{{0}}};
    split = 1;
    top = 480; bottom = -480;
    ui_widget_content_bounds(&form, 0, &top, &bottom, pieces);
    assert(top == 300 && bottom == 326);
    split = 0;
    top = 480; bottom = 0;
    ui_widget_content_bounds(&form, 0, &top, &bottom, pieces);
    assert(top == 0 && bottom == 326);
    return 0;
}
'''.replace('__HELPER__', helper)
    path, binary = tmp_path / 'bounds.c', tmp_path / 'bounds'
    path.write_text(harness)
    cc.build([path], output=binary, extra_warnings=True, port_stubs=True)
    subprocess.run([str(binary)], check=True)



def test_a_draws_uniform_inputs_are_counted():
    """Class: an input of a draw's uniforms added without room for it writes past the array, or leaves the last one
    out of the comparison that decides whether they changed: every draw checks the count it filled."""
    probe_source.assert_reaches("port/linux/src/d3d8_device.c", "prepare_draw", "draw_uniform_inputs_counted(")
