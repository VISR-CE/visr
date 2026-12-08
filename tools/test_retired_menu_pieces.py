"""Menu screens the cleanup retired stay retired: no layout is declared for their ids and the game cannot reach
their disc widgets from the main menu (`retired_menu_pieces.RETIRED` is the one table; add an entry there).

Bug class: a retired screen lingers (a layout entry, a capture row, a disc row that still opens it) until someone
treats it as live. Reachability is the disc contract's own walk of the map's handlers and our patches."""
import pytest

import disc_contract
import retired_menu_pieces
import xbox_menus


def declared_ids():
    # layouts are keyed by capture id (native) or widget path (generated); both name a screen
    names = set(xbox_menus.NATIVE_SCREEN_LAYOUTS) | set(xbox_menus.SCREEN_LAYOUTS)
    return names | {name.rsplit('/', 1)[-1] for name in names}


def test_no_layout_is_declared_for_a_retired_id():
    assert declared_ids().isdisjoint(retired_menu_pieces.RETIRED), sorted(
        declared_ids() & set(retired_menu_pieces.RETIRED))


def test_the_game_cannot_reach_a_retired_disc_widget():
    shown = disc_contract.shown_screens()
    reachable = {widget for widget in retired_menu_pieces.widgets() if widget in shown}
    assert reachable == set(), sorted(reachable)


def test_the_table_names_real_widgets():
    """A typo in the table would make the reachability test pass for the wrong reason."""
    import ui_map_tags

    layout = ui_map_tags.load_layout()
    assert sorted(widget for widget in retired_menu_pieces.widgets() if widget not in layout) == []


def test_the_reachability_check_fails_when_a_retired_screen_is_reachable():
    """Negative control: with the patch that removes the GAME DEMOS row dropped, the demo screen is reachable."""
    import xml.etree.ElementTree as ET

    demo = retired_menu_pieces.RETIRED['xdemo_wait'][0]
    root = ET.parse(disc_contract.XBOX / 'patches.xml').getroot()
    import ui_map_tags
    layout, ours = ui_map_tags.load_layout(), disc_contract.xbox_widgets()
    redirects = {source.replace('/', '\\'): target.replace('/', '\\')
                 for source, target in xbox_menus.SCREEN_ALWAYS + xbox_menus.SCREEN_REPLACED}
    named = disc_contract.screens_named_in_the_game()
    assert demo not in disc_contract.reachable_screens(layout, root, ours, redirects, named)
    for patch in root.iter('patch'):
        for op in list(patch):
            if op.tag == 'remove' and op.get('child', '').endswith('main_menu_item_game_demos'):
                patch.remove(op)
    assert demo in disc_contract.reachable_screens(layout, root, ours, redirects, named)


def test_teams_and_hud_holds_the_indicator_settings_that_replaced_indicator_options():
    from pathlib import Path

    teams_hud = (Path(__file__).resolve().parents[1] / 'port/assets/menus/xbox'
                 / 'main_menu.multiplayer_type_select.teams_hud_edit.xml').read_text()
    for key in ('radar display', 'players_on_radar', 'friends_on_screen'):
        assert f'op_indicator_options_{key}' in teams_hud, key
