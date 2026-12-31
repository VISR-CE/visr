"""Every menu, box and dim drawn in a split-screen view fits that view, on every window shape, safe area and player count.

Bug class: a split view's menu placed by the whole screen's geometry. The menu window's safe-area zoom, its minimum
scale on short windows and the wide screen's margins were all worked out for one 640x480 design over the whole screen,
then applied to a half- or quarter-screen form drawn (and clipped) in one view. The top view's menu was pushed below
the split line, and the dims stopped short of the view's sides.

The probe compiles the production window geometry, drawing coefficients and pointer inverse from `d3d8_device.c`, the
fill call sites and the menu measurement from `ui_widget.c` and the views themselves from `main.c` (`compute_window_bounds`), and checks where
each corner is drawn.
"""
from pathlib import Path
import subprocess

import pytest
from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]

# the window a menu is drawn in, for the "ui-surface" and "menu-window" regions
PRELUDE = r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "menu_scale.h"
#include "halo_ui_pointer.h"
#include "halo_ui_layout.h"
#include "halo_menu_screen.h"
#include "halo_ui_surface.h"
#define SCREEN_HEIGHT 480
#define CONFIG_SCENE_MENU 1
#define TRUE 1
#define FALSE 0
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define match_assert(file, line, condition) assert(condition)
typedef int boolean;
typedef struct { short y0, x0, y1, x1; } rectangle2d;
static int height, width, zoom_on = 1;
static float insets_now[4];
int config_boolean(const char *name) { (void)name; return zoom_on; } /* fake: the probe switches the zoom setting */
int halo_scene_class(void) { return CONFIG_SCENE_MENU; }
long halo_screen_width(void) { return width; }
int halo_screen_ui_portrait(void) { return width < 640; }
float halo_screen_pixel_scale(void) { return 3; }
void platform_video_window_size(int *w, int *h) { *w = width; *h = height; }
void platform_video_safe_insets(float *insets) { memcpy(insets, insets_now, sizeof(insets_now)); }
int host_sdl_menu_height_points(void) { return height; }
'''

HARNESS = PRELUDE + r'''
static struct { struct { rectangle2d screen_bounds, frame_bounds; } reserved04; } rasterizer_globals;
static boolean hud_split_screen_layout(void) { return FALSE; }

/* a menu's widgets, as ui_widget.c walks them */
#define NONE -1
#define WINDOW_MAXIMUM_ROWS 16
#define _ui_widget_type_column_list 1
struct ref { int index; };
struct ui_widget_definition { struct ref background_bitmap, text_font; rectangle2d bounds; };
struct widget_instance {
    int visible, definition_tag_index, vertical_offset, type;
    struct widget_instance *child, *next;
    struct { struct { struct widget_instance *extended_description; } list; } parameters;
};
enum { ROOT, BOX, TITLE, LIST, ROW, HINTS, WIDGETS = ROW + 8 };
static struct ui_widget_definition definitions[WIDGETS];
static int we_are_at_the_main_menu;
static const char *root_name;
static struct ui_widget_definition *ui_widget_definition_get(int index) { return &definitions[index]; }
static const char *tag_get_name(int index) { return index == ROOT ? root_name : "pause/pausebox_center"; }
static int pc_menu_list_window(int index) { (void)index; return 0; }
static short column_list_window_begin(struct widget_instance *widget, struct ui_widget_definition *definition,
    short window, boolean *saved) { (void)widget; (void)definition; (void)window; (void)saved; return 0; }
static void column_list_window_end(struct widget_instance *widget, short count, boolean *saved) {
    (void)widget; (void)count; (void)saved; }
__HELPERS__
__CALL_SITES__
__CONTENT__
__VIEWS__
static int failures;
#define EXPECT(condition, ...) do { if (!(condition)) { failures++; printf("FAIL %s: ", #condition); \
    printf(__VA_ARGS__); printf("\n"); } } while (0)

struct viewport { float viewport_scale[1][4], viewport_offset[1][4]; };
static rectangle2d view;

