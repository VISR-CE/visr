"""The Xbox look's titles are drawn from high-resolution pictures this project ships, none stretched."""
import json
from pathlib import Path
import struct
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
TITLES = ROOT / 'port/assets/titles'
sys.path.insert(0, str(ROOT / 'tools'))

import pytest


def need(module):
    """Import a module these tests require (tools/requirements-ci.txt installs them). A missing one fails the test:
    a skip here once let every plate test look green on a Python without scipy."""
    import importlib
    try:
        return importlib.import_module(module)
    except ImportError as error:
        pytest.fail(f'{module} is required by the title plate tests and is not installed: {error}')


def title_assets_module():
    """`tools/title_assets.py` (it needs numpy and Pillow)"""
    need('numpy')
    need('PIL')
    import title_assets
    return title_assets

SCALE = 4
# edge_slope_kink above this means the plate edge has steps: a Gaussian edge measures about 0.02, the DXT3 terraces
# blurred and enlarged 0.08 or more
KINK_THRESHOLD = 0.06


def png_size(path):
    header = path.read_bytes()[:24]
    assert header[:8] == b'\x89PNG\r\n\x1a\n', path
    return struct.unpack('>II', header[16:24])


def frames():
    """the Xbox look's bitmaps (name -> first frame)"""
    return {b.get('name'): b.find('frame') for b in ET.parse(MENUS / 'xbox/bitmaps.xml').getroot()}


def header_widgets():
    for file in sorted((MENUS / 'xbox').glob('*.xml')):
        for w in ET.parse(file).iter('widget'):
            leaf = w.get('name', '').rsplit('/', 1)[-1]
            if (leaf == 'header' or leaf.startswith('header_')) and w.get('bitmap') and w.get('type') is None:
                yield file.name, w


def test_every_xbox_xml_title_is_a_shipped_high_resolution_picture():
    bitmaps = frames()
    seen = 0
    for file, w in header_widgets():
        frame = bitmaps[w.get('bitmap')]
        # (each title is a PNG of its own, not the map's bitmap)
        assert frame.get('map') is None, (file, w.get('name'))
        png = MENUS / frame.get('png')
        assert png.is_file(), (file, w.get('name'), png)
        width, height = png_size(png)
        assert width >= SCALE * int(frame.get('width')) and height >= SCALE * int(frame.get('height')), \
            (png.name, width, height)
        seen += 1
    assert seen >= 20


def test_no_title_widget_scales_its_picture_unevenly():
    bitmaps = frames()
    for file, w in header_widgets():
        frame = bitmaps[w.get('bitmap')]
        picture = (int(frame.get('width')), int(frame.get('height')))
        widget = (int(w.get('width')), int(w.get('height')))
        if picture == (512, 64):
            assert widget == picture, (file, w.get('name'), widget)


def test_every_title_the_maps_hold_has_a_shipped_picture():
    title_assets = title_assets_module()
    listed = json.loads((TITLES / 'titles.json').read_text())['assets']
    by_tag = {}
    for entry in listed:
        by_tag.setdefault(entry['tag'], []).append(entry)
        assert (TITLES / (entry['name'] + '.png')).is_file(), entry['name']
        width, height = png_size(TITLES / (entry['name'] + '.png'))
        assert (width, height) == (entry['width'] * entry['scale'], entry['height'] * entry['scale']), entry['name']
        assert entry['scale'] >= 2
    for tag, texts in title_assets.TEXTS.items():
        assert len(by_tag[tag]) == len(texts), tag
        assert [e['text'] for e in sorted(by_tag[tag], key=lambda e: e['bitmap'])] == texts
    # the name-entry screen's ENTER NAME is in its backdrop's picture
    assert [e['text'] for e in by_tag['ui\\bkd_virtual_keyboard']] == ['ENTER NAME']
    assert 'bkd_virtual_keyboard.svg' in title_assets.BACKGROUNDS.values()


def plate_only(image, color):
    """texels of a title picture that are its plate alone (no lettering over them)"""
    import numpy as np
    return np.abs(image[..., :3].astype(int) - np.array(color)).max(axis=-1) <= 2


def shipped_plates():
    """(name, RGBA texels, scale) of every shipped disc title header picture"""
    np = need('numpy')
    Image = need('PIL.Image')
    import title_plate
    found = []
    scales = {entry['name']: entry['scale'] for entry in json.loads((TITLES / 'titles.json').read_text())['assets']}
    for path in sorted(TITLES.glob('*__header_*.png')):
        image = np.asarray(Image.open(path).convert('RGBA'))
        found.append((path.name, image, scales.get(path.stem) or title_plate.header_scale(image)))
    assert found
    return found


