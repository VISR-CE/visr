"""Executes the bar's touch visibility from source/interface/ui_widget.c for each scope and input.

Bug class: what a bar action shows on touch decided by its widget's name or caption. A declared bar action shows by
the scope the menus' data gives it (halo_menu_meta.h): on touch a select or back action is not drawn (a tap on the item
selects, the title's chevron goes back) and a screen-wide action is; with a controller every action is drawn. The
probe's widget names say nothing (reading one aborts), so a name-based answer fails.

Bug class: a legend that offers an action that cannot happen. The select action sends A to the focused widget, so
when the focus is in a list whose items take A and none of them is shown (a map kind with no maps left SELECT in
the legend), the action is not drawn on any input; a list of rows that take no A handler is not judged. The probe builds lists with shown, hidden and nested items and reads
nothing but each widget's handlers, its visibility and the focus chain. The glyph's draw decision
(ui_legend_glyph_drawn, which a controller's bar goes through) and the caption's agree in every state, so a bar
never shows an A button without SELECT; the draw itself is checked to ask it.
"""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc
from probekit import source as probekit_source

ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    """the whole definition that starts at the last occurrence of signature (the first may be a declaration)"""
    start = source.rindex(signature)
    start = source.rindex("\n", 0, start) + 1
    depth, index = 0, source.index("{", start)
    while True:
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        index += 1
        if depth == 0:
            return source[start:index]


def test_bar_actions_show_by_scope():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    meta = (ROOT / "port/linux/include/halo_menu_meta.h").read_text()
    pieces = [function(source, "static short ui_bar_slot_button(unsigned char slot)"),
              function(source, "static boolean ui_bar_select_target("),
              function(source, "static struct widget_instance *ui_bar_focused_list("),
              function(source, "static boolean ui_bar_select_empty("),
              function(source, "static boolean ui_widget_row_is_standard("),
              function(source, "static boolean ui_bar_has_value_row("),
              function(source, "static boolean ui_bar_focus_is_value_row("),
              function(source, "static boolean ui_bar_action_unavailable("),
              probekit_source.enumeration(ROOT / "source/interface/ui_widget.c", "_ui_legend_action_drawn"),
              function(source, "static short ui_legend_action_state("),
              function(source, "static boolean ui_legend_glyph_drawn("),
              function(source, "static boolean ui_legend_suppressed(struct widget_instance *widget)")]
    # the draw asks the decision (the glyph is drawn in the widget's render, nowhere else)
    probekit_source.assert_reaches(ROOT / "source/interface/ui_widget.c", "widget_instance_render_recursive",
                                   "ui_legend_glyph_drawn(", depth=0)
    if not cc.available():
        raise SkipTest("A C compiler is required for the bar scope probe")
    harness = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
enum { _gamepad_analog_button_a, _gamepad_analog_button_b, _gamepad_analog_button_x, _gamepad_analog_button_y };
__META__
enum { _ui_widget_type_container, _ui_widget_type_column_list, _ui_widget_type_spinner_list };
struct widget_instance { struct widget_instance *parent; long definition_tag_index; short local_player_index;
    struct widget_instance *child, *next, *focused_child; boolean visible; short type; boolean bar_hidden; };
struct ui_widget_event_handler_reference { short event_type; long flags; };
struct ui_widget_definition { struct { long count; void *address; } event_handlers; struct { long count; } child_widgets; };
/* a widget's handlers by its tag: 1 takes A, 2 takes only B (event type 1), 3 has an A handler that does nothing */
static struct ui_widget_event_handler_reference takes_a = { 0, 1 }, takes_b = { 1, 1 }, idle_a = { 0, 0 };
/* tag 4 is a declared (standard) spinner row, 5 a declared carousel (a spinner list that holds child widgets) */
static struct ui_widget_definition definitions[] = { { { 0, NULL }, { 0 } }, { { 1, &takes_a }, { 0 } },
    { { 1, &takes_b }, { 0 } }, { { 1, &idle_a }, { 0 } }, { { 0, NULL }, { 0 } }, { { 0, NULL }, { 2 } } };
