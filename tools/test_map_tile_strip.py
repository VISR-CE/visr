"""The map picker's tile strip, as the generated menu files ship it.

Bug class: a screen part whose place is written twice, or tuned for one screen, and drifts. The Nov 18 build of this
screen kept the strip's numbers in the generator and again in the engine, shrank the map-kind chooser to a row of
its own height, and found its widgets in the engine by name. Everything here is read from the shipped files and from
tools/menu_geometry.py, the one place the numbers live (the engine's copy is the generated menu_geometry.h, which
halo_ui_grid.h reads and port/ios/tests/menu_grid_probe.c checks the arithmetic of):

- the chooser is the standard tall row every other list uses, on the first row;
- the chooser's band, the strip, the info lines and the button bar's rule never overlap, so nothing on the screen
  scrolls up or down, on any device (the menus are laid out in 640x480 units and scaled whole);
- the strip's widget is exactly the frame the peeks fade out in, and holds exactly the tiles the arithmetic can show;
- a tile is a full tap target, its picture is shown cropped to the tile, and its art is drawn at the tile's size;
- in every menu file, a strip or a cropped picture is declared whole (no half-set attributes).
- in every menu file, what a windowed list lays out as a row is on the list's pitch: the engine's window
  (column_list_window_begin in ui_widget.c) moves every child that has children or handlers onto the pitch, so a
  part placed by its own bounds must be a strip or a childless widget (the first real run drew the strip and the
  info lines one and two rows too low because both counted as rows).

It also builds and runs the arithmetic's probe, so tools/ios_test.py and pytest both run all of it."""
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree as ET

from probekit import cc, source

import menu_geometry as g
import menu_png
import xbox_menu_art

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
BASE = 'xbox/main_menu/multiplayer_type_select/mp_map_select'
LIST = BASE + '/mp_map_select_list_2'


def roots():
    return [ET.parse(path).getroot() for path in sorted((MENUS / 'xbox').glob('*.xml'))]


def widgets():
    return {w.get('name'): w for root in roots() for w in root.iter('widget')}


def box(widget):
    left, top = int(widget.get('left', 0)), int(widget.get('top', 0))
    return left, top, left + int(widget.get('width')), top + int(widget.get('height'))


def test_the_chooser_is_the_standard_tall_row_on_the_first_row():
    all_widgets = widgets()
    rows = all_widgets[LIST]
    first = rows.findall('child')[0]
    chooser = all_widgets[first.get('widget')]
    # (the shared chooser, not a copy of this screen's)
    assert not chooser.get('name').startswith(BASE)
    assert chooser.get('row') == 'tall' and int(chooser.get('height')) == g.COMFORTABLE_PITCH
    assert (int(first.get('x')), int(first.get('y'))) == (g.MAP_GRID_X, g.FIRST_ROW)
    tall = {w.get('height') for w in all_widgets.values() if w.get('row') == 'tall'}
    assert tall == {str(g.COMFORTABLE_PITCH)}, 'every tall row has the one tap band'


def test_the_screens_bands_do_not_overlap_and_end_above_the_bar():
    all_widgets = widgets()
    rows = all_widgets[LIST]
    first = rows.findall('child')[0]
    chooser = (int(first.get('y')), int(first.get('y')) + int(all_widgets[first.get('widget')].get('height')))
    grid = box(all_widgets[BASE + '/map_grid'])
    info = (g.MAP_GRID_X, g.MAP_GRID_INFO_Y, g.MAP_GRID_X + g.MAP_GRID_WIDTH, g.MAP_GRID_INFO_Y + g.MAP_GRID_INFO_HEIGHT)
    bands = [chooser, (grid[1], grid[3]), (info[1], info[3]), (g.RULE_Y, g.LEGEND_Y)]
    assert bands == sorted(bands)
    for (_, end), (start, _) in zip(bands, bands[1:]):
        assert end <= start, bands
    # the info lines' text stays inside their box, and inside the whole columns' span
    for leaf in ('map_grid_info_name', 'map_grid_info_facts'):
        left, top, right, bottom = box(all_widgets[f'{BASE}/{leaf}'])
        assert info[0] <= left and right <= info[2] and info[1] <= top and bottom <= info[3], leaf
    # none is a row on the list's pitch: each is placed by its own bounds
    for leaf in ('map_grid', 'map_grid_info_name', 'map_grid_info_facts'):
        placed = rows.find(f'child[@widget="{BASE}/{leaf}"]')
        assert placed is not None and placed.get('y') is None and placed.get('x') is None, leaf


