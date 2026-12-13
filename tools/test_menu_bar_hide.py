"""Executes the bar's run-time hiding from source/interface/ui_widget.c.

Bug class: a legend that offers an action the player cannot take, or a hidden action whose button still runs. A
screen leaves a bar action out while it does not apply (a joined player's lobby has no START GAME) through one hook,
ui_widget_port_bar_hide, by the action's button: its glyph and caption hide together (a hidden widget is not drawn,
and a tap or a click only finds drawn legend targets), and the dispatch refuses that button's press while the action
is hidden, wherever the handler that matched sits (the screen, or a list or row inside it), and touch's
press-and-hold does not offer a hidden X. The probe's widget names say nothing (reading one aborts), so a
name-based answer fails.
"""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc
from probekit import source as probekit_source

from test_menu_bar_scope import function

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"


def test_dispatch_refuses_a_hidden_actions_button():
    probekit_source.assert_reaches(UI_WIDGET, "event_handler_dispatch", "ui_bar_action_hidden(", depth=0)


def test_menu_code_finds_bar_actions_only_through_the_hooks():
    """game menu code never finds a bar action itself (by role, slot or name) to show, hide or dim it: it names the
    action's button to ui_widget_port_bar_hide or ui_widget_port_bar_dim, which find both halves"""
    game = ROOT / "port/linux/game"
    for path in sorted(game.glob("*.c")):
        if path.name == "menu_tags.c":  # assigns the roles and slots
            continue
        text = path.read_text()
        for token in ("HALO_MENU_ROLE_BAR_ACTION", "HALO_MENU_SLOT_", "ui_bar_action_widget"):
            assert token not in text, f"{path.name} finds a bar action through {token}"


def test_touch_x_sites_skip_hidden_actions():
    """every place that offers the X action to right-click and press-and-hold skips an action the screen left out:
    the two legend sites ask ui_secondary_action_offered, which asks the legend's own decision
    (ui_legend_action_state), and that checks bar_hidden (visible alone is not enough, since a touch legend is never
    drawn); the handler scan asks ui_bar_button_hidden (probed below)"""
    probekit_source.assert_reaches(UI_WIDGET, "ui_touch_screen_x_scan", "ui_bar_button_hidden(", depth=0)
    probekit_source.assert_reaches(UI_WIDGET, "ui_secondary_action_offered", "ui_legend_action_state(", depth=0)
    probekit_source.assert_reaches(UI_WIDGET, "ui_legend_action_state", "bar_hidden", depth=0)
    probekit_source.assert_reaches(UI_WIDGET, "ui_legend_action_state", "ui_bar_action_unavailable(", depth=0)
    render = probekit_source.body(UI_WIDGET, "widget_instance_render_recursive")
    assert probekit_source.calls_in_order(render, "ui_secondary_action_offered", "ui_secondary_action_note",
                                          "ui_secondary_action_offered", "ui_secondary_action_note")
    assert "ui_touch_x_seen" not in render


