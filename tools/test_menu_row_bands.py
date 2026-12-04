"""No menu row's art reaches into the row after it, on any list of any length.

Bug class: a frame sized by numbers tuned to one picture and drawn with another. A row frame's picture is a band in
a padded picture; the frame says the height the whole picture is drawn at and a `y`, negative to start the picture
that far in so the padding above the band is cut off at the row's top (port/linux/include/halo_menu_frame.h, probed
in port/ios/tests/menu_patch_probe.c). The comfortable row is 36 units of art on a 39-unit pitch, but its frames
were 59 and 53 units tall with a y of -10 and -7, and the game ignored where a frame's part of its picture starts,
so the whole picture was drawn from the row's top: the band of the shipped `option_bkds` (96 px of 128, 112 when
selected) reached 47.9 units (46.4 when selected) and every row covered the first 7 to 9 units of the next, on
AUDIO SETUP's six rows as on every other settings list. The generator now sizes the frame from the band the PNG
has (tools/xbox_menus.py `band_frame`, tools/menu_png.py), and the game honors the start.

The menus are laid out in 640x480 menu units and scaled whole to the device (the safe-area zoom scales, it never
re-lays rows out), so a check in units holds on every device size. This reads every shipped menu file: every row
picture every list's rows draw, on every pitch, and every list of tall rows whatever its length."""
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
    """(top, bottom) in menu units of what a frame's picture covers, from the row's top, as halo_menu_frame.h draws
    it: the picture's top is `y` from the row's, at the frame's height. None for a frame that draws nothing (a
    picture row's unselected frame) or has no PNG of ours."""
    if not frame.get('png'):
        return None
    try:
        first, last, height = menu_png.band(str(MENUS / frame.get('png')))
    except ValueError:
        return None
    drawn, y = int(frame.get('height')), int(frame.get('y', 0))
    # (a negative place cuts the picture off at the row's top: it must cut padding only, never the band)
    assert -y <= first * drawn / height + 1e-9, (frame.get('png'), y, first, drawn, height)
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
    """The sizing rule, for pictures padded every which way: the place cuts off padding and never the band, the band
    is never taller than asked, never leaves the row, and sits centered when it has the room."""
    import importlib
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    generator = importlib.import_module('xbox_menus')
    real = menu_png.band
    try:
        for first, last, height in ((8, 104, 128), (0, 112, 128), (0, 128, 128), (30, 60, 64), (1, 255, 256),
                                    (40, 41, 128), (100, 128, 128), (0, 1, 2048)):
            menu_png.band = lambda path, f=first, l=last, h=height: (f, l, h)
            for units in (ART, PITCH):
                drawn, top = generator.band_frame('any.png', units)
                band_top, band_bottom = top + first * drawn / height, top + last * drawn / height
                assert 1 <= drawn <= 2048 and -top <= first * drawn / height, (first, last, height, units, drawn, top)
                assert band_bottom - band_top <= units + 1e-9, (first, last, height, units)
                assert band_top >= -1e-9 and band_bottom <= PITCH + 1e-9, (first, last, height, units)
                # (centered to the unit a place is given in)
                assert abs((band_top + band_bottom) / 2 - PITCH / 2) <= 1, (first, last, height, units)
    finally:
        menu_png.band = real


def test_every_frame_of_a_tall_row_bitmap_says_its_picture_and_height():
    """A tall row's frame is drawn at the height it says, from the PNG it names (the game draws the PNG where a map
    has no ui.map bitmap, and the checks here measure it): none may leave either out."""
    roots = documents()
    every = bitmaps(roots)
    for name in tall_row_bitmaps(roots):
        frames = every[name].findall('frame')
        assert frames, name
        for index, frame in enumerate(frames):
            assert frame.get('png') and int(frame.get('height') or 0) > 0, (name, index, frame.attrib)


def test_no_tall_row_picture_leaves_its_row():
    roots = documents()
    every = bitmaps(roots)
    names = tall_row_bitmaps(roots)
    assert len(names) >= 3
    checked = 0
    for name in names:
        bands = []
        for index, frame in enumerate(every[name].findall('frame')):
            assert int(frame.get('height', 1)) <= 2048, (name, index)
            band = frame_band(frame)
            if band is None:
                continue
            checked += 1
            top, bottom = band
            assert top >= -1e-9 and bottom <= PITCH + 1e-9, (name, index, top, bottom)
            bands.append(bottom - top)
        # (a selected frame may fill the pitch; the bitmap's least band is the row at rest, which leaves a gap)
        if bands:
            assert min(bands) <= ART + 1e-9, (name, bands)
    assert checked >= 4