def test_the_strip_is_its_frame_and_holds_the_tiles_the_arithmetic_shows():
    all_widgets = widgets()
    grid = all_widgets[BASE + '/map_grid']
    assert grid.get('strip') == 'fade'
    assert box(grid) == (g.MAP_GRID_X - g.MAP_GRID_PEEK, g.MAP_GRID_Y,
                         g.MAP_GRID_X + g.MAP_GRID_WIDTH + g.MAP_GRID_PEEK, g.MAP_GRID_Y + g.MAP_GRID_HEIGHT)
    children = [c.get('widget') for c in grid.findall('child')]
    tiles = [f'{BASE}/map_grid_tile_{slot}' for slot in range(g.MAP_GRID_SLOTS)]
    assert children == tiles + [BASE + '/map_grid_focus']
    # (the engine places them each frame: a place in the file would be a second copy of the arithmetic)
    assert all(c.get('x') is None and c.get('y') is None for c in grid.findall('child'))
    # every column that can have a part in the frame has a tile for each of its rows
    pitch = g.MAP_GRID_TILE_WIDTH + g.MAP_GRID_GAP
    most = max(sum(1 for column in range(-3, g.MAP_GRID_COLUMNS + 3)
                   if column * pitch - shift / 8 + g.MAP_GRID_TILE_WIDTH > -g.MAP_GRID_PEEK
                   and column * pitch - shift / 8 < g.MAP_GRID_WIDTH + g.MAP_GRID_PEEK)
               for shift in range(pitch * 8))
    assert g.MAP_GRID_SLOTS == most * g.MAP_GRID_ROWS
    # the list's own d-pad moves among the tiles, so the list does not also tab through its children
    rows = all_widgets[LIST]
    for event in ('left', 'right', 'up', 'down'):
        assert rows.find(f'on[@event="{event}"]').get('run') == f'port map grid {event}'
    assert 'tabs_children' not in rows.get('flags', '')