/* where a point of the view's menu lands on the screen, 0..width by 0..480, through the draw's coefficients */
static void drawn(float x, float y, float *out_x, float *out_y) {
    float menu_from[2] = {0}, menu_to[2] = {0}, menu_zoom = 1;
    if (menu_window_drawing) menu_window_draw(menu_from, menu_to, &menu_zoom);
    struct { float viewport_offset[4]; } device = { { width * 0.5f, 240 } };
    struct viewport uniforms = { { { width * 0.5f, -240 } }, { { width * 0.5f, 240 } } };
    struct viewport *converted = &uniforms;
    __COEFFICIENTS__
    float fit = width < 640 ? halo_ui_layout_scale(width) : 1;
    float screen_x = (width < 640 ? 0 : halo_ui_layout_margin(width)) + fit * (view.x0 + x);
    float screen_y = (width < 640 ? halo_ui_layout_y_offset(width) : 0) + fit * (view.y0 + y);
    float ndc_x = (screen_x - converted->viewport_offset[0][0]) / converted->viewport_scale[0][0];
    float ndc_y = (screen_y - converted->viewport_offset[0][1]) / converted->viewport_scale[0][1];
    *out_x = (ndc_x + 1) * width / 2;
    *out_y = (1 - ndc_y) * 240;
}
/* the view is a picture's worth of the screen; a full-form dim covers it and nothing smaller is left bare */
static void dim_covers(const char *where, int zoomed) {
    struct halo_menu_screen screen;
    long columns, rows;
    boolean wide, tall;
    float x0, y0, x1, y1;

    halo_screen_menu_design(&columns, &rows);
    rectangle2d dim = {0, 0, (short)rows, (short)columns};
    halo_screen_menu_screen_rect(zoomed, &screen);
    ui_widget_screen_fill_kind(&dim, 16, 16, &screen, &wide, &tall);
    ui_widget_screen_fill_extend(&dim, &screen, wide, tall, FALSE);
    drawn(dim.x0, dim.y0, &x0, &y0);
    drawn(dim.x1, dim.y1, &x1, &y1);
    EXPECT(x0 <= view.x0 + 0.5f && x1 >= view.x1 - 0.5f && y0 <= view.y0 + 0.5f && y1 >= view.y1 - 0.5f,
        "%s dim (zoomed %d) x %.1f..%.1f y %.1f..%.1f in view x %d..%d y %d..%d",
        where, zoomed, x0, x1, y0, y1, view.x0, view.x1, view.y0, view.y1);
}

/* rows > 0: a pause menu of that many buttons, its box's top in the form's units; else content as stated, or a design */
struct menu { const char *name; int rows; float top, bottom; const char *root; };
static struct menu const menus[] = {
    {"form", 0, 0, 0, NULL},
    {"measured", 0, 60, 225, NULL},
    {"3 rows", 3, 29, 0, "pause"},
    {"4 rows", 4, 3, 0, "pause"},
    {"5 rows", 5, -20, 0, "pause"},
    {"6 rows", 6, -40, 0, "pause"},
    {"whole design", 0, 0, 0, "xbox/settings"},
};
#define PAUSE_BOX_ROWS_TOP 44
#define PAUSE_BOX_HEIGHT(rows) (89 + 39 * (rows)) /* port_settings.pause_box_height, the art's own height */

/* the box widget's own height, when it is not its art's */
static int box_height;

