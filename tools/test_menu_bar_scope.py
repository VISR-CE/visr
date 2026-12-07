"""Executes the bar's touch visibility from source/interface/ui_widget.c for each scope and input.

Bug class: what a bar action shows on touch decided by its widget's name or caption. A declared bar action shows by
the scope the menus' data gives it (halo_menu_meta.h): on touch a select or back action is not drawn (a tap on the item
selects, the title's chevron goes back) and a screen-wide action is; with a controller every action is drawn. The
probe's widget names say nothing (reading one aborts), so a name-based answer fails.
"""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc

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
              function(source, "static boolean ui_touch_legend_suppressed(struct widget_instance *widget)")]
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
struct widget_instance { struct widget_instance *parent; long definition_tag_index; short local_player_index; };
static short local_player_index_for_draw_string_and_hack_in_icons = 0;
static int touch;
static int controller_glyph_hidden(short owner, short button) { (void)owner; (void)button; return touch; }
/* a bar action's name says nothing: reading it is the bug */
static char const *tag_get_name(long tag_index) { (void)tag_index; abort(); }
static short ui_mouse_key_button(struct widget_instance *widget) { (void)widget; return NONE; }
static struct widget_instance *ui_legend_save_caption(struct widget_instance *widget) { (void)widget; abort(); }
static struct halo_menu_meta record;
struct halo_menu_meta const *pc_menu_meta(long tag_index) { (void)tag_index; return &record; }
__PIECES__
int main(void) {
    struct widget_instance action = { NULL, 7, NONE };
    static unsigned char const slots[] = { HALO_MENU_SLOT_X, HALO_MENU_SLOT_Y, HALO_MENU_SLOT_B, HALO_MENU_SLOT_A };
    static unsigned char const scopes[] = { HALO_MENU_SCOPE_GLOBAL, HALO_MENU_SCOPE_SELECT, HALO_MENU_SCOPE_BACK };
    record.role = HALO_MENU_ROLE_BAR_ACTION;
    for (touch = 0; touch < 2; touch++)
        for (int slot = 0; slot < 4; slot++)
            for (int scope = 0; scope < 3; scope++) {
                record.slot = slots[slot];
                record.scope = scopes[scope];
                assert(ui_bar_slot_button(record.slot) != NONE);
                assert(ui_touch_legend_suppressed(&action) ==
                       (touch && scopes[scope] != HALO_MENU_SCOPE_GLOBAL));
            }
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
