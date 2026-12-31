"""Standard rows keep tap bands contiguous and settings inside their viewport."""
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

import menu_geometry
from probekit import cc
from test_xbox_menus import generator

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'


def documents():
    return [ET.parse(p).getroot() for p in (MENUS / 'xbox').glob('*.xml')]


def test_pitch_constants():
    module = generator()
    assert module.COMFORTABLE_PITCH == 39
    assert not hasattr(module, 'COMPACT_PITCH')


def test_no_compact_variant_is_generated_or_listed():
    expected = {'main_menu.multiplayer_type_select.join_game',
                'main_menu.multiplayer_type_select.lobby',
                'main_menu.multiplayer_type_select.mp_map_select',
                'main_menu.settings_select.multiplayer_setup.playlist_select',
                'settings.controls_setup'}
    manifest = json.loads((MENUS / 'menus.json').read_text())['files']
    for name in expected:
        path = 'xbox/' + name + '.xml'
        assert (MENUS / path).is_file()
        assert path in manifest
    assert not list((MENUS / 'xbox').glob('*.compact.xml'))
    assert not [path for path in manifest if '.compact.' in path]


def test_menus_have_unique_definitions_and_tiled_tap_bands():
    roots = documents()
    definitions = [(e.tag, e.get('name')) for root in roots for e in root if e.get('name')]
    assert len(definitions) == len(set(definitions))
    widgets = {w.get('name'): w for root in roots for w in root.iter('widget')}
    bitmaps = {b.get('name'): b for root in roots for b in root.iter('bitmap')}
    pitch = 39
    seen = []
    for options in widgets.values():
        if options.get('type') != 'column_list' or options.get('name') in menu_geometry.OWN_GEOMETRY_ROW_LISTS:
            # the server browser and the Direct Link table keep their own geometry (asserted in test_menu_layout)
            continue
        rows = [c for c in options.findall('child')
                if re.fullmatch(r'(?:list_item_|server_item_)\d+',
                                c.get('widget').rsplit('/', 1)[-1])]
        if not rows:
            continue
        seen.append(options.get('name'))
        slots = sorted({int(c.get('y', 0)) for c in rows})
        assert all(b - a == pitch for a, b in zip(slots, slots[1:])), options.get('name')
        for child in rows:
            row = widgets[child.get('widget')]
            assert int(row.get('top', 0)) == 0
            assert int(row.get('height')) == pitch
            if row.get('bitmap'):
                heights = {f.get('height') for f in bitmaps[row.get('bitmap')].findall('frame')}
                # (padded option art is drawn taller than its band: tools/test_menu_row_bands.py checks the bands)
                assert all(int(height) >= 36 for height in heights)
        visible = int(options.get('visible_rows', len(slots)))
        assert slots[0] + visible * pitch <= 414
    # Every list built from standard rows, by name, so a list cannot drop out of this check unnoticed. The
    # lobby's eleven-row roster (lobby_list) left it when the approved K12 roster (decision S18) replaced it;
    # the roster entries have their own geometry, checked in test_xbox_menus.test_lobby_k12_roster_fits_its_panels.
    assert sorted(seen) == [
        'xbox/main_menu/multiplayer_type_select/lobby/player_profile_list',
        'xbox/main_menu/multiplayer_type_select/mp_map_select/mp_map_select_list_2',
        'xbox/main_menu/settings_select/multiplayer_setup/playlist_select/playlist_select_list',
    ]


def test_fixed_settings_fit_and_use_comfortable_tap_bands():
    module = generator()
    for page in module.PAGES:
        root = ET.parse(MENUS / 'xbox' / f'settings.{page}.xml')
        widgets = {w.get('name'): w for w in root.iter('widget')}
        options = next(w for w in widgets.values() if w.get('name').endswith('/options_menu'))
        rows = [c for c in options.findall('child')
                if 'button_bar' not in c.get('widget') and '/scroll_' not in c.get('widget')]
        slots = sorted({int(c.get('y')) for c in rows})
        # (a row that leads the list on a platform that drops the rows before it may skip past a place)
        assert all((b - a) % 39 == 0 for a, b in zip(slots, slots[1:]))
        slots = list(range(slots[0], slots[-1] + 1, 39))
        assert all(widgets[c.get('widget')].get('height') == '39' for c in rows)
        help_top = int(next(w for w in widgets.values() if w.get('name').endswith('/help')).get('top'))
        assert slots[0] + int(options.get('visible_rows', len(slots))) * 39 <= help_top


def test_comfortable_art_centers_labels_and_controls():
    root = ET.parse(MENUS / 'xbox/settings.audio_settings.xml')
    widgets = {w.get('name').rsplit('/', 1)[-1]: w for w in root.iter('widget')}
    row = widgets['op_volume']
    children = {c.get('widget').rsplit('/', 1)[-1]: c for c in row.findall('child')}
    # The art's band is centered in the 39-unit row: a 20-unit text line has
    # nine units above it.
    label = widgets['volume_label']
    assert int(children['volume_label'].get('y')) + int(label.get('text_y')) == 9
    spinner = widgets['volume_spinner']
    assert (int(children['volume_spinner'].get('y')) + int(spinner.get('top'))
            + int(spinner.get('text_y'))) == 9
    assert row.get('height') == '39'
    assert '/row_36/' in row.get('bitmap')


