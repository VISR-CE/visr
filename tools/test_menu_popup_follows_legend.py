"""The right-click and press-and-hold popup offers exactly the secondary (X) action the legend offers.

The bug class: the popup decided on its own whether the focused item had a secondary action and what it was called
(a handler-name match for locked items, a fallback caption for handlers it did not know), so it offered DELETE on
items whose legend showed none, a label for an action that did not exist, and the last screen's caption. One answer
serves both: the legend's X button, asked through ui_secondary_action_offered, with the legend's own caption.
"""
from pathlib import Path
import re
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc

from test_menu_bar_scope import function

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"


def test_the_popup_has_no_answer_of_its_own():
    source = UI_WIDGET.read_text()
    note = function(source, "static void ui_secondary_action_note(")
    render = function(source, "static void widget_instance_render_recursive(")
    # the popup opens, and press-and-hold grows, on the legend's answer alone
    assert "ui_hold_grows = ui_touch_x_seen;" in source
    assert "ui_popup_pending <= 1 && ui_touch_x_seen)" in source
    # one writer says an action is offered and names it, and only the legend sites call it, behind the one question
    assert source.count("ui_touch_x_seen = TRUE") == 1 and "ui_touch_x_seen = TRUE;" in note
    writes = re.findall(r"ui_touch_x_caption\[[^\]]*\] = [^;]*;", source)
    assert len(writes) == 3 and sum(write in note for write in writes) == 2, writes
    assert source.count("ui_secondary_action_note(caption);") == 2 == render.count("ui_secondary_action_note(caption);")
    for site in render.split("ui_secondary_action_note(caption);")[:-1]:
        assert "ui_secondary_action_offered(widget)" in site[site.rfind("if (ui_mouse_noting_targets"):]
    # nothing is left over from the last frame's item or screen
    reset = source[source.index("ui_touch_x_caption[0] = 0;") - 200:source.index("ui_touch_x_caption[0] = 0;")]
    assert "ui_touch_x_seen = FALSE;" in reset
    # the handler scan styles the action and nothing more; no caption is made up and no handler or tag name is read
    scan = function(source, "static boolean ui_touch_widget_x_scan(")
    assert "ui_touch_x_seen" not in scan and "ui_touch_x_caption" not in scan
    assert '"OPTIONS"' not in source and '"DELETE"' not in source and "del playlist" not in source
    offered = function(source, "static boolean ui_secondary_action_offered(")
    assert "tag_get_name" not in offered and "function_name" not in offered


def test_popup_offer_equals_the_legend_for_locked_and_unlocked_items():
    source = UI_WIDGET.read_text()
    meta = (ROOT / "port/linux/include/halo_menu_meta.h").read_text()
    pieces = [function(source, "static short ui_bar_slot_button(unsigned char slot)"),
              function(source, "static struct widget_instance *ui_bar_action_widget("),
              function(source, "static void ui_bar_action_widgets("),
              function(source, "void ui_widget_port_bar_hide("),
              function(source, "static boolean ui_bar_action_unavailable("),
              function(source, "static boolean ui_secondary_action_offered("),
              function(source, "static void ui_secondary_action_note(")]
    if not cc.available():
        raise SkipTest("A C compiler is required for the popup probe")
    harness = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _gamepad_analog_button_y };
enum { _ui_widget_type_container, _ui_widget_type_text_box };
__META__
struct widget_instance { struct widget_instance *parent; long definition_tag_index; struct widget_instance *child,
    *next; boolean visible; short type; boolean bar_hidden; struct widget_instance *focused_child;
    short local_player_index; short button; boolean global;
    struct { struct { unsigned short const *text; } text_box; } parameters; };
