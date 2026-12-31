"""The touch BACK chevron is drawn only where back goes to another menu screen.

Bug class: a control drawn for "any screen with a B action", when the B action does not always go back through the
menus. Seen as: the chevron on the top of the pause menu (its B returns to the game in progress), on the title
screen (nothing to go back to) and on dialogs (they answer their own OK and CANCEL), each found one screen at a time
in the every-screen sweep, and kept off some of them by a match on the screen's name. The menus' data now says where a
screen's back goes when it is not another menu screen (`<back>`, `tools/menu_back.py`), the engine reads that one
fact (`ui_touch_screen_back_scope`), and the chevron and the edge swipe both need it.

Checked here: the scope's answer for every kind of back (compiled from `ui_widget.c`), that it does not look at a
name, that the chevron and the swipe use it, and that the data names every dialog (the layout kind K8), the title
and the top of each pause menu, and no ordinary screen.
"""
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from probekit import cc, source as probe_source

import menu_back
import xbox_menus

ROOT = Path(__file__).resolve().parents[1]
WIDGET = "source/interface/ui_widget.c"
MENUS = ROOT / "port/assets/menus"

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
typedef int boolean;
#include "halo_menu_meta.h"
struct widget_instance { int definition_tag_index; };
static struct halo_menu_meta meta_now;
struct halo_menu_meta const *pc_menu_meta(long tag_index) { (void)tag_index; return &meta_now; }
__RULE__
/* argument: the screen's back, as the enum's number */
int main(int argc, char **argv) {
    struct widget_instance widget = {0};
    (void)argc;
    meta_now.back = (unsigned char)atoi(argv[1]);
    printf("%d\n", ui_touch_screen_back_scope(&widget));
    return 0;
}
'''


@pytest.fixture(scope="module")
def scope(tmp_path_factory):
    if not cc.available():
        pytest.skip("A C compiler is required for the chevron scope probe")
    folder = tmp_path_factory.mktemp("back_chevron_scope")
    path, binary = folder / "scope.c", folder / "scope"
    path.write_text(HARNESS.replace("__RULE__", probe_source.function(WIDGET, "ui_touch_screen_back_scope")))
    cc.build([path], output=binary, std="c11", extra_warnings=True, relaxed=["unused-function"],
             options=["-idirafter", str(ROOT / "port/linux/include")], port_stubs=True)

    def run(back):
        return subprocess.check_output([str(binary), str(back)], text=True).strip() == "1"
    return run


def back_values():
    enum = probe_source.enumeration("port/linux/include/halo_menu_meta.h", "HALO_MENU_BACK_MENU")
    return {name: int(index) for index, name in enumerate(re.findall(r"HALO_MENU_BACK_(\w+)", enum))}


def test_a_screen_that_goes_back_to_a_menu_screen_has_the_chevron(scope):
    assert scope(back_values()["MENU"])


@pytest.mark.parametrize("where", ["GAME", "NONE"])
def test_a_screen_that_goes_back_to_the_game_or_nowhere_has_none(scope, where):
    """The top of the pause menu (B returns to the game), the title and the dialogs."""
    assert not scope(back_values()[where])


def test_the_scope_reads_data_and_not_names():
    body = probe_source.body(WIDGET, "ui_touch_screen_back_scope")
    assert "tag_get_name" not in body and "strstr" not in body and "strcmp" not in body


def test_the_old_name_matches_are_gone():
    body = probe_source.body(WIDGET, "ui_touch_screen_back_acts")
    assert "tag_get_name" not in body and "strstr" not in body


def test_the_chevron_the_swipe_and_the_render_use_the_scope():
    probe_source.assert_reaches(WIDGET, "ui_touch_back_chevron_draw", "ui_touch_back_scope")
    probe_source.assert_reaches(WIDGET, "ui_widgets_process_mouse", "ui_touch_back_scope")
    probe_source.assert_reaches(WIDGET, "render_ui_widgets", "ui_touch_screen_back_scope")


def declared_backs():
    root = ET.parse(MENUS / "xbox/backs.xml").getroot()
    return {back.get("screen"): back.get("to") for back in root.findall("back")}


def generated_screens():
    return {widget.get("name") for path in (MENUS / "xbox").glob("*.xml") for widget in
            ET.parse(path).getroot().iter("widget")}


def test_every_dialog_screen_has_no_back_and_no_ordinary_screen_does():
    """Dialogs are the layout kind K8; the data is the only thing the engine reads."""
    screens = generated_screens()
    dialogs = {name for name, spec in xbox_menus.SCREEN_LAYOUTS.items() if spec["kind"] == "K8" and name in screens}
    backs = declared_backs()
    ours = {name: where for name, where in backs.items() if "\\" not in name}
    assert dialogs, "no dialog screen found"
    assert ours == {name: "none" for name in dialogs}
    for name in ("xbox/main_menu/quit_select/quit_screen", "xbox/error/confirm_delete_profile_modal_fullscreen",
                 "xbox/error/confirm_delete_gametype_modal_fullscreen", "xbox/error/confirm_join_big_modal_fullscreen"):
        assert ours.get(name) == "none", name
    assert set(ours) <= screens


LAYOUT = ROOT / "tools/fixtures/disc_menu_layout.json"


def engine_pause_tops():
    """The pause screens the engine opens, from its own pause-open code: every tag path it names with a `pause_game` folder,
    written there, or in a `ui_pause_menu_...` function (one that another of them calls too) or a macro of the file that it uses."""
    body = probe_source.body(WIDGET, "ui_check_for_pause_game")
    followed = set()
    while new := set(re.findall(r"\b(ui_pause_menu_\w+)\s*\(", body)) - followed:
        followed |= new
        body += "".join(probe_source.body(WIDGET, name) for name in sorted(new))
    for name in set(re.findall(r"\b[A-Z][A-Z0-9_]+\b", body)):
        try:
            body += probe_source.macro(WIDGET, name)
        except LookupError:
            pass   # (not a macro of this file)
    names = {text.replace("\\\\", "\\") for text in re.findall(r'"(ui\\\\shell\\\\[a-z_]*game\\\\pause_game\\\\[a-z0-9_]+)"', body)}
    assert names, "the pause-open code names no pause screen (renamed or split?)"
    return names


def test_every_pause_top_the_engine_opens_is_declared_to_return_to_the_game():
    """The names come from the engine's pause-open code, not from this test or the generator's table: a pause screen the engine
    opens under another name (it did: the campaign's is `solo_game`, not `pause_game`) draws the chevron until it is declared."""
    backs = declared_backs()
    opened = engine_pause_tops()
    assert {name: backs.get(name) for name in opened} == {name: "game" for name in opened}
    assert {name for name, where in backs.items() if where == "game"} == opened, "a declared pause top the engine never opens"


def test_every_declared_screen_is_a_real_screen():
    """A `<back>` that names nothing fails nothing at run time, so the screen would keep its chevron: ours must be a generated widget;
    the disc's must be a tag of the disc's layout fixture, or a pause screen the engine opens (those are in the game maps, which the
    fixture does not hold), by the exact path."""
    layout = json.loads(LAYOUT.read_text())
    screens = generated_screens()
    opened = engine_pause_tops()
    for name in declared_backs():
        if "\\" in name:
            assert name in layout or name in opened, f"{name} is not a disc screen or a pause screen the engine opens"
        else:
            assert name in screens, f"{name} is not a generated screen"


def test_the_title_is_declared_and_every_value_is_valid():
    backs = declared_backs()
    assert backs["ui\\shell\\main_menu\\main_menu"] == "none"
    assert set(backs.values()) <= {"game", "none"}
    assert backs == {**{name: "none" for name in backs if "\\" not in name}, **menu_back.DISC,
                     **{name: "none" for name in menu_back.disc_dialogs()}}


def test_no_disc_dialog_gets_a_chevron():
    """Class: the disc's own dialogs (roots under ui\\shell\\error that no other tag embeds) are found from the layout
    fixture and declared by path, never by a match on their name."""
    dialogs = menu_back.disc_dialogs()
    layout = json.loads(LAYOUT.read_text())
    assert len(dialogs) >= 8 and set(dialogs) <= set(layout)
    backs = declared_backs()
    for name in dialogs:
        assert backs.get(name) == "none", f"{name} is a disc dialog with no declared back"


def test_disc_dialogs_ignore_names_and_embedding():
    layout = {
        "ui\\shell\\error\\a": {"handlers": [1], "children": []},
        "ui\\shell\\error\\b": {"handlers": [1], "children": [{"widget": "ui\\shell\\error\\c"}]},
        "ui\\shell\\error\\c": {"handlers": [1], "children": []},
        "ui\\shell\\error\\d": {"handlers": [], "children": []},
        "ui\\shell\\other\\dialog": {"handlers": [1], "children": []},
    }
    assert menu_back.disc_dialogs(layout) == ["ui\\shell\\error\\a", "ui\\shell\\error\\b"]


def test_every_lobby_kind_screen_gets_the_touch_chevron_in_its_b_slot():
    """K12 (game strip + roster panels): touch shows the BACK chevron in place of the bar's B pill (D8).

    The chevron needs the screen's back to go through the menus (nothing in `backs.xml`), a B or back handler, and the
    bar's B action scoped as back, so the pill it replaces (LEAVE in the lobby) is the one hidden on touch.
    """
    screens = generated_screens()
    widgets = {widget.get("name"): widget for path in (MENUS / "xbox").glob("*.xml") for widget in
               ET.parse(path).getroot().iter("widget")}
    lobby_kind = sorted(name for name, spec in xbox_menus.SCREEN_LAYOUTS.items()
                        if spec["kind"] == "K12" and name in screens)
    assert lobby_kind, "no lobby-kind screen found"
    backs = declared_backs()
    for name in lobby_kind:
        assert name not in backs, name
        screen = widgets[name]
        events = {on.get("event"): on for on in screen.findall("on")}
        for event in ("b", "back"):
            assert event in events and events[event].get("back") == "true", (name, event)
        bar = {action.get("slot"): action for action in screen.find("bar").findall("action")}
        assert bar["b"].get("scope") == "back", name
        assert bar["b"].get("run") == events["b"].get("run"), name
    lobby = widgets["xbox/main_menu/multiplayer_type_select/lobby/lobby_screen"]
    assert {a.get("slot"): a.get("text") for a in lobby.find("bar").findall("action")}["b"] == "LEAVE"