static struct ui_widget_definition *ui_widget_definition_get(long tag_index)
{ return &definitions[tag_index >= 1 && tag_index <= 5 ? tag_index : 0]; }
/* the menus' declared rows: a widget whose tag is 4 or 5 is in the menus' own files, none is a tall row */
static int pc_menu_tag(long tag_index) { return tag_index == 4 || tag_index == 5; }
static int pc_menu_row_tall(long tag_index) { (void)tag_index; return 0; }
static short local_player_index_for_draw_string_and_hack_in_icons = 0;
static int touch;
static int controller_glyph_hidden(short owner, short button) { (void)owner; (void)button; return touch; }
/* a bar action's name says nothing: reading it is the bug */
static char const *tag_get_name(long tag_index) { (void)tag_index; abort(); }
/* (a bar action's button is its slot's; the first loop's lone action has none, as before) */
static short key_button = NONE;
static short ui_mouse_key_button(struct widget_instance *widget) { (void)widget; return key_button; }
static struct widget_instance *ui_legend_save_caption(struct widget_instance *widget) { (void)widget; abort(); }
/* fake: the chip rows' answer (menu_functions.c), whether the focus ends on a tab already selected in its group */
static boolean selected_tab;
static boolean ui_widget_port_focus_is_selected_tab(struct widget_instance *widget) { (void)widget; return selected_tab; }
static struct halo_menu_meta record;
struct halo_menu_meta const *pc_menu_meta(long tag_index) { (void)tag_index; return &record; }
__PIECES__
int main(void) {
    struct widget_instance action = { NULL, 7, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    /* a screen whose list has a row that takes A (shown or hidden), a row that takes only B, a row whose A does
    nothing, and a strip of items one level down; the bar's action is the screen's child too */
    struct widget_instance screen = { NULL, 0, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance list = { &screen, 0, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_column_list };
    struct widget_instance row = { &list, 1, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance other = { &list, 2, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance idle = { &list, 3, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance strip = { &list, 0, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance tile = { &strip, 1, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    struct widget_instance bar = { &screen, 7, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
    static unsigned char const slots[] = { HALO_MENU_SLOT_X, HALO_MENU_SLOT_Y, HALO_MENU_SLOT_B, HALO_MENU_SLOT_A };
    static unsigned char const scopes[] = { HALO_MENU_SCOPE_GLOBAL, HALO_MENU_SCOPE_SELECT, HALO_MENU_SCOPE_BACK };
    record.role = HALO_MENU_ROLE_BAR_ACTION;
    for (touch = 0; touch < 2; touch++)
        for (int slot = 0; slot < 4; slot++)
            for (int scope = 0; scope < 3; scope++) {
                record.slot = slots[slot];
                record.scope = scopes[scope];
                assert(ui_bar_slot_button(record.slot) != NONE);
                assert(ui_legend_suppressed(&action) ==
                       (touch && scopes[scope] != HALO_MENU_SCOPE_GLOBAL));
            }
    /* the select action and the list the focus is in */
    touch = 0;
    record.slot = HALO_MENU_SLOT_A;
    screen.child = &list; list.next = &bar; screen.focused_child = &list;
    list.child = &other; other.next = &idle; idle.next = &row; row.next = &strip; strip.child = &tile;
    list.focused_child = &other;
    key_button = _gamepad_analog_button_a;
    for (int scope = 0; scope < 3; scope++) {
        boolean select = scopes[scope] == HALO_MENU_SCOPE_SELECT;
        record.scope = scopes[scope];
        /* the draw decision with a controller (touch is 0: nothing is hidden for the input): the glyph and the
        caption go together, in every state below */
#define BOTH_OR_NEITHER() assert(ui_legend_glyph_drawn(&bar) == !ui_legend_suppressed(&bar))
        row.visible = tile.visible = strip.visible = TRUE;
        assert(!ui_legend_suppressed(&bar));          /* a row and a tile take A */
        BOTH_OR_NEITHER();
        row.visible = FALSE;
        assert(!ui_legend_suppressed(&bar));          /* the tile, one level down, still does */
        BOTH_OR_NEITHER();
        tile.visible = FALSE;
        assert(ui_legend_suppressed(&bar) == select); /* only B and an idle A are left: nothing to select */
        BOTH_OR_NEITHER();
        tile.visible = TRUE; strip.visible = FALSE;
        assert(ui_legend_suppressed(&bar) == select); /* a shown item in a hidden strip is not shown */
        BOTH_OR_NEITHER();
        strip.visible = TRUE;
        assert(!ui_legend_suppressed(&bar));
        BOTH_OR_NEITHER();
        /* a list none of whose widgets takes A by a handler (settings rows) is not judged */
        tile.visible = FALSE; row.definition_tag_index = tile.definition_tag_index = 2;
        assert(!ui_legend_suppressed(&bar));
        BOTH_OR_NEITHER();
        row.definition_tag_index = tile.definition_tag_index = 1;
        /* a focus that is in no list is not judged */
        tile.visible = FALSE; screen.focused_child = NULL;
        assert(!ui_legend_suppressed(&bar));
        BOTH_OR_NEITHER();
        screen.focused_child = &list;
    }
    /* a focused value row (a spinner, no A handler) has nothing to select (S7); one that also takes A keeps the action */
    {
        struct widget_instance value = { &list, 2, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_container };
        struct widget_instance spin = { &value, 4, NONE, NULL, NULL, NULL, TRUE, _ui_widget_type_spinner_list };
        value.child = &spin; list.child = &value; list.focused_child = &value; row.next = NULL;
        record.scope = HALO_MENU_SCOPE_SELECT; row.visible = tile.visible = strip.visible = TRUE;
        assert(ui_legend_suppressed(&bar) && !ui_legend_glyph_drawn(&bar));
        record.scope = HALO_MENU_SCOPE_BACK;
        assert(!ui_legend_suppressed(&bar));
        record.scope = HALO_MENU_SCOPE_SELECT;
        spin.definition_tag_index = 5;                /* a carousel is not a value row */
        assert(!ui_legend_suppressed(&bar));
        spin.definition_tag_index = 0;                /* nor is a spinner the menus do not declare */
        assert(!ui_legend_suppressed(&bar));
        spin.definition_tag_index = 4;
        value.definition_tag_index = 1;               /* the row also takes A: it opens something */
        assert(!ui_legend_suppressed(&bar));
        list.child = &other; list.focused_child = &other; row.next = &strip;
    }
    /* and the glyph of the select action over a list with nothing to select is not drawn with a controller */
    record.scope = HALO_MENU_SCOPE_SELECT; row.visible = tile.visible = FALSE;
    assert(!ui_legend_glyph_drawn(&bar) && ui_legend_suppressed(&bar));
    row.visible = TRUE;
    assert(ui_legend_glyph_drawn(&bar) && !ui_legend_suppressed(&bar));
    /* the focus on a chip row's tab already selected: its A does nothing, so the select action is left out; the
    other scopes are not */
    selected_tab = TRUE;
    assert(!ui_legend_glyph_drawn(&bar) && ui_legend_suppressed(&bar));
    record.scope = HALO_MENU_SCOPE_BACK;
    assert(ui_legend_glyph_drawn(&bar) && !ui_legend_suppressed(&bar));
    record.scope = HALO_MENU_SCOPE_SELECT;
    selected_tab = FALSE;
    /* (a widget that is no button has no glyph) */
    key_button = NONE;
    assert(!ui_legend_glyph_drawn(&bar));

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


def bar_actions_and_twins(path):
    """(slot, action, twin steps) for each bar action on a button that run or open, where a widget of the same file
    that is not the bar still has `<on event=BUTTON>` handlers: the item the action replaced. The twin's steps are
    its handlers in order, each as (run, open)."""
    from xml.etree import ElementTree as ET
    root = ET.parse(path).getroot()
    twins = {}
    for widget in root.iter("widget"):
        for slot in ("x", "y", "a", "b"):
            steps = [(on.get("run"), on.get("open")) for on in widget.findall("on") if on.get("event") == slot]
            if steps:
                twins.setdefault(slot, []).append(steps)
    found = []
    for action in root.iter("action"):
        if action.get("run") or action.get("open"):
            for steps in twins.get(action.get("slot"), []):
                found.append((action.get("slot"), action, steps))
    return found


# A bar action has one handler. Where the item it replaced did more than one thing (two handlers, or a run and a
# separate open), the action's handler must do all of it, and a behavior probe says it does: handler -> (test file,
# test function) that runs the real function against fakes and asks what the player is left looking at.
COMPLETE_CONVERSIONS = {
    "port browser create": ("test_browser_create.py", "test_create_with_a_profile_makes_the_server_and_opens_the_map"),
}


def unfinished_conversions(paths, complete=COMPLETE_CONVERSIONS):
    """The bar actions that replaced a multi-step item and have no probe saying they do every step."""
    import ast
    unfinished = []
    for path in paths:
        for slot, action, steps in bar_actions_and_twins(path):
            multi = len(steps) > 1 or any(run and open_ for run, open_ in steps)
            if not multi:
                continue
            probe = complete.get(action.get("run"))
            tests = {node.name for node in ast.parse((ROOT / "tools" / probe[0]).read_text()).body
                     if isinstance(node, ast.FunctionDef)} if probe else set()
            if not probe or probe[1] not in tests:
                unfinished.append((Path(path).name, slot, action.get("run") or action.get("open")))
    return unfinished


def test_a_bar_action_that_replaced_a_two_step_item_has_a_probe_for_every_step():
    """Bug class: a conversion that keeps fewer steps than the item it replaced. The Create Game item had two
    handlers on Y (`join controller to mp game`, then `mp type set mode` opening the map); its bar action `port
    browser create` ran the first and opened nothing, so CREATE's key and legend worked and the screen did not change.
    The twin lived in the PC-style table of `main_menu.multiplayer_type_select.join_game.xml`, retired with it; this
    finds every pair that remains in the menu files and requires a probe that runs the action's real handler."""
    paths = sorted((ROOT / "port/assets/menus").glob("*/*.xml"))
    assert unfinished_conversions(paths) == []
    assert COMPLETE_CONVERSIONS["port browser create"][1] in {
        node.name for node in __import__("ast").parse((ROOT / "tools/test_browser_create.py").read_text()).body
        if isinstance(node, __import__("ast").FunctionDef)}, "the CREATE probe was renamed or removed"


def test_a_conversion_without_its_probe_is_found(tmp_path):
    """Negative control: a bar action whose twin item had two handlers, with no probe registered, is reported; a
    stale registration (the named test does not exist) is reported too."""
    path = tmp_path / "screen.xml"
    path.write_text("""<screen><widget name="item"><on event="y" run="first step"/><on event="y" open="second"/></widget>
<bar><action slot="y" run="port browser create" text="CREATE"/></bar></screen>""")
    assert [row[1:] for row in unfinished_conversions([path], complete={})] == [("y", "port browser create")]
    stale = {"port browser create": ("test_browser_create.py", "a_test_that_was_renamed")}
    assert [row[1:] for row in unfinished_conversions([path], complete=stale)] == [("y", "port browser create")]
    assert unfinished_conversions([path]) == []


def test_every_bar_action_a_legend_draws_has_something_to_do():
    """Bug class: a legend that shows a key (a glyph for its slot) for an action that has no handler at all. Every
    declared action runs a function, opens a screen, or hands its button to the focused widget (`focus`); a global X
    or Y action has no focused widget to hand it to, so it must run or open. This finds an action with nothing
    behind it, not one that does too little (that is the class check above)."""
    from xml.etree import ElementTree as ET
    seen = 0
    for path in sorted((ROOT / "port/assets/menus").glob("*/*.xml")):
        for action in ET.parse(path).iter("action"):
            seen += 1
            handled = action.get("run") or action.get("open") or action.get("focus") == "true"
            assert handled, (path.name, action.get("slot"), action.get("text"))
            if action.get("slot") in ("x", "y"):
                assert action.get("run") or action.get("open"), (path.name, action.get("slot"), action.get("text"))
    assert seen > 20, "the menus' bar actions were not found"


def _xbox_value_row_survey(paths=None):
    """Classify every row of every column list in the Xbox menus: `value` (the row holds a childless `spinner`
    widget and no A handler, so the engine's declared-standard-row check calls it a value row) or `action` (a row
    that takes A). Returns (value_rows, action_rows, mixed_lists, lists_with_a_handler_above_value_rows)."""
    from xml.etree import ElementTree as ET
    value_rows = action_rows = mixed = leaks = 0
    for path in paths or sorted((ROOT / "port/assets/menus/xbox").glob("*.xml")):
        widgets = {w.get("name"): w for w in ET.parse(path).getroot().iter("widget")}

        def subtree(w):
            yield w
            for c in w.findall("child"):
                t = widgets.get(c.get("widget"))
                if t is not None:
                    yield from subtree(t)

        def takes_a(w):
            return any(on.get("event") == "a" for on in w.findall("on"))

        for column in widgets.values():
            if column.get("type") != "column_list":
                continue
            kinds = set()
            for c in column.findall("child"):
                row = widgets.get(c.get("widget"))
                if row is None:
                    continue
                parts = list(subtree(row))
                spinner = any(w.get("type") == "spinner" and not w.findall("child") for w in parts)
                if any(takes_a(w) for w in parts):
                    action_rows += 1
                    kinds.add("action")
                elif spinner:
                    value_rows += 1
                    kinds.add("value")
                    leaks += takes_a(column)
            mixed += kinds == {"value", "action"}
    return value_rows, action_rows, mixed, leaks


def test_every_value_row_in_a_column_list_has_no_a_caption():
    """Bug class: a bar's A caption offered while the focus is on a value row (S7). Walks every column list in the
    Xbox menus. A value row (a childless `spinner` with no A handler in its row) must not sit under a list that
    takes A for it, because the caption would then be true; a row that takes A keeps its caption. The engine side
    of the classification is checked by the probe in `test_value_row_focus_has_no_a_caption`."""
    value_rows, action_rows, mixed, leaks = _xbox_value_row_survey()
    assert value_rows >= 50, f"only {value_rows} value rows found: the walk reads the wrong attributes"
    assert action_rows, "no rows that take A found: the walk reads the wrong attributes"
    assert mixed >= 5, f"only {mixed} mixed lists found: the walk reads the wrong attributes"
    assert leaks == 0, f"{leaks} value rows sit under a list that handles A"


def test_value_row_survey_negative_control():
    """The survey must notice a value row hiding under an A handler, or the class test above cannot fail."""
    import tempfile
    xml = ('<menus><widget name="l" type="column_list"><on event="a" run="go" /><child widget="r" /></widget>'
           '<widget name="r"><child widget="s" /></widget><widget name="s" type="spinner" /></menus>')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "leak.xml"
        path.write_text(xml)
        assert _xbox_value_row_survey([path]) == (1, 0, 0, 1)
