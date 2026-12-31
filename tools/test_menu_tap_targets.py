"""Execute the production menu pointer's target search with a finger's reach."""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from xml.etree import ElementTree as ET

from probekit import cc, source as probe_source


ROOT = Path(__file__).resolve().parents[1]
WIDGET = "source/interface/ui_widget.c"


def test_target_search_reach():
    search = probe_source.span(WIDGET, "ui_mouse_distance_squared", "ui_mouse_target_at")
    if not cc.available():
        raise SkipTest("A C compiler is required for the menu target probe")
    harness = r'''
#include <assert.h>
#include <stddef.h>
typedef short boolean;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
struct widget_instance { int definition_tag_index; struct widget_instance *parent; };
struct ui_widget_definition { struct { int count; } event_handlers; unsigned long flags; };
enum { _widget_pass_unhandled_events_to_children_bit = 3 };
#define TEST_FLAG(flags, bit) ((flags) >> (bit) & 1)
#define FALSE 0
#define TRUE 1
static struct ui_widget_definition definitions[2] = {{{0}, 1 << _widget_pass_unhandled_events_to_children_bit}, {{1}, 0}};
static struct ui_widget_definition *ui_widget_definition_get(int index) { return &definitions[index]; }
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind; short button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 96
static struct ui_mouse_target ui_mouse_targets[UI_MOUSE_MAXIMUM_TARGETS];
static long ui_mouse_target_count = 0;
static short ui_mouse_radius = 0;
static boolean ui_pointer_is_finger(void) { return ui_mouse_radius > 0; }
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ABS(a) ((a) < 0 ? -(a) : (a))
enum { _ui_mouse_target_item, _ui_mouse_target_value, _ui_mouse_target_list_slot, _ui_mouse_target_button,
       _ui_mouse_target_action };
static long ui_redraw_touch_target_units(void) { return 0; }
__GROUP__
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
    /* a group noted after its row, as a list is, does not take a finger's press from the row or near it */
    struct widget_instance group = {0, NULL}, row = {1, &group};
    ui_mouse_target_count = 0;
    add(100, 100, 300, 120);
    add(80, 90, 320, 200);
    ui_mouse_targets[0].widget = &row;
    ui_mouse_targets[1].widget = &group;
    assert(ui_mouse_target_is_group(&ui_mouse_targets[1]) && !ui_mouse_target_is_group(&ui_mouse_targets[0]));
    ui_mouse_radius = 10;
    assert(ui_mouse_target_at(150, 110) == &ui_mouse_targets[0]);
    assert(ui_mouse_target_at(150, 125) == &ui_mouse_targets[0]);
    return 0;
}
'''.replace("__SEARCH__", search).replace("__GROUP__", probe_source.function(WIDGET, "ui_mouse_target_is_group"))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(harness)
        cc.build([probe], output=binary, options=["-O1"])
        subprocess.run([str(binary)], check=True)


def test_click_waits_for_the_first_draw():
    process = probe_source.function(WIDGET, "ui_widgets_process_mouse")
    # a click before the menu has drawn has no targets and would be the "nothing to pick" A
    assert "!ui_mouse_menu_drawn" in process
    # forgotten whenever the pointer is gone, so the next menu draws first
    assert process.index("ui_mouse_menu_drawn = FALSE") < process.index("ui_mouse_radius = pointer.radius")
    # a screen with no menu widget (the scores after a game) has nothing to draw first
    assert "if (!ui_mouse_menu())\n\t\t\tui_mouse_menu_drawn = TRUE;" in process
    render = probe_source.function(WIDGET, "render_ui_widgets")
    noting = render.index("ui_mouse_noting_targets = widget->local_player_index == NONE")
    assert "ui_mouse_menu_drawn = TRUE" in render[noting:render.index("debug_show_path", noting)]


def test_scroll_arrows_are_targets():
    note = probe_source.function(WIDGET, "ui_mouse_note_target")
    # a list's scroll arrows (Xbox look: server browser, map lists) step the list when tapped
    assert 'strcmp(widget->name, "scroll_up_arrow")' in note and "_widget_event_dpad_up" in note
    assert 'strcmp(widget->name, "scroll_down_arrow")' in note and "_widget_event_dpad_down" in note


