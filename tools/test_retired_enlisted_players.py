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
    body = pc_menus_screen()
    probe_source.assert_reaches('port/linux/game/menu_tags.c', 'pc_menus_screen', 'lobby')
    assert not re.search(r'\blan\b|multiplayer_lan', body)
    for path in (TAGS, FUNCTIONS):
        assert not re.search(r'pc_menu_multiplayer_lan', path.read_text(encoding='utf-8')), path


def test_the_probe_checks_every_input_not_a_system_link_exception():
    probe = (ROOT / 'port/ios/tests/menu_patch_probe.c').read_text(encoding='utf-8')
    assert not re.search(r'probe_lan|system link game.s pregame stays', probe)
