"""The scores after a game can be left by touch.

The postgame report is not a widget screen: `game_engine_post_rasterize_post_game` draws "quit" and "pick game" as
a string with button glyphs, and the game read only the gamepads, so on touch the captions drew without glyphs
and a tap did nothing. `ui_widget_port_postgame_legend` draws them as the standard legend buttons and notes them
as pointer targets, and the game takes a tap through `ui_widget_port_postgame_pressed`. This compiles the two
functions with the legend's own slot code and checks the buttons exist, sit in A's and B's slots without
overlapping, and deliver exactly one press each.
"""
from pathlib import Path
import subprocess

from probekit import cc, source
from test_controller_glyphs import block

ROOT = Path(__file__).resolve().parents[1]


def test_postgame_buttons_are_targets_in_the_standard_slots(tmp_path):
    source = (ROOT / 'source/interface/ui_widget.c').read_text()
    slots = source[source.index("/* port: the touch legend's four fixed slots."):
                   source.index('void halo_screen_menu_visible_bottom(')]
    slots += block(source, 'static void ui_touch_legend_slot_bounds(')
    legend = block(source, 'boolean ui_widget_port_postgame_legend(')
    pressed = block(source, 'boolean ui_widget_port_postgame_pressed(')
    program = r'''
#include <assert.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char boolean; typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define csmemset memset
#include "menu_geometry.h"
typedef struct { short y0, x0, y1, x1; } rectangle2d;
typedef struct { real alpha, red, green, blue; } real_argb_color;
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _gamepad_analog_button_y };
enum { _ui_mouse_target_item, _ui_mouse_target_button, _ui_mouse_target_action };
struct widget_instance;
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind, button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 96
static struct ui_mouse_target ui_mouse_targets[UI_MOUSE_MAXIMUM_TARGETS];
static long ui_mouse_target_count;
static int touch = 2, pills, texts;
static struct widget_instance *menu_up;
static struct widget_instance *ui_mouse_menu(void) { return menu_up; }
int halo_menu_pointer_controls(void) { return touch; }
static void draw_string_set_font(long index) { (void)index; }
static void draw_string_set_format(long a, long b, long c) { (void)a; (void)b; (void)c; }
static void draw_string_set_indents(long a, long b) { (void)a; (void)b; }
static void draw_string_set_draw_mode(long a, long b, long c, long d, real_argb_color *e) { (void)a; (void)b; (void)c; (void)d; (void)e; }
/* 12 units a letter */
static short ui_widget_port_text_width(wchar_t const *text) { return (short)(12 * wcslen(text)); }
static void ui_widget_draw_touch_legend(rectangle2d const *bounds, rectangle2d const *clip, real alpha, boolean pressed)
{ (void)clip; (void)alpha; (void)pressed; assert(bounds->x1 > bounds->x0); pills++; }
static void rasterizer_draw_unicode_string(rectangle2d const *bounds, void *a, void *b, long c, wchar_t const *text)
{ (void)a; (void)b; (void)c; assert(bounds && text[0]); texts++; }
static void ui_widget_port_draw_text_fitted(rectangle2d const *bounds, rectangle2d const *clip, wchar_t const *text)
{ rasterizer_draw_unicode_string(bounds, (void *)clip, NULL, 0, text); }
''' + slots + r'''
static short ui_postgame_pending = NONE, ui_postgame_pressed = NONE, ui_postgame_pressed_frames;
''' + legend + pressed + r'''
int main(void)
{
    /* a controller, or keyboard and mouse: the game draws its own prompt */
    touch = 0;
    assert(!ui_widget_port_postgame_legend(1, 1.0f, TRUE) && !ui_mouse_target_count && !pills);
    touch = 2;
    /* a hosted game: PICK GAME and QUIT */
    assert(ui_widget_port_postgame_legend(1, 1.0f, TRUE));
    assert(ui_mouse_target_count == 2 && pills == 2 && texts == 2);
    assert(ui_mouse_targets[0].button_index == _gamepad_analog_button_a);
    assert(ui_mouse_targets[1].button_index == _gamepad_analog_button_b);
    for (int i = 0; i < 2; i++) {
        rectangle2d b = ui_mouse_targets[i].bounds;
        /* an action of its own kind, never a widget's button: nothing that walks the buttons reads its widget */
        assert(ui_mouse_targets[i].kind == _ui_mouse_target_action && !ui_mouse_targets[i].widget);
        assert(b.x0 >= 0 && b.x1 <= 640 && b.y0 >= 0 && b.y1 <= 480 && b.y1 - b.y0 >= 60 && b.x1 - b.x0 >= 60);
    }
    /* B's slot is left of A's, and they do not overlap */
    assert(ui_mouse_targets[1].bounds.x1 <= ui_mouse_targets[0].bounds.x0);
    /* a joined game: QUIT alone, still in B's slot */
    rectangle2d quit = ui_mouse_targets[1].bounds;
    ui_mouse_target_count = 0;
    assert(ui_widget_port_postgame_legend(1, 1.0f, FALSE) && ui_mouse_target_count == 1);
    assert(ui_mouse_targets[0].button_index == _gamepad_analog_button_b && ui_mouse_targets[0].bounds.x0 == quit.x0);
    /* a tap is taken once, by the button it was for */
    assert(!ui_widget_port_postgame_pressed(_gamepad_analog_button_a));
    ui_postgame_pending = _gamepad_analog_button_b;
    assert(!ui_widget_port_postgame_pressed(_gamepad_analog_button_a));
    assert(ui_widget_port_postgame_pressed(_gamepad_analog_button_b));
    assert(!ui_widget_port_postgame_pressed(_gamepad_analog_button_b));
    /* a menu over the scores (a dialog, the pause menu): no buttons, no targets, and a waiting press is dropped */
    ui_mouse_target_count = pills = 0;
    ui_postgame_pending = _gamepad_analog_button_b;
    menu_up = (struct widget_instance *)&touch;
    assert(!ui_widget_port_postgame_legend(1, 1.0f, TRUE) && !ui_mouse_target_count && !pills);
    assert(!ui_widget_port_postgame_pressed(_gamepad_analog_button_b));
    menu_up = 0;
    /* a press the game never takes is dropped when its button stops showing pressed, not kept for the next scores */
    ui_postgame_pending = ui_postgame_pressed = _gamepad_analog_button_a;
    ui_postgame_pressed_frames = 3;
    for (int frame = 0; frame < 2; frame++) {
        ui_mouse_target_count = 0;
        assert(ui_widget_port_postgame_legend(1, 1.0f, TRUE) && ui_postgame_pending == _gamepad_analog_button_a);
    }
    ui_mouse_target_count = 0;
    assert(ui_widget_port_postgame_legend(1, 1.0f, TRUE) && ui_postgame_pending == NONE);
    assert(!ui_widget_port_postgame_pressed(_gamepad_analog_button_a));
    return 0;
}
'''
    probe, binary = tmp_path / 'postgame.c', tmp_path / 'postgame'
    probe.write_text(program)
    cc.build([probe], output=binary, std='gnu11', sanitize=True, port_stubs=True,
             options=['-iquote', str(ROOT / 'port/linux/include')])
    subprocess.run([str(binary)], check=True)


