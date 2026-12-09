"""Execute the production menu pointer's target search with a finger's reach."""

import re
from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest
from xml.etree import ElementTree as ET

import pytest
from probekit import cc, source as probe_source

import menu_geometry as g
import test_menu_fill_reach as fill_reach
from test_menu_fill_reach import (
    DUO_INNER_LANDSCAPE, DUO_INNER_PORTRAIT, DUO_OUTER_LANDSCAPE, DUO_OUTER_LANDSCAPE_RIGHT, DUO_OUTER_PORTRAIT,
    IPAD, IPHONE_17_PRO)

ROOT = Path(__file__).resolve().parents[1]
WIDGET = "source/interface/ui_widget.c"


def test_target_search_reach():
    search = probe_source.span(WIDGET, "ui_mouse_distance_squared", "ui_mouse_target_at")
    if not cc.available():
        raise SkipTest("A C compiler is required for the menu target probe")
    harness = r'''
#include <assert.h>
#include <stddef.h>
typedef short boolean;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
struct widget_instance;
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind; short button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 96
static struct ui_mouse_target ui_mouse_targets[UI_MOUSE_MAXIMUM_TARGETS];
static long ui_mouse_target_count = 0;
static short ui_mouse_radius = 0;
static boolean ui_pointer_is_finger(void) { return ui_mouse_radius > 0; }
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ABS(a) ((a) < 0 ? -(a) : (a))
enum { _ui_mouse_target_item, _ui_mouse_target_value, _ui_mouse_target_list_slot, _ui_mouse_target_button,
       _ui_mouse_target_action };
static long ui_redraw_touch_target_units(void) { return 0; }
__SEARCH__
static void add(short x0, short y0, short x1, short y1) {
    ui_mouse_targets[ui_mouse_target_count].bounds = (rectangle2d){ x0, y0, x1, y1 };
    ui_mouse_target_count++;
}
int main(void) {
    /* two rows 20 units tall with a 10 unit gap, and a button drawn over the first row's right end */
    add(100, 100, 300, 120);
    add(100, 130, 300, 150);
    add(250, 100, 300, 120);
    assert(ui_mouse_target_at(150, 110) == &ui_mouse_targets[0]);
    /* containment: the target drawn last wins */
    assert(ui_mouse_target_at(260, 110) == &ui_mouse_targets[2]);
    /* a mouse (no reach) finds nothing in the gap or outside */
    assert(!ui_mouse_target_at(150, 125));
    assert(!ui_mouse_target_at(90, 110));
    /* a finger's reach: the nearest target within it, none beyond */
    ui_mouse_radius = 12;
    assert(ui_mouse_target_at(150, 123) == &ui_mouse_targets[0]);   /* 4 below the first row, 7 above the second */
    assert(ui_mouse_target_at(150, 127) == &ui_mouse_targets[1]);
    assert(ui_mouse_target_at(95, 110) == &ui_mouse_targets[0]);
    assert(!ui_mouse_target_at(60, 110));
    assert(!ui_mouse_target_at(150, 80));
    /* containment still beats a nearer edge of another target */
    assert(ui_mouse_target_at(150, 119) == &ui_mouse_targets[0]);
    /* the reach does not change what contains the point */
    assert(ui_mouse_target_at(260, 110) == &ui_mouse_targets[2]);
    ui_mouse_radius = 0;
    assert(!ui_mouse_target_at(150, 125));
    return 0;
}
'''.replace("__SEARCH__", search)
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(harness)
        cc.build([probe], output=binary, options=["-O1"])
        subprocess.run([str(binary)], check=True)


def test_click_waits_for_the_first_draw():
    process = probe_source.function(WIDGET, "ui_widgets_process_mouse")
    # a click before the menu has drawn has no targets and would be the "nothing to pick" A
    assert "!ui_mouse_menu_drawn" in process
    # forgotten whenever the pointer is gone, so the next menu draws first
    assert process.index("ui_mouse_menu_drawn = FALSE") < process.index("ui_mouse_radius = pointer.radius")
    # a screen with no menu widget (the scores after a game) has nothing to draw first
    assert "if (!ui_mouse_menu())\n\t\t\tui_mouse_menu_drawn = TRUE;" in process
    render = probe_source.function(WIDGET, "render_ui_widgets")
    noting = render.index("ui_mouse_noting_targets = widget->local_player_index == NONE")
    assert "ui_mouse_menu_drawn = TRUE" in render[noting:render.index("debug_show_path", noting)]


def test_scroll_arrows_are_targets():
    note = probe_source.function(WIDGET, "ui_mouse_note_target")
    # a list's scroll arrows (Xbox look: server browser, map lists) step the list when tapped
    assert 'strcmp(widget->name, "scroll_up_arrow")' in note and "_widget_event_dpad_up" in note
    assert 'strcmp(widget->name, "scroll_down_arrow")' in note and "_widget_event_dpad_down" in note


