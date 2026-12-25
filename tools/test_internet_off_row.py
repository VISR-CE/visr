"""The INTERNET row on the multiplayer screen when internet play is off (network.online false)."""
from pathlib import Path
import re

from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
MENU_FUNCTIONS = (ROOT / "port/linux/game/menu_functions.c").read_text()
DESCRIPTION = (ROOT / "source/interface/ui_widget_game_data_input_functions.c").read_text()
PATCHES = (ROOT / "port/assets/menus/xbox/patches.xml").read_text()


def test_off_state_has_its_own_panel_and_picture():
    assert "Internet play is off." in PATCHES and "Turn it on in Network Settings." in PATCHES
    assert "internet_off.png" in PATCHES
    assert "xbox/art/internet_off.png" in (ROOT / "port/assets/menus/menus.json").read_text()
    assert (ROOT / "port/assets/menus/xbox/art/internet_off.png").is_file()


def test_row_stays_focusable_but_cannot_be_activated():
    """The row declares its condition (tools/test_menu_row_conditions.py runs the code over it): no function names it."""
    row = re.search(r'<row [^>]*name="multiplayer_type_internet"[^>]*>', PATCHES).group(0)
    assert 'disabled_when="internet_off"' in row and 'alternate="multiplayer_type_internet_off"' in row
    disabled = probe_source.function_in(MENU_FUNCTIONS, "menu_row_disabled", "menu_functions.c")
    assert re.search(r'MENU_DISABLED_INTERNET_OFF\) && !config_boolean\("network.online"\)', disabled)
    assert "menu_row_disabled(widget)" in probe_source.function_in(MENU_FUNCTIONS, "multiplayer_host", "menu_functions.c")
    assert re.search(r'"mp type set mode".{0,400}menu_row_disabled', MENU_FUNCTIONS, re.S)
    # dimmed through the draw hook, never through `disabled` (which would drop focus)
    assert "menu_row_disabled(widget)" in probe_source.function_in(MENU_FUNCTIONS, "ui_widget_port_row_unavailable", "menu_functions.c")


def test_description_follows_the_online_setting_live():
    """The panel is asked for again on every update, through the one function that knows a disabled row's alternate."""
    update = probe_source.function_in(DESCRIPTION, "multiplayer_type_menu_update_extended_description",
                                      "ui_widget_game_data_input_functions.c")
    assert "ui_widget_port_list_index(list_widget)" in update
    ui_widget = (ROOT / "source/interface/ui_widget.c").read_text()
    assert "menu_row_disabled_description(" in probe_source.function_in(ui_widget, "ui_widget_port_row_description", "ui_widget.c")
    assert "ui_widget_port_row_description(" in probe_source.function_in(ui_widget, "ui_widget_port_list_index", "ui_widget.c")


def test_server_browser_no_longer_toasts_internet_off():
    assert "INTERNET PLAY IS OFF" not in MENU_FUNCTIONS
    assert "Internet play is off (Settings)" not in MENU_FUNCTIONS