def test_carousel_peeks_are_targets():
    source = probe_source.read(WIDGET)
    # Peek targets follow the drawn card geometry and scroll without activating a card.
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "halo_ui_carousel_item_x")
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "_ui_mouse_target_carousel_peek")
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "target->button_index = direction;")
    assert "UI_MOUSE_CAROUSEL_ARROW_WIDTH" not in source
    note = probe_source.function(WIDGET, "ui_mouse_note_target")
    assert "ui_mouse_note_carousel_peeks(widget, offset)" in note
    assert "_ui_mouse_target_list_slot" in note


def test_touch_legend_labels_have_minimum_tap_bounds(tmp_path):
    program = (ROOT / "port/ios/tests/menu_legend_touch_probe.c").read_text()
    program = program.replace('#include "menu_geometry.h"',
                              (ROOT / "port/linux/include/menu_geometry.h").read_text())
    program = program.replace("/* SLOTS */", probe_source.span(WIDGET, "UI_TOUCH_LEGEND_SLOTS", "ui_touch_legend_slot_bounds"))
    program = program.replace("/* GEOMETRY */", probe_source.macro(WIDGET, "UI_LEGEND_CAPTION_GAP") + "\n" +
                              probe_source.function(WIDGET, "ui_legend_nearest_text") + "\n" +
                              probe_source.function(WIDGET, "ui_mouse_legend_bounds"))
    program = program.replace("/* SLICE */", probe_source.function(WIDGET, "ui_widget_draw_touch_legend_slice"))
    program = program.replace("/* DRAW */", probe_source.function(WIDGET, "ui_widget_draw_touch_legend"))
    program = program.replace("/* NOTE */", probe_source.function(WIDGET, "ui_mouse_note_target"))
    program = program.replace("/* GROUP */", probe_source.function(WIDGET, "ui_mouse_target_is_group"))
    program = program.replace("/* SEARCH */", probe_source.span(WIDGET, "ui_mouse_distance_squared", "ui_mouse_target_at"))
    if not cc.available():
        raise SkipTest("A C compiler is required for the legend tap probe")
    probe, binary = tmp_path / "legend.c", tmp_path / "legend"
    probe.write_text(program)
    # Every UB check but shift-base: production ui_widget.c packs alpha as a signed 255 << 24; drop the exemption once
    # that shift is unsigned.
    cc.build([probe], output=binary, sanitize=True, options=["-fno-sanitize=shift-base"])
    subprocess.run([str(binary)], check=True)


def test_deleted_widget_keeps_no_caption_shift():
    # the shift table is keyed by address, and the pool hands a freed address to the next screen
    probe_source.assert_reaches(WIDGET, "ui_widget_delete", "ui_touch_legend_forget_caption_shift(", depth=0)


SCROLL_ARROWS = ("scroll_up_arrow", "scroll_down_arrow")


