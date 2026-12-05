"""Executes the bar's touch visibility from source/interface/ui_widget.c for each scope and input.

Bug class: what a bar action shows on touch decided by its widget's name or caption. A declared bar action shows by
the scope the menus' data gives it (halo_menu_meta.h): on touch a select or back action is not drawn (a tap on the item
selects, the title's chevron goes back) and a screen-wide action is; with a controller every action is drawn. The
probe's widget names say nothing (reading one aborts), so a name-based answer fails.

Bug class: a legend that offers an action that cannot happen. The select action sends A to the focused widget, so
when the focus is in a list whose items take A and none of them is shown (a map kind with no maps left SELECT in
the legend), the action is not drawn on any input; a list of rows that take no A handler is not judged. The probe builds lists with shown, hidden and nested items and reads
nothing but each widget's handlers, its visibility and the focus chain.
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
              function(source, "static boolean ui_bar_select_target("),
              function(source, "static boolean ui_bar_select_empty("),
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
enum { _ui_widget_type_container, _ui_widget_type_column_list };
struct widget_instance { struct widget_instance *parent; long definition_tag_index; short local_player_index;
    struct widget_instance *child, *next, *focused_child; boolean visible; short type; };
struct ui_widget_event_handler_reference { short event_type; long flags; };
struct ui_widget_definition { struct { long count; void *address; } event_handlers; };
/* a widget's handlers by its tag: 1 takes A, 2 takes only B (event type 1), 3 has an A handler that does nothing */
static struct ui_widget_event_handler_reference takes_a = { 0, 1 }, takes_b = { 1, 1 }, idle_a = { 0, 0 };
static struct ui_widget_definition definitions[] = { { { 0, NULL } }, { { 1, &takes_a } }, { { 1, &takes_b } },
    { { 1, &idle_a } } };
static struct ui_widget_definition *ui_widget_definition_get(long tag_index)
{ return &definitions[tag_index >= 1 && tag_index <= 3 ? tag_index : 0]; }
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
                assert(ui_touch_legend_suppressed(&action) ==
                       (touch && scopes[scope] != HALO_MENU_SCOPE_GLOBAL));
            }
    /* the select action and the list the focus is in */
    touch = 0;
    record.slot = HALO_MENU_SLOT_A;
    screen.child = &list; list.next = &bar; screen.focused_child = &list;
    list.child = &other; other.next = &idle; idle.next = &row; row.next = &strip; strip.child = &tile;
    list.focused_child = &other;
    for (int scope = 0; scope < 3; scope++) {
        boolean select = scopes[scope] == HALO_MENU_SCOPE_SELECT;
        record.scope = scopes[scope];
        row.visible = tile.visible = strip.visible = TRUE;
        assert(!ui_touch_legend_suppressed(&bar));          /* a row and a tile take A */
        row.visible = FALSE;
        assert(!ui_touch_legend_suppressed(&bar));          /* the tile, one level down, still does */
        tile.visible = FALSE;
        assert(ui_touch_legend_suppressed(&bar) == select); /* only B and an idle A are left: nothing to select */
        tile.visible = TRUE; strip.visible = FALSE;
        assert(ui_touch_legend_suppressed(&bar) == select); /* a shown item in a hidden strip is not shown */
        strip.visible = TRUE;
        assert(!ui_touch_legend_suppressed(&bar));
        /* a list none of whose widgets takes A by a handler (settings rows) is not judged */
        tile.visible = FALSE; row.definition_tag_index = tile.definition_tag_index = 2;
        assert(!ui_touch_legend_suppressed(&bar));
        row.definition_tag_index = tile.definition_tag_index = 1;
        /* a focus that is in no list is not judged */
        tile.visible = FALSE; screen.focused_child = NULL;
        assert(!ui_touch_legend_suppressed(&bar));
        screen.focused_child = &list;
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
