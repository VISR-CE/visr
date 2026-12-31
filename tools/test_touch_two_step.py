"""A finger in the menus, driven through the real gesture code and the real dispatch: the first tap on a game in the
SERVER BROWSER only selects it, a second joins it, and a tap that lands on nothing does nothing.

Two bug classes. The first: one touch counted twice. The finger going down moves the highlight (a drag shows where it
is, and a hold gives the item focus), so by the time the finger lifts the row under it is already selected and a rule
that asks "is it selected?" takes the first tap for the second. What counts is what was selected before the finger
came down. The second: a container taken for an item. A widget that only passes events to what is inside it can be as
large as the screen, and a tap on it pressed A for whichever child had the focus.

The program below compiles `ui_widgets_process_mouse` and its helpers as they are in ui_widget.c, on top of
host_menu_pointer.h, which turns finger down, moved, and up into taps and scrolls. Each test runs one gesture.
"""
from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"
FUNCTIONS = (
    "ui_widget_port_list_row", "ui_mouse_forget_targets", "ui_mouse_press", "ui_mouse_child_index", "ui_mouse_only_buttons", "ui_mouse_widget_has_focus",
    "ui_mouse_give_focus", "ui_touch_note_press", "ui_mouse_selection_row", "ui_mouse_only_selects", "ui_mouse_list_directions", "ui_mouse_row_step",
    "ui_hold_outcome", "ui_popup_follow_offer", "ui_widgets_process_mouse",
)

PRELUDE = r"""
/* (whole headers and declaration blocks are taken in: most of what they hold is not called here) */
#pragma clang diagnostic ignored "-Wunused-function"
#pragma clang diagnostic ignored "-Wunused-variable"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "host_menu_pointer.h"
#include "halo_ui_pointer.h"
#include "halo_menu_row.h"
#include "halo_menu_slider.h"
#include "halo_ui_drag.h"
typedef unsigned char boolean;
typedef float real;
typedef struct { short y0, x0, y1, x1; } rectangle2d;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define ABS(a) ((a) < 0 ? -(a) : (a))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define TEST_FLAG(flags, bit) (((flags) & (1u << (bit))) != 0)
#define csmemmove memmove
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define HALO_UI_CAROUSEL_PITCH 100
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x };
enum { _ui_audio_feedback_cursor };
enum { _ui_widget_type_container, _ui_widget_type_text_box, _ui_widget_type_spinner_list, _ui_widget_type_column_list };
enum { _widget_dont_focus_a_specific_child_bit, _widget_dpad_leftright_tabs_thru_children_bit,
	_widget_dpad_updown_tabs_thru_children_bit, _widget_dpad_leftright_tabs_thru_list_items_bit,
	_widget_dpad_updown_tabs_thru_list_items_bit, _widget_pass_unhandled_events_to_children_bit };
enum { _widget_event_dpad_up, _widget_event_dpad_down, _widget_event_dpad_left, _widget_event_dpad_right };
struct ui_widget_definition { unsigned long flags; struct { long count; } event_handlers; };
struct widget_instance {
	struct widget_instance *parent, *child, *next, *focused_child;
	char name[32];
	short type;
	long definition_tag_index;
	struct { struct { short selected_index, number_of_items; void *list_items; } list; } parameters;
};
"""