/* What ui_widget.c states for a menu in the current view (ui_widget_menu_content), and what that comes to. */
static void state_menu(struct menu const *menu) {
    static struct ui_widget_definition const text = {{NONE}, {0}, {0, 0, 24, 232}};
    struct widget_instance widgets[WIDGETS];
    rectangle2d clip;
    long columns, rows;
    int index, top = (int)menu->top, height = PAUSE_BOX_HEIGHT(menu->rows);

    int split = halo_screen_menu_form(&columns, &rows);

    if (!split)
        columns = 640, rows = 480;
    if (!menu->root) {
        halo_screen_menu_content(menu->top, menu->bottom);
        return;
    }
    memset(widgets, 0, sizeof(widgets));
    for (index = 0; index < WIDGETS; index++) {
        definitions[index] = text;
        widgets[index].visible = TRUE;
        widgets[index].definition_tag_index = index;
        widgets[index].next = index + 1 < WIDGETS ? &widgets[index + 1] : NULL;
    }
    root_name = menu->root;
    /* the root is the dim, the form's size; the box (three pieces on screen) is its picture's
       height and narrower than the view */
    definitions[ROOT] = (struct ui_widget_definition){{BOX}, {NONE}, {0, 0, (short)rows, (short)columns}};
    definitions[BOX] = (struct ui_widget_definition){{BOX}, {NONE}, {0, 48, (short)(box_height ? box_height : height), 48 + 224}};
    widgets[ROOT].child = &widgets[BOX];
    widgets[ROOT].next = NULL;
    widgets[BOX].vertical_offset = top;
    widgets[TITLE].vertical_offset = top + 14;
    widgets[LIST].type = _ui_widget_type_column_list;
    widgets[LIST].vertical_offset = top + PAUSE_BOX_ROWS_TOP;
    definitions[LIST] = (struct ui_widget_definition){{NONE}, {NONE}, {0, 0, 0, 0}};
    widgets[LIST].child = &widgets[ROW];
    widgets[LIST].next = &widgets[HINTS];
    widgets[HINTS].next = NULL;
    widgets[HINTS].vertical_offset = top + height - 30;
    /* (HINTS sits between the first row and the others) */
    widgets[ROW].next = menu->rows > 1 ? &widgets[HINTS + 1] : NULL;
    for (index = 1; index < menu->rows; index++) {
        widgets[HINTS + index].vertical_offset = 39 * index;
        widgets[HINTS + index].next = index + 1 < menu->rows ? &widgets[HINTS + index + 1] : NULL;
    }
    clip = (rectangle2d){0, 0, (short)rows, (short)columns};
    ui_widget_menu_content(&widgets[ROOT], &clip);
    if (!split)
        return;
    if (menu->rows) {
        EXPECT(menu_extent[0] == top && menu_extent[1] == top + height && !menu_whole_design,
            "%s box %.0f..%.0f, not its art's %d..%d", menu->name, menu_extent[0], menu_extent[1], top, top + height);
        EXPECT(menu_content_top == top + 14 && menu_content_bottom == top + height - 6,
            "%s content %.0f..%.0f", menu->name, menu_content_top, menu_content_bottom);
        EXPECT(clip.y0 <= MIN(0, top) && clip.y1 >= MAX(rows, top + height), "%s clipped %d..%d", menu->name,
            clip.y0, clip.y1);
    } else
        EXPECT(menu_whole_design && clip.x1 == 640 && clip.y1 == 480, "%s is not a full-screen design", menu->name);
}

static float zoom_of(void) {
    float from[2], to[2], zoom;
    menu_window_draw(from, to, &zoom);
    return zoom;
}