def test_a_tile_is_a_tap_target_with_a_cropped_picture_and_art_of_its_size():
    all_widgets = widgets()
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')}
    size = (str(g.MAP_GRID_TILE_WIDTH), str(g.MAP_GRID_TILE_HEIGHT))
    assert min(g.MAP_GRID_TILE_WIDTH, g.MAP_GRID_TILE_HEIGHT) >= g.COMFORTABLE_PITCH
    for slot in range(g.MAP_GRID_SLOTS):
        tile = all_widgets[f'{BASE}/map_grid_tile_{slot}']
        assert (tile.get('width'), tile.get('height')) == size
        assert {on.get('event'): on.get('run') for on in tile.findall('on')} == {
            'a': 'emit custom activation event', 'start': 'emit custom activation event'}
        parts = {c.get('widget').rsplit('/', 1)[-1]: c for c in tile.findall('child')}
        assert list(parts) == ['map_grid_picture', 'map_grid_shade', 'map_grid_name', 'map_grid_no_art']
        # the shade is the tile's foot, and the name is on it
        shade = all_widgets[BASE + '/map_grid_shade']
        assert int(parts['map_grid_shade'].get('y')) + int(shade.get('height')) == g.MAP_GRID_TILE_HEIGHT
        name = all_widgets[BASE + '/map_grid_name']
        assert int(parts['map_grid_name'].get('y')) >= int(parts['map_grid_shade'].get('y'))
        assert int(parts['map_grid_name'].get('y')) + int(name.get('height')) <= g.MAP_GRID_TILE_HEIGHT
        assert int(parts['map_grid_name'].get('x')) + int(name.get('width')) <= g.MAP_GRID_TILE_WIDTH
    picture = all_widgets[BASE + '/map_grid_picture']
    assert box(picture) == (0, 0, g.MAP_GRID_TILE_WIDTH, g.MAP_GRID_TILE_HEIGHT)
    # the picture's part of the disc's frame is the box the disc's own screen shows it in
    source = all_widgets[BASE + '/mp_map_right_pic']
    # (the same picture of the map's as the panel's, every frame of it: test_only_the_tiles_picture... below)
    assert (bitmaps[picture.get('bitmap')].find('frame').get('map') ==
            bitmaps[source.get('bitmap')].find('frame').get('map'))
    assert (picture.get('picture_width'), picture.get('picture_height')) == (source.get('width'), source.get('height'))
    frame = bitmaps[picture.get('bitmap')].find('frame')
    assert int(picture.get('picture_width')) <= int(frame.get('width'))
    assert int(picture.get('picture_height')) <= int(frame.get('height'))
    # the strip's own art is drawn at the size it was drawn for (4x pictures, placed at their size in units)
    glow = xbox_menu_art.MAP_GRID_GLOW
    expected = {
        'map_grid_focus': (g.MAP_GRID_TILE_WIDTH + 2 * glow, g.MAP_GRID_TILE_HEIGHT + 2 * glow),
        'map_grid_no_art': (g.MAP_GRID_TILE_WIDTH, g.MAP_GRID_TILE_HEIGHT),
        'map_grid_shade': (g.MAP_GRID_TILE_WIDTH, g.MAP_GRID_LABEL_HEIGHT),
    }
    assert set(xbox_menu_art.map_grid_shapes()) == set(expected)
    for name, (width, height) in expected.items():
        widget = all_widgets[f'{BASE}/{name}']
        assert (int(widget.get('width')), int(widget.get('height'))) == (width, height), name
        frame = bitmaps[widget.get('bitmap')].find('frame')
        assert (int(frame.get('width')), int(frame.get('height'))) == (width, height), name
        assert (frame.get('x'), frame.get('y')) == ('0', '0'), name
        assert menu_png.size(str(MENUS / frame.get('png'))) == (4 * width, 4 * height), name
    # the outline surrounds the tile it is moved to
    focus = all_widgets[BASE + '/map_grid_focus']
    assert box(focus) == (-glow, -glow, g.MAP_GRID_TILE_WIDTH + glow, g.MAP_GRID_TILE_HEIGHT + glow)


def test_the_info_lines_words_are_catalog_strings():
    kinds = next(s for root in roots() for s in root.iter('strings') if s.get('name') == BASE + '/map_grid_kinds')
    # (a built-in map's line is its player counts alone)
    assert [s.get('text') for s in kinds] == ['Custom map']
    assert all(s.get('id') for s in kinds)
    # a kind with no maps says so in the same lines, in the same order (stock kinds, custom kinds)
    empty = next(s for root in roots() for s in root.iter('strings') if s.get('name') == BASE + '/map_grid_empty')
    assert len(empty) == 2 and all(s.get('id') and s.get('text').endswith('.') for s in empty)


def test_every_strip_and_cropped_picture_is_declared_whole():
    """in every menu file: a strip is "fade" and has a size to be a frame; a cropped picture names both of its
    sizes and has a bitmap to crop"""
    strips = pictures = 0
    for name, widget in widgets().items():
        if widget.get('strip') is not None:
            strips += 1
            assert widget.get('strip') == 'fade', name
            # (wider than both fades; menu_grid_probe.c holds MAP_GRID_PEEK to the engine's fade width)
            assert int(widget.get('width', 0)) > 2 * g.MAP_GRID_PEEK and int(widget.get('height', 0)) > 0, name
        if widget.get('picture_width') is not None or widget.get('picture_height') is not None:
            pictures += 1
            assert int(widget.get('picture_width', 0)) > 0 and int(widget.get('picture_height', 0)) > 0, name
            assert widget.get('bitmap'), name
            assert int(widget.get('width', 0)) > 0 and int(widget.get('height', 0)) > 0, name
    assert strips and pictures


