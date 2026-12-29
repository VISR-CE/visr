"""Execute the production menu pointer's target search with a finger's reach."""

from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest import SkipTest

import save_test_source as probe_source

ROOT = Path(__file__).resolve().parents[1]


def test_target_search_reach():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    start = source.index("/* the squared distance from a point to a rectangle")
    end = source.index("static boolean ui_mouse_widget_has_focus(", start)
    search = source[start:end]
    compiler = shutil.which("clang") or shutil.which("cc")
    if not compiler:
        raise SkipTest("A C compiler is required for the menu target probe")
    harness = r'''
#include <assert.h>
#include <stddef.h>
typedef short boolean;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
struct widget_instance;
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind; short button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 96
static struct ui_mouse_target ui_mouse_targets[UI_MOUSE_MAXIMUM_TARGETS];
static long ui_mouse_target_count = 0;
static short ui_mouse_radius = 0;
__SEARCH__
static void add(short x0, short y0, short x1, short y1) {
    ui_mouse_targets[ui_mouse_target_count].bounds = (rectangle2d){ x0, y0, x1, y1 };
    ui_mouse_target_count++;
}
int main(void) {
    /* two rows 20 units tall with a 10 unit gap, and a button drawn over the first row's right end */
    add(100, 100, 300, 120);
    add(100, 130, 300, 150);
    add(250, 100, 300, 120);
    assert(ui_mouse_target_at(150, 110) == &ui_mouse_targets[0]);
    /* containment: the target drawn last wins */
    assert(ui_mouse_target_at(260, 110) == &ui_mouse_targets[2]);
    /* a mouse (no reach) finds nothing in the gap or outside */
    assert(!ui_mouse_target_at(150, 125));
    assert(!ui_mouse_target_at(90, 110));
    /* a finger's reach: the nearest target within it, none beyond */
    ui_mouse_radius = 12;
    assert(ui_mouse_target_at(150, 123) == &ui_mouse_targets[0]);   /* 4 below the first row, 7 above the second */
    assert(ui_mouse_target_at(150, 127) == &ui_mouse_targets[1]);
    assert(ui_mouse_target_at(95, 110) == &ui_mouse_targets[0]);
    assert(!ui_mouse_target_at(60, 110));
    assert(!ui_mouse_target_at(150, 80));
    /* containment still beats a nearer edge of another target */
    assert(ui_mouse_target_at(150, 119) == &ui_mouse_targets[0]);
    /* the reach does not change what contains the point */
    assert(ui_mouse_target_at(260, 110) == &ui_mouse_targets[2]);
    ui_mouse_radius = 0;
    assert(!ui_mouse_target_at(150, 125));
    return 0;
}
'''.replace("__SEARCH__", search)
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(harness)
        subprocess.run([compiler, "-O1", "-Wall", "-Werror", str(probe), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


def test_click_waits_for_the_first_draw():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    process = source[source.index("static void ui_widgets_process_mouse("):]
    process = process[:process.index("\n}\n")]
    # a click before the menu has drawn has no targets and would be the "nothing to pick" A
    assert "!ui_mouse_menu_drawn" in process
    # forgotten whenever the pointer is gone, so the next menu draws first
    assert process.index("ui_mouse_menu_drawn = FALSE") < process.index("ui_mouse_radius = pointer.radius")
    # a screen with no menu widget (the scores after a game) has nothing to draw first
    assert "if (!ui_mouse_menu())\n\t\t\tui_mouse_menu_drawn = TRUE;" in process
    render = source[source.index("ui_mouse_noting_targets = widget->local_player_index == NONE"):]
    assert "ui_mouse_menu_drawn = TRUE" in render[:render.index("debug_show_path")]


def test_background_click_answers_no_question():
    """A click beside the buttons dismisses a message, but never picks A for the player on a screen that asks for A or
    B (delete, exit), whatever else that screen draws."""
    if not probe_source.available():
        raise SkipTest("A C compiler is required for the background click probe")
    widget = ROOT / "source/interface/ui_widget.c"
    process = probe_source.body(widget, "ui_widgets_process_mouse")
    start = process.rindex("\t\t\telse\n\t\t\t{\n")
    background = process[process.index("{", start):process.index("\n\t\t\t}\n", start) + 5]
    assert "nothing to pick" in background
    decision = ""
    if "ui_mouse_only_buttons" in background:
        decision = probe_source.function_in(widget.read_text(), "ui_mouse_only_buttons")
    harness = r'''
#include <assert.h>
#include <stddef.h>
typedef short boolean;
#define TRUE 1
#define FALSE 0
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _widget_event_dpad_up = 40 };
enum { _ui_mouse_target_item, _ui_mouse_target_button };
static struct { short kind, button_index; } ui_mouse_targets[8];
static long ui_mouse_target_count;
static short presses;
static void halo_ui_pointer_feedback(int kind) { (void)kind; }
static void ui_mouse_press(short button) { assert(button == _gamepad_analog_button_a); presses++; }
__DECISION__
static short click(int count, short const *buttons) {
    presses = 0;
    ui_mouse_target_count = count;
    for (int i = 0; i < count; i++) {
        ui_mouse_targets[i].kind = buttons[i] < 0 ? _ui_mouse_target_item : _ui_mouse_target_button;
        ui_mouse_targets[i].button_index = buttons[i];
    }
    __BACKGROUND__
    return presses;
}
int main(void) {
    enum { A = _gamepad_analog_button_a, B = _gamepad_analog_button_b, UP = _widget_event_dpad_up, ITEM = -1 };
    /* a message: its one button, or none drawn */
    assert(click(0, NULL) == 1);
    assert(click(1, (short const[]){ A }) == 1);
    assert(click(1, (short const[]){ B }) == 1);
    /* a question: in either order, and beside a scroll arrow */
    assert(click(2, (short const[]){ A, B }) == 0);
    assert(click(2, (short const[]){ B, A }) == 0);
    assert(click(3, (short const[]){ B, UP, A }) == 0);
    /* something to pick */
    assert(click(2, (short const[]){ A, ITEM }) == 0);
    return 0;
}
'''
    program = harness.replace("__DECISION__", decision).replace("__BACKGROUND__", background)
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        probe_source.build([probe], binary, options=["-O1"])
        subprocess.run([str(binary)], check=True)