static void menu_fits(const char *shape, int players, int player, struct menu const *menu) {
    char where[128];
    long columns, rows, form_columns, form_rows;
    float fit = width < 640 ? halo_ui_layout_scale(width) : 1;
    float side = fmaxf(insets_now[0], insets_now[1]) * width;
    float safe_y0 = fmaxf(view.y0, insets_now[2] * 480), safe_y1 = fminf(view.y1, (1 - insets_now[3]) * 480);
    float x0, y0, x1, y1, top, bottom, left, right, zoom;

    snprintf(where, sizeof(where), "%s, %d players, player %d, %s", shape, players, player + 1, menu->name);
    halo_screen_menu_view(player, players, view.x0, view.y0, view.x1, view.y1);
    halo_screen_menu_form(&form_columns, &form_rows);
    state_menu(menu);
    halo_screen_menu_design(&columns, &rows);
    assert(menu_whole_design ? columns == 640 && rows == 480 : columns == form_columns && rows == form_rows);

    /* the unzoomed dims (a fade) */
    dim_covers(where, FALSE);
    halo_screen_menu_window(1);
    dim_covers(where, TRUE);

    /* the menu's box, or its form where that is larger */
    float body_top = 0, body_bottom = rows;
    if (menu->rows) { /* the form, and what the box draws past it */
        body_top = fminf(body_top, menu->top);
        body_bottom = fmaxf(body_bottom, menu->top + PAUSE_BOX_HEIGHT(menu->rows));
    }
    drawn(0, body_top, &x0, &y0);
    drawn(columns, body_bottom, &x1, &y1);
    EXPECT(x0 >= view.x0 - 0.05f && x1 <= view.x1 + 0.05f && y0 >= view.y0 - 0.05f && y1 <= view.y1 + 0.05f,
        "%s box x %.1f..%.1f y %.1f..%.1f in view x %d..%d y %d..%d",
        where, x0, x1, y0, y1, view.x0, view.x1, view.y0, view.y1);

    /* what it shows clears the safe area (a form that states no content is all content) */
    drawn(0, menu_content_active ? menu_content_top : body_top, &left, &top);
    drawn(columns, menu_content_active ? menu_content_bottom : body_bottom, &right, &bottom);
    EXPECT(left >= fmaxf(view.x0, side) - 0.05f && right <= fminf(view.x1, width - side) + 0.05f &&
        top >= safe_y0 - 0.05f && bottom <= safe_y1 + 0.05f,
        "%s content x %.1f..%.1f y %.1f..%.1f", where, left, right, top, bottom);

    /* scaled evenly, down only; at its own size where that fits; a taller one in the middle with a margin */
    zoom = zoom_of();
    EXPECT(fabsf((x1 - x0) / columns - (y1 - y0) / (body_bottom - body_top)) < 0.001f, "%s uneven", where);
    EXPECT(zoom <= 1, "%s enlarged %.3f", where, zoom);
    int bare = side == 0 && insets_now[2] == 0 && insets_now[3] == 0;
    float room = (view.y1 - view.y0) / fit;
    if (bare && columns * fit <= view.x1 - view.x0 + 0.01f && body_bottom - body_top <= room)
        EXPECT(zoom == 1, "%s fits but is scaled %.3f", where, zoom);
    if (body_bottom - body_top > room) {
        float margin = (fminf(4, (body_bottom - body_top - room) / 2) - 0.1f) * fit;
        EXPECT(y0 - view.y0 >= margin && view.y1 - y1 >= margin, "%s has no margin", where);
        if (bare) EXPECT(fabsf((y0 - view.y0) - (view.y1 - y1)) < 0.05f, "%s off center", where);
    }

    /* a touch where a point is drawn reaches that point, during the draw and between draws */
    halo_screen_menu_window(0);
    halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
    if (player == 0) {
        int point;
        for (point = 0; point < 3; point++) {
            float x = columns * (point + 1) / 4.0f, y = body_top + (body_bottom - body_top) * (point + 1) / 4.0f, sx, sy;
            struct halo_ui_pointer pointer = {0};
            menu_window_drawing = 1; menu_view.index = 0;
            drawn(x, y, &sx, &sy);
            menu_window_drawing = 0; menu_view.index = -1;
            sx = (sx - (width < 640 ? 0 : halo_ui_layout_margin(width))) / fit;
            sy = (sy - (width < 640 ? halo_ui_layout_y_offset(width) : 0)) / fit;
            pointer.x = pointer.click_x = (short)lroundf(sx);
            pointer.y = pointer.click_y = (short)lroundf(sy);
            menu_window_pointer(&pointer);
            EXPECT(abs(pointer.x - (int)x) <= 1 / zoom + 1 && abs(pointer.y - (int)y) <= 1 / zoom + 1 &&
                pointer.click_x == pointer.x && pointer.click_y == pointer.y,
                "%s touch at %.1f,%.1f reads %d,%d", where, x, y, pointer.x, pointer.y);
        }
    }
    printf("%s: zoom %.3f x %.1f..%.1f y %.1f..%.1f\n", where, zoom, x0, x1, y0, y1);
}

/* one view's window, by what it draws and what it reads */
static void one_view_of(int views, int right, float out[8]) {
    struct halo_ui_pointer pointer = {.x = 200, .y = 100, .click_x = 40, .click_y = 300, .radius = 20};
    view = (rectangle2d){0, 0, 480, (short)right};
    halo_screen_menu_view(0, views, 0, 0, right, 480);
    halo_screen_menu_content(41, 443);
    halo_screen_menu_window(1);
    menu_window_draw(&out[0], &out[2], &out[4]);
    halo_screen_menu_window(0);
    halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
    menu_window_pointer(&pointer);
    out[5] = pointer.x; out[6] = pointer.y; out[7] = pointer.radius;
}

static void one_view(float out[8]) { one_view_of(1, width, out); }

