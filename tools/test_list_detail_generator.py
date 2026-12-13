"""The generator's list-and-detail kind (`list_detail_layout`) and its FILTER screens (`filters_layout`) have every
screen as a caller that supplies content only: the kind's registries name the screens, and a kind the engine cannot run
yet is built without being shipped."""

import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import menu_geometry  # noqa: E402
import menu_text_metrics  # noqa: E402
import port_settings  # noqa: E402
import xbox_menus  # noqa: E402
from probekit import source as probe_source  # noqa: E402

XBOX = ROOT / 'port/assets/menus/xbox'
MP = 'xbox/' + xbox_menus.MP
STEM = 'main_menu.multiplayer_type_select.'


@lru_cache(maxsize=None)
def built():
    return xbox_menus.build()


def screen_file(kind):
    return STEM + menu_geometry.LIST_DETAIL_LISTS[kind][0] + '.xml'


def widgets_of(root):
    return {w.get('name'): w for w in root.iter('widget')}


def test_every_kind_is_built_and_only_a_pending_one_is_not_shipped():
    documents = built()
    for kind, (folder, _, _) in menu_geometry.LIST_DETAIL_LISTS.items():
        for filename in (screen_file(kind), f'{STEM}{folder}.filters.xml'):
            assert filename in documents, filename
            assert (XBOX / filename).is_file() == (kind not in menu_geometry.LIST_DETAIL_PENDING), filename
    assert xbox_menus.pending_files() <= documents.keys()


def test_each_kind_has_the_same_frame_from_its_registries():
    for kind, (folder, list_leaf, _) in menu_geometry.LIST_DETAIL_LISTS.items():
        widgets = widgets_of(built()[screen_file(kind)])
        base = f'{MP}/{folder}'
        rows = widgets[f'{base}/{list_leaf}']
        assert [c.get('widget') for c in rows.findall('child')] == [
            f'{base}/{leaf}' for leaf in menu_geometry.list_detail_row_names(kind)]
        assert rows.get('visible_rows') == str(menu_geometry.LIST_DETAIL_ROWS)
        assert (f'{base}/{list_leaf}' in menu_geometry.OWN_GEOMETRY_ROW_LISTS) == (kind in menu_geometry.LIST_DETAIL_SHIPPED)
        places = {}
        for parent in widgets.values():
            for c in parent.findall('child'):
                places[c.get('widget')] = (c.get('x'), c.get('y'))
        for leaf, _, _, x, width, _, _ in menu_geometry.chip_places(
                menu_geometry.LIST_DETAIL_LIST_X, menu_geometry.LIST_DETAIL_CHIP_GROUPS[kind],
                menu_geometry.LIST_DETAIL_CHIP_ACTIONS[kind], right=menu_geometry.LIST_DETAIL_CHIP_RIGHT):
            assert places[f'{base}/{leaf}'] == (str(x), str(menu_geometry.CHIP_ROW_Y)), leaf
            assert widgets[f'{base}/{leaf}'].get('width') == str(width), leaf
        screens = [w for w in widgets.values() if w.find('bar') is not None]
        assert len(screens) == 1
        if kind in menu_geometry.LIST_DETAIL_SHIPPED:
            assert xbox_menus.SCREEN_LAYOUTS[screens[0].get('name')]['kind'] == 'K6'


def test_a_bitmap_two_kinds_draw_is_defined_once():
    seen = {}
    for kind in menu_geometry.LIST_DETAIL_LISTS:
        for bitmap in built()[screen_file(kind)].findall('bitmap'):
            assert bitmap.get('name') not in seen, (bitmap.get('name'), kind, seen[bitmap.get('name')])
            seen[bitmap.get('name')] = kind