STUBS = r"""
struct carousel_capture { struct halo_ui_drag drag; struct widget_instance *widget; };
static struct carousel_capture *ui_carousel_capture;
static boolean ui_carousel_pointer_was_down;
static struct { boolean open; } ui_dropdown;
static struct widget_instance *ui_dropdown_widget;
static int ui_dropdown_selection;

static struct host_menu_pointer host;
static struct ui_widget_definition definitions[16];
static struct widget_instance widgets[16];
static rectangle2d places[16];
static int widget_count, screen, radius_units, presses_a, presses_other, deaf, silent;
static unsigned long games[4] = {11, 12, 13, 14}; /* the game each of the browser's rows shows */
static unsigned long now_ms = 1000;

static void halo_menu_pointer_activity(struct halo_ui_pointer *p) { (void)p; }
static int halo_ui_carousel_max_first(int n) { return n; }
static int halo_ui_menus_hear_input(void) { return !deaf; }
void halo_ui_pointer_feedback(int kind) { (void)kind; }
static void event_manager_post_pointer_button(short c, short b)
{ (void)c; if (b == _gamepad_analog_button_a) presses_a++; else presses_other++; }
/* every screen here is a generated one */
static boolean pc_menu_tag(long tag) { (void)tag; return TRUE; }
static unsigned long system_milliseconds(void) { return now_ms; }
static void ui_play_audio_feedback_sound(int s) { (void)s; }
static long ui_redraw_touch_target_units(void) { return radius_units; }
static struct ui_widget_definition *ui_widget_definition_get(long tag) { return &definitions[tag]; }
/* the browser's rows, the only list a tap selects in first */
static boolean ui_widget_port_selection_row(struct widget_instance *w)
{ return screen == 'b' && w->parent == &widgets[3]; }
static unsigned long ui_widget_port_selection_entry(struct widget_instance *w)
{ return ui_widget_port_selection_row(w) ? games[w - &widgets[4]] : 0; }
static boolean virtual_keyboard_active(void) { return FALSE; }
static boolean widget_instance_can_receive_events(struct widget_instance *w) { (void)w; return TRUE; }
static struct widget_instance *widget_instance_get_topmost_parent(struct widget_instance *w)
{ while (w->parent) w = w->parent; return w; }
static void widget_instance_give_focus_directly(struct widget_instance *root, struct widget_instance *w)
{ (void)root; for (; w->parent; w = w->parent) w->parent->focused_child = w; }
static boolean ui_dropdown_owner_valid(void) { return TRUE; }
static boolean ui_dropdown_process_pointer(struct halo_ui_pointer *p) { (void)p; return FALSE; }
static boolean ui_slider_process_pointer(struct halo_ui_pointer *p) { (void)p; return FALSE; }
static boolean ui_carousel_pointer(struct halo_ui_pointer *p) { (void)p; return FALSE; }
static boolean ui_widget_is_carousel(struct widget_instance *w) { (void)w; return FALSE; }
static int ui_widget_port_screen_pointer(struct widget_instance *w, struct halo_ui_pointer *p, float dt)
{ (void)w; (void)p; (void)dt; return 0; }
static real main_get_seconds_elapsed(void) { return 1.0f / 60.0f; }
static boolean ui_mouse_focus_slot_target(struct ui_mouse_target *t, short x) { (void)t; (void)x; return FALSE; }
static void ui_mouse_log_dispatch(char const *what, struct ui_mouse_target const *t) { (void)what; (void)t; }
static struct widget_instance *ui_mouse_wheel_widget(struct widget_instance *w) { (void)w; return NULL; }
static void ui_carousel_activate(struct ui_mouse_target *t) { (void)t; }
static void ui_carousel_peek(struct widget_instance *w, int direction) { (void)w; (void)direction; }
static void ui_widget_port_strip_step(struct widget_instance *w, int side) { (void)w; (void)side; }
static short ui_postgame_pending, ui_postgame_pressed, ui_postgame_pressed_frames;
static char const *tag_get_name(long tag) { (void)tag; return ""; }
static boolean player_ui_local_player_wants_to_play_multiplayer(short p) { (void)p; return TRUE; }
static int halo_menu_pointer_controls(void) { return 0; }
static boolean ui_widget_row_has_dropdown(struct widget_instance *w) { (void)w; return FALSE; }
static struct halo_menu_row ui_widget_row_control(struct widget_instance *w)
{ struct halo_menu_row row; (void)w; memset(&row, 0, sizeof(row)); return row; }
static void ui_dropdown_open(struct ui_mouse_target *t) { (void)t; }
static boolean ui_mouse_button_drawn(struct widget_instance *w) { (void)w; return TRUE; }
static struct widget_instance *ui_mouse_menu(void) { return &widgets[0]; }
static boolean ui_mouse_menus_active(void) { return TRUE; }
static void ui_widget_menu_content(struct widget_instance *w, rectangle2d *clip) { (void)w; (void)clip; }

int halo_ui_pointer_update(int active, struct halo_ui_pointer *out)
{
	struct host_ui_pointer in;

	(void)active;
	memset(out, 0, sizeof(*out));
	host_menu_pointer_read(&host, &in);
	out->x = (short)in.x; out->y = (short)in.y;
	out->click_x = (short)in.click_x; out->click_y = (short)in.click_y;
	out->moved = in.moved != 0; out->left_clicks = (unsigned char)in.left_clicks;
	out->right_clicks = (unsigned char)in.right_clicks;
	out->wheel_steps = (signed char)-in.wheel_steps;
	out->radius = (short)in.radius;
	out->down = in.down != 0; out->held = in.held != 0;
	if (silent) memset(out, 0, sizeof(*out));
	return !silent;
}
"""