/* one view's pause menus are placed by what is in the box, so by nothing of how tall the box's art is */
static void one_view_pause_box(const char *shape) {
    int index;

    for (index = 0; index < (int)(sizeof(menus) / sizeof(menus[0])); index++) {
        float seen[2][5];
        int tall;

        /* (the port's boxes; a taller one starts above its form, as only a split view's may) */
        if (!menus[index].rows || menus[index].top < 0)
            continue;
        for (tall = 0; tall < 2; tall++) {
            box_height = tall ? 256 : 0;
            memset(seen[tall], 0, sizeof(seen[tall]));
            view = (rectangle2d){0, 0, 480, (short)width};
            halo_screen_menu_view(0, 1, 0, 0, width, 480);
            state_menu(&menus[index]);
            halo_screen_menu_window(1);
            menu_window_draw(&seen[tall][0], &seen[tall][2], &seen[tall][4]);
            EXPECT(menu_content_top == menus[index].top + 14 &&
                menu_content_bottom == menus[index].top + PAUSE_BOX_HEIGHT(menus[index].rows) - 6,
                "%s: one view's %s content %.0f..%.0f", shape, menus[index].name, menu_content_top, menu_content_bottom);
            halo_screen_menu_window(0);
            halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
        }
        box_height = 0;
        EXPECT(!memcmp(seen[0], seen[1], sizeof(seen[0])), "%s: one view's %s moved with its box's height", shape,
            menus[index].name);
    }
}

/* a player's view for one frame, with a menu open in it or none */
static void view_frame(int players, int player, struct menu const *menu) {
    rectangle2d safe;
    compute_window_bounds(player, players, &view, &safe);
    halo_screen_menu_view(player, players, view.x0, view.y0, view.x1, view.y1);
    if (menu) {
        state_menu(menu);
        halo_screen_menu_window(1);
        halo_screen_menu_window(0);
    }
    halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
}

static struct halo_ui_pointer touch_read(void) {
    struct halo_ui_pointer pointer = {.x = 200, .y = 100, .click_x = 40, .click_y = 300, .radius = 20};
    menu_window_pointer(&pointer);
    return pointer;
}

/* The pointer goes by player 1's menu while it is open. Once it closes, neither that menu's window nor the one another
player opens is left for it: it reads the whole screen's. */
static void closed_menus(const char *shape, int players) {
    struct halo_ui_pointer whole, open, closed;
    int index;

    halo_screen_menu_content(0, 0);
    menu_pointer_window_held = 0;
    whole = touch_read();
    for (index = 0; index < (int)(sizeof(menus) / sizeof(menus[0])); index++) {
        view_frame(players, 0, &menus[index]);
        view_frame(players, 1, NULL);
        open = touch_read();
        /* (a menu drawn at full size, in place, is where the whole screen's is) */
        EXPECT(menu_pointer_window_held && (menu_pointer_window.zoom == 1 || memcmp(&open, &whole, sizeof(open))),
            "%s, %d players: the pointer misses player 1's %s", shape, players, menus[index].name);
        view_frame(players, 0, NULL);
        view_frame(players, 1, &menus[index]);
        closed = touch_read();
        EXPECT(!memcmp(&closed, &whole, sizeof(closed)), "%s, %d players: a touch after player 1 closes %s reads %d,%d, not %d,%d",
            shape, players, menus[index].name, closed.x, closed.y, whole.x, whole.y);
    }
}

/* a Duo's outer display, player 2's own, in the lower half of a 698-column frame */
static struct halo_ui_surface const own_surface = {.width = 712, .insets = {0.1239f, 0, 0, 0.073f},
    .height_points = 457, .lines = 240, .y = 240, .columns = 698, .rows = 240};

/* A menu over the whole screen, drawn outside any view, takes the pointer from a split view's menu by itself. One on a
view's own display does not: the pointer reads the main display. */
static void whole_screen_menu(const char *shape, int players) {
    struct halo_ui_pointer whole, open, now;
    halo_screen_menu_content(0, 0);
    menu_pointer_window_held = 0;
    whole = touch_read();
    view_frame(players, 0, &menus[0]);
    open = touch_read();
    halo_ui_surface_set(&own_surface);
    halo_screen_menu_window(1);
    halo_screen_menu_window(0);
    halo_ui_surface_set(NULL);
    now = touch_read();
    EXPECT(menu_pointer_window_held && !memcmp(&now, &open, sizeof(now)),
        "%s, %d players: a menu on another display took the pointer from player 1's", shape, players);
    halo_screen_menu_window(1);
    halo_screen_menu_window(0);
    now = touch_read();
    EXPECT(!menu_pointer_window_held && !memcmp(&now, &whole, sizeof(now)),
        "%s, %d players: a touch on a whole-screen menu reads player 1's: %d,%d, not %d,%d", shape, players,
        now.x, now.y, whole.x, whole.y);
}

