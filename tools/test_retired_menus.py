"""Retired menu screens stay deleted.

Bug class: a replaced screen or control coming back. The map-kind chooser (a spinner row of SINGLEPLAYER,
MULTIPLAYER, CUSTOM SINGLEPLAYER and CUSTOM MULTIPLAYER, `list_item_0_map_kind`) and the PC New Game list it
headed (`solo_level_select_list`), and the PC co-op screens that opened that list, were replaced by the Map screen's chip row, yet the chooser kept reappearing:
a generator source snapshot (tools/menu_sources) still named it, so every regeneration wrote it again. These checks
read what ships (the generated menus, the string catalog), what the generator reads (its source rows) and what the
engine runs (its menu functions), so a returning name fails here whichever way it comes back."""
from pathlib import Path
import re
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'

# the names of the chooser and of the PC New Game list, never again in a menu file, the catalog or the engine
RETIRED_NAMES = ('list_item_0_map_kind', 'var_map_kinds', 'solo_level_select_list', 'solo_level_select_screen',
                 'MAP_KIND_CHOOSER', 'map_picker_chips',
                 # the PC co-op screens (player 2's profile, then the New Game list), which the Xbox look never showed
                 'player_2_profile', 'xbox/main_menu/multiplayer_type_select/coop/', 'CO-OP CAMPAIGN')
# the chooser's captions: the chip row says CAMPAIGN or MULTIPLAYER, ORIGINAL or CUSTOM
RETIRED_CAPTIONS = ('SINGLEPLAYER', 'CUSTOM SINGLEPLAYER', 'CUSTOM MULTIPLAYER')
# the engine functions that served the chooser and the PC New Game list
RETIRED_FUNCTIONS = ('mp map kind previous', 'mp map kind next', 'initialize sp level list solo',
                     'solo level set map', 'solo map list update', 'difficulty item select', 'port coop begin',
                     'port coop player 2')


def shipped_and_source_files():
    """the generated menus, the menus' manifest, the string catalog and the generator's source rows"""
    return [*sorted((MENUS / 'xbox').glob('*.xml')), MENUS / 'menus.json', ROOT / 'port/assets/strings/en.toml',
            *sorted((ROOT / 'tools/menu_sources').glob('*.xml'))]


def test_the_retired_names_appear_nowhere_the_menus_come_from():
    files = shipped_and_source_files()
    assert len(files) > 10, 'the menu files were found'
    found = [(path.relative_to(ROOT).as_posix(), name) for path in files for name in RETIRED_NAMES
             if name in path.read_text(encoding='utf-8')]
    assert not found, found


def test_no_strings_list_or_catalog_entry_holds_a_retired_caption():
    for path in sorted((MENUS / 'xbox').glob('*.xml')) + sorted((ROOT / 'tools/menu_sources').glob('*.xml')):
        for strings in ET.parse(path).getroot().iter('strings'):
            texts = {s.get('text') for s in strings.findall('string')}
            assert not texts & set(RETIRED_CAPTIONS), (path.name, strings.get('name'))
    catalog = (ROOT / 'port/assets/strings/en.toml').read_text(encoding='utf-8')
    for caption in RETIRED_CAPTIONS:
        assert not re.search(rf'=\s*"{re.escape(caption)}"\s*$', catalog, re.M), caption


def test_the_engine_does_not_run_the_retired_functions_or_ship_the_chooser_file():
    for path in (ROOT / 'port/linux/game/menu_functions.c', ROOT / 'port/linux/game/menu_tags.c'):
        text = path.read_text(encoding='utf-8')
        for name in (*RETIRED_FUNCTIONS, *RETIRED_NAMES):
            assert f'"{name}"' not in text and name not in text, (path.name, name)
    assert not (MENUS / 'xbox/main_menu.new_select.port.xml').exists()


def test_the_pc_import_does_not_write_the_new_game_list_again():
    """tools/ce_menus.py writes every PC widget the main menu reaches; the New Game list is reached, so it is listed
    as never written (port_settings.NOT_WRITTEN: ce_menus.py itself needs Pillow, which the CI suite does not have),
    and the Map screen's list leaves out the PC list's first row (where the chooser was)"""
    import port_settings

    prefix = 'ui\\shell\\main_menu\\solo_level_select\\'
    assert {prefix + 'solo_level_select_list', prefix + 'solo_level_select_screen'} <= port_settings.NOT_WRITTEN
    patch = port_settings.WIDGET_PATCHES['main_menu/multiplayer_type_select/mp_map_select/mp_map_select_list_2']
    assert patch.get('drop') == ['main_menu/new_select/list_item_0'] and 'swap' not in patch
    assert not any(isinstance(v, dict) and 'map_kind' in str(v.get('swap', {}))
                   for v in port_settings.WIDGET_PATCHES.values())
    # (nor does the port's generator write the PC co-op screens)
    generated = '\n'.join(line for lines in port_settings.multiplayer_files().values() for line in lines)
    assert 'player_2_profile' not in generated and 'solo_level_select_screen' not in generated


# the game's own map carousel (mp_map_select_list): every picker wrapper that held it opens the Map screen now
# (tools/test_map_entries.py), so the port code that once fed it Custom Edition maps is gone, and its handlers are the
# game's own again
CAROUSEL_HANDLERS = (('source/interface/ui_widget_event_handler_functions.c', 'multiplayer_level_list_initialize'),
                     ('source/interface/ui_widget_game_data_input_functions.c',
                      'mp_level_select_list_update_displayed_items'))
CAROUSEL_PORT_HOOKS = ('custom_edition_maps_level_display_index',)


def test_the_retired_map_carousel_carries_no_port_code():
    from probekit import source

    for path, function in CAROUSEL_HANDLERS:
        body = source.function(ROOT / path, function)
        assert 'port:' not in body and 'custom_edition' not in body, (path, function)
    for path in (*(ROOT / 'port/linux/game').glob('*.[ch]'), *(ROOT / 'source/interface').glob('*.[ch]')):
        text = path.read_text(encoding='utf-8', errors='replace')
        for hook in CAROUSEL_PORT_HOOKS:
            assert hook not in text, (path.name, hook)
