"""The right-click and press-and-hold popup offers exactly the secondary (X) action the legend offers.

The bug class: the popup decided on its own whether the focused item had a secondary action and what it was called
(a handler-name match for locked items, a fallback caption for handlers it did not know), so it offered DELETE on
items whose legend showed none, a label for an action that did not exist, and the last screen's caption. One answer
serves both: ui_legend_action_state, which decides whether the legend draws a button, is also what
ui_secondary_action_offered asks, and the popup takes the legend's own caption and closes when the offer goes away.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ElementTree
from unittest import SkipTest
from probekit import cc
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"
XBOX_MENUS = ROOT / "port/assets/menus/xbox"


def test_the_popup_has_no_answer_of_its_own():
    """The legend's drawing and the popup's offer read the one decision; the offer has one writer, reached only
    through that decision; the popup closes when the offer goes away; and no caption is made up."""
    text = source.read(UI_WIDGET)
    for reader in ("ui_legend_suppressed", "ui_secondary_action_offered"):
        assert "ui_legend_action_state" in source.called_names(source.body(UI_WIDGET, reader)), reader
    # the offer never guesses from names or handlers of its own
    assert not {"tag_get_name", "ui_widget_x_handler_style", "ui_widget_event_handler_function_is_destructive"} & set(
        source.called_names(source.body(UI_WIDGET, "ui_secondary_action_offered")))
    setters = [name for name, _, brace, end in source.definitions(text)
               if re.search(r"\bui_touch_x_seen\s*=\s*TRUE\b", source.mask(text[brace:end]))]
    assert setters == ["ui_secondary_action_note"], setters
    callers = [name for name, _, brace, end in source.definitions(text)
               if re.search(r"\bui_secondary_action_note\s*\(", source.mask(text[brace:end]))
               and name != "ui_secondary_action_note"]
    assert callers == ["widget_instance_render_recursive"], callers
    render = source.body(UI_WIDGET, "widget_instance_render_recursive")
    assert len(re.findall(r"\bui_secondary_action_note\s*\(", source.mask(render))) == 2
    assert source.calls_in_order(render, "ui_secondary_action_offered", "ui_secondary_action_note",
                                 "ui_secondary_action_offered", "ui_secondary_action_note")
    assert source.calls_in_order(source.body(UI_WIDGET, "render_ui_widgets"),
                                 "ui_popup_follow_offer", "ui_hold_popup_draw")
    strings = source.mask(text, strings=False)
    for word in ("OPTIONS", "DELETE"):
        assert f'"{word}"' not in strings


def test_popup_offer_equals_the_legend_on_every_input():
    """Compiles the real decision (ui_legend_action_state and its readers) and checks, for every kind of X button,
    every input and every way an item locks its action, that the popup offers exactly what the legend draws or what
    the input in use does without a legend button, under the legend's caption and style, and closes otherwise.
    The caption is found and its text resolved by the code under test, so a caption whose text comes from a string
    list and has not been drawn yet (touch suppresses it, or it follows the button in the row) still labels the
    popup."""
    meta = (ROOT / "port/linux/include/halo_menu_meta.h").read_text()
    pieces = [source.enumeration(UI_WIDGET, "_ui_legend_action_drawn"),
              source.function(UI_WIDGET, "ui_bar_slot_button"),
              source.function(UI_WIDGET, "ui_bar_action_widget"),
              source.function(UI_WIDGET, "ui_bar_action_widgets"),
              source.function(UI_WIDGET, "ui_widget_port_bar_hide"),
              source.function(UI_WIDGET, "ui_bar_action_unavailable"),
              source.function(UI_WIDGET, "ui_legend_action_state"),
              source.function(UI_WIDGET, "ui_legend_suppressed"),
              source.function(UI_WIDGET, "ui_secondary_action_offered"),
              source.macro(UI_WIDGET, "UI_FOCUSED_CHAIN_DEPTH"),
              source.function(UI_WIDGET, "ui_legend_nearest_text"),
              source.function(UI_WIDGET, "ui_screen_x_destructive"),
              source.function(UI_WIDGET, "ui_legend_button_caption"),
              source.function(UI_WIDGET, "ui_secondary_action_note"),
              source.function(UI_WIDGET, "ui_popup_follow_offer")]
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
#define ABS(x) ((x) < 0 ? -(x) : (x))
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _gamepad_analog_button_y };
enum { _ui_widget_type_container, _ui_widget_type_text_box };
__META__
struct widget_instance { struct widget_instance *parent; long definition_tag_index; struct widget_instance *child,
    *next; boolean visible; short type; boolean bar_hidden; struct widget_instance *focused_child;
    short local_player_index; short button; boolean global; boolean x_handler, x_destructive;
    struct { struct { unsigned short const *text; } text_box; } parameters;
    short horizontal_offset, vertical_offset; unsigned short const *string_list_text; };
struct ui_widget_definition { struct { short x0, y0, x1, y1; } bounds; };
/* the X buttons' tags: 0 a screen built before bars, 1 a bar's X for the focused item, 2 a bar's screen-wide X,
3 the lobby's hand-placed SWITCH TEAM; 4 an ordinary screen, 5 the lobby's team button */
enum { PRE_BAR, BAR_SELECT, BAR_GLOBAL, LOBBY, KINDS, SCREEN = KINDS, LOBBY_TEAM };
static struct halo_menu_meta records[6];
static char const *names[6] = { "ui\\screen\\x_butn", "ui\\screen\\bar_x", "ui\\screen\\bar_x",
    "ui\\lobby\\lobby_button_team\\x_butn", "ui\\screen", "ui\\lobby\\lobby_button_team" };
struct halo_menu_meta const *pc_menu_meta(long tag_index) { return &records[tag_index]; }
static char const *tag_get_name(long tag_index) { return names[tag_index]; }
/* the definitions: tags 0-5 are buttons, CAPTION + kind the caption beside one, FAR a text box farther along the
row (the next legend's caption) */
enum { CAPTION = 8, FAR = 15 };
static struct ui_widget_definition definitions[16];
static struct ui_widget_definition *ui_widget_definition_get(long tag_index) { return &definitions[tag_index]; }
/* the engine's text resolve: a text box whose text comes from a string list gets it here, whether or not it is
ever drawn */
static void ui_text_box_text_resolve(struct widget_instance *widget, struct ui_widget_definition *definition)
{
    (void)definition;
    if (widget->string_list_text) widget->parameters.text_box.text = widget->string_list_text;
}
static short local_player_index_for_draw_string_and_hack_in_icons;
static boolean touch, focus_locked;
static long controller_glyph_hidden(short owner, short button) { (void)owner; (void)button; return touch; }
static short ui_mouse_key_button(struct widget_instance *widget) { return widget->button; }
static boolean ui_widget_is_global_x_action(struct widget_instance *widget) { return widget->global; }
static struct widget_instance *ui_legend_save_caption(struct widget_instance *widget) { (void)widget; return NULL; }
/* a select-scope action has nothing to act on (an empty list, a value row, the selected tab) */
static boolean ui_bar_select_empty(struct widget_instance *widget) { (void)widget; return focus_locked; }
static boolean ui_bar_focus_is_value_row(struct widget_instance *widget) { (void)widget; return FALSE; }
static boolean ui_widget_port_focus_is_selected_tab(struct widget_instance *widget) { (void)widget; return FALSE; }
static boolean ui_widget_x_handler_style(struct widget_instance *widget, boolean *destructive)
{
    if (!widget->x_handler) return FALSE;
    *destructive = widget->x_destructive;
    return TRUE;
}
static boolean ui_touch_x_seen, ui_popup_x_destructive, ui_popup_open;
static short ui_popup_highlight;
static char ui_touch_x_caption[24];
__PIECES__
static int states_seen[3];
/* one frame of the render walk at the X button, then the popup's own check before it draws */
static boolean frame(struct widget_instance *x)
{
    struct widget_instance *caption;
    short state = ui_legend_action_state(x);
    /* the legend as the player sees it: the pill is drawn, or the input in use does the action without one */
    boolean legend_draws = x->visible && !ui_legend_suppressed(x);
    boolean legend_offers = !ui_widget_is_global_x_action(x) && (legend_draws || state == _ui_legend_action_by_input);
    states_seen[state]++;
    ui_touch_x_seen = FALSE; ui_touch_x_caption[0] = 0; ui_popup_x_destructive = TRUE;
    ui_popup_open = TRUE; ui_popup_highlight = 1;
    /* the render walk's order: the offer, then the caption the code under test finds and resolves */
    if (ui_secondary_action_offered(x) && (caption = ui_legend_button_caption(x, ui_widget_definition_get(
        x->definition_tag_index)))) ui_secondary_action_note(x, caption);
    ui_popup_follow_offer();
    assert(ui_touch_x_seen == legend_offers);
    assert(ui_popup_open == ui_touch_x_seen);
    if (!ui_touch_x_seen) assert(ui_popup_highlight == -1 && !ui_touch_x_caption[0]);
    return ui_touch_x_seen;
}
int main(void) {
    static unsigned short const delete_text[] = { 'D', 'E', 'L', 'E', 'T', 'E', 0 };
    static unsigned short const defaults_text[] = { 'D', 'E', 'F', 'A', 'U', 'L', 'T', 'S', 0 };
    static unsigned short const team_text[] = { 'S', 'W', 'I', 'T', 'C', 'H', ' ', 'T', 'E', 'A', 'M', 0 };
    static unsigned short const *const texts[KINDS] = { team_text, delete_text, defaults_text, team_text };
    for (int tag = 0; tag < CAPTION; tag++) definitions[tag] = (struct ui_widget_definition){ { 0, 0, 20, 20 } };
    for (int kind = 0; kind < KINDS; kind++) definitions[CAPTION + kind] = (struct ui_widget_definition){ { 25, 0, 120, 20 } };
    definitions[FAR] = (struct ui_widget_definition){ { 160, 0, 260, 20 } };
    records[BAR_SELECT].role = HALO_MENU_ROLE_BAR_ACTION; records[BAR_SELECT].slot = HALO_MENU_SLOT_X;
    records[BAR_SELECT].scope = HALO_MENU_SCOPE_SELECT;
    records[BAR_GLOBAL].role = HALO_MENU_ROLE_BAR_ACTION; records[BAR_GLOBAL].slot = HALO_MENU_SLOT_X;
    records[BAR_GLOBAL].scope = HALO_MENU_SCOPE_GLOBAL;
    for (int kind = 0; kind < KINDS; kind++) for (touch = 0; touch < 2; touch++) {
        boolean bar = kind == BAR_SELECT || kind == BAR_GLOBAL;
        /* the screen's focused row holds the X handler a press reaches: DELETE is destructive, the others are not */
        struct widget_instance row = { NULL, SCREEN, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE, NONE,
            0, TRUE, kind == BAR_SELECT, { { NULL } } };
        struct widget_instance screen = { NULL, kind == LOBBY ? LOBBY_TEAM : SCREEN, NULL, NULL, TRUE,
            _ui_widget_type_container, 0, &row, NONE, NONE, 0, FALSE, FALSE, { { NULL } } };
        struct widget_instance x = { &screen, kind, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE,
            _gamepad_analog_button_x, kind == BAR_GLOBAL, FALSE, FALSE, { { NULL } } };
        struct widget_instance caption = { &screen, CAPTION + kind, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL,
            NONE, NONE, 0, FALSE, FALSE, { { texts[kind] } } };
        /* the next legend's caption, farther from the button and ahead of the right one in the row */
        struct widget_instance far = { &screen, FAR, NULL, NULL, TRUE, _ui_widget_type_text_box, 0, NULL, NONE, NONE, 0,
            FALSE, FALSE, { { defaults_text } } };
        unsigned short caption_ascii[24]; char expected[24]; int i;
        row.parent = &screen; screen.child = &far; far.next = &x; x.next = &caption; screen.next = NULL;
        for (i = 0; texts[kind][i]; i++) expected[i] = (char)texts[kind][i];
        expected[i] = 0; (void)caption_ascii;
        /* an unlocked item: the popup offers the legend's action under the legend's caption and style. Only the
        screen-wide X is not an item's action; the bar's item X is a tap on touch, the lobby's is drawn everywhere */
        focus_locked = FALSE;
        assert(frame(&x) == (kind != BAR_GLOBAL));
        if (kind != BAR_GLOBAL) {
            assert(!strcmp(ui_touch_x_caption, expected));
            assert(ui_popup_x_destructive == (kind == BAR_SELECT));
        }
        /* a locked item, the screen's way: a bar hides its action through the hook, an older screen stops drawing
        its button. Only a finger, which never draws a pre-bar X legend, still offers there (an accepted follow-up:
        touch cannot tell an undrawn button from a hidden one) */
        if (bar) ui_widget_port_bar_hide(&screen, _gamepad_analog_button_x, TRUE); else x.visible = caption.visible = FALSE;
        assert(frame(&x) == (kind == PRE_BAR && touch));
        if (bar) ui_widget_port_bar_hide(&screen, _gamepad_analog_button_x, FALSE); else x.visible = caption.visible = TRUE;
        assert(frame(&x) == (kind != BAR_GLOBAL));
        /* a locked item, the bar's way: a select-scope action with nothing to act on offers nowhere */
        focus_locked = TRUE;
        assert(frame(&x) == (kind == PRE_BAR || kind == LOBBY));
    }
    /* a caption whose text comes from a string list and was never drawn (touch suppresses a bar's caption) still
    labels the popup, before the button or after it in the row; with no text at all there is nothing to offer */
    for (int before = 0; before < 2; before++) {
        struct widget_instance row = { NULL, SCREEN, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE, NONE,
            0, TRUE, TRUE, { { NULL } } };
        struct widget_instance screen = { NULL, SCREEN, NULL, NULL, TRUE, _ui_widget_type_container, 0, &row, NONE,
            NONE, 0, FALSE, FALSE, { { NULL } } };
        struct widget_instance x = { &screen, BAR_SELECT, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE,
            _gamepad_analog_button_x, FALSE, FALSE, FALSE, { { NULL } } };
        struct widget_instance caption = { &screen, CAPTION + BAR_SELECT, NULL, NULL, TRUE, _ui_widget_type_text_box, 0,
            NULL, NONE, NONE, 0, FALSE, FALSE, { { NULL } }, 0, 0, delete_text };
        row.parent = &screen;
        if (before) { screen.child = &caption; caption.next = &x; x.next = NULL; }
        else { screen.child = &x; x.next = &caption; caption.next = NULL; }
        focus_locked = FALSE;
        for (touch = 0; touch < 2; touch++) {
            caption.parameters.text_box.text = NULL;
            assert(frame(&x));
            assert(!strcmp(ui_touch_x_caption, "DELETE") && ui_popup_x_destructive);
        }
        caption.parameters.text_box.text = NULL; caption.string_list_text = NULL;
        ui_touch_x_seen = FALSE;
        assert(ui_secondary_action_offered(&x) && !ui_legend_button_caption(&x, ui_widget_definition_get(BAR_SELECT)));
    }
    /* every answer the decision gives was exercised */
    assert(states_seen[_ui_legend_action_none] && states_seen[_ui_legend_action_by_input] &&
        states_seen[_ui_legend_action_drawn]);
    /* a legend button that is not X is never the secondary action */
    { struct widget_instance y = { NULL, SCREEN, NULL, NULL, TRUE, _ui_widget_type_container, 0, NULL, NONE,
        _gamepad_analog_button_y, 0, FALSE, FALSE, { { NULL } } };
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


# The X events in the menus' data that are not a bar action, each with why the popup's rule holds for it. A bar action
# has a scope, and the bar's legend and the popup read it through the one decision; anything else must be listed.
X_EVENTS_OUTSIDE_THE_BAR = {
    "xbox/main_menu/multiplayer_type_select/lobby/lobby_screen":
        "the lobby's SWITCH TEAM for the screen; its legend is the hand-placed lobby_button_team, drawn on every input",
    "xbox/main_menu/multiplayer_type_select/lobby/lobby_button_team":
        "the lobby's hand-placed SWITCH TEAM legend, drawn on every input (ui_legend_action_state's lobby_button_ rule)",
    "xbox/main_menu/multiplayer_type_select/server_settings/server_settings_screen":
        "copying the invite is a screen-wide action with its own legend button, not an item's secondary action",
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/button_refresh_create_inter":
        "the legacy PC join table, retired under the DIRECT LINK decision and being deleted",
}


def x_events(root):
    """Every X event in the menus' data: (file, owner name, scope or None for a raw handler)."""
    found = []
    for path in sorted(root.glob("*.xml")):
        def walk(element, owner):
            for child in element:
                if child.tag == "action" and child.get("slot") == "x":
                    found.append((path.name, owner, child.get("scope")))
                elif child.tag == "on" and child.get("event") == "x":
                    found.append((path.name, owner, None))
                walk(child, child.get("name") or owner)
        walk(ElementTree.parse(path).getroot(), None)
    return found


def test_every_x_event_is_a_scoped_bar_action_or_a_listed_exception():
    events = x_events(XBOX_MENUS)
    assert events, "no X events found: did the menus' data move?"
    for file, owner, scope in events:
        if scope is not None:
            assert scope in ("select", "global"), (file, owner, scope)
    raw = {owner for _, owner, scope in events if scope is None}
    # exact: a new X handler outside the bar fails here, and so does an exception whose screen is gone
    assert raw == set(X_EVENTS_OUTSIDE_THE_BAR), (sorted(raw - set(X_EVENTS_OUTSIDE_THE_BAR)),
                                                 sorted(set(X_EVENTS_OUTSIDE_THE_BAR) - raw))
    assert any(scope == "select" for _, _, scope in events)