/* A view with a display to itself is laid out for that display, so a smaller rectangle (its share of the split) is not
fitted a second time. */
static void own_display(const char *shape) {
    static const short rectangles[][2] = {{712, 240}, {356, 480}, {356, 240}};
    float whole[5], now[5];
    long form_width, form_height;
    int index;
    halo_ui_surface_set(&own_surface);
    for (index = -1; index < 3; index++) {
        int right = index < 0 ? 712 : rectangles[index][0], bottom = index < 0 ? 480 : rectangles[index][1];
        float *out = index < 0 ? whole : now;
        halo_screen_menu_view(1, index < 0 ? 1 : 2, 0, 0, right, bottom);
        halo_screen_menu_form(&form_width, &form_height);
        halo_screen_menu_content(41, 443);
        halo_screen_menu_window(1);
        menu_window_draw(&out[0], &out[2], &out[4]);
        halo_screen_menu_window(0);
        EXPECT(menu_view.index < 0 && form_width == 640 && form_height == 480 &&
                (index < 0 || !memcmp(whole, now, sizeof(now))),
            "%s: a view with its own display is fitted again to %dx%d", shape, right, bottom);
        halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
    }
    halo_ui_surface_set(NULL);
    halo_screen_menu_content(0, 0);
}

/* A press on a menu drawn small reaches more menu units, up to the widest press there is; a mouse has no reach. */
static void press_reach(const char *shape, int players) {
    static const short read[][2] = {{0, 0}, {1, 1}, {20, 20}, {64, 64}};
    int index;
    menu_pointer_window_held = 0;
    view_frame(players, 0, &menus[0]);
    menu_pointer_window.zoom = 0.4f;
    for (index = 0; index < 4; index++) {
        struct halo_ui_pointer pointer = {.x = 200, .y = 100, .radius = read[index][0]};
        menu_window_pointer(&pointer);
        EXPECT(pointer.radius >= read[index][1] && pointer.radius <= 64 && (read[index][0] || !pointer.radius),
            "%s, %d players: a press %d wide reaches %d", shape, players, read[index][0], pointer.radius);
    }
    menu_pointer_window_held = 0;
}

/* A menu drawn a little taller, or in a view a little shorter, is a little smaller and a little moved: no jump where it
stops fitting. */
static void sizes_without_a_jump(const char *shape) {
    float last[3] = {0, 0, 0}, now[3], step;
    int by_view, index;
    for (by_view = 0; by_view < 2; by_view++)
        for (index = 0; index <= 160; index++) {
            /* No higher than half the design: above that a menu is laid out in the whole one. */
            int y1 = by_view ? 240 - index / 2 : 240;
            step = by_view ? 1.0f : 0.25f;
            view = (rectangle2d){0, 0, (short)y1, (short)width};
            halo_screen_menu_view(1, 2, 0, 0, width, y1);
            halo_screen_menu_content(0, 0);
            halo_screen_menu_extent(4, by_view ? 200.0f : 220.0f + 0.25f * (float)index, 0);
            halo_screen_menu_window(1);
            now[0] = zoom_of();
            drawn(0, 0, &now[1], &now[2]);
            halo_screen_menu_window(0);
            halo_screen_menu_view(-1, 0, 0, 0, 0, 0);
            if (index)
                EXPECT(fabsf(now[0] - last[0]) <= step / 60 && fabsf(now[2] - last[2]) <= 1.5f * step,
                    "%s: %s %d: zoom %.3f to %.3f, top %.1f to %.1f", shape, by_view ? "view" : "menu", index,
                    last[0], now[0], last[2], now[2]);
            memcpy(last, now, sizeof(last));
        }
}

