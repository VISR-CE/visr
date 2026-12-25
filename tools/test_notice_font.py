"""Catch a notice for the player drawn in the console's monospaced font: the console's notices (the refused-camera line,
an invite, a failed connection) and the map download's progress line draw in `ui_notice_font`, the menus' own font; the
console's other output keeps the terminal's font, as does a notice in a
map without the menus' font."""
import subprocess

from probekit import cc
from probekit import source as probe_source

PROGRAM = r'''
#include <stdio.h>
#include <string.h>
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define NUMBEROF(a) (sizeof(a) / sizeof(*(a)))
#define PIN(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))
#define TERMINAL_GETS_MAXIMUM_PROMPT_LENGTH 31
#define TERMINAL_PRINTF_MAXIMUM_LINE_LENGTH 255
enum { TERMINAL_FONT = 7, NOTICE_FONT = 9, _interface_font_terminal = 1 };
typedef union { struct { short y0, x0, y1, x1; }; short v[4]; } rectangle2d;
typedef struct { real alpha, red, green, blue; } real_argb_color;
struct terminal_gets_state { char prompt[32]; char result[256]; real_argb_color color; struct { short insertion_point_index; } edit; };
struct output_line_datum { long newer_line_index, older_line_index; boolean tabstop; char buffer[256]; real_argb_color color; long timer; boolean notice; };
static struct { boolean initialized; long newest_output_line_index; struct terminal_gets_state *input_state; boolean insertion_point_visible; } terminal_globals;
static struct output_line_datum lines[2];
#define output_line_get(index) (&lines[index])
struct font_header { short ascending_height, descending_height, leading_height; };
static struct font_header font = {10, 3, 1};
/* fake: every font the same height */
static struct font_header *font_definition_get(long index) { (void)index; return &font; }
static struct { struct { rectangle2d window_bounds, viewport_bounds; } camera; } render;
static boolean terminal_render_enable = TRUE, terminal_port_notices_only;
static const short terminal_tab_stops[] = {160, 320, 470};
static long notice_font = NOTICE_FONT;
/* fake: the menus' font, or none in this map */
static long ui_notice_font(void) { return notice_font; }
static long interface_get_tag_index(short which) { (void)which; return TERMINAL_FONT; }
static void offset_rectangle2d(rectangle2d *r, short x, short y) { (void)r; (void)x; (void)y; }
static void draw_string_set_tab_stops(short const *stops, short count) { (void)stops; (void)count; }
static long drawn_font[8]; static int draws;
/* fake: the font of each line drawn */
static void draw_string_set_draw_mode(long font_index, short style, short justification, unsigned flags, real_argb_color const *color)
{ (void)style; (void)justification; (void)flags; (void)color; if (draws < 8) drawn_font[draws] = font_index; }
static void rasterizer_draw_string(rectangle2d const *bounds, void *a, void *b, long c, char const *text)
{ (void)bounds; (void)a; (void)b; (void)c; (void)text; draws++; }
static void text_filter_suspend(void) {}
static void text_filter_resume(void) {}
static short csstrlen(char const *s) { return (short)strlen(s); }
/* DRAW */
int main(void) {
    terminal_globals.initialized = TRUE;
    terminal_globals.newest_output_line_index = 0;
    render.camera.window_bounds = (rectangle2d){.x0 = 0, .y0 = 0, .x1 = 640, .y1 = 480};
    lines[0] = (struct output_line_datum){NONE, 1, FALSE, "Allow camera access in Settings to use the cover display", {1, 1, 1, 1}, 0, TRUE};
    lines[1] = (struct output_line_datum){0, NONE, FALSE, "developer output", {1, 1, 0, 0}, 0, FALSE};
    for (int case_ = 0; case_ < 3; case_++) {
        /* 0: the notices alone, in the menus' font; 1: the whole console, the terminal's; 2: no menus' font in the map */
        terminal_port_notices_only = case_ != 1;
        notice_font = case_ == 2 ? NONE : NOTICE_FONT;
        draws = 0;
        terminal_draw();
        if (draws != (case_ == 1 ? 2 : 1)) return 10 + case_;
        for (int i = 0; i < draws; i++)
            if (drawn_font[i] != (case_ == 0 ? NOTICE_FONT : TERMINAL_FONT)) return 20 + case_;
    }
    return 0;
}
'''


