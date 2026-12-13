"""A touch press held past the hold threshold never acts on the item when the finger lifts.

The bug class: a long press acting as a tap. The hold opened a context menu only on items with a secondary action;
on every other item the release fell through to the tap path and opened the item, so a press the player meant as a
hold did what a tap does. iOS treats a press that outlasts the long-press threshold as a long press, never a tap.
One decision, ui_hold_outcome, answers for every touch target the hold starts on (rows, value rows, cards, tiles,
and chips, which are rows of a chip-row container): while the finger is down it opens the menu only where there is
a secondary action, and on release a press shorter than the threshold is a tap and a longer one does nothing.
"""
from pathlib import Path
import re
import subprocess
import tempfile
from unittest import SkipTest
from probekit import cc
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
UI_WIDGET = ROOT / "source/interface/ui_widget.c"

# the targets a touch hold starts on, and the ones it never starts on (each with the reason)
HOLD_KINDS = {"_ui_mouse_target_item", "_ui_mouse_target_value", "_ui_mouse_target_list_slot"}
NO_HOLD_KINDS = {
    "_ui_mouse_target_carousel_peek",  # steps the carousel; not an item
    "_ui_mouse_target_button",  # legend pills and scroll arrows act on a tap only
    "_ui_mouse_target_action",  # drawn outside the widget tree (postgame QUIT, PICK GAME)
}


def _process_mouse() -> str:
    return source.mask(source.body(UI_WIDGET, "ui_widgets_process_mouse"))


def test_every_target_kind_is_classified():
    """Every pointer target kind either starts a hold or is named as one that never does, so a new kind of item
    (a new card, tile or chip) cannot skip the long-press rule unnoticed."""
    enumeration = source.mask(source.enumeration(UI_WIDGET, "_ui_mouse_target_item"))
    kinds = set(re.findall(r"\b(_ui_mouse_target_\w+)", enumeration))
    assert kinds == HOLD_KINDS | NO_HOLD_KINDS, kinds ^ (HOLD_KINDS | NO_HOLD_KINDS)
    body = _process_mouse()
    start = re.search(r"if\s*\(\s*!ui_hold_active\s*\)\s*\{(.*?)ui_hold_active\s*=\s*TRUE", body, re.S)
    assert start, "the hold start was not found"
    assert set(re.findall(r"\b(_ui_mouse_target_\w+)", start.group(1))) == HOLD_KINDS
    # chips are items: a chip row's children are classified as items, not a kind of their own
    assert "tabs_thru_children" in source.mask(source.body(UI_WIDGET, "ui_mouse_widget_is_item"))


def test_one_decision_drives_the_menu_and_the_release():
    """The menu opens only through ui_hold_outcome while the finger is down, and the release clears the tap
    (both the pending click and the click count) when ui_hold_outcome says the press was a long one."""
    body = _process_mouse()
    assert "UI_HOLD_OPEN_MS" not in body, "the threshold is read only by ui_hold_outcome"
    opens = re.findall(r"ui_hold_outcome\s*\(\s*TRUE\s*,\s*ui_hold_grows\s*,\s*elapsed\s*\)\s*==\s*_ui_hold_open_menu",
        body)
    assert len(opens) == 1
    assert len(re.findall(r"ui_popup_open\s*=\s*TRUE", body[body.index(opens[0]):])) >= 1
    assert re.search(r"ui_hold_outcome\s*\(\s*FALSE\s*,\s*ui_hold_grows\s*,\s*ui_hold_down_ms\s*\)\s*==\s*"
        r"_ui_hold_release_nothing\s*\)", body), "the release does not ask ui_hold_outcome"
    release = source.block_in(body, "_ui_hold_release_nothing", "ui_widgets_process_mouse")
    assert re.search(r"pointer\.left_clicks\s*=\s*0", release)
    assert re.search(r"ui_mouse_click_pending\s*=\s*FALSE", release)
    # the held time is kept while the finger is down, from the hold's start
    assert re.search(r"ui_hold_down_ms\s*=\s*elapsed\s*;", body)
    assert re.search(r"ui_hold_start_ms\s*=\s*now\s*;\s*ui_hold_down_ms\s*=\s*0\s*;", body)
    # the release check runs before the tap dispatch reads the pending click
    assert body.index(release) < body.rindex("ui_mouse_click_pending")


def test_hold_outcome_for_every_press():
    """Held past the threshold on an item without a secondary action: nothing while down, nothing on release.
    A short tap acts. An item with a secondary action opens its menu at the threshold."""
    if not cc.available():
        raise SkipTest("no C compiler")
    pieces = [
        source.macro(UI_WIDGET, "UI_HOLD_OPEN_MS"),
        source.enumeration(UI_WIDGET, "_ui_hold_waiting") + ";",
        source.function(UI_WIDGET, "ui_hold_outcome"),
    ]
    harness = r'''
#include <assert.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
__PIECES__
int main(void) {
    static unsigned long const times[] = { 0, 1, 149, 150, 300, UI_HOLD_OPEN_MS - 1, UI_HOLD_OPEN_MS,
        UI_HOLD_OPEN_MS + 1, 2000, 60000 };
    for (unsigned i = 0; i < sizeof(times) / sizeof(times[0]); i++) {
        unsigned long t = times[i];
        boolean long_press = t >= UI_HOLD_OPEN_MS;
        for (int secondary = 0; secondary < 2; secondary++) {
            short down = ui_hold_outcome(TRUE, secondary, t);
            short up = ui_hold_outcome(FALSE, secondary, t);
            /* while down: only an item with a secondary action, only past the threshold, opens a menu */
            assert(down == (secondary && long_press ? _ui_hold_open_menu : _ui_hold_waiting));
            /* on release: a short press is a tap on every item; a long one never acts, menu or not */
            assert(up == (long_press ? _ui_hold_release_nothing : _ui_hold_release_tap));
        }
    }
    return 0;
}
'''
    program = harness.replace("__PIECES__", "\n".join(pieces))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        cc.build([probe], output=binary, relaxed=["unused-function"], options=["-O1"])
        subprocess.run([str(binary)], check=True)