def edge_slope_kink(image, rows=None, scale=SCALE):
    """How abruptly the slope of a plate's soft top edge changes, relative to its mean slope: the
    worst over several columns of the largest change in slope (alpha smoothed over 1.25 map texels), over the rows above the lettering (rows: how many, if there is none).
    About 0.02 for a Gaussian edge; 0.08 to 0.18 or more for the DXT3 steps blurred and enlarged."""
    np = need('numpy')
    ndimage = need('scipy.ndimage')
    need('scipy.special')
    if rows is None:
        rows = int(np.argmax(((image[..., 1] > 60) & (image[..., 3] > 0)).any(axis=1)))
    ramp = image[:rows, :, 3].astype(float)
    kinks = []
    for x in range(16 * scale, ramp.shape[1] // 2, 8 * scale):
        smooth = ndimage.gaussian_filter1d(ramp[:, x], 1.25 * scale)
        slope = np.diff(smooth)
        edge = (smooth[:-1] > 15) & (smooth[:-1] < 0.9 * smooth.max())
        if edge.sum() > 5 * scale and smooth.max() > 100:
            kinks.append(np.abs(np.diff(slope))[edge[:-1]].max() / (np.abs(slope[edge]).mean() + 1e-9))
    assert kinks
    return max(kinks)


def test_title_plates_are_smooth_not_stepped():
    """Bug class: a plate's soft edge showing the disc's DXT3 alpha steps (16 levels) as terraces.

    Every shipped header's plate edge must have a smooth slope, whatever the title."""
    np = need('numpy')
    checked = 0
    for name, image, scale in shipped_plates():
        plate = plate_only(image, (0, 25, 47)) & (image[..., 3] > 0)
        assert plate.sum() >= 1000, f'{name}: no plate behind it'
        checked += 1
        assert edge_slope_kink(image, scale=scale) < KINK_THRESHOLD, f'{name}: its plate edge has steps'
    assert checked >= 20


def test_a_measured_plate_is_redrawn_from_dxt3_steps_without_them():
    """The fit recovers a rounded rectangle from its 16-step alpha, and draws it smooth at 4x."""
    np = need('numpy')
    need('scipy.special')
    module = title_assets_module()
    truth = np.array([20.0, 14.0, 150.0, 80.0, 12.0, 6.0, 0.7])
    alpha = module.plate_alpha((64, 192), 1, truth)
    stepped = np.round(alpha * 15) / 15
    image = np.zeros((64, 192, 4), np.uint8)
    image[..., :3] = (0, 25, 47)
    image[..., 3] = np.round(stepped * 255)
    no_text = np.zeros((64, 192), bool)
    measured = module.measure_plate(image, no_text)
    assert measured is not None
    color, parameters, clip, edges, error = measured
    assert tuple(color) == (0, 25, 47)
    assert error < 0.03
    assert abs(parameters[6] - 0.7) < 0.05
    drawn = module.draw_plate((256, 768), 4, measured)
    levels = np.unique(np.round(drawn[..., 3]))
    assert len(levels) >= 96
    stepped_picture = np.zeros((256, 768, 4), np.uint8)
    stepped_picture[..., :3] = (0, 25, 47)
    stepped_picture[..., 3] = np.repeat(np.repeat(image[..., 3], 4, axis=0), 4, axis=1)
    assert edge_slope_kink(stepped_picture, 140) > KINK_THRESHOLD  # the check sees steps where there are some
    smooth_picture = stepped_picture.copy()
    smooth_picture[..., 3] = np.round(drawn[..., 3])
    assert edge_slope_kink(smooth_picture, 140) < KINK_THRESHOLD


def test_every_header_picture_the_menus_draw_has_its_plate_drawn_by_draw_plate():
    """Bug class: a header picture from a source other than the disc titles (the PC-look screens' and the port's
    own, set from text) keeping a blurred rectangle's plate, with its shoulders. Every header picture bitmaps.xml
    names has its text in `port_settings` and a plate equal to the one `draw_plate` makes for its lettering's
    extent, is smooth at its edge, and fades out inside its frame; every disc title header is smooth and fades out."""
    np = need('numpy')
    ndimage = need('scipy.ndimage')
    Image = need('PIL.Image')
    import title_plate
    texts = title_plate.header_texts()
    pictures = [path for path, text in texts.items() if text is not None]
    assert len(pictures) >= 30
    from xml.etree import ElementTree as ET
    for bitmap in ET.parse(MENUS / 'xbox/bitmaps.xml').getroot().iter('bitmap'):
        if bitmap.get('name').rsplit('/', 1)[-1].startswith('header_') and not bitmap.get('name').startswith('xbox/bitmaps'):
            frame = bitmap.find('frame').get('png')
            assert texts.get(MENUS / frame) is not None, f'{frame}: no text, so no plate drawn by draw_plate'
    for path in pictures + sorted(TITLES.glob('*__header_*.png')):
        if 'postgame' in path.name or 'keyboard' in path.name:
            continue
        image = np.asarray(Image.open(path).convert('RGBA'))
        scale = title_plate.header_scale(image)
        assert edge_slope_kink(image, scale=scale) < KINK_THRESHOLD, f'{path.name}: its plate edge has steps'
        edges = max(image[0, :, 3].max(), image[:, 0, 3].max(), image[:, -1, 3].max())
        assert edges <= 4, f'{path.name}: its plate does not fade out inside the picture ({edges}/255)'
        if path in texts:
            letters = (image[..., 1] > 60) & (image[..., 3] > 0)
            extent = title_plate.lettering_extent(letters.astype(float), scale)
            plate = title_plate.draw_plate(image.shape[:2], scale,
                                           title_plate.plate_for_lettering(extent, image.shape[1] / scale))
            away = ~ndimage.binary_dilation(letters, iterations=2 * scale)
            assert np.abs(plate[..., 3][away] - image[..., 3][away].astype(float)).max() <= 3, \
                f'{path.name}: its plate is not the one draw_plate makes for its lettering'


def test_header_picture_sets_the_text_over_a_drawn_plate_that_fades_out_inside_the_frame():
    np = need('numpy')
    need('scipy.optimize')
    need('PIL')
    import title_plate
    short = title_plate.header_picture('LOBBY')
    long = title_plate.header_picture('EDIT MULTIPLAYER GAMETYPE WITH A VERY LONG NAME')
    for picture in (short, long):
        assert picture.shape == (256, 2048, 4)
        assert max(picture[0, :, 3].max(), picture[:, 0, 3].max(), picture[:, -1, 3].max()) <= 4
        assert edge_slope_kink(picture) < KINK_THRESHOLD
    # the long title is set smaller to fit (its capitals are shorter), the short one at the standard size
    heights = []
    for picture in (short, long):
        rows = np.nonzero(((picture[..., 1] > 60) & (picture[..., 3] > 0)).any(axis=1))[0]
        heights.append(rows.max() - rows.min())
    assert heights[1] < heights[0]


MID_BLUE = (20, 60, 120)


def luminance_steps(image, scale, threshold=1.5, run_units=8):
    """How many columns and rows of a header picture, composited over mid-blue, hold a luminance step: a jump of more
    than `threshold` levels between neighboring pixels along `run_units` units or more, away from the lettering and
    its glow (1.5 units around the blue-white ink). A smooth plate has none; the DXT3 terraces and a hard cut of the
    plate (where the title rule sits) each show as one."""
    np = need('numpy')
    alpha = image[..., 3:4] / 255.0
    luminance = (image[..., :3] * alpha + np.array(MID_BLUE, float) * (1 - alpha)).mean(axis=2)
    ink = (image[..., 2] > 180) & (alpha[..., 0] > 0.6)
    near = ink.copy()
    for shift in range(1, round(1.5 * scale) + 1):
        near[:, shift:] |= ink[:, :-shift]
        near[:, :-shift] |= ink[:, shift:]
        near[shift:, :] |= ink[:-shift, :]
        near[:-shift, :] |= ink[shift:, :]
    across = np.abs(np.diff(luminance, axis=1))
    across[near[:, 1:] | near[:, :-1]] = 0
    down = np.abs(np.diff(luminance, axis=0))
    down[near[1:, :] | near[:-1, :]] = 0
    run = run_units * scale
    return int(((across > threshold).sum(axis=0) >= run).sum()), int(((down > threshold).sum(axis=1) >= run).sum())


def shipped_header_pictures():
    """(name, path) of every header picture the game ships: the disc titles titles.json lists and the generated ones"""
    import title_plate
    listed = json.loads((TITLES / 'titles.json').read_text())['assets']
    titles = [TITLES / (entry['name'] + '.png') for entry in listed if '__header_' in entry['name']]
    return [(path.name, path) for path in titles + title_plate.header_pictures()]


def test_every_header_picture_has_no_luminance_step_over_the_backdrop():
    """Bug class: a header picture whose plate shows a visible edge over the menu backdrop: the DXT3 alpha terraces,
    or the plate cut off hard at its bottom where it meets the title rule. Composited over mid-blue, no column or
    row outside the lettering may hold a step of more than 1.5 levels along 8 units or more."""
    np = need('numpy')
    Image = need('PIL.Image')
    import title_plate
    pictures = shipped_header_pictures()
    assert len(pictures) >= 50
    for name, path in pictures:
        image = np.asarray(Image.open(path).convert('RGBA')).astype(float)
        columns, rows = luminance_steps(image, title_plate.header_scale(image))
        assert (columns, rows) == (0, 0), f'{name}: {columns} columns and {rows} rows hold a luminance step'


def test_every_header_picture_is_8_bit_rgba_not_a_palette():
    """Bug class: a plate stored with fewer levels than its soft edge needs (a palette or a low bit depth) bands once
    the engine uploads it (hud_hires.c reads 8-bit RGBA and uploads BGRA8, with no compression)."""
    need('numpy')
    import title_plate
    pictures = list(TITLES.glob('*__header_*.png')) + title_plate.header_pictures()
    assert len(pictures) >= 50
    for path in pictures:
        header = path.read_bytes()[:33]
        depth, color_type, interlace = header[24], header[25], header[28]
        assert (depth, color_type, interlace) == (8, 6, 0), f'{path.name}: not 8-bit RGBA ({depth}, {color_type}, {interlace})'


def test_header_lettering_starts_at_the_disc_titles_left_edge_whatever_its_first_letter():
    """Bug class: lettering placed from the font's bearing starts anywhere in a two-unit span by first letter; the
    disc titles' ink starts between 28 and 31 units."""
    need('numpy')
    need('PIL')
    import title_plate
    from PIL import ImageFont
    font = ImageFont.truetype(str(ROOT / 'port/assets/fonts/OpenCE-Regular.ttf'), 120)
    for text in ('ABOUT', 'PASSWORD', 'TEAMS & HUD', 'OPEN SOURCE NOTICES', 'GAME', 'JOIN', 'LOBBY', 'XBOX'):
        letters = title_plate.set_lettering(text, font, 4, (title_plate.HEADER_UNITS * 4, 512 * 4))
        left = title_plate.lettering_extent(letters[..., 3] / 255, 4)[0]
        assert 28.0 <= left <= 31.0 and abs(left - title_plate.INK_LEFT) <= 0.5, f'{text}: ink starts at {left}'


def test_port_titles_take_their_text_from_menu_titles():
    """Bug class: one title's text kept in two tables drifts apart. port_settings.TITLES (the pictures ce_menus
    draws) is derived from menu_titles.VISR (the plates draw_headers draws), so every name it lists is in VISR."""
    import menu_titles
    import port_settings
    assert len(set(port_settings.PORT_TITLES)) == len(port_settings.PORT_TITLES)
    for name, text in port_settings.TITLES.items():
        assert menu_titles.VISR['xbox/' + name] == text, name


def test_generated_header_pictures_regenerate_byte_identical():
    """Bug class: a generated header PNG that no longer matches what tools/title_plate.py draws (an edit to the
    drawing, or a Pillow text layout that differs from machine to machine), so the next regeneration silently
    changes shipped pictures. Every text-set header must come out of header_picture identical to the committed one."""
    np = need('numpy')
    Image = need('PIL.Image')
    import title_plate
    texts = {path: text for path, text in title_plate.header_texts().items() if text is not None}
    assert len(texts) == 33
    for path, text in texts.items():
        committed = np.asarray(Image.open(path).convert('RGBA'))
        drawn = title_plate.header_picture(text)
        assert drawn.shape == committed.shape and np.array_equal(drawn, committed), f'{path.name}: differs from {text!r} redrawn'


def test_every_header_asset_is_shipped_and_no_header_svg_is_left():
    """Bug class: a header picture left behind when its screen changed: a disc-title PNG that titles.json no longer
    lists (never embedded, so it rots unseen), or a header SVG under port_svg that nothing draws any more."""
    listed = {entry['name'] for entry in json.loads((TITLES / 'titles.json').read_text())['assets']}
    orphans = sorted(path.name for path in TITLES.glob('*__header_*.png') if path.stem not in listed)
    assert orphans == [], f'header PNGs titles.json does not list: {orphans}'
    svgs = sorted(str(path.relative_to(MENUS)) for path in (MENUS / 'port_svg').rglob('header_*.svg'))
    assert svgs == [], f'header SVGs nothing draws: {svgs}'
