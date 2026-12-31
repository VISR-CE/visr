"""The press that closes a menu over the scores after a game does not also leave the scores."""
from pathlib import Path
import subprocess

from probekit import cc
from test_menu_cancel import block

ROOT = Path(__file__).resolve().parents[1]


def test_the_press_that_closes_a_menu_over_the_scores_does_not_also_leave_them(tmp_path):
    """The class guarded: one press acting twice, in the menu that takes it and in what is under the menu.

    The scores read whether a button is down, not a press, so A held for one frame after it answered a dialog also
    started the next game. This runs the scores' own update with the latch, a frame at a time, in both orders of the
    frame (the scores' update before the menus' and after)."""
    widget = (ROOT / 'source/interface/ui_widget.c').read_text(encoding='latin-1')
    engine = (ROOT / 'source/game/game_engine.c').read_text(encoding='latin-1')
    start = widget.find('static boolean ui_postgame_buttons_covered')
    latch = widget[start:widget.index("void process_ui_widgets(", start)] if start >= 0 else ''
    # the menus' pass notes a menu before the frame's presses can close it
    process = block(widget, 'void process_ui_widgets(\n\tvoid)\n{')
    noted = 'ui_widget_port_postgame_note_cover();'
    note = noted if noted in process and process.index(noted) < process.index('ui_widgets_process_mouse();') else ''
    program = r'''
#include <assert.h>
#include <stddef.h>
typedef unsigned char boolean; typedef float real;
#define TRUE 1
#define FALSE 0
struct gamepad_state { unsigned char buttons[16]; };
static struct gamepad_state pads[4];
static struct gamepad_state const *input_get_gamepad_state(short index) { return index == 3 ? NULL : &pads[index]; }
static int menu, keyboard, server = 1, next_games, aborts;
__attribute__((unused)) static boolean ui_widgets_active(void) { return menu != 0; }
__attribute__((unused)) static boolean virtual_keyboard_active(void) { return keyboard != 0; }
static void rumble_clear_all_now(void) {}
static void *global_network_game_server_get(void) { return server ? &server : NULL; }
static void network_game_server_reset_to_pregame(void *s) { (void)s; next_games++; }
static void network_game_abort(void) { aborts++; }
enum { game_engine_mode_postgame_rasterize_delay = 2, game_engine_mode_postgame_rasterize };
static struct { int postgame_state; real postgame_timer, postgame_progress; } game_engine_globals = { 3, 0, 0 };
static int engine; static int *game_engine = &engine;
''' + latch + block(engine, 'static boolean test_any_gamepad_button(\n\tlong button_index)\n{') \
        + block(engine, 'void game_engine_update_non_deterministic(\n\treal delta_seconds)\n{') + r'''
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
        /* the keyboard is a menu too */
        next_games = aborts = 0; keyboard = 1;
        frame(2, button, 1); keyboard = 0; frame(2, button, 1);
        assert(!next_games && !aborts);
        frame(2, button, 0);
    }
    return 0;
}
'''
    probe, binary = tmp_path / 'leave.c', tmp_path / 'leave'
    probe.write_text(program)
    cc.build([probe], output=binary, std='gnu11', sanitize=True, port_stubs=True)
    subprocess.run([str(binary)], check=True)