def test_carousel_peeks_are_targets():
    source = probe_source.read(WIDGET)
    # Peek targets follow the drawn card geometry and scroll without activating a card.
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "halo_ui_carousel_item_x")
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "_ui_mouse_target_carousel_peek")
    probe_source.assert_reaches(WIDGET, "ui_mouse_note_carousel_peeks", "target->button_index = direction;")
    assert "UI_MOUSE_CAROUSEL_ARROW_WIDTH" not in source
    note = probe_source.function(WIDGET, "ui_mouse_note_target")
    assert "ui_mouse_note_carousel_peeks(widget, offset)" in note
    assert "_ui_mouse_target_list_slot" in note


def test_touch_legend_labels_have_minimum_tap_bounds(tmp_path):
    program = (ROOT / "port/ios/tests/menu_legend_touch_probe.c").read_text()
    program = program.replace('#include "menu_geometry.h"',
                              (ROOT / "port/linux/include/menu_geometry.h").read_text())
    program = program.replace("/* SLOTS */", probe_source.span(WIDGET, "UI_TOUCH_LEGEND_SLOTS", "ui_touch_legend_slot_bounds"))
    program = program.replace("/* GEOMETRY */", probe_source.macro(WIDGET, "UI_LEGEND_CAPTION_GAP") + "\n" +
                              probe_source.function(WIDGET, "ui_legend_nearest_text") + "\n" +
                              probe_source.function(WIDGET, "ui_mouse_legend_bounds"))
    program = program.replace("/* SLICE */", probe_source.function(WIDGET, "ui_widget_draw_touch_legend_slice"))
    program = program.replace("/* DRAW */", probe_source.function(WIDGET, "ui_widget_draw_touch_legend"))
    program = program.replace("/* NOTE */", probe_source.function(WIDGET, "ui_mouse_note_target"))
    program = program.replace("/* SEARCH */", probe_source.span(WIDGET, "ui_mouse_distance_squared", "ui_mouse_target_at"))
    if not cc.available():
        raise SkipTest("A C compiler is required for the legend tap probe")
    probe, binary = tmp_path / "legend.c", tmp_path / "legend"
    probe.write_text(program)
    # Every UB check but shift-base: production ui_widget.c packs alpha as a signed 255 << 24; drop the exemption once
    # that shift is unsigned.
    cc.build([probe], output=binary, sanitize=True, options=["-fno-sanitize=shift-base"])
    subprocess.run([str(binary)], check=True)


# The every-screen tap-target sweep (architecture review M1): every generated Xbox-look screen, every touch device at
# its real scale and safe-area insets. Controller and keyboard/mouse aim with a precise pointer, so the 44 pt floor
# holds for touch only; the cutout band holds for every input, since the layout does not change with input.

# The smallest iPad window (iPad mini, 744 pt tall in landscape).
IPAD_MINI = "640x744:0,0,0,0"
# Phones take the vertical finger reach (ui_redraw_touch_target_units, HALO_HOST_PHONE_SCALE); iPads do not.
PHONES = {"duo outer": DUO_OUTER_LANDSCAPE, "duo outer right": DUO_OUTER_LANDSCAPE_RIGHT,
          "duo outer portrait": DUO_OUTER_PORTRAIT, "duo inner": DUO_INNER_LANDSCAPE,
          "duo inner portrait": DUO_INNER_PORTRAIT, "iphone 17 pro": IPHONE_17_PRO}
IPADS = {"ipad": IPAD, "ipad mini": IPAD_MINI}
SCROLL_ARROWS = ("scroll_up_arrow", "scroll_down_arrow")

