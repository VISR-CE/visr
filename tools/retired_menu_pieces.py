"""Menu screens that were retired, with the disc widgets each one was.

One entry per retired screen: its capture/layout id mapped to the disc widgets (tag paths) that must not be reachable
from the main menu any more. An id whose widgets are all still used by live screens maps to an empty tuple (only
the id is banned). Adding an entry is one line.

Read by `test_retired_menu_pieces.py` and, with `--repo`, by the capture table's `check_screens.py`."""
MM = 'ui\\shell\\main_menu\\'
SETUP = MM + 'settings_select\\multiplayer_setup\\'

RETIRED = {
    # The PC look's screens: the Xbox look has none (CAMPAIGN opens the profile pick, PROFILE the settings hub).
    'load_campaign': (),
    'profile_manager': (),
    # Its row was removed Nov 7; the capture is LOAD LEVEL.
    'custom_campaign': (),
    # The disc's GAME DEMOS row opened it; a patch removes the row.
    'xdemo_wait': (MM + 'xdemo\\xbox_demo_wait_screen',),
    # The disc's ENLISTED PLAYERS pregame: every network game opens the generated lobby (tools/test_retired_enlisted_players.py).
    'enlisted_players': (MM + 'multiplayer_type_select\\connected\\pregame\\connected_pregame_screen',),
    # TEAMS & HUD holds its three settings.
    'gt_indicator': (SETUP + 'indicator_options_edit\\indicator_options_screen',
                     SETUP + 'indicator_options_edit\\indicator_options_menu'),
    # ENLISTED PLAYERS (SELECT TEAMS): four machines of four players. Every network game opens the lobby, which scrolls
    # to 128; `menu_screen_always` maps the disc screen to it for every opener (the system link list's JOIN included).
    'conn_pregame': (MM + 'multiplayer_type_select\\connected\\pregame\\connected_pregame_screen',),
}


def widgets():
    """Every retired disc widget, as a tag path."""
    return {widget for found in RETIRED.values() for widget in found}


def list_leaves():
    """The last name of each retired option list (a widget ending in _menu), for the disc contract's never-shown set."""
    return {widget.rsplit('\\', 1)[-1] for widget in widgets() if widget.endswith('_menu')}


def folders():
    """The disc folder of each retired widget: everything in it (its header title included) is retired too."""
    return {widget.rsplit('\\', 1)[0] for widget in widgets()}
