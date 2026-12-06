"""Chip rows (LAYOUTS.md "chip row"; spec 2026-12-05 chip tabs): one component for the server browser and the map pickers.

Bug class: a component built privately for one screen (the browser's chips: art named for each chip, positions written
by hand, a caption special-cased by name) that the next screen copies instead of sharing. Everything here is read from
tools/menu_geometry.py, the art on disk and the shipped menu files:

- a chip's width is its widest caption, with its widest count, plus the padding, so no caption is clipped;
- the members of a row lie left to right without overlapping, the groups' gap wider than the chips' gap;
- art is drawn for every width the rows use, five frames each, and is named for its width, never for a screen;
- every chip bitmap the menus declare has the five frames at its width, and every chip the menus place uses one."""
from pathlib import Path
from xml.etree import ElementTree as ET

import menu_geometry as g
import menu_png
import menu_text_metrics

ROOT = Path(__file__).resolve().parent.parent
MENUS = ROOT / 'port/assets/menus'
ART = MENUS / 'xbox/art/chips'


def test_chip_width_fits_its_widest_caption():
    for _, caption, max_count in g.CHIP_MEMBERS:
        width = g.chip_width(caption, max_count)
        text = g.chip_caption(caption, max_count)
        assert width % 2 == 0
        assert width >= menu_text_metrics.text_width(g.CHIP_FONT, text) + 2 * g.CHIP_PADDING, caption
        assert width < menu_text_metrics.text_width(g.CHIP_FONT, text) + 2 * g.CHIP_PADDING + 2, caption


def test_count_captions_declare_their_count():
    for caption, max_count in (('ALL {count}', None), ('ALL', 9)):
        try:
            g.chip_width(caption, max_count)
        except ValueError:
            continue
        raise AssertionError(f'{caption!r} with max_count {max_count} was measured')


def test_places_left_to_right_with_group_and_action_gaps():
    groups = (g.MAP_FAMILY_CHIPS, g.MAP_SOURCE_CHIPS)
    places = g.chip_places(48, groups)
    for left, right in zip(places, places[1:]):
        gap = right[3] - (left[3] + left[4])
        assert gap == (g.CHIP_GAP if left[5] == right[5] else g.CHIP_GROUP_GAP), (left, right)
    assert [place[5] for place in places] == [0, 0, 1, 1]
    browser = g.chip_places(24, g.BROWSER_CHIP_GROUPS, g.BROWSER_CHIP_ACTIONS, right=616)
    assert browser[-1][5] is None and browser[-1][3] + browser[-1][4] == 616
    assert browser[-1][3] > browser[-2][3] + browser[-2][4]


def test_art_for_every_width_with_five_frames():
    for width in g.chip_widths():
        for index in range(g.CHIP_FRAMES):
            path = ART / f'chip_{width}__{index}.png'
            assert path.is_file(), path
            assert menu_png.size(str(path)) == (width * 4, g.CHIP_HEIGHT * 4), path
    widths = {int(path.stem.split('_')[1]) for path in ART.glob('chip_*.png')}
    assert widths == set(g.chip_widths()), 'art for a width no row uses'


def test_disabled_frame_differs_from_the_rest_frame():
    for width in g.chip_widths():
        rest, disabled = (ART / f'chip_{width}__{i}.png' for i in (0, g.CHIP_FRAME_DISABLED))
        assert rest.read_bytes() != disabled.read_bytes(), width


def roots():
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        yield ET.parse(path).getroot()


def test_chip_bitmaps_and_chips_agree():
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')
               if b.get('name', '').startswith('xbox/chips/')}
    assert set(bitmaps) == {f'xbox/chips/chip_{width}' for width in g.chip_widths()}
    for name, bitmap in bitmaps.items():
        width = int(name.rsplit('_', 1)[1])
        frames = bitmap.findall('frame')
        assert len(frames) == g.CHIP_FRAMES, name
        assert all((f.get('width'), f.get('height')) == (str(width), str(g.CHIP_HEIGHT)) for f in frames), name
    for root in roots():
        for element in root.iter('widget'):
            if element.get('chip'):
                assert element.get('bitmap') == f"xbox/chips/chip_{element.get('width')}", element.get('name')


def test_the_chip_rows_rules(tmp_path=None):
    """port/ios/tests/menu_chip_row_probe.c: stepping over disabled members and dead groups at the start, the middle
    and the end, entering, choosing, settling and the invariants, over the browser's and the map pickers' rows"""
    import subprocess
    import tempfile

    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-chip-row-probe'
        cc.build([ROOT / 'port/ios/tests/menu_chip_row_probe.c'], output=binary,
                 includes=[ROOT / 'port/runtime/include'], extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)



def test_the_map_tabs_rules(tmp_path=None):
    """port/ios/tests/menu_map_tabs_probe.c: the Map screen's chip row in every context (hosting or not, both
    debug.map_picker_chips variants, 0, 1 and 9 custom maps of each family): CUSTOM follows the family chosen, the kind
    listed is the chips' family and source, a choice in one group leaves the other's, the family group hides only as
    asked, and the start is the remembered choice, settled, or MULTIPLAYER and ORIGINAL"""
    import subprocess
    import tempfile

    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-map-tabs-probe'
        cc.build([ROOT / 'port/ios/tests/menu_map_tabs_probe.c'], output=binary,
                 includes=[ROOT / 'port/runtime/include'], extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)