MAIN = r"""
static struct widget_instance *add(struct widget_instance *parent, short type, unsigned long flags, long handlers,
	short x, short y, short width, short height)
{
	struct widget_instance *w = &widgets[widget_count], **link;

	w->type = type; w->parent = parent; w->definition_tag_index = widget_count;
	definitions[widget_count].flags = flags;
	definitions[widget_count].event_handlers.count = handlers;
	places[widget_count].x0 = x; places[widget_count].y0 = y;
	places[widget_count].x1 = (short)(x + width); places[widget_count].y1 = (short)(y + height);
	widget_count++;
	if (parent)
	{
		for (link = &parent->child; *link; link = &(*link)->next) {}
		*link = w;
		if (!parent->focused_child) parent->focused_child = w;
	}
	return w;
}

/* one frame: the screen notes what it drew, then the pointer is handled */
static void frame(void)
{
	int index;

	for (index = 1; index < widget_count; index++)
	{
		struct ui_mouse_target *t = &ui_mouse_targets[ui_mouse_target_count];

		if (index == 3 && screen != 'm') continue; /* the row list itself is not an item */
		memset(t, 0, sizeof(*t));
		t->widget = &widgets[index]; t->bounds = places[index];
		t->kind = _ui_mouse_target_item; t->button_index = NONE;
		if (screen == 'm') { t->widget = NULL; t->kind = _ui_mouse_target_button; t->button_index = _gamepad_analog_button_a; }
		ui_mouse_target_count++;
	}
	ui_mouse_menu_drawn = TRUE;
	ui_widgets_process_mouse();
	now_ms += 16;
}

/* a screen: b the server browser (a full-screen container of a filter row and the games), l a list built the same
way whose rows have a generated list's names, m a message with one button; then one letter a step, x and y after d, m,
h, and c. x deletes a widget somewhere, r puts the next game in each row, q and s have the menus hear nothing or get no
pointer until the same letter comes again */
int main(int argc, char **argv)
{
	unsigned long pass = 1u << _widget_pass_unhandled_events_to_children_bit;
	int index, row;

	screen = argv[1][0];
	radius_units = atoi(argv[2]);
	host_menu_pointer_set_geometry(&host, 640, 480, 640, 480);
	host_menu_pointer_set_menus(&host, 1);
	add(NULL, _ui_widget_type_column_list, 0, 0, 0, 0, 640, 480);
	if (screen == 'm')
		add(&widgets[0], _ui_widget_type_text_box, 0, 1, 40, 420, 100, 30);
	else
	{
		add(&widgets[0], _ui_widget_type_container, pass, 0, 0, 0, 640, 480);
		add(&widgets[1], _ui_widget_type_text_box, 0, 1, 40, 60, 100, 30);
		add(&widgets[1], _ui_widget_type_column_list, pass, 0, 40, 120, 300, 200);
		for (row = 0; row < 4; row++)
			snprintf(add(&widgets[3], _ui_widget_type_text_box, 0, 1, 40, (short)(120 + 40 * row), 300, 36)->name,
				sizeof(widgets[0].name), screen == 'b' ? "game_%d" : "list_item_%d", row);
		widget_instance_give_focus_directly(&widgets[0], &widgets[4]);
	}
	frame();
	for (index = 3; index < argc; index++)
	{
		char step = argv[index][0];
		double x = 0, y = 0;

		sscanf(argv[index] + 1, "%lf,%lf", &x, &y);
		if (step == 'd') host_menu_pointer_touch_begin(&host, 1, x, y);
		else if (step == 'm') host_menu_pointer_touch_move(&host, 1, x, y);
		else if (step == 'u') host_menu_pointer_touch_end(&host, 1);
		else if (step == 'h') host_menu_pointer_device_move(&host, x, y);
		else if (step == 'c') host_menu_pointer_device_click(&host, 0, x, y);
		else if (step == 'w') now_ms += (unsigned long)x;
		else if (step == 'x') ui_mouse_forget_targets();
		else if (step == 'r') for (row = 0; row < 4; row++) games[row]++;
		else if (step == 'q') deaf = !deaf;
		else if (step == 's') silent = !silent;
		else if (step == 'f') frame();
	}
	for (index = 0; index < 4; index++) frame();
	for (row = -1, index = 4; index < widget_count; index++)
		if (ui_mouse_widget_has_focus(&widgets[index])) row = index - 4;
	printf("%d %d %d\n", row, presses_a, presses_other);
	return 0;
}
"""