def test_every_filter_screen_is_one_layout_over_its_own_rows():
    assert xbox_menus.FILTER_SCREENS.keys() == menu_geometry.LIST_DETAIL_LISTS.keys()
    shapes = set()
    for kind, spec in xbox_menus.FILTER_SCREENS.items():
        page = xbox_menus.filter_page(kind)
        base = f'{MP}/{page}'
        widgets = widgets_of(built()[STEM + page.replace('/', '.') + '.xml'])
        screen, menu = widgets[f'{base}/filters_screen'], widgets[f'{base}/options_menu']
        assert [c.get('widget') for c in menu.findall('child')] == [f'{base}/op_{key}' for key, _ in spec['rows']]
        assert screen.find('data').get('input') == spec['update']
        actions = {a.get('slot'): a for a in screen.find('bar')}
        assert actions['x'].get('run') == spec['reset'] and actions['b'].get('scope') == 'back'
        assert f'{base}/{spec["status"]}' in widgets
        source = {key: (setting, values) for key, _, _, setting, values, _ in port_settings.FILTER_SCREENS[xbox_menus.MP + '/' + page]}
        for key, _ in spec['rows']:
            spinner = widgets[f'{base}/{key}_spinner']
            assert (spinner.get('setting'), spinner.get('values').split('|')) == (source[key][0], [str(v) for v in source[key][1]])
            assert len(spinner.get('strings').split('|')) == len(source[key][1]), key
            row = widgets[f'{base}/op_{key}']
            # (not the value's x: the browser's rows sit 3 units left of the standard place, moved there by the
            # centering pass to line up with the source's GAMES row, which the screen no longer shows)
            shapes.add((row.get('width'), row.get('height'), row.get('bitmap'), spinner.get('width'),
                        spinner.get('left'), tuple(c.get('y') for c in row.findall('child'))))
        assert [int(c.get('y')) - int(menu.find('child').get('y')) for c in menu.findall('child')] == [
            index * xbox_menus.COMFORTABLE_PITCH for index in range(len(spec['rows']))]
    assert len(shapes) == 1, 'every FILTER row, on every FILTER screen, is the one standard row'


def test_generator_source_matches_no_filter_screen_or_kind_by_its_folder():
    source = (ROOT / 'tools/xbox_menus.py').read_text()
    for literal in ("'/join_game/filters/'", "'join_game.filters'"):
        assert literal not in source, f'{literal}: read menu_geometry.LIST_DETAIL_LISTS or FILTER_SCREENS'


MENU = 'port/linux/game/menu_functions.c'


def test_the_engines_filter_values_are_the_generated_header():
    """menu_filters.h is the FILTER rows' settings and values as port_settings has them, and the engine spells none of
    its own: a setting or a row's values written out in menu_functions.c would drift from the rows."""
    header = xbox_menus.filters_header()
    assert xbox_menus.FILTERS_HEADER_PATH.read_text() == header, 'menu_filters.h is stale; run tools/xbox_menus.py'
    code = probe_source.mask(probe_source.read(MENU), strings=False)
    for base, filters in port_settings.FILTER_SCREENS.items():
        kind = next(kind for kind in xbox_menus.FILTER_SCREENS if base.endswith('/' + xbox_menus.filter_page(kind)))
        for key, _, _, setting, values, _ in filters:
            stem = f'MENU_{kind.upper()}_FILTER_{key.upper()}'
            assert f'#define {stem}_SETTING "{setting}"' in header
            assert f'#define {stem}_VALUES ' + ', '.join(f'"{value}"' for value in values) in header
            assert f'"{setting}"' not in code, f'{setting}: read {stem}_SETTING'
            assert f'{stem}_SETTING' in code, f'the engine never reads {setting}'
            if len(values) > 2:
                assert ', '.join(f'"{value}"' for value in values) not in code, f'{setting}: read {stem}_VALUES'


def test_every_kind_has_one_group_of_counted_tabs_the_engine_can_fill():
    """A kind's tabs are one group of the shared chip row (tools/test_chip_rows.py checks its look and its count's
    room), every tab with a count; the engine has a value for each tab, and no tab's count is drawn past the room the
    generator left."""
    engine_tabs = {'browser': probe_source.region(MENU, "browser_tabs")}
    assert engine_tabs.keys() == menu_geometry.LIST_DETAIL_CHIP_GROUPS.keys() == menu_geometry.LIST_DETAIL_CHIP_ACTIONS.keys()
    for kind, groups in menu_geometry.LIST_DETAIL_CHIP_GROUPS.items():
        (tabs,) = groups
        assert all('{count}' not in caption and largest == menu_geometry.CHIP_COUNT_MAX for _, caption, largest in tabs), kind
        values = engine_tabs[kind].split('{', 1)[1].rsplit('}', 1)[0]
        if 'MENU_' in values:
            filters = (ROOT / 'port/linux/include/menu_filters.h').read_text()
            values = probe_source.macro_in(filters, values.strip()).split(None, 2)[2]
        assert values.count('"') == 2 * len(tabs), (kind, values)
    # (tools/test_list_detail_probe_c.py runs the component with a larger count: it draws this one)