def test_background_click_answers_no_question():
    """A click beside the buttons dismisses a message, but never picks A for the player on a screen that asks for A or
    B (delete, exit), whatever else that screen draws. An A that touch leaves out is no such button, unless the parts
    inside it are drawn."""
    if not cc.available():
        raise SkipTest("A C compiler is required for the background click probe")
    body = probe_source.mask(probe_source.body(WIDGET, "ui_widgets_process_mouse"), strings=False)
    start = body.rindex("else", 0, body.index("ui_mouse_only_buttons"))
    background = body[body.index("{", start):probe_source.block_end(body, start)]
    harness = r'''
#include <assert.h>
#include <stddef.h>
#include <string.h>
typedef short boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _widget_event_dpad_up = 40 };
enum { _ui_mouse_target_item, _ui_mouse_target_button };
struct widget_instance { struct widget_instance *child, *next; long definition_tag_index; boolean visible, suppressed; };
static struct { struct widget_instance *widget; short kind, button_index; } ui_mouse_targets[8];
static long ui_mouse_target_count;
static struct widget_instance screen;
static char const *screen_name;
static short joined, claim_controller, presses;
static struct widget_instance *ui_mouse_menu(void) { return &screen; }
static char const *tag_get_name(long index) { (void)index; return screen_name; }
static boolean player_ui_local_player_wants_to_play_multiplayer(short player) { return player < joined; }
static void halo_ui_pointer_feedback(int kind) { (void)kind; }
static void ui_mouse_press(short button) { assert(button == _gamepad_analog_button_a); presses++; }
static boolean ui_legend_suppressed(struct widget_instance *widget) { return widget->suppressed; }
/* how every button of the screen is drawn: with its own art, left out for touch, or left out with its parts shown or hidden */
static enum { ART, LEFT_OUT, TOUCH_PARTS, HIDDEN_PARTS } look;
__DRAWN__
__DECISION__
static short click(char const *name, int count, short const *buttons) {
    screen_name = name;
    presses = 0;
    claim_controller = NONE;
    ui_mouse_target_count = count;
    struct widget_instance touch_part = { .visible = look == TOUCH_PARTS };
    struct widget_instance glyph = { .next = &touch_part };
    struct widget_instance button = { .visible = TRUE, .suppressed = look != ART,
        .child = look == TOUCH_PARTS || look == HIDDEN_PARTS ? &glyph : NULL };
    for (int i = 0; i < count; i++) {
        ui_mouse_targets[i].kind = buttons[i] < 0 ? _ui_mouse_target_item : _ui_mouse_target_button;
        ui_mouse_targets[i].button_index = buttons[i];
        ui_mouse_targets[i].widget = &button;
    }
    __BACKGROUND__
    return presses;
}
int main(void) {
    enum { A = _gamepad_analog_button_a, B = _gamepad_analog_button_b, UP = _widget_event_dpad_up, ITEM = -1 };
    /* a message: its one button, or none drawn */
    assert(click("message", 0, NULL) == 1);
    assert(click("message", 1, (short const[]){ A }) == 1);
    assert(click("message", 1, (short const[]){ B }) == 1);
    /* a question: in either order, and beside a scroll arrow */
    assert(click("question", 2, (short const[]){ A, B }) == 0);
    assert(click("question", 2, (short const[]){ B, A }) == 0);
    assert(click("question", 3, (short const[]){ B, UP, A }) == 0);
    /* something to pick */
    assert(click("list", 2, (short const[]){ A, ITEM }) == 0);
    /* the split screen pregame: a click joins the next player whatever is drawn */
    joined = 1;
    assert(click("splitscreen_pregame", 2, (short const[]){ A, B }) == 1 && claim_controller == 1);
    /* and once every player has joined, it answers nothing while A is drawn */
    joined = MAXIMUM_NUMBER_OF_LOCAL_PLAYERS;
    assert(click("splitscreen_pregame", 2, (short const[]){ A, B }) == 0);
    /* touch leaves the A out: the tap is that A, on this screen and any other */
    look = LEFT_OUT;
    assert(click("splitscreen_pregame", 2, (short const[]){ A, B }) == 1 && claim_controller == NONE);
    assert(click("message", 2, (short const[]){ B, A }) == 1);
    look = HIDDEN_PARTS;
    assert(click("message", 2, (short const[]){ A, B }) == 1);
    /* a dialog whose buttons draw their touch form as children still asks */
    look = TOUCH_PARTS;
    assert(click("question", 2, (short const[]){ A, B }) == 0);
    assert(click("question", 2, (short const[]){ B, A }) == 0);
    return 0;
}
'''
    program = (harness.replace("__DECISION__", probe_source.function(WIDGET, "ui_mouse_only_buttons"))
        .replace("__DRAWN__", probe_source.function(WIDGET, "ui_mouse_button_drawn"))
        .replace("__BACKGROUND__", background))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        cc.build([probe], output=binary, relaxed=["unused-function"], options=["-O1"])
        subprocess.run([str(binary)], check=True)


def tappables():
    """(name, width, height) of every widget a tap activates (an `a` handler) or that steps a list."""
    found = {}
    for path in sorted((ROOT / "port/assets/menus/xbox").glob("*.xml")):
        for widget in ET.parse(path).getroot().iter("widget"):
            name = widget.get("name", "")
            events = {on.get("event") for on in widget.findall("on")}
            if ("a" in events or name.rsplit("/", 1)[-1] in SCROLL_ARROWS) and widget.get("width"):
                found[name] = (int(widget.get("width")), int(widget.get("height")))
    assert len(found) > 100, "the sweep found the generated menus"
    return found
