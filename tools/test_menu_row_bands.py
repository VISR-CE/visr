"""No menu row's art reaches into the row after it, on any list of any length.

Bug class: a frame sized by numbers tuned to one picture and drawn with another. The comfortable row is 36 units of
art on a 39-unit pitch, but its frame heights (59 and 53 units) were worked out for a band that fills less of its
picture than the shipped `option_bkds` does, so every row's band was drawn about 44 units tall (46 when selected) and
each row overlapped the next by 5 units: on AUDIO SETUP's six rows as on every other settings list. The generator now
sizes the frame from the band the PNG has (tools/xbox_menus.py `band_frame`, tools/menu_png.py).

The menus are laid out in 640x480 menu units and scaled whole to the device (the safe-area zoom scales, it never
re-lays rows out), so a check in units holds on every device size. This reads every shipped menu file: every row
picture a tall row draws, in every list, and every list of six rows or more."""
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

import menu_geometry
import menu_png

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
PITCH = menu_geometry.COMFORTABLE_PITCH
ART = menu_geometry.COMFORTABLE_ROW_ART


def documents():
    return {path.name: ET.parse(path).getroot() for path in sorted((MENUS / 'xbox').glob('*.xml'))}


def bitmaps(roots):
    return {b.get('name'): b for root in roots.values() for b in root.iter('bitmap')}


def frame_band(frame):
    """(top, bottom) in menu units of what a frame's picture covers, from the row's top; None for a frame that
    draws nothing (a picture row's unselected frame) or has no PNG of ours"""
    if not frame.get('png'):
        return None
    try:
        first, last, height = menu_png.band(str(MENUS / frame.get('png')))
    except ValueError:
        return None
    drawn, y = int(frame.get('height')), int(frame.get('y', 0))
    return y + first * drawn / height, y + last * drawn / height


def tall_row_bitmaps(roots):
    """every bitmap a standard tall row draws: the rows of our files (row="tall") and the art a patch gives the
    disc's rows (tall_art, tall_top_art)"""
    names = {w.get('bitmap') for root in roots.values() for w in root.iter('widget')
             if w.get('row') == 'tall' and w.get('bitmap')}
    for root in roots.values():
        for patch in root.iter('patch'):
            names |= {patch.get(key) for key in ('tall_art', 'tall_top_art') if patch.get(key)}
    return sorted(names)


def test_band_frame_puts_any_padded_picture_inside_the_pitch():
    """The sizing rule, for pictures padded every which way: the band is never taller than asked and never leaves
    the row."""
    import importlib
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    generator = importlib.import_module('xbox_menus')
    real = menu_png.band
    try:
        for first, last, height in ((8, 104, 128), (0, 112, 128), (0, 128, 128), (30, 60, 64), (1, 255, 256), (40, 41, 128)):
            menu_png.band = lambda path, f=first, l=last, h=height: (f, l, h)
            for units in (ART, PITCH):
                drawn, top = generator.band_frame('any.png', units)
                band_top, band_bottom = top + first * drawn / height, top + last * drawn / height
                assert band_bottom - band_top <= units + 1e-9, (first, last, height, units)
                assert band_top >= -0.5 - 1e-9 and band_bottom <= PITCH + 0.5 + 1e-9, (first, last, height, units)
    finally:
        menu_png.band = real


def test_no_tall_row_picture_leaves_its_row():
    roots = documents()
    every = bitmaps(roots)
    names = tall_row_bitmaps(roots)
    assert len(names) >= 3
    checked = 0
    for name in names:
        for index, frame in enumerate(every[name].findall('frame')):
            band = frame_band(frame)
            if band is None:
                continue
            checked += 1
            top, bottom = band
            # (half a unit of rounding; a selected frame may fill the pitch, an unselected one leaves a gap)
            assert top >= -0.5 and bottom <= PITCH + 0.5, (name, index, top, bottom)
            if index == 0:
                assert bottom - top <= ART + 0.5, (name, top, bottom)
    assert checked >= 4


def long_lists(roots):
    widgets = {w.get('name'): w for root in roots.values() for w in root.iter('widget')}
    found = []
    for file, root in roots.items():
        for options in root.iter('widget'):
            if options.get('type') != 'column_list':
                continue
            rows = [c for c in options.findall('child') if c.get('y') is not None
                    and widgets.get(c.get('widget')) is not None and widgets[c.get('widget')].get('row') == 'tall']
            if len({c.get('y') for c in rows}) >= 6:
                found.append((file, options, rows, widgets))
    return found


def test_lists_of_six_rows_or_more_stand_a_pitch_apart_and_fit():
    """Every list with six or more tall rows: its rows' places are at least a pitch apart (rows that share a place
    are for different platforms or modes and never show together), each row is no taller than the pitch, and the rows the
    list shows at once end above the legend."""
    roots = documents()
    lists = long_lists(roots)
    assert len(lists) >= 5, [file for file, *_ in lists]
    for file, options, rows, widgets in lists:
        name = options.get('name')
        slots = sorted({int(c.get('y')) for c in rows})
        assert all(b - a >= PITCH for a, b in zip(slots, slots[1:])), (file, name, slots)
        for c in rows:
            assert int(widgets[c.get('widget')].get('height')) <= PITCH, (file, c.get('widget'))
        shown = int(options.get('visible_rows') or len(slots))
        assert slots[0] + min(shown, len(slots)) * PITCH <= menu_geometry.LEGEND_Y, (file, name)


@pytest.mark.parametrize('page', ['audio_settings', 'network_setup', 'gamepad_setup', 'video_settings'])
def test_settings_rows_end_above_their_help(page):
    root = ET.parse(MENUS / 'xbox' / f'settings.{page}.xml').getroot()
    widgets = {w.get('name'): w for w in root.iter('widget')}
    options = next(w for w in widgets.values() if w.get('name').endswith('/options_menu'))
    slots = sorted({int(c.get('y')) for c in options.findall('child')
                    if c.get('widget').rsplit('/', 1)[-1].startswith('op_')})
    shown = min(int(options.get('visible_rows') or len(slots)), len(slots))
    help_top = int(next(w for w in widgets.values() if w.get('name').endswith('/help')).get('top'))
    assert slots[0] + shown * PITCH <= help_top + PITCH - ART, (page, slots, shown, help_top)