def test_the_game_draws_every_tall_row_frame_where_frame_band_says(tmp_path):
    """frame_band above is this file's reading of the drawing rule; the rule itself is halo_menu_frame_quad
    (port/linux/include/halo_menu_frame.h). The menu patch probe prints the quad the rule gives every shipped
    tall-row frame, and the band in that quad must be the band frame_band computes, to the texel the quad rounds
    to."""
    import shutil
    import subprocess
    import sys

    if sys.platform != 'darwin' or not shutil.which('xcrun'):
        pytest.skip('needs the Apple toolchain (xcrun) to build the menu patch probe')
    from menu_probe_build import build_probe

    roots = documents()
    every = bitmaps(roots)
    asked = {}
    for name in tall_row_bitmaps(roots):
        for index, frame in enumerate(every[name].findall('frame')):
            # (a frame that draws nothing has no band to place: a picture row's unselected frame)
            if frame_band(frame) is None:
                continue
            first, last, height = menu_png.band(str(MENUS / frame.get('png')))
            # (a frame of ui.map's is always placed at its size; one of ours only when it says a place)
            placed = int(bool(frame.get('map') or frame.get('x') or frame.get('y')))
            asked[f'{name}#{index}'] = (frame, first, last, height, ' '.join(str(v) for v in (
                placed, int(frame.get('x', 0)), int(frame.get('y', 0)), int(frame.get('width')),
                int(frame.get('height')), int(frame.get('width')), height if placed else int(frame.get('height')),
                int(frame.get('width')), ART)))
    assert len(asked) >= 4, sorted(asked)
    binary = build_probe(tmp_path, 'port/ios/tests/menu_patch_probe.c')
    result = subprocess.run([str(binary), 'quads'], input=''.join(f'{key} {line}\n' for key, (*_, line) in asked.items()),
                            capture_output=True, text=True, check=True)
    answers = {line.split()[0]: [int(v) for v in line.split()[1:]] for line in result.stdout.splitlines()}
    assert answers.keys() == asked.keys()
    for key, (frame, first, last, height, line) in asked.items():
        shown, _, y0, _, y1, _, texel0, _, texel1 = answers[key]
        assert shown and texel1 > texel0, (key, answers[key])
        # (the quad shows the picture from share0 to share1 of its height, over y0 to y1)
        texels = int(line.split()[6])
        share0, share1 = texel0 / texels, texel1 / texels
        scale = (y1 - y0) / (share1 - share0)
        top, bottom = y0 + (first / height - share0) * scale, y0 + (last / height - share0) * scale
        expected = frame_band(frame)
        # (the quad starts on a whole texel)
        tolerance = scale / texels + 1e-9
        assert abs(max(top, y0) - expected[0]) <= tolerance and abs(bottom - expected[1]) <= tolerance, (
            key, (top, bottom), expected, answers[key])
        assert bottom <= PITCH + tolerance, (key, bottom)


def lists_of_rows(roots):
    """(file, list, its placed rows' children, every widget by name) for every column list of every menu file"""
    widgets = {w.get('name'): w for root in roots.values() for w in root.iter('widget')}
    found = []
    for file, root in roots.items():
        for options in root.iter('widget'):
            if options.get('type') != 'column_list':
                continue
            rows = [c for c in options.findall('child') if c.get('y') is not None and widgets.get(c.get('widget')) is not None]
            if rows:
                found.append((file, options, rows, widgets))
    return found


def row_children(options, rows, widgets):
    """a list's rows among its placed children, as the menus' files say them: the children that are tall rows
    (row="tall"), on a list that gives its grid (row_top, row_pitch) the children standing on it, and on a list
    that Up and Down step through (the up_down_tabs_children flag) the children A activates (the disc's 28-unit
    rows say nothing else). A list also holds scroll arrows, a button bar or a header, which stand wherever they
    like and are not rows."""
    top, pitch = options.get('row_top'), options.get('row_pitch')
    stepped = 'up_down_tabs_children' in (options.get('flags') or '').split()

    def activated(widget):
        return any(on.get('event') == 'a' for on in widget.findall('on'))

    return [c for c in rows if widgets[c.get('widget')].get('row') == 'tall'
            or (pitch and (int(c.get('y')) - int(top)) % int(pitch) == 0 and int(c.get('y')) >= int(top))
            or (stepped and activated(widgets[c.get('widget')]))]


