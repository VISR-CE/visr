"""Guard: the disc's ENLISTED PLAYERS pregame (`connected_pregame_screen`) is retired; every network game, system link
included, opens the generated lobby.

Bug class: a roster capped by its layout (one local machine panel and three remote ones, four players each: sixteen
players on four machines) silently hid every machine past the fourth in a larger system link game. The lobby scrolls
all 128 players and takes the players of one machine as rows."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAGS = ROOT / 'port/linux/game/menu_tags.c'
FUNCTIONS = ROOT / 'port/linux/game/menu_functions.c'


def pc_menus_screen():
    source = TAGS.read_text(encoding='utf-8')
    return source.split('char const *pc_menus_screen(', 1)[1].split('\n}\n', 1)[0]


def test_the_pregame_is_the_lobby_whatever_the_mode():
    body = pc_menus_screen()
    assert 'return lobby;' in body
    assert 'lan' not in body.lower().replace('lobby', '').replace('loaded', '').replace('tag_loaded', '')
    assert 'pc_menu_multiplayer_lan' not in TAGS.read_text(encoding='utf-8')
    assert 'pc_menu_multiplayer_lan' not in FUNCTIONS.read_text(encoding='utf-8')


def test_the_probe_checks_every_input_not_a_system_link_exception():
    probe = (ROOT / 'port/ios/tests/menu_patch_probe.c').read_text(encoding='utf-8')
    assert 'probe_lan' not in probe
    assert 'system link game\'s pregame stays the Xbox\'s' not in probe
