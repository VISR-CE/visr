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
    "_ui_mouse_target_strip_arrow",  # steps the tile strip; not an item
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


def _statement_block(body: str, pattern: str, what: str) -> str:
    """The first `if (...) { ... }` in the body whose head matches the pattern, through its closing brace."""
    match = re.search(pattern, body)
    assert match, f"{what} was not found in ui_widgets_process_mouse"
    later = re.search(pattern, body[match.end():])
    text = body[match.start():match.end() + later.start()] if later else body[match.start():]
    return source.block_in(text, match.group(0), what)


def test_no_click_is_dispatched_after_a_long_press():
    """Frame by frame, as the platform reports a touch: the press, the frames it is held, then the lift, which is
    the frame the click arrives in (the host counts a tap on lift). The real click-pending, release and dispatch
    statements of ui_widgets_process_mouse run in their order; a press held past the threshold on an item without a
    secondary action dispatches nothing, and a shorter one dispatches exactly one tap."""
    if not cc.available():
        raise SkipTest("no C compiler")
    body = source.mask(source.body(UI_WIDGET, "ui_widgets_process_mouse"), strings=False)
    pending = _statement_block(body, r"if\s*\(\s*pointer\.left_clicks\s*\)", "the click-pending block")
    release = _statement_block(body, r"if\s*\(\s*ui_hold_active\s*&&\s*!pointer\.down\s*&&", "the release block")
    dispatch = re.findall(r"if\s*\((\s*!ui_mouse_press_count\s*&&\s*ui_mouse_click_pending\s*)\)", body)
    assert len(dispatch) == 1, dispatch
    # the order the frame runs them in
    assert body.index(pending) < body.index(release) < body.index(dispatch[0])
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
struct pointer_state { boolean down; float radius; int left_clicks; float click_x, click_y; };
static boolean ui_mouse_click_pending, ui_hold_active, ui_hold_grows;
static float ui_mouse_click_x, ui_mouse_click_y;
static unsigned long ui_hold_start_ms, ui_hold_down_ms;
static int ui_mouse_press_count, dispatched;

/* one frame; the hold branch keeps the held time as the code does (its statements are pinned by
   test_one_decision_drives_the_menu_and_the_release), on an item without a secondary action */
static void frame(struct pointer_state pointer, unsigned long now) {
    __PENDING__
    if (pointer.down && pointer.radius > 0) {
        if (!ui_hold_active) {
            ui_hold_active = TRUE;
            ui_hold_grows = FALSE;
            ui_hold_start_ms = now; ui_hold_down_ms = 0;
        } else {
            unsigned long elapsed = now - ui_hold_start_ms;
            ui_hold_down_ms = elapsed;
            assert(ui_hold_outcome(TRUE, ui_hold_grows, elapsed) != _ui_hold_open_menu);
        }
    } else {
        __RELEASE__
        ui_hold_active = FALSE;
        ui_hold_grows = FALSE;
    }
    if (__DISPATCH__) {
        ui_mouse_click_pending = FALSE;
        dispatched++;
    }
}

int main(void) {
    static unsigned long const held[] = { 0, 16, 100, 149, 300, UI_HOLD_OPEN_MS - 1, UI_HOLD_OPEN_MS,
        UI_HOLD_OPEN_MS + 1, 2000, 60000 };
    for (unsigned i = 0; i < sizeof(held) / sizeof(held[0]); i++) {
        struct pointer_state down = { TRUE, 22.0f, 0, 0, 0 }, lift = { FALSE, 22.0f, 1, 10, 10 };
        dispatched = 0;
        ui_mouse_click_pending = ui_hold_active = ui_hold_grows = FALSE;
        unsigned long t = 1000;
        frame(down, t);
        for (unsigned long step = 0; step < held[i]; step += 16)
            frame(down, t + step);
        frame(down, t + held[i]);
        frame(lift, t + held[i] + 8);
        /* a few idle frames after the lift: nothing arrives late */
        struct pointer_state idle = { FALSE, 22.0f, 0, 0, 0 };
        frame(idle, t + held[i] + 24);
        frame(idle, t + held[i] + 40);
        assert(dispatched == (held[i] < UI_HOLD_OPEN_MS ? 1 : 0));
    }
    return 0;
}
'''
    program = (harness.replace("__PIECES__", "\n".join(pieces)).replace("__PENDING__", pending)
        .replace("__RELEASE__", release).replace("__DISPATCH__", dispatch[0]))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        cc.build([probe], output=binary, relaxed=["unused-function"], options=["-O1"])
        subprocess.run([str(binary)], check=True)


def test_the_menu_acts_on_the_item_it_names():
    """The bug class: a hold and its action read two positions. A held finger slides within the host's slop, which is
    enough to cross onto the next row; the menu then named the pressed item while DELETE went to the one the finger had
    reached. The real hold branch of ui_widgets_process_mouse runs frame by frame over two rows: whatever way the
    finger slides, the item with the focus is the one the menu opens for, and a new press starts from its own place."""
    if not cc.available():
        raise SkipTest("no C compiler")
    body = source.mask(source.body(UI_WIDGET, "ui_widgets_process_mouse"), strings=False)
    hold = source.block_in(body, "else if (pointer.down && pointer.radius > 0 && ui_mouse_menu_drawn)", "the hold branch")
    hold = hold[hold.index("{"):]
    pieces = [
        source.macro(UI_WIDGET, "UI_HOLD_OPEN_MS"),
        source.macro(UI_WIDGET, "UI_HOLD_GROW_START_MS"),
        # the held item's state, where the finger went down, and the hold's outcomes
        source.span(UI_WIDGET, "UI_HOLD_SHRINK_MS", "ui_hold_outcome"),
    ]
    harness = r'''