def test_the_game_takes_the_taps_and_skips_its_own_prompt_on_touch():
    """(wiring that only a build and a device can show working: the call sites exist and are ordered)"""
    engine = (ROOT / 'source/game/game_engine.c').read_text()
    raster = block(engine, 'void game_engine_post_rasterize_post_game(\n\tvoid)\n{')
    assert raster.index('ui_widget_port_postgame_legend(') < raster.index('draw_string_and_hack_in_icons(')
    assert engine.count('ui_widget_port_postgame_pressed(_gamepad_analog_button_a)') == 1
    assert engine.count('ui_widget_port_postgame_pressed(_gamepad_analog_button_b)') == 1


def test_the_press_that_closes_a_menu_over_the_scores_does_not_also_leave_them(tmp_path):
    """The class guarded: one press acting twice, in the menu that takes it and in what is under the menu.

    The scores read whether a button is down, not a press, so A held for one frame after it answered a dialog also
    started the next game. This runs the scores' own update with the latch, a frame at a time, in both orders of the
    frame (the scores' update before the menus' and after)."""
    widget = ROOT / 'source/interface/ui_widget.c'
    engine = ROOT / 'source/game/game_engine.c'
    names = ('ui_widget_port_postgame_covered', 'ui_widget_port_postgame_note_cover',
             'ui_widget_port_postgame_takes_buttons')
    latch = 'static struct input_hold ui_postgame_hold;\n' + ''.join(
        source.function(widget, name) + '\n' for name in names)
    # the menus' pass notes a menu before the frame's presses can close it
    noted = names[1] + '();'
    note = noted if source.calls_in_order(source.function(widget, 'process_ui_widgets'), noted,
                                          'ui_widgets_process_mouse();') else ''
    program = r'''
#include <assert.h>
#include <stddef.h>
#include "input_hold.h"
typedef unsigned char boolean; typedef float real;
#define TRUE 1
#define FALSE 0
enum { _gamepad_analog_button_a = 0, _gamepad_analog_button_b, _gamepad_binary_button_start = 12,
    _gamepad_binary_button_back, NUMBER_OF_GAMEPAD_BUTTONS = 16 };
struct gamepad_state { unsigned char buttons[NUMBER_OF_GAMEPAD_BUTTONS]; };
static struct gamepad_state pads[4];
static struct gamepad_state const *input_get_gamepad_state(short index) { return index == 3 ? NULL : &pads[index]; }
static int menu, keyboard, server = 1, next_games, aborts, tap = -1;
__attribute__((unused)) static boolean ui_widgets_active(void) { return menu != 0; }
__attribute__((unused)) static boolean virtual_keyboard_active(void) { return keyboard != 0; }
static void rumble_clear_all_now(void) {}
static void *global_network_game_server_get(void) { return server ? &server : NULL; }
static void network_game_server_reset_to_pregame(void *s) { (void)s; next_games++; }
static void network_game_abort(void) { aborts++; }
static boolean ui_widget_port_postgame_pressed(short button) { boolean hit = tap == button; if (hit) tap = -1; return hit; }
enum { game_engine_mode_postgame_rasterize_delay = 2, game_engine_mode_postgame_rasterize };
static struct { int postgame_state; real postgame_timer, postgame_progress; } game_engine_globals = { 3, 0, 0 };
static int engine; static int *game_engine = &engine;
''' + latch + source.function(engine, 'test_any_gamepad_button') + '\n' \
        + source.function(engine, 'game_engine_update_non_deterministic') + r'''
static int scores_first, opens;
/* the menus' pass: a new press closes the menu that is up, or opens one */
static void menus(int pressed)
{
    ''' + note + r'''
    if (pressed && menu) menu = 0;
    else if (pressed && opens) menu = 1;
}
static void frame(int pad, int button, int down)
{
    int pressed = down && !pads[pad].buttons[button];
    pads[pad].buttons[button] = (unsigned char)down;
    if (!scores_first) menus(pressed);
    game_engine_update_non_deterministic(0.1f);
    if (scores_first) menus(pressed);
}
int main(void)
{
    static int const buttons[4] = { 0, 12, 1, 13 };
    int order, index;

    for (order = 0; order < 2; order++) for (index = 0; index < 4; index++) {
        int button = buttons[index], i;
        scores_first = order;
        next_games = aborts = 0;
        /* a dialog is up over the scores; one press, held for several frames, closes it and nothing else */
        menu = 1;
        frame(1, button, 0);
        for (i = 0; i < 6; i++) frame(1, button, 1);
        assert(!menu && !next_games && !aborts);
        /* another player's pad does not get around it while the press is held */
        frame(0, button, 1);
        assert(!next_games && !aborts);
        frame(0, button, 0);
        frame(1, button, 0);
        assert(!next_games && !aborts);
        /* the next press leaves the scores, as with no dialog */
        frame(1, button, 1);
        assert(next_games + aborts == 1 && next_games == (index < 2));
        frame(1, button, 0);
        /* a press that opens a menu does not act on the scores while the menu is up or after it is closed under the
        same press (the scores' update runs after the menus' here) */
        if (!order) {
            next_games = aborts = 0; opens = 1;
            frame(0, button, 1);
            assert(menu && !next_games && !aborts);
            opens = 0; menu = 0;
            frame(0, button, 1);
            assert(!next_games && !aborts);
            frame(0, button, 0);
        }
        /* a button down since before the menu stays with neither: it does not leave the scores once the menu is gone */
        next_games = aborts = 0; menu = 1;
        pads[1].buttons[button] = 1;
        frame(1, button, 1); menu = 0; frame(1, button, 1); frame(1, button, 1);
        assert(!next_games && !aborts);
        frame(1, button, 0);
        /* the keyboard is a menu too */
        next_games = aborts = 0; keyboard = 1;
        frame(2, button, 1); keyboard = 0; frame(2, button, 1);
        assert(!next_games && !aborts);
        frame(2, button, 0);
    }
    /* a tap still works with no button down */
    next_games = 0; tap = 0; frame(0, 0, 0);
    assert(next_games == 1);
    return 0;
}
'''
    probe, binary = tmp_path / 'leave.c', tmp_path / 'leave'
    probe.write_text(program)
    cc.build([probe], output=binary, std='gnu11', sanitize=True, port_stubs=True,
             options=['-iquote', str(ROOT / 'port/linux/include')])
    subprocess.run([str(binary)], check=True)