def _declarations() -> str:
    """The pointer's types and state from ui_widget.c, with the finger test as its only function."""
    text = source.span(UI_WIDGET, "UI_MOUSE_MAXIMUM_TARGETS", "ui_mouse_forget_targets")
    for name, begin, _, end in reversed(source.definitions(text)):
        if name != "ui_pointer_is_finger":
            text = text[:begin] + text[end:]
    return text


_built = {}


def _program() -> Path:
    if not cc.available():
        raise SkipTest("no C compiler")
    if "binary" not in _built:
        _built["folder"] = tempfile.TemporaryDirectory()
        folder = Path(_built["folder"].name)
        parts = [PRELUDE, _declarations(), STUBS]
        parts.append(source.function(UI_WIDGET, "ui_mouse_target_is_group"))
        parts.append(source.span(UI_WIDGET, "ui_mouse_distance_squared", "ui_mouse_target_at"))
        parts += [source.function(UI_WIDGET, name) for name in FUNCTIONS]
        parts.append(MAIN)
        probe = folder / "probe.c"
        probe.write_text("\n".join(parts))
        _built["binary"] = cc.build([probe], output=folder / "probe", options=[
            "-O1", "-iquote", str(ROOT / "port/ios/host"), "-iquote", str(ROOT / "port/runtime/include"), "-iquote", str(ROOT / "port/linux/include")])
    return _built["binary"]


def run(screen: str, *steps: str, reach: int = 0) -> tuple[int, int]:
    """The row selected at the end and how many times A was pressed. A frame runs after every step but one ending in
    `+`, which shares its frame with the next."""
    arguments = []
    for step in steps:
        arguments.append(step.rstrip("+"))
        if not step.endswith("+"):
            arguments.append("f")
    output = subprocess.run([str(_program()), screen, str(reach), *arguments], check=True, capture_output=True, text=True)
    row, a, other = map(int, output.stdout.split())
    assert other == 0, output.stdout
    return row, a


# (row 0 is selected when a screen opens; the rows are 40 apart from y = 120, and 100,220 is row 2)
TAP = ("d100,220", "u")


def test_the_first_tap_selects_a_game_and_the_second_joins_it() -> None:
    assert run("b", *TAP) == (2, 0)
    assert run("b", *TAP, *TAP) == (2, 1)
    assert run("b", "d100,130", "u") == (0, 1), "the game already selected: one tap joins"


def test_each_new_game_takes_its_own_first_tap() -> None:
    assert run("b", *TAP, "d100,260", "u") == (3, 0)
    assert run("b", *TAP, "d100,260", "u", *TAP) == (2, 0)


def test_a_slow_first_tap_only_selects() -> None:
    # (past 0.15 s the hold itself gives the row focus; past 0.5 s the lift is no tap)
    assert run("b", "d100,220", "w100", "f", "w100", "f", "u") == (2, 0)
    assert run("b", "d100,220", "w100", "f", "w100", "f", "u", *TAP) == (2, 1)


def test_a_tap_inside_one_frame_counts_the_same() -> None:
    assert run("b", "d100,220+", "u") == (2, 0)
    assert run("b", "d100,220+", "u", "d100,220+", "u") == (2, 1)


def test_a_small_drag_is_still_one_tap() -> None:
    assert run("b", "d100,220", "m103,223", "m105,225", "u") == (2, 0)
    assert run("b", *TAP, "d100,220", "m103,223", "u") == (2, 1)


def test_a_finger_that_slips_to_the_next_row_taps_the_row_it_came_down_on() -> None:
    assert run("b", "d100,194", "m100,202", "u") == (1, 0)
    assert run("b", "d100,154", "m100,162", "u") == (0, 1), "row 0 was selected when the finger came down"