#include <assert.h>
#include <stddef.h>
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
typedef struct { short y0, x0, y1, x1; } rectangle2d;
struct widget_instance { int row; };
enum { _ui_mouse_target_item, _ui_mouse_target_value, _ui_mouse_target_list_slot };
struct ui_mouse_target { int kind; rectangle2d bounds; struct widget_instance *widget; };
static boolean ui_hold_active, ui_hold_light_done, ui_hold_focused, ui_hold_grows, ui_hold_shrinking;
static long ui_hold_focus_frames;
static unsigned long ui_hold_shrink_ms;
static real ui_hold_shrink_from;
static rectangle2d ui_popup_anchor;
static boolean ui_popup_anchor_is_item, ui_popup_prev_down;
static short ui_popup_highlight;
static struct widget_instance *ui_popup_widget;
__PIECES__
struct pointer_state { boolean down; float radius; short x, y; };
static struct widget_instance rows[2] = { { 0 }, { 1 } }, *focused;
static struct ui_mouse_target targets[2];
static boolean ui_mouse_menu_drawn = TRUE, ui_mouse_hover_pending, ui_touch_x_seen = TRUE;
static unsigned long clock_ms;
static unsigned long system_milliseconds(void) { return clock_ms; }
static void halo_ui_pointer_feedback(int kind) { (void)kind; }
static struct ui_mouse_target *ui_mouse_target_at(short x, short y) { (void)x; return y < 36 ? targets : targets + 1; }
static void ui_mouse_give_focus(struct widget_instance *widget) { focused = widget; }
static boolean ui_mouse_focus_slot_target(struct ui_mouse_target *target, short x) {
    assert(x == 100);   /* a slot's side is picked by where the finger went down too */
    focused = target->widget;
    return TRUE;
}
static void frame(struct pointer_state pointer) {
    struct ui_mouse_target *target;
    if (pointer.down && pointer.radius > 0 && ui_mouse_menu_drawn)
    __HOLD__
}
/* a finger down on one row that slides to `to_y` at `slide_ms` and stays until the menu opens */
static void hold(short from_y, short to_y, unsigned long slide_ms) {
    unsigned long start = clock_ms += 1000;
    ui_popup_open = ui_hold_active = FALSE;
    ui_popup_widget = focused = NULL;
    for (; clock_ms <= start + UI_HOLD_OPEN_MS + 50 && !ui_popup_open; clock_ms += 16) {
        boolean slid = clock_ms - start >= slide_ms;
        frame((struct pointer_state){ TRUE, 8, slid ? 120 : 100, slid ? to_y : from_y });
    }
    assert(ui_popup_open && ui_popup_widget == &rows[from_y >= 36] && focused == ui_popup_widget);
}
int main(void) {
    static int const kinds[] = { _ui_mouse_target_item, _ui_mouse_target_value, _ui_mouse_target_list_slot };
    for (int kind = 0; kind < 3; kind++) {
        for (int i = 0; i < 2; i++) targets[i] = (struct ui_mouse_target){ kinds[kind], { 0 }, &rows[i] };
        for (unsigned long slide = 16; slide < UI_HOLD_OPEN_MS; slide += 16) {
            hold(30, 40, slide);
            hold(40, 30, slide);
        }
        hold(30, 30, UI_HOLD_OPEN_MS * 2);   /* a finger that never slides */
    }
    return 0;
}
'''
    program = harness.replace("__PIECES__", "\n".join(pieces)).replace("__HOLD__", hold)
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(program)
        cc.build([probe], output=binary, relaxed=["unused-function", "unused-variable", "unused-but-set-variable"],
            options=["-O1"])
        subprocess.run([str(binary)], check=True)
