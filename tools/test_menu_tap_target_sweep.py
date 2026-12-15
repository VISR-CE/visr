"""The every-screen tap-target sweep. It needs pytest and the fill-reach probe, so it runs under ci_test, not as a bare
script the way `test_menu_tap_targets` does under `ios_test`."""

import re
import subprocess

import pytest
from probekit import source as probe_source

import menu_geometry as g
import test_menu_fill_reach as fill_reach
from test_menu_fill_reach import (
    DUO_INNER_LANDSCAPE, DUO_INNER_PORTRAIT, DUO_OUTER_LANDSCAPE, DUO_OUTER_LANDSCAPE_RIGHT, DUO_OUTER_PORTRAIT,
    IPAD, IPHONE_17_PRO)

from test_menu_tap_targets import ROOT, SCROLL_ARROWS, WIDGET, tappables  # noqa: F401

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

# Targets known to be under the floor, by name with list indexes dropped, and the devices they fail on. Each one is
# a tracked bug: the sweep fails when a new target joins this list and when a listed one is fixed, so the ledger
# stays exact. Do not add to it to make a change pass.
KNOWN_UNDERSIZED = {
    # 16x16-unit list scroll arrows: 13 pt on the Duo outer display, 28 pt on the iPad
    **{f"{screen}/{arrow}": "all" for arrow in SCROLL_ARROWS for screen in (
        "xbox/main_menu/multiplayer_type_select/server_settings/options_menu",
        "xbox/main_menu/multiplayer_type_select/mp_map_select/mp_map_select_list_2",
        "xbox/main_menu/multiplayer_type_select/lobby/player_profile_list",
        "xbox/settings/about/options_menu",
        "xbox/settings/about/notices/options_menu",
        "xbox/settings/controls_setup/options_menu",
        "xbox/settings/gamepad_setup/options_menu",
        "xbox/main_menu/settings_select/multiplayer_setup/playlist_select/playlist_select_list")},
    # 22-28-unit-tall rows, value fields and OK/BACK/CANCEL buttons: iPads have no vertical finger reach, so these
    # are 34-43 pt there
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
    "xbox/main_menu/multiplayer_type_select/mp_map_select/mp_map_select_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/respawn_options_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/teams_hud_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/vehicle_types_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/multiplayer_type_select/weapons_edit/button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/new_select/list_item": ('ipad mini',),
    "xbox/main_menu/quit_select/quit_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/ctf_edit/ctf_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/koth_edit/koth_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/oddball_edit/oddball_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/race_edit/race_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/playlist_edit/slayer_edit/slayer_button_ok": ('ipad', 'ipad mini'),
    "xbox/main_menu/settings_select/multiplayer_setup/vehicle_options_edit/vehicle_button_ok": ('ipad', 'ipad mini'),
}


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
