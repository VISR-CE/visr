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



def test_the_menus_apply_the_chip_rules():
    """The menus' code answers the engine and the row's events through halo_ui_chip_row.h, not rules of its own."""
    from probekit import source

    functions = ROOT / 'port/linux/game/menu_functions.c'
    for function, rule in (('ui_widget_port_focus_passes_over', 'halo_ui_chip_passes_over('),
                           ('chip_select', 'halo_ui_chip_select('), ('chip_row_enter', 'halo_ui_chip_enter_group('),
                           ('chip_row_update', 'halo_ui_chip_frame('), ('chip_row_update', 'halo_ui_chip_row_valid(')):
        source.assert_reaches(functions, function, rule, depth=0)


if __name__ == '__main__':
    for name, test in sorted(globals().items()):
        if name.startswith('test_'):
            test()