def room_below(rows):
    """{a row's place: the distance to the next place below it} for a list's rows (rows that share a place are for
    different platforms or modes and never show together); the last place has no entry"""
    slots = sorted({int(c.get('y')) for c in rows})
    return {a: b - a for a, b in zip(slots, slots[1:])}


def test_every_row_picture_ends_before_the_next_rows_place():
    """Every row of every list, whatever its height and the distance between its list's rows: what its picture
    covers ends before the place of the row below it. A row that is not a tall row is drawn inside its own widget
    (the disc's 28-unit rows, a browser row), so its picture is cut at the widget's height."""
    roots = documents()
    every = bitmaps(roots)
    checked, heights = 0, set()
    for file, options, rows, widgets in lists_of_rows(roots):
        rows = row_children(options, rows, widgets)
        room = room_below(rows)
        for c in rows:
            row = widgets[c.get('widget')]
            if row.get('bitmap') not in every or int(c.get('y')) not in room:
                continue
            for index, frame in enumerate(every[row.get('bitmap')].findall('frame')):
                band = frame_band(frame)
                if band is None:
                    continue
                bottom = band[1] if row.get('row') == 'tall' else min(band[1], int(row.get('height')))
                assert bottom <= room[int(c.get('y'))] + 1e-9, (file, options.get('name'), row.get('name'), index, bottom)
                checked += 1
                heights.add(int(row.get('height')))
    assert checked >= 100 and {PITCH, 28} <= heights, (checked, sorted(heights))


def test_lists_of_tall_rows_stand_a_pitch_apart_and_fit():
    """Every list of tall rows, whatever its length: its rows' places are at least a pitch apart, each row is no
    taller than the pitch, and the rows the list shows at once end above the legend."""
    roots = documents()
    lists = [(file, options, [c for c in rows if widgets[c.get('widget')].get('row') == 'tall'], widgets)
             for file, options, rows, widgets in lists_of_rows(roots)]
    lists = [entry for entry in lists if entry[2]]
    assert len(lists) >= 20, len(lists)
    for file, options, rows, widgets in lists:
        name = options.get('name')
        slots = sorted({int(c.get('y')) for c in rows})
        assert all(b - a >= PITCH for a, b in zip(slots, slots[1:])), (file, name, slots)
        for c in rows:
            assert int(widgets[c.get('widget')].get('height')) <= PITCH, (file, c.get('widget'))
        shown = int(options.get('visible_rows') or len(slots))
        assert slots[0] + min(shown, len(slots)) * PITCH <= menu_geometry.LEGEND_Y, (file, name)


def test_tall_rows_end_above_the_help_below_them():
    """Every list of tall rows whose description (the list's own link to its help text) stands under its rows, in
    the rows' own columns: the rows the list shows at once end above the help, with the gap a row leaves under its
    art. A description beside the rows (a side panel) is not under them."""
    roots = documents()
    checked = 0
    for file, options, rows, widgets in lists_of_rows(roots):
        tall = [c for c in rows if widgets[c.get('widget')].get('row') == 'tall']
        slots = sorted({int(c.get('y')) for c in tall})
        help_text = widgets.get(options.get('description'))
        if not slots or help_text is None or help_text.get('top') is None:
            continue
        left = int(help_text.get('left') or 0)
        right = left + int(help_text.get('width') or 0)
        under = any(int(c.get('x') or 0) < right and left < int(c.get('x') or 0) + int(widgets[c.get('widget')].get('width'))
                    for c in tall)
        # (a panel that starts level with the first row stands beside the rows, whatever its left edge)
        if not under or int(help_text.get('top')) < slots[0] + PITCH:
            continue
        shown = min(int(options.get('visible_rows') or len(slots)), len(slots))
        assert slots[0] + shown * PITCH <= int(help_text.get('top')) + PITCH - ART, (file, options.get('name'), slots, shown)
        checked += 1
    assert checked >= 8, checked
