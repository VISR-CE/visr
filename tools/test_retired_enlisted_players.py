"""Guard: the disc's ENLISTED PLAYERS pregame (`connected_pregame_screen`) is retired; every network game, system link
included, opens the generated lobby.

Bug class: a roster capped by its layout (one local machine panel and three remote ones, four players each: sixteen
players on four machines) silently hid every machine past the fourth in a larger system link game. The lobby scrolls
all 128 players and takes the players of one machine as rows."""

from pathlib import Path
import re

from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
TAGS = ROOT / 'port/linux/game/menu_tags.c'
FUNCTIONS = ROOT / 'port/linux/game/menu_functions.c'


def pc_menus_screen():
    return probe_source.body('port/linux/game/menu_tags.c', 'pc_menus_screen')


def test_the_pregame_is_the_lobby_whatever_the_mode():
    """one route decides it: the always-table (`menu_equivalence.h`), so `pc_menus_screen` names no screen"""
    body = pc_menus_screen()
    assert not re.search(r'pregame|lobby|\blan\b|multiplayer_lan', body)
    for path in (TAGS, FUNCTIONS):
        assert not re.search(r'pc_menu_multiplayer_lan', path.read_text(encoding='utf-8')), path


def test_the_probe_checks_every_input_not_a_system_link_exception():
    probe = (ROOT / 'port/ios/tests/menu_patch_probe.c').read_text(encoding='utf-8')
    assert not re.search(r'probe_lan|system link game.s pregame stays', probe)


def test_no_route_opens_the_disc_pregame():
    """The disc's system link list opens the pregame by its tag name (`ui_widget_event_handler_functions.c`, the JOIN
    row), without the `pc_menus_screen` call the port's own openers make, and a debug open takes the path as given. Both
    reach `pc_menu_screen_open`, whose always-table is the one place that sees every opener."""
    generator = (ROOT / 'tools/xbox_menus.py').read_text(encoding='utf-8')
    assert "connected/pregame/connected_pregame_screen', 'pc/xbox/' + MP + '/lobby/lobby_screen'" in generator
    header = (ROOT / 'port/linux/include/menu_equivalence.h').read_text(encoding='utf-8')
    assert re.search(r'connected\\\\pregame\\\\connected_pregame_screen".*lobby\\\\lobby_screen', header)
    assert 'conn_pregame' not in generator
    assert 'header_select_teams' not in (ROOT / 'tools/menu_titles.py').read_text(encoding='utf-8')