def test_runtime_draws_row_art_inside_the_tap_band(tmp_path):
    import subprocess

    if not cc.available():
        pytest.skip('A C compiler is required for the row drawing probe')
    source = (ROOT / 'source/interface/ui_widget.c').read_text()
    start = source.index('if (pc_menu_row_tall(widget->definition_tag_index))\n\t\t\tbounds.y1 = MIN(')
    clamp = source[start:source.index('\n\n', start)]
    harness = r'''
#include <assert.h>
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#include "menu_geometry.h"
typedef struct { short x0, y0, x1, y1; } rectangle2d;
/* the engine is told which widgets are tall rows (row="tall" in the menus' files, or a patch's rows="tall") */
static int tall_tag = 7;
static int pc_menu_row_tall(long tag) { return tag == tall_tag; }
static rectangle2d draw_bounds(const rectangle2d *tap, long tag) {
    struct { long definition_tag_index; } instance = { tag }, *widget = &instance;
    rectangle2d bounds = *tap;
    __CLAMP__
    return bounds;
}
int main(void) {
    rectangle2d tap = {0, 0, 512, 39};
    rectangle2d art = draw_bounds(&tap, 7);
    assert(art.y1 - art.y0 == 36 && tap.y1 - tap.y0 == 39);
    tap.y0 = 73; tap.y1 = 112;
    assert(draw_bounds(&tap, 7).y1 == 109);
    tap.y1 = 90;
    assert(draw_bounds(&tap, 7).y1 == 90);
    /* a widget nobody called a tall row keeps its bounds, whatever its picture is named */
    tap.y0 = 0; tap.y1 = 39;
    assert(draw_bounds(&tap, 8).y1 == 39);
    return 0;
}
'''.replace('__CLAMP__', clamp)
    path, binary = tmp_path / 'row.c', tmp_path / 'row'
    path.write_text(harness)
    cc.build([path], output=binary, extra_warnings=True, options=['-iquote', str(ROOT / 'port/linux/include')],
             port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_pause_settings_hub_uses_comfortable_rows():
    module = generator()
    root = ET.parse(MENUS / 'xbox/settings.xml')
    widgets = {w.get('name'): w for w in root.iter('widget')}
    bitmaps = {b.get('name'): b for b in ET.parse(MENUS / 'xbox/bitmaps.xml').iter('bitmap')}
    options = widgets['xbox/settings/settings_list']
    rows = module.density_rows(options, widgets)
    assert len(rows) == len(module.HUB_ROWS)
    slots = sorted({int(c.get('y')) for c in rows})
    assert slots == [78 + i * 39 for i in range(len(slots))]
    for child in rows:
        row = widgets[child.get('widget')]
        assert row.get('height') == '39'
        assert row.get('text_y') == '8'
        assert '/row_36/' in row.get('bitmap')
        assert all(f.get('height') == '36' for f in bitmaps[row.get('bitmap')].findall('frame'))
    # The short hub has the same rows in both runtime density selections.
    assert not (MENUS / 'xbox/settings.compact.xml').exists()


def test_png_only_row_frames_carry_height_and_offset():
    import re
    xml = (ROOT / 'port/assets/menus/xbox/bitmaps.xml').read_text()
    # (every tall row's frame that is a PNG of ours, with no frame of the map's, is drawn at its band's size; the
    # map-kind chooser's was the last such row, so today the frames are checked wherever the generator writes one)
    blocks = re.findall(r'<bitmap name="xbox/bitmaps/row_36/[^"]+">(.*?)</bitmap>', xml, re.S)
    assert blocks, 'the tall rows have their art'
    frames = [f for block in blocks for f in re.findall(r'<frame [^>]*/>', block) if 'map=' not in f]
    # (sized from the band each PNG has: tools/test_menu_row_bands.py checks where the bands land)
    assert all(re.search(r'height="\d+"', f) for f in frames)
    reader = (ROOT / 'port/linux/src/menu_files.c').read_text()
    assert '(frame.x || frame.y) && !frame.width' in reader


def test_pause_buttons_are_comfortable_rows():
    source = (ROOT / 'port/linux/game/menu_tags.c').read_text()
    assert '#define PAUSE_ROW_PITCH 39' in source
    assert '#define PAUSE_ROW_BITMAP "pause/pause_row"' in source
    bitmaps = {b.get('name'): b for b in ET.parse(MENUS / 'xbox/bitmaps.xml').iter('bitmap')}
    assert all(f.get('height') == '36' and f.get('width') == '232' for f in bitmaps['pause/pause_row'].findall('frame'))
    # the pause box holds its 39-unit rows plus the stock 89 units of margin and legend
    import port_settings
    assert [port_settings.pause_box_height(n) for n in port_settings.PAUSE_BOX_BUTTONS] == [206, 245]
    # and its art is exactly that tall: a split view fits the box by its picture's height (ui_widget_menu_content)
    for side in ('left', 'center', 'right'):
        frames = bitmaps[f'pause/pausebox_{side}'].findall('frame')
        assert [int(f.get('height')) for f in frames] == [206, 245]


def test_tall_rows_are_said_outright_and_never_guessed_from_a_name():
    """Every generated row that draws the tall art says row="tall", and the engine has no name test left."""
    tall, untold = 0, []
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        for widget in ET.parse(path).getroot().iter('widget'):
            art = '/row_36/' in (widget.get('bitmap') or '')
            tall += widget.get('row') == 'tall'
            if art != (widget.get('row') == 'tall'):
                untold.append((path.name, widget.get('name')))
    assert tall > 100 and untold == []
    for name in ('source/interface/ui_widget.c', 'port/linux/game/menu_tags.c', 'port/linux/game/menu_functions.c'):
        assert 'row_36' not in (ROOT / name).read_text(errors='replace'), name