int main(int argc, char **argv) {
    int players, player, border, index;
    (void)argc;
    assert(sscanf(argv[1], "%dx%d:%f,%f,%f,%f", &width, &height, &insets_now[0], &insets_now[1], &insets_now[2],
        &insets_now[3]) == 6);
    float before[8], after[8];
    one_view(before);
    for (border = 0; border <= 24; border += 24)
        for (players = 2; players <= 4; players++)
            for (player = 0; player < players; player++)
                for (index = 0; index < (int)(sizeof(menus) / sizeof(menus[0])); index++) {
                    rectangle2d safe;
                    rasterizer_globals.reserved04.screen_bounds = (rectangle2d){0, 0, 480, (short)width};
                    rasterizer_globals.reserved04.frame_bounds =
                        (rectangle2d){(short)border, (short)border, (short)(480 - border), (short)(width - border)};
                    compute_window_bounds(player, players, &view, &safe);
                    menu_fits(argv[1], players, player, &menus[index]);
                }
    /* a one-view screen after them is what it was before them */
    one_view(after);
    EXPECT(!memcmp(before, after, sizeof(before)), "%s: the split views' window reached a one-view screen", argv[1]);
    /* nor is one view a split while its rectangle lags a rotation or fold, or one of two that fills the screen */
    one_view_of(1, width - 40, after);
    EXPECT(!memcmp(before, after, sizeof(before)), "%s: a lagging rectangle made one view a split", argv[1]);
    one_view_of(2, width, after);
    EXPECT(!memcmp(before, after, sizeof(before)), "%s: a view as large as the screen is fitted as a split", argv[1]);
    one_view_pause_box(argv[1]);
    own_display(argv[1]);
    sizes_without_a_jump(argv[1]);
    for (players = 2; players <= 4; players++) {
        closed_menus(argv[1], players);
        whole_screen_menu(argv[1], players);
        press_reach(argv[1], players);
    }
    return failures != 0;
}
'''

# width (menu units at 480 lines) x window height (points) : safe-area insets (fractions: left, right, top, bottom)
SHAPES = {
    "iphone": "1043x402:0.0709,0.0709,0,0.0522",
    "iphone-small": "853x375:0,0,0,0",
    "iphone-one-side-cutout": "1040x393:0.0693,0,0,0.0534",
    "iphone-portrait": "221x874:0,0,0.0709,0.0389",
    "duo-inner": "698x699:0,0,0,0.0508",
    "duo-inner-camera-side": "698x466:0.1239,0,0,0.073",
    "duo-inner-portrait": "330x1017:0,0,0.035,0.035",
    "duo-inner-odd-width": "699x699:0,0,0,0.0508",
    "duo-outer": "712x457:0.1239,0,0,0.073",
    "ipad": "640x834:0,0,0,0",
    "ipad-insets": "688x834:0,0,0.0288,0.024",
    "ipad-portrait": "360x1194:0,0,0.0201,0.0168",
    "mac": "768x800:0,0,0,0",
    "mac-short-window": "768x400:0,0,0,0",
    "mac-ultrawide": "1147x1440:0,0,0,0",
    "apple-tv": "853x1080:0,0,0,0",
    "apple-tv-overscan": "853x1080:0.0417,0.0417,0.0556,0.0556",
}


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("A C compiler is required for the split-view menu probe")
    device, widget, game = "port/linux/src/d3d8_device.c", "source/interface/ui_widget.c", "source/main/main.c"
    pieces = {
        "__HELPERS__": probe_source.region(device, "ui-surface") + probe_source.region(device, "menu-window"),
        "__CALL_SITES__": "\n".join(probe_source.function(widget, name) for name in (
            "ui_widget_screen_fill_kind", "ui_widget_screen_fill_extend")),
        "__CONTENT__": "\n".join(probe_source.function(widget, name) for name in (
            "ui_widget_view_fill", "ui_widget_content_bounds", "ui_widget_menu_content")),
        "__VIEWS__": "\n".join(probe_source.function(game, name) for name in (
            "compute_subframe_counts", "compute_window_bounds")),
        "__COEFFICIENTS__": probe_source.region(device, "menu-zoom-coefficients"),
    }
    text = HARNESS
    for mark, piece in pieces.items():
        text = text.replace(mark, piece)
    folder = tmp_path_factory.mktemp("menu_split_views")
    path, binary = folder / "split.c", folder / "split"
    path.write_text(text)
    cc.build([path, ROOT / "port/linux/src/menu_scale.c"], output=binary, std="c11", extra_warnings=True,
             relaxed=["unused-function"], includes=[ROOT / "port/linux/src", ROOT / "port/runtime/include"],
             options=["-idirafter", str(ROOT / "port/linux/include")], port_stubs=True)
    return binary


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES.keys())
def test_every_menu_and_dim_fits_its_view(probe, shape):
    result = subprocess.run([probe, shape], capture_output=True, text=True, check=False)
    print(result.stdout)
    failures = [line for line in result.stdout.splitlines() if line.startswith("FAIL")]
    assert result.returncode == 0 and not failures, "\n".join(failures[:20]) + result.stderr
