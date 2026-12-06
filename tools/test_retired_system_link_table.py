"""Guard: the PC-style table behind Join Game (`join_game_legacy`) is retired and must not come back.

Bug class: a retired screen kept "for its named widgets and its error screen" outlived its use (the server browser
replaced it for the Internet, and Direct Link has no host to pick). SYSTEM LINK PLAY keeps the Xbox disc list, so the
disc list's own exemption in `DISC_LIST_EXEMPTIONS` stays; only the PC table's names, widgets, art and native code
are checked here."""

from pathlib import Path
import re
import xml.etree.ElementTree as ET

from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
SOURCE = ROOT / 'port/linux/game/menu_functions.c'
CODE_SCREEN = 'xbox/main_menu/multiplayer_type_select/join_game/code/code_screen'


def test_no_menu_file_names_the_legacy_table():
    for path in sorted(MENUS.rglob('*.xml')):
        assert 'join_game_legacy' not in path.read_text(encoding='utf-8'), path


def test_no_generator_native_code_or_string_names_the_legacy_table():
    for path in [*sorted((ROOT / 'tools').glob('*.py')), SOURCE, ROOT / 'port/linux/game/menu_tags.c',
                 ROOT / 'port/assets/strings/en.toml']:
        if path.name == Path(__file__).name:
            continue
        assert 'join_game_legacy' not in path.read_text(encoding='utf-8'), path


def test_the_tables_error_screen_and_art_are_gone():
    widgets = {w.get('name') for path in (MENUS / 'xbox').glob('*.xml') for w in ET.parse(path).iter('widget')}
    assert not {name for name in widgets if name.endswith(('/gamespy_error_fullscreen', '/error_legend'))}
    assert 'xbox/error/browser_error_panel' not in widgets
    for art in ('browser_row__0', 'browser_row__1', 'browser_status__0'):
        assert not list((MENUS / 'xbox/art').glob(art + '.*')), art


def test_direct_link_and_invites_open_the_code_screen():
    patches = ET.parse(MENUS / 'xbox/patches.xml')
    assert patches.find('.//row[@name="multiplayer_type_join_direct"]').get('open') == CODE_SCREEN
    source = SOURCE.read_text(encoding='utf-8')
    invite = probe_source.body('port/linux/game/menu_functions.c', 'invite_jump')
    assert 'CODE_NAME' in invite


def test_the_native_table_code_is_gone():
    source = SOURCE.read_text(encoding='utf-8')
    for dead in ('browser_games_read', 'browser_pick', 'browser_select', 'browser_dedicated_first',
                 'multiplayer.game_count', 'multiplayer.games', 'game_chosen', 'button_clipboard'):
        assert not re.search(r'(?<![A-Za-z_])' + re.escape(dead) + r'(?![A-Za-z_])', source), dead


def test_system_link_keeps_the_disc_list_and_its_exemption():
    source = (ROOT / 'tools/xbox_menus.py').read_text(encoding='utf-8')
    assert 'connected\\\\server_list\\\\server_list' in source.split('DISC_LIST_EXEMPTIONS = {', 1)[1].split('}', 1)[0]
    patches = ET.parse(MENUS / 'xbox/patches.xml')
    assert '4way_start2join_screen' in patches.find('.//replace[@name="multiplayer_type_join_lan"]').get('open')