/* tag 1: a bar's X action for the focused item; tag 2: a bar's screen-wide X action; 0: a screen built before bars */
static struct halo_menu_meta records[3];
struct halo_menu_meta const *pc_menu_meta(long tag_index) { return &records[tag_index]; }
static char const *tag_get_name(long tag_index) { (void)tag_index; abort(); }
static short local_player_index_for_draw_string_and_hack_in_icons;
static boolean touch, focus_locked;
static long controller_glyph_hidden(short owner, short button) { (void)owner; (void)button; return touch; }
static short ui_mouse_key_button(struct widget_instance *widget) { return widget->button; }
static boolean ui_widget_is_global_x_action(struct widget_instance *widget) { return widget->global; }
/* a select-scope action has nothing to act on (an empty list, a value row, the selected tab) */
static boolean ui_bar_select_empty(struct widget_instance *widget) { (void)widget; return focus_locked; }
static boolean ui_bar_focus_is_value_row(struct widget_instance *widget) { (void)widget; return FALSE; }
static boolean ui_widget_port_focus_is_selected_tab(struct widget_instance *widget) { (void)widget; return FALSE; }
static boolean ui_touch_x_seen;
static char ui_touch_x_caption[24];
__PIECES__
/* the legend as the player reads it: the X button is drawn, or only the input in use keeps it off the screen */
static boolean legend_shows(struct widget_instance *x, boolean screen_hid_it, boolean locked_by_focus)
{
    if (x->global || screen_hid_it || locked_by_focus) return FALSE;
    return x->visible || touch;
}
/* what the render walk does at the X button: ask the one question, note the legend's caption */
static void draw(struct widget_instance *x, struct widget_instance *caption)
{
    ui_touch_x_seen = FALSE; ui_touch_x_caption[0] = 0;
    if (ui_secondary_action_offered(x)) ui_secondary_action_note(caption);
}
int main(void) {
    static unsigned short const delete_text[] = { 'D', 'E', 'L', 'E', 'T', 'E', 0 };
    static unsigned short const team_text[] = { 'S', 'W', 'I', 'T', 'C', 'H', ' ', 'T', 'E', 'A', 'M', 0 };
    records[1].role = HALO_MENU_ROLE_BAR_ACTION; records[1].slot = HALO_MENU_SLOT_X;
    records[1].scope = HALO_MENU_SCOPE_SELECT;
    records[2].role = HALO_MENU_ROLE_BAR_ACTION; records[2].slot = HALO_MENU_SLOT_X;
    records[2].scope = HALO_MENU_SCOPE_GLOBAL;
    /* every kind of screen with an X action, on a pointer or controller and on touch */
    for (int kind = 0; kind < 3; kind++) for (touch = 0; touch < 2; touch++) {
        struct widget_instance screen = { NULL, 0, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE, NONE, 0, { { NULL } } };
        struct widget_instance x = { &screen, kind, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE,
            _gamepad_analog_button_x, kind == 2, { { NULL } } };
        struct widget_instance caption = { &screen, kind, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL, NONE, NONE, 0,
            { { kind ? delete_text : team_text } } };
        screen.child = &x; x.next = &caption;
        /* an unlocked item: the popup offers the legend's action under the legend's caption */
        focus_locked = FALSE;
        draw(&x, &caption);
        assert(ui_touch_x_seen == legend_shows(&x, FALSE, FALSE));
        assert(ui_touch_x_seen == (kind != 2));
        assert(!strcmp(ui_touch_x_caption, kind == 2 ? "" : kind ? "DELETE" : "SWITCH TEAM"));
        /* a locked item, the screen's way: it hides the action (a bar through the hook, an older screen by not
        drawing its button). The legend shows none, so the popup offers none, and no caption is left over */
        if (kind) ui_widget_port_bar_hide(&screen, _gamepad_analog_button_x, TRUE); else x.visible = caption.visible = FALSE;
        draw(&x, &caption);
        assert(ui_touch_x_seen == legend_shows(&x, kind != 0, FALSE));
        /* touch never draws this legend, so a button that is merely not drawn still offers there; one the screen hid
        through the hook offers nowhere */
        assert(ui_touch_x_seen == (kind == 0 && touch));
        if (!ui_touch_x_seen) assert(!ui_touch_x_caption[0]);
        if (kind) ui_widget_port_bar_hide(&screen, _gamepad_analog_button_x, FALSE); else x.visible = caption.visible = TRUE;
        draw(&x, &caption);
        assert(ui_touch_x_seen == (kind != 2));
        /* a locked item, the bar's way: a select-scope action with nothing to act on */
        focus_locked = TRUE;
        draw(&x, &caption);
        assert(ui_touch_x_seen == legend_shows(&x, FALSE, kind == 1));
        assert(ui_touch_x_seen == (kind == 0));
    }
    /* a legend button that is not X is never the secondary action */
    { struct widget_instance y = { NULL, 0, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE,
        _gamepad_analog_button_y, 0, { { NULL } } };
      assert(!ui_secondary_action_offered(&y)); }
    return 0;
}
'''
    program = harness.replace("__META__", meta).replace("__PIECES__", "\n".join(pieces))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        cc.build([probe], output=binary, relaxed=["unused-function"], options=["-O1"], port_stubs=True)
        subprocess.run([str(binary)], check=True)