def test_hidden_bar_action_hides_both_halves_and_its_button():
    source = UI_WIDGET.read_text()
    meta = (ROOT / "port/linux/include/halo_menu_meta.h").read_text()
    pieces = [function(source, "static short ui_bar_slot_button(unsigned char slot)"),
              function(source, "static struct widget_instance *ui_bar_action_widget("),
              function(source, "static void ui_bar_action_widgets("),
              function(source, "void ui_widget_port_bar_hide("),
              function(source, "static boolean ui_bar_button_hidden("),
              function(source, "static boolean ui_bar_action_hidden("),
              probekit_source.macro(UI_WIDGET, "UI_FOCUSED_CHAIN_DEPTH"),
              function(source, "static boolean ui_screen_x_destructive("),
              function(source, "static void ui_touch_screen_x_scan(")]
    if not cc.available():
        raise SkipTest("A C compiler is required for the bar hide probe")
    harness = r'''
#include <assert.h>
#include <stdlib.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _gamepad_analog_button_y };
enum { _ui_widget_type_container, _ui_widget_type_text_box };
enum { _event_type_none, _event_type_button };
__META__
struct widget_instance { struct widget_instance *parent; long definition_tag_index; struct widget_instance *child,
    *next; boolean visible; short type; boolean bar_hidden; struct widget_instance *focused_child; boolean x_handler; };
struct event_record { short type; struct { struct { short index; boolean pointer; } button; } data; };
/* tags 1-4: the X, Y, B and A actions; 0: anything else */
static struct halo_menu_meta records[5];
struct halo_menu_meta const *pc_menu_meta(long tag_index) { return &records[tag_index >= 1 && tag_index <= 4 ? tag_index : 0]; }
/* a bar action's name says nothing: reading it is the bug */
static char const *tag_get_name(long tag_index) { (void)tag_index; abort(); }
/* the handler scan: a widget with an X handler gives the X action its style */
static boolean ui_touch_x_destructive;
static boolean ui_screen_has_global_x_action(struct widget_instance *widget, long depth) { (void)widget; (void)depth; return FALSE; }
static boolean ui_widget_x_handler_style(struct widget_instance *widget, boolean *destructive) { if (!widget->x_handler) return FALSE; *destructive = TRUE; return TRUE; }
__PIECES__
int main(void) {
    static unsigned char const slots[] = { HALO_MENU_SLOT_X, HALO_MENU_SLOT_Y, HALO_MENU_SLOT_B, HALO_MENU_SLOT_A };
    static short const buttons[] = { _gamepad_analog_button_x, _gamepad_analog_button_y, _gamepad_analog_button_b,
        _gamepad_analog_button_a };
    struct widget_instance screen = { NULL, 0, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, 0 };
    struct widget_instance glyphs[4], captions[4], other = { &screen, 0, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL, 0 };
    struct widget_instance *last = &other;
    /* a list inside the screen and a row inside the list, both carrying handlers but no bar of their own
    (the list holds the X handler) */
    struct widget_instance list = { &screen, 0, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, 1 };
    struct widget_instance row = { &list, 0, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL, 1 };
    list.child = &row; list.focused_child = &row; other.next = NULL;
    screen.child = &other; screen.focused_child = &list;
    for (int i = 0; i < 4; i++) {
        records[i + 1].role = HALO_MENU_ROLE_BAR_ACTION;
        records[i + 1].slot = slots[i];
        glyphs[i] = (struct widget_instance){ &screen, i + 1, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, 0 };
        captions[i] = (struct widget_instance){ &screen, i + 1, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL, 0 };
        last->next = &glyphs[i]; glyphs[i].next = &captions[i]; last = &captions[i];
    }
    for (int hidden = 0; hidden < 4; hidden++) {
        ui_widget_port_bar_hide(&screen, buttons[hidden], TRUE);
        for (int i = 0; i < 4; i++) {
            struct event_record press = { _event_type_button, { { buttons[i], FALSE } } };
            struct event_record tap = { _event_type_button, { { buttons[i], TRUE } } };
            /* the glyph and caption go together; only the hidden action is touched */
            assert(glyphs[i].visible == (i != hidden) && captions[i].visible == (i != hidden));
            /* its press and a pointer press on its button do nothing; the others run */
            assert(ui_bar_action_hidden(&screen, &press) == (i == hidden));
            assert(ui_bar_action_hidden(&screen, &tap) == (i == hidden));
            /* a handler on the focused list or row is refused just the same: the bar is the screen's */
            assert(ui_bar_action_hidden(&list, &press) == (i == hidden));
            assert(ui_bar_action_hidden(&row, &press) == (i == hidden));
        }
        /* a hidden X takes no style from the scan, though the list still has an X handler */
        ui_touch_x_destructive = FALSE;
        ui_touch_screen_x_scan(&screen);
        assert(ui_touch_x_destructive == (buttons[hidden] != _gamepad_analog_button_x));
        assert(other.visible);
        /* a hidden screen's actions are not judged (nothing on it is shown) */
        screen.visible = FALSE;
        { struct event_record press = { _event_type_button, { { buttons[hidden], FALSE } } };
          assert(!ui_bar_action_hidden(&screen, &press)); }
        screen.visible = TRUE;
        /* shown again, its button runs again */
        ui_widget_port_bar_hide(&screen, buttons[hidden], FALSE);
        for (int i = 0; i < 4; i++) {
            struct event_record press = { _event_type_button, { { buttons[i], FALSE } } };
            assert(glyphs[i].visible && captions[i].visible && !ui_bar_action_hidden(&screen, &press));
            assert(!ui_bar_action_hidden(&row, &press));
        }
        ui_touch_x_destructive = FALSE;
        ui_touch_screen_x_scan(&screen);
        assert(ui_touch_x_destructive);
    }
    /* an event that is not a button, no event, and a screen without the action are not judged */
    { struct event_record none = { _event_type_none, { { _gamepad_analog_button_a, FALSE } } };
      ui_widget_port_bar_hide(&screen, _gamepad_analog_button_a, TRUE);
      assert(!ui_bar_action_hidden(&screen, &none) && !ui_bar_action_hidden(&screen, NULL));
      assert(!ui_bar_action_hidden(NULL, &none)); }
    { struct widget_instance bare = { NULL, 0, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, 0 };
      struct event_record press = { _event_type_button, { { _gamepad_analog_button_a, FALSE } } };
      ui_widget_port_bar_hide(&bare, _gamepad_analog_button_a, TRUE);
      assert(!ui_bar_action_hidden(&bare, &press)); }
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