def panel_texts(kind):
    """One kind's detail panel as built: its text boxes, ``{leaf: (widget, x, y)}``, from the panel's own children and
    its content container's."""
    widgets = widgets_of(built()[screen_file(kind)])
    base = f'{MP}/{menu_geometry.LIST_DETAIL_LISTS[kind][0]}'
    panels = [widget for name, widget in widgets.items()
              if name.startswith(base + '/') and name.endswith(('_detail', '_detail_content'))]
    assert len(panels) == 2, kind
    texts = {}
    for panel in panels:
        for placed in panel.findall('child'):
            box = widgets[placed.get('widget')]
            if box.get('type') == 'text':
                texts[box.get('name').rsplit('/', 1)[-1]] = (box, int(placed.get('x')), int(placed.get('y')))
    return texts


def test_every_detail_panel_text_box_stays_inside_the_panel_and_keeps_its_words():
    """The class: text drawn past a panel's inside edge, or cut in a word. Every text box of every list-and-detail panel
    keeps the panel's inset on all four sides (a box wraps and clips to its own width, so a box inside the inset draws no
    glyph past it), and the text the generator gives a box is drawn whole, its words unbroken."""
    g = menu_geometry
    right = g.LIST_DETAIL_PANEL_LEFT + g.LIST_DETAIL_PANEL_WIDTH - g.LIST_DETAIL_PANEL_INSET
    for kind in g.LIST_DETAIL_LISTS:
        texts = panel_texts(kind)
        assert texts, kind
        for leaf, (box, x, y) in texts.items():
            width, height = int(box.get('width')), int(box.get('height'))
            assert g.LIST_DETAIL_CONTENT_X <= x and x + width <= right, (kind, leaf)
            assert g.LIST_DETAIL_CONTENT_Y <= y and y + height <= g.LIST_DETAIL_CONTENT_BOTTOM, (kind, leaf)
            if box.get('text'):
                assert menu_text_metrics.box_fits(box.get('font'), box.get('text'), width, height,
                                                  int(box.get('text_x', 0)), int(box.get('text_y', 0))), (kind, leaf)


def test_the_kind_lays_out_an_attribute_line_as_its_label_and_value():
    """Class: one attribute per line (Dec 8) is the kind's layout, so a caller names an attribute and never places its
    label and value columns itself (which would let two list-and-detail screens line them up differently)."""
    g = menu_geometry
    label, value = xbox_menus.list_detail_lines([dict(kind='attribute', label='l', caption='RULES', value='v', y=50)])
    assert (label['leaf'], label['x'], label['y'], label['width'], label['text']) == \
        ('l', g.LIST_DETAIL_CONTENT_X, 50, g.LIST_DETAIL_LABEL_COLUMN, 'RULES')
    assert (value['leaf'], value['x'], value['y'], value['width']) == \
        ('v', g.LIST_DETAIL_CONTENT_X + g.LIST_DETAIL_LABEL_COLUMN, 50, g.LIST_DETAIL_CONTENT_WIDTH - g.LIST_DETAIL_LABEL_COLUMN)
    assert label['color'] == xbox_menus.BLUE and value['color'] == '#FFFFFFFF'
    assert label['height'] == value['height'] == g.LIST_DETAIL_LINE
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(xbox_menus))
    users = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
             for inner in ast.walk(node) if isinstance(inner, ast.Attribute) and inner.attr == 'LIST_DETAIL_LABEL_COLUMN'}
    assert users == {'list_detail_lines'}, users