# Targets known to be under the floor, by name with list indexes dropped, and the devices they fail on. Each one is
# a tracked bug: the sweep fails when a new target joins this list and when a listed one is fixed, so the ledger
# stays exact. Do not add to it to make a change pass.
KNOWN_UNDERSIZED = {
    # 16x16-unit list scroll arrows: 13 pt on the Duo outer display, 28 pt on the iPad
    **{f"{screen}/{arrow}": "all" for arrow in SCROLL_ARROWS for screen in (
        "xbox/main_menu/multiplayer_type_select/server_settings/options_menu",
        "xbox/main_menu/multiplayer_type_select/mp_map_select/mp_map_select_list_2",
        "xbox/main_menu/multiplayer_type_select/lobby/lobby_list",
        "xbox/main_menu/multiplayer_type_select/lobby/player_profile_list",
        "xbox/settings/about/options_menu",
        "xbox/settings/about/notices/options_menu",
        "xbox/settings/controls_setup/options_menu",
        "xbox/settings/gamepad_setup/options_menu",
        "xbox/main_menu/settings_select/multiplayer_setup/playlist_select/playlist_select_list")},
    # 22-28-unit-tall rows, value fields and OK/BACK/CANCEL buttons: iPads have no vertical finger reach, so these
    # are 34-43 pt there; the legacy PC join table (join_game_legacy, still reached from the browser) likewise
    "xbox/common_button_back": ('ipad', 'ipad mini'),
    "xbox/common_button_cancel": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/direct_ip/server_address_value_label": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/direct_ip/server_port_value_label": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/game_options_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game/button_clipboard": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game/code/button_ok": ('ipad mini',),
    "xbox/main_menu/multiplayer_type_select/join_game/code/op_code": ('ipad mini',),
    "xbox/main_menu/multiplayer_type_select/join_game/filters/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game/password/button_ok": ('ipad mini',),
    "xbox/main_menu/multiplayer_type_select/join_game/password/op_password": ('ipad mini',),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/join_game_button_join": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/join_game_button_update": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/scroll_down_button": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/scroll_up_button": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/server_item": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/sort_header_map": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/sort_header_ping": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/join_game_legacy/sort_header_server_name": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/lobby/preview_button_add": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/lobby/preview_button_back": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/lobby/preview_button_join": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/mp_map_select/mp_map_select_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/respawn_options_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/teams_hud_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/vehicle_types_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/weapons_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/new_select/list_item": ('ipad mini',),
    "xbox/main_menu/profile_manager/profile_manager_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/quit_select/quit_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/ctf_edit/ctf_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/koth_edit/koth_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/oddball_edit/oddball_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/race_edit/race_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/slayer_edit/slayer_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_select/playlist_button_delete": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_select/playlist_button_new": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/vehicle_options_edit/vehicle_button_ok": ('ipad', 'ipad mini'),
}


def tappables():
    """(name, width, height) of every widget a tap activates (an `a` handler) or that steps a list."""
    found = {}
    for path in sorted((ROOT / "port/assets/menus/xbox").glob("*.xml")):
        for widget in ET.parse(path).getroot().iter("widget"):
            name = widget.get("name", "")
            events = {on.get("event") for on in widget.findall("on")}
            if ("a" in events or name.rsplit("/", 1)[-1] in SCROLL_ARROWS) and widget.get("width"):
                found[name] = (int(widget.get("width")), int(widget.get("height")))
    assert len(found) > 100, "the sweep found the generated menus"
    return found


@pytest.fixture(scope="module")
def reach_probe(tmp_path_factory):
    """The fill-reach probe binary: lays a screen out at a window size and insets, and fails if a fill or edge control
    enters the safe area."""
    return fill_reach.probe.__wrapped__(tmp_path_factory)


def points_per_unit(probe, screen):
    result = subprocess.run([str(probe), screen], capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"{screen}: a fill or edge control enters the safe area\n{result.stdout}"
    zoom = float(result.stdout.split("zoom ")[1].split()[0])
    return float(screen.split(":")[0].split("x")[1]) * zoom / 480


def undersized(probe):
    targets = tappables()
    failures = {}
    for devices, vertical_reach in ((PHONES, True), (IPADS, False)):
        for device, screen in devices.items():
            scale = points_per_unit(probe, screen)
            for name, (width, height) in targets.items():
                if width * scale < g.MIN_TAP_POINTS or (not vertical_reach and height * scale < g.MIN_TAP_POINTS):
                    failures.setdefault(re.sub(r"_\d+$", "", name), set()).add(device)
    return failures


def test_every_touch_target_clears_the_floor_on_every_device(reach_probe):
    failures = undersized(reach_probe)
    known = {name: set(PHONES) | set(IPADS) if devices == "all" else set(devices)
             for name, devices in KNOWN_UNDERSIZED.items()}
    new = {name: sorted(devices - known.get(name, set())) for name, devices in failures.items()
           if devices - known.get(name, set())}
    fixed = sorted(name for name in known if name not in failures)
    assert not new, f"tap targets under {g.MIN_TAP_POINTS} pt: {new}"
    assert not fixed, f"fixed, so drop them from KNOWN_UNDERSIZED: {fixed}"


def test_finger_reach_is_wired_to_the_device_scale():
    """The sweep credits phones with the vertical reach and nothing else: pin each piece it leans on."""
    probe_source.assert_reaches(WIDGET, "ui_mouse_target_at", "ui_redraw_touch_target_units")
    probe_source.assert_reaches("port/linux/src/ui_redraw.c", "ui_redraw_touch_target_units",
                                "HALO_HOST_PHONE_SCALE")
    probe_source.assert_reaches(WIDGET, "ui_mouse_legend_bounds", "UI_TOUCH_LEGEND_MINIMUM_POINTS")