def test_notices_draw_in_the_menus_font(tmp_path):
    source = tmp_path / "probe.c"
    binary = tmp_path / "probe"
    source.write_text(PROGRAM.replace("/* DRAW */", probe_source.function("source/interface/terminal.c", "terminal_draw")))
    cc.build([source], output=binary, relaxed=["unused-variable", "unused-function"])
    subprocess.run([str(binary)], check=True)


MAP_SHARE = r'''
#include <stdio.h>
#include <string.h>
typedef int boolean;
typedef float real;
#define NONE -1
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAXIMUM_CONNECTIONS 2
enum { TERMINAL_FONT = 7, NOTICE_FONT = 9, _interface_font_terminal = 1, _map_share_text_centered = 2 };
enum { _download_idle, _download_asking, _download_transferring };
enum { _connection_closed, _connection_open };
typedef union { struct { short y0, x0, y1, x1; }; short v[4]; } rectangle2d;
typedef struct { real alpha, red, green, blue; } real_argb_color;
struct download { int state; char const *level_name; unsigned long last_window_time, last_window_bytes, total_bytes, done_bytes; };
struct connection { boolean used, hello_heard; int state; };
static struct { struct download download; struct connection connections[MAXIMUM_CONNECTIONS]; } map_share_globals;
struct font_header { short ascending_height, descending_height, leading_height; };
static struct font_header terminal = {10, 3, 1}, notice = {20, 5, 2};
/* fake: each font's height */
#define font_definition_get(index) ((index) == NOTICE_FONT ? &notice : &terminal)
static struct { struct { rectangle2d window_bounds, viewport_bounds; } camera; } render;
static long notice_font = NOTICE_FONT;
/* fake: the menus' font, or none in this map */
static long ui_notice_font(void) { return notice_font; }
static long interface_get_tag_index(short which) { (void)which; return TERMINAL_FONT; }
static char const *tag_name_strip_path(char const *name) { return name; }
static short map_share_name_base_length(char const *name) { return (short)strlen(name); }
static void offset_rectangle2d(rectangle2d *r, short x, short y) { (void)r; (void)x; (void)y; }
static long drawn_font; static short drawn_rows;
/* fake: the font drawn in */
static void draw_string_set_draw_mode(long font_index, short style, short justification, unsigned flags, real_argb_color const *color)
{ (void)style; (void)justification; (void)flags; (void)color; drawn_font = font_index; }
static void rasterizer_draw_string(rectangle2d const *bounds, void *a, void *b, long c, char const *text)
{ (void)a; (void)b; (void)c; (void)text; drawn_rows = bounds->y1 - bounds->y0; }
/* RENDER */
int main(void) {
    render.camera.window_bounds = (rectangle2d){.x0 = 0, .y0 = 0, .x1 = 640, .y1 = 480};
    map_share_globals.download = (struct download){_download_transferring, "levels\\test\\bloodgulch", 1000, 5 << 20, 12 << 20, 6 << 20};
    for (int case_ = 0; case_ < 2; case_++) {
        /* 0: the menus' font, its line tall; 1: no menus' font in the map: the terminal's */
        notice_font = case_ ? NONE : NOTICE_FONT;
        drawn_font = NONE;
        map_share_render();
        if (drawn_font != (case_ ? TERMINAL_FONT : NOTICE_FONT)) return 1 + case_;
        if (drawn_rows != (case_ ? 14 : 27)) return 3 + case_;
    }
    return 0;
}
'''


def test_the_map_download_line_uses_the_same_font(tmp_path):
    source = tmp_path / "map_share.c"
    binary = tmp_path / "map_share"
    source.write_text(MAP_SHARE.replace("/* RENDER */", probe_source.function("port/linux/game/map_share.c", "map_share_render")))
    cc.build([source], output=binary, relaxed=["unused-variable", "unused-function"])
    subprocess.run([str(binary)], check=True)