def test_the_map_screen_chip_row_sits_above_its_strip():
    """The Map screen's chip row (layout 1): the family group then the source group, in the chooser's band, Down to the
    list and B the list's; every chip's tap area ends above the strip's frame, so nothing under a finger is both."""
    for name, row, members in chip_rows():
        if not name.endswith('mp_map_select.xml'):
            continue
        root = ET.parse(MENUS / 'xbox' / name).getroot()
        widgets = {w.get('name'): w for w in root.iter('widget')}
        grid = next(w for n, w in widgets.items() if n.endswith('/map_grid'))
        content = widgets[row.get('chip_row')]
        assert any(c.get('widget') == grid.get('name') for c in content.findall('child')), 'Down leaves to the strip'
        assert {h.get('event') for h in row.findall('on[@run="port chip row back"]')} == {'b', 'back'}
        leaves = [member.get('name').rsplit('/', 1)[-1] for member, _, _ in members]
        assert leaves == [leaf for leaf, _, _ in (*g.MAP_FAMILY_CHIPS, *g.MAP_SOURCE_CHIPS)], leaves
        assert [member.get('chip') for member, _, _ in members] == ['tab 0', 'tab 0', 'tab 1', 'tab 1']
        for member, x, y in members:
            assert y + int(member.get('height')) <= int(grid.get('top')), (member.get('name'), y)
            assert x + int(member.get('width')) <= g.MAP_GRID_X + g.MAP_GRID_WIDTH, member.get('name')
        break
    else:
        raise AssertionError('the Map screen has no chip row')


def test_the_menus_apply_the_chip_rules():
    """The menus' code answers the engine and the row's events through halo_ui_chip_row.h, not rules of its own."""
    from probekit import source

    functions = ROOT / 'port/linux/game/menu_functions.c'
    for function, rule in (('ui_widget_port_focus_passes_over', 'halo_ui_chip_passes_over('),
                           ('chip_select', 'halo_ui_chip_select('), ('chip_row_enter', 'halo_ui_chip_enter_group('),
                           ('chip_row_update', 'halo_ui_chip_frame('), ('chip_row_update', 'halo_ui_chip_row_valid(')):
        source.assert_reaches(functions, function, rule, depth=0)



def chip_rows():
    """Every chip row the menu files declare: (file, row, members with their places), members left to right."""
    rows = []
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        root = ET.parse(path).getroot()
        widgets = {w.get('name'): w for w in root.iter('widget')}
        for row in widgets.values():
            if row.get('chip_row') is None:
                continue
            members = [(widgets[c.get('widget')], int(c.get('x')), int(c.get('y'))) for c in row.findall('child')]
            rows.append((path.name, row, members))
    return rows


def test_every_chip_row_is_whole():
    """chip_row= implies the tabs flag; every member says what it is, is as wide as its widest caption (with its widest
    count) measures, uses the art of its width, and has its caption in the catalog; groups come before actions."""
    catalog = (ROOT / 'port/assets/strings/en.toml').read_text()
    rows = chip_rows()
    assert rows, 'no chip row in the menus'
    for name, row, members in rows:
        assert 'left_right_tabs_items' in row.get('flags', '').split(), (name, row.get('name'))
        assert row.get('type') == 'column_list', row.get('name')
        kinds = [member.get('chip') for member, _, _ in members]
        assert all(kinds), (row.get('name'), kinds)
        assert kinds == sorted(kinds, key=lambda kind: (kind == 'action', kind)), ('tabs by group, then actions', kinds)
        for member, _, _ in members:
            caption = member.get('text')
            max_count = 999 if '{count}' in caption else None
            assert caption and member.get('text_id') and f'"{caption}"' in catalog, member.get('name')
            leaf = member.get('name').rsplit('/', 1)[-1]
            declared = {m[0]: m[2] for m in g.CHIP_MEMBERS}
            assert leaf in declared, leaf
            assert int(member.get('width')) == g.chip_width(caption, declared[leaf]), member.get('name')
            assert member.get('bitmap') == f"xbox/chips/chip_{member.get('width')}", member.get('name')
            assert max_count == declared[leaf] or declared[leaf] is None, member.get('name')


def test_chip_tap_areas_are_apart_and_large_enough():
    """Neighbors' tap areas do not overlap, and each is at least DROPDOWN_PITCH units each way (menu_geometry: 44 pt
    on the smallest iPhone in landscape at the minimum menu scale)."""
    for name, row, members in chip_rows():
        boxes = sorted((x, x + int(member.get('width')), y, y + int(member.get('height'))) for member, x, y in members)
        for box in boxes:
            assert box[1] - box[0] >= g.DROPDOWN_PITCH and box[3] - box[2] >= g.DROPDOWN_PITCH, (row.get('name'), box)
        for left, right in zip(boxes, boxes[1:]):
            assert left[1] <= right[0] or left[3] <= right[2] or right[3] <= left[2], (row.get('name'), left, right)


def test_no_chip_or_panel_is_found_by_name():
    """Bug class: the browser found its chips, its detail panel and the map pickers their chooser by name. The menus'
    code finds them by the menus' data (chip_row=, chip=, panel=): no chip row's, member's or panel's name appears in
    it as a string."""
    from probekit import source

    text = source.mask(source.read(ROOT / 'port/linux/game/menu_functions.c'), strings=False)
    names = {'browser_detail'}
    for _, row, members in chip_rows():
        names.add(row.get('name').rsplit('/', 1)[-1])
        names.update(member.get('name').rsplit('/', 1)[-1] for member, _, _ in members)
    names.update(leaf for leaf, _, _ in g.CHIP_MEMBERS)
    for name in sorted(names):
        assert f'"{name}"' not in text, name

if __name__ == '__main__':
    for name, test in sorted(globals().items()):
        if name.startswith('test_'):
            test()