def test_a_scroll_or_a_lift_on_another_row_joins_nothing() -> None:
    assert run("b", "d100,220", "m100,200", "m100,170", "m100,130", "u")[1] == 0
    assert run("b", *TAP, "d100,220", "m100,235", "m100,260", "u")[1] == 0
    assert run("b", *TAP, "d100,130", "m100,170", "m100,220", "u")[1] == 0


def test_every_other_list_acts_on_the_first_tap() -> None:
    assert run("l", *TAP) == (2, 1)
    assert run("l", "d100,220", "w100", "f", "w100", "f", "u") == (2, 1)
    assert run("l", "d100,220+", "u") == (2, 1)
    assert run("b", "d60,70", "u") == (-1, 1), "the browser's own controls are no games"


def test_a_widget_deleted_under_the_finger_leaves_the_first_tap_a_first_tap() -> None:
    # (the first frame of the press selects the row; a deletion must not have the next frame take that for a new press)
    assert run("b", "d100,220", "w200", "f", "x", "u") == (2, 0)
    assert run("b", "d100,220", "w200", "f", "x", "f", "u") == (2, 0)
    assert run("b", "d100,220", "w200", "f", "x", "u", *TAP) == (2, 1), "the next tap joins"
    assert run("l", "d100,220", "w200", "f", "x", "u") == (2, 1)


def test_menus_that_stop_listening_under_the_finger_leave_the_first_tap_a_first_tap() -> None:
    for pause in "qs":
        assert run("b", "d100,220", "w200", "f", pause, pause, "f", "u") == (2, 0), pause
        assert run("b", "d100,220", "w200", "f", pause, pause, "f", "u", *TAP) == (2, 1), pause


def test_frames_drawn_while_the_menus_hear_nothing_do_not_end_the_press() -> None:
    # (the pointer's kind is forgotten on the first such frame; the ones after it must still know the finger)
    for pause in "qs":
        for drawn in (1, 2, 3):
            frames = [pause + "+", *["f+"] * drawn, pause]
            assert run("b", "d100,220", "w200", *frames, "u") == (2, 0), (pause, drawn)
            assert run("b", "d100,220", "w200", *frames, "f", "u") == (2, 0), (pause, drawn)
            assert run("b", "d100,220", "w200", *frames, "u", *TAP) == (2, 1), (pause, drawn, "the next tap joins")
            assert run("l", "d100,220", "w200", *frames, "u") == (2, 1), (pause, drawn)


def test_a_lift_the_menus_do_not_see_ends_the_press() -> None:
    for pause in "qs":
        assert run("b", "d100,220", "w200", pause, "u", pause) == (2, 0), pause
        assert run("b", "d100,220", "w200", pause, "u", pause, *TAP) == (2, 1), pause


def test_a_refresh_under_the_finger_joins_no_other_game() -> None:
    # (a refresh sorts the games again into the same rows)
    assert run("b", *TAP, "d100,220", "r", "u") == (2, 0)
    assert run("b", *TAP, "d100,220", "r", "u", *TAP) == (2, 1), "the next tap joins the game now shown"
    assert run("b", *TAP, "r", *TAP) == (2, 1), "between taps the row shows its new game before the finger lands"
    assert run("b", "d100,220", "w200", "f", "r", "x", "u") == (2, 0)


def test_the_mouse_hovers_to_select_and_clicks_to_act() -> None:
    for screen in "bl":
        assert run(screen, "h100,220") == (2, 0)
        assert run(screen, "h100,220", "c100,220") == (2, 1)
        assert run(screen, "h100,220", "r", "c100,220") == (2, 1), "a click acts on what it sees"


def test_a_tap_on_nothing_does_nothing() -> None:
    for screen in "bl":
        assert run(screen, "d500,400", "u") == (0, 0), screen
        assert run(screen, "d500,400+", "u") == (0, 0), screen
        assert run(screen, "d500,400", "w100", "f", "w100", "f", "u") == (0, 0), screen


def test_a_tap_just_off_a_row_still_finds_it() -> None:
    assert run("l", "d100,282", "u") == (3, 1)


def test_a_message_with_only_a_button_takes_a_tap_anywhere() -> None:
    assert run("m", "d500,100", "u")[1] == 1