def test_what_a_windowed_list_lays_out_as_a_row_is_on_its_pitch():
    everything = widgets()
    checked = 0
    for name, owner in everything.items():
        if owner.get('type') != 'column_list' or not owner.get('visible_rows'):
            continue
        rows = []
        for placed in owner.findall('child'):
            target = everything.get(placed.get('widget'))
            if target is None or target.get('type') == 'column_list' or target.get('strip'):
                continue
            if target.find('child') is not None or target.find('on') is not None:
                rows.append(placed)
        if len(rows) < 2:
            continue
        assert all(row.get('y') is not None for row in rows), \
            (name, [row.get('widget') for row in rows if row.get('y') is None])
        ys = [int(row.get('y')) for row in rows]
        pitch = next((y - ys[0] for y in ys if y != ys[0]), 0)
        assert pitch > 0, name
        assert all((y - ys[0]) % pitch == 0 for y in ys), (name, ys)
        checked += 1
    assert checked
    strip_owner = everything[LIST]
    assert BASE + '/map_grid' in [c.get('widget') for c in strip_owner.findall('child')]


def test_only_the_tiles_picture_takes_the_whole_of_a_maps_bitmap():
    """Bug class: a role decided by a name. The tile picture needs every frame of the map's picture bitmap; that
    is declared on the one bitmap that needs it (whole="true"), never read off a bitmap's name, so the other
    screens that show a map picture keep the bitmap they had."""
    bitmaps = [b for root in roots() for b in root.iter('bitmap')]
    whole = [b for b in bitmaps if b.get('whole') is not None]
    assert whole and all(b.get('whole') == 'true' for b in whole)
    for bitmap in whole:
        frames = bitmap.findall('frame')
        assert len(frames) == 1 and frames[0].get('map') and frames[0].get('png'), bitmap.get('name')
    names = {b.get('name') for b in whole}
    users = {name for name, widget in widgets().items() if widget.get('bitmap') in names}
    assert users == {BASE + '/map_grid_picture'}, users


def test_the_strip_draws_a_full_page_and_placeholders_are_not_items():
    """The product rule since Dec 5: the strip always shows at least 8 thumbnails; past the kind's maps they are the unknown map's
    picture. The rule and its counts (0, 1, 7, 8, 9) are halo_ui_grid.h's, run by the probe below. Here: the
    geometry's page is 8 and the strip has a widget for every tile of it, and the screen's code draws by the
    rule, shows the unknown map's frame and disables what is no item (a disabled widget takes no event, holds no
    focus and does not bring SELECT back: test_menu_bar_scope.py)."""
    assert g.MAP_GRID_COLUMNS * g.MAP_GRID_ROWS == 8 <= g.MAP_GRID_SLOTS
    functions = ROOT / 'port/linux/game/menu_functions.c'
    for needle in ('halo_ui_grid_tiles(', 'halo_ui_grid_placeholder(', 'custom_edition_maps_unknown_frame(',
                   '->disabled = '):
        source.assert_reaches(functions, 'map_grid_update', needle, depth=0)


def test_an_empty_strip_never_keeps_the_focus():
    """Bug class: a focus container left focused with nothing focusable in it (a kind with no maps, the strip
    focused, trapped the d-pad). The rule is halo_ui_grid.h's (the probe below runs it); here, the screen's code
    asks it both where a direction is taken and where the kind's maps are counted."""
    functions = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(functions, 'map_grid_direction', 'halo_ui_grid_up_leaves(', depth=0)
    source.assert_reaches(functions, 'map_grid_direction', 'halo_ui_grid_holds_focus(', depth=0)
    source.assert_reaches(functions, 'map_list_update', 'halo_ui_grid_holds_focus(', depth=0)


def test_the_strips_arithmetic_and_pointer_rules(tmp_path=None):
    """port/ios/tests/menu_grid_probe.c: the d-pad, the tiles in view and the hit test, then a finger's and a
    mouse's taps, drags, hover and wheel, over several shapes of strip"""
    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-grid-probe'
        cc.build([ROOT / 'port/ios/tests/menu_grid_probe.c'], output=binary, includes=[ROOT / 'port/runtime/include'],
                 extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    for name, test in sorted(globals().items()):
        if name.startswith('test_'):
            test()
