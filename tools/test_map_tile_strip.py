"""The map picker's tile strip, as the generated menu files ship it.

Bug class: a screen part whose place is written twice, or tuned for one screen, and drifts. The Nov 18 build of this
screen kept the strip's numbers in the generator and again in the engine, shrank the row above the strip (then the
map-kind chooser, now the chip row) to a row of its own height, and found its widgets in the engine by name. Everything here is read from the shipped files and from
tools/menu_geometry.py, the one place the numbers live (the engine's copy is the generated menu_geometry.h, which
halo_ui_grid.h reads and port/ios/tests/menu_grid_probe.c checks the arithmetic of):

- the chip row's band ends where the first row's tall band ends, and the list's own rows (the difficulty step's)
  start under it;
- the chip row's band, the strip, the info lines and the button bar's rule never overlap, so nothing on the screen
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
import test_menu_tap_targets as tap_targets
import xbox_menu_art

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
BASE = 'xbox/main_menu/multiplayer_type_select/mp_map_select'
LIST = BASE + '/mp_map_select_list_2'
# the strip's tile shapes (menu_geometry MAP_GRID_*): (path, name prefix, tile width, tiles), in the strip's order
SHAPES = [(BASE, 'map_grid', g.MAP_GRID_TILE_WIDTH, g.MAP_GRID_SLOTS),
          (BASE + '/wide', 'map_grid_wide', g.MAP_GRID_WIDE_TILE_WIDTH, g.MAP_GRID_WIDE_SLOTS)]


def roots():
    return [ET.parse(path).getroot() for path in sorted((MENUS / 'xbox').glob('*.xml'))]


def widgets():
    return {w.get('name'): w for root in roots() for w in root.iter('widget')}


def box(widget):
    left, top = int(widget.get('left', 0)), int(widget.get('top', 0))
    return left, top, left + int(widget.get('width')), top + int(widget.get('height'))


def chip_band(all_widgets):
    """the Map screen's chip row's band: the top of its chips' tap areas to their bottom"""
    row = all_widgets[BASE + '/map_chips']
    places = [(int(c.get('y')), int(c.get('y')) + int(all_widgets[c.get('widget')].get('height')))
              for c in row.findall('child')]
    assert places, 'the Map screen has its chip row'
    return min(top for top, _ in places), max(bottom for _, bottom in places)


def test_the_chip_row_is_in_the_first_rows_band_and_the_rows_start_under_it():
    all_widgets = widgets()
    assert chip_band(all_widgets) == (g.MAP_CHIP_Y, g.MAP_CHIP_Y + g.CHIP_HEIGHT)
    # (the list's first child is its first numbered row: nothing above the strip is the list's)
    first = all_widgets[LIST].findall('child')[0]
    assert first.get('widget') == BASE + '/list_item_1'
    assert (int(first.get('x')), int(first.get('y'))) == (g.MAP_GRID_X, g.CHIP_ROW_CONTENT_TOP)
    tall = {w.get('height') for w in all_widgets.values() if w.get('row') == 'tall'}
    assert tall == {str(g.COMFORTABLE_PITCH)}, 'every tall row has the one tap band'


def test_the_screens_bands_do_not_overlap_and_end_above_the_bar():
    all_widgets = widgets()
    rows = all_widgets[LIST]
    chips = chip_band(all_widgets)
    grid = box(all_widgets[BASE + '/map_grid'])
    info = (g.MAP_GRID_X, g.MAP_GRID_INFO_Y, g.MAP_GRID_X + g.MAP_GRID_WIDTH, g.MAP_GRID_INFO_Y + g.MAP_GRID_INFO_HEIGHT)
    bands = [chips, (grid[1], grid[3]), (info[1], info[3]), (g.RULE_Y, g.LEGEND_Y)]
    assert bands == sorted(bands)
    for (_, end), (start, _) in zip(bands, bands[1:]):
        assert end <= start, bands
    # the info lines' text stays inside their box, and inside the whole columns' span
    for leaf in ('map_grid_info_name', 'map_grid_info_facts', 'map_grid_info_words'):
        left, top, right, bottom = box(all_widgets[f'{BASE}/{leaf}'])
        assert info[0] <= left and right <= info[2] and info[1] <= top and bottom <= info[3], leaf
    # none is a row on the list's pitch: each is placed by its own bounds
    for leaf in ('map_grid', 'map_grid_info_name', 'map_grid_info_facts', 'map_grid_info_words'):
        placed = rows.find(f'child[@widget="{BASE}/{leaf}"]')
        assert placed is not None and placed.get('y') is None and placed.get('x') is None, leaf


def test_the_strip_is_its_frame_and_holds_the_tiles_the_arithmetic_shows():
    all_widgets = widgets()
    grid = all_widgets[BASE + '/map_grid']
    assert grid.get('strip') == 'fade'
    assert box(grid) == (g.MAP_GRID_X - g.MAP_GRID_PEEK, g.MAP_GRID_Y,
                         g.MAP_GRID_X + g.MAP_GRID_WIDTH + g.MAP_GRID_PEEK, g.MAP_GRID_Y + g.MAP_GRID_HEIGHT)
    children = [c.get('widget') for c in grid.findall('child')]
    expected = []
    for base, prefix, _, slots in SHAPES:
        expected += [f'{base}/{prefix}_tile_{slot}' for slot in range(slots)] + [f'{base}/{prefix}_focus']
    assert children == expected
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


def test_the_engine_finds_the_strips_tiles_by_their_role_not_by_their_names():
    """every tile and focus outline of the strip carries its role (map_tile="<shape> <slot>|focus", halo_menu_meta.h),
    nothing else does, and the engine never builds a tile's name to find it"""
    all_widgets = widgets()
    grid = all_widgets[BASE + '/map_grid']
    expected = {}
    for (base, prefix, _, slots), shape in zip(SHAPES, ('narrow', 'wide')):
        expected.update({f'{base}/{prefix}_tile_{slot}': f'{shape} {slot}' for slot in range(slots)})
        expected[f'{base}/{prefix}_focus'] = f'{shape} focus'
    assert {c.get('widget'): all_widgets[c.get('widget')].get('map_tile') for c in grid.findall('child')} == expected
    assert {name for name, w in all_widgets.items() if w.get('map_tile')} == set(expected)
    source.assert_reaches(ROOT / 'port/linux/game/menu_functions.c', 'map_grid_tile', 'map_tile_slot', depth=1)


def test_the_wide_shape_is_a_short_lists_option_of_the_same_strip():
    """the grid option (halo_ui_grid.h halo_ui_map_grid_for, run by the probe below): a list of at most
    MAP_GRID_WIDE_MAX_ENTRIES maps shows tiles 1.5x as wide, in the same rows and height, in the same frame with the
    same left edge (the wider tiles' columns end at another place, so the right peek is what the frame has left)"""
    assert 2 * g.MAP_GRID_WIDE_TILE_WIDTH == 3 * g.MAP_GRID_TILE_WIDTH
    assert g.MAP_GRID_WIDE_COLUMNS * g.MAP_GRID_ROWS <= g.MAP_GRID_WIDE_MAX_ENTRIES <= g.MAP_GRID_WIDE_SLOTS
    wide_whole = g.MAP_GRID_WIDE_COLUMNS * (g.MAP_GRID_WIDE_TILE_WIDTH + g.MAP_GRID_GAP) - g.MAP_GRID_GAP
    assert g.MAP_GRID_WIDE_WIDTH == wide_whole
    assert (g.MAP_GRID_PEEK + g.MAP_GRID_WIDE_WIDTH + g.MAP_GRID_WIDE_PEEK_FAR ==
            g.MAP_GRID_PEEK + g.MAP_GRID_WIDTH + g.MAP_GRID_PEEK)
    assert set(xbox_menu_art.map_grid_tile_shapes()) == {prefix for _, prefix, _, _ in SHAPES}


def test_a_tile_is_a_tap_target_with_a_cropped_picture_and_art_of_its_size():
    for shape in SHAPES:
        check_tile_shape(*shape)
    all_widgets = widgets()
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')}
    # the wide tiles show the 2:1 rendered pictures the server browser's preview shows, the engine setting each map's
    wide = all_widgets[BASE + '/wide/map_grid_picture']
    assert box(wide) == (0, 0, g.MAP_GRID_WIDE_TILE_WIDTH, g.MAP_GRID_TILE_HEIGHT)
    frame = bitmaps[wide.get('bitmap')].find('frame')
    # (the stand-in frame the engine replaces is the disc's 541x271 box; the rendered pictures are 512x256)
    assert abs(int(frame.get('width')) / int(frame.get('height')) - 2) < 0.01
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
    assert set(xbox_menu_art.map_grid_shapes()) == {
        prefix + leaf for _, prefix, _, _ in SHAPES for leaf in ('_focus', '_no_art', '_shade')}


def check_tile_shape(base, prefix, width, slots):
    all_widgets = widgets()
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')}
    size = (str(width), str(g.MAP_GRID_TILE_HEIGHT))
    # every tile is a tap target, so the every-screen sweep holds it to g.MIN_TAP_POINTS at each device's real scale
    swept = tap_targets.tappables()
    assert all(f'{base}/{prefix}_tile_{slot}' in swept for slot in range(slots))
    for slot in range(slots):
        tile = all_widgets[f'{base}/{prefix}_tile_{slot}']
        assert (tile.get('width'), tile.get('height')) == size
        assert {on.get('event'): on.get('run') for on in tile.findall('on')} == {
            'a': 'emit custom activation event', 'start': 'emit custom activation event'}
        parts = {c.get('widget').rsplit('/', 1)[-1]: c for c in tile.findall('child')}
        assert list(parts) == ['map_grid_picture', 'map_grid_shade', 'map_grid_name', 'map_grid_no_art',
                               'map_grid_empty']
        # the shade is the tile's foot, and the name is on it
        shade = all_widgets[base + '/map_grid_shade']
        assert int(parts['map_grid_shade'].get('y')) + int(shade.get('height')) == g.MAP_GRID_TILE_HEIGHT
        name = all_widgets[base + '/map_grid_name']
        assert int(parts['map_grid_name'].get('y')) >= int(parts['map_grid_shade'].get('y'))
        assert int(parts['map_grid_name'].get('y')) + int(name.get('height')) <= g.MAP_GRID_TILE_HEIGHT
        assert int(parts['map_grid_name'].get('x')) + int(name.get('width')) <= width
    # the strip's own art is drawn at the size it was drawn for (4x pictures, placed at their size in units)
    glow = xbox_menu_art.MAP_GRID_GLOW
    expected = {
        f'{prefix}_focus': (width + 2 * glow, g.MAP_GRID_TILE_HEIGHT + 2 * glow),
        f'{prefix}_no_art': (width, g.MAP_GRID_TILE_HEIGHT),
        f'{prefix}_shade': (width, g.MAP_GRID_LABEL_HEIGHT),
    }
    for name, (width, height) in expected.items():
        widget = all_widgets[f'{base}/{name}' if name.endswith('_focus') else f'{base}/map_grid' + name[len(prefix):]]
        assert (int(widget.get('width')), int(widget.get('height'))) == (width, height), name
        frame = bitmaps[widget.get('bitmap')].find('frame')
        assert (int(frame.get('width')), int(frame.get('height'))) == (width, height), name
        assert (frame.get('x'), frame.get('y')) == ('0', '0'), name
        assert menu_png.size(str(MENUS / frame.get('png'))) == (4 * width, 4 * height), name
    # the outline surrounds the tile it is moved to
    focus = all_widgets[f'{base}/{prefix}_focus']
    assert box(focus) == (-glow, -glow, width + glow, g.MAP_GRID_TILE_HEIGHT + glow)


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


def test_only_the_tiles_pictures_take_the_whole_of_a_maps_bitmap():
    """Bug class: a role decided by a name. The tile's picture and its empty-slot picture each need every frame of a
    game bitmap; that is declared on the bitmaps that need it (whole="true"), never read off a bitmap's name, so the
    other screens that show a map picture keep the bitmap they had."""
    bitmaps = [b for root in roots() for b in root.iter('bitmap')]
    whole = [b for b in bitmaps if b.get('whole') is not None]
    assert whole and all(b.get('whole') == 'true' for b in whole)
    for bitmap in whole:
        frames = bitmap.findall('frame')
        assert len(frames) == 1 and frames[0].get('map') and frames[0].get('png'), bitmap.get('name')
    names = {b.get('name') for b in whole}
    users = {name for name, widget in widgets().items() if widget.get('bitmap') in names}
    assert users == {BASE + '/map_grid_picture', BASE + '/map_grid_empty', BASE + '/wide/map_grid_empty'}, users


def test_the_strip_draws_a_full_page_and_placeholders_are_not_items():
    """The product rule since Dec 5: the strip always shows at least 8 thumbnails; past the kind's maps they are
    empty slots (Dec 6: the empty-slot picture, not the unknown map's: tools/test_map_art.py). The rule and its counts
    (0, 1, 7, 8, 9) are halo_ui_grid.h's, run by the probe below. Here: the geometry's page is 8 and the strip has a
    widget for every tile of it, and the screen's code draws by the rule and shows each tile by its art, which
    disables what is no item (a disabled widget takes no event, holds no focus and does not bring SELECT back:
    test_menu_bar_scope.py)."""
    assert g.MAP_GRID_COLUMNS * g.MAP_GRID_ROWS == 8 <= g.MAP_GRID_SLOTS
    functions = ROOT / 'port/linux/game/menu_functions.c'
    for needle in ('halo_ui_grid_tiles(', 'halo_ui_grid_placeholder(', 'map_tile_show('):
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


def test_the_grid_header_links_in_the_game_unit_with_no_libm_symbol_it_cannot_declare(tmp_path=None):
    """Bug class: a shared header calls a C99 libm name that the Linux game unit (gnu89, `__STRICT_ANSI__`) cannot see.
    glibc leaves out the isfinite macro there, so the call is an undefined symbol (the Linux release link failed on it). The header is built the
    game's way, implicit declarations are errors, and the object may not ask for isfinite."""
    with tempfile.TemporaryDirectory() as scratch:
        unit = Path(tmp_path or scratch) / 'grid_game_unit.c'
        unit.write_text('#include "halo_ui_grid.h"\n'
                        'int grid_game_unit(const struct halo_ui_grid *grid, float x, float y, float scroll, int count)\n'
                        '{ int begin = 0, end = 0; halo_ui_grid_visible_columns(grid, scroll, count, &begin, &end);\n'
                        '  return halo_ui_grid_settled_first(grid, scroll, count) + halo_ui_grid_can_step(grid, 1, scroll, count)\n'
                        '       + halo_ui_grid_hit_test(grid, x, y, count, scroll) + begin + end; }\n')
        obj = Path(tmp_path or scratch) / 'grid_game_unit.o'
        cc.build([unit], output=obj, product='object', game_unit=True, includes=[ROOT / 'port/runtime/include'],
                 warnings=['error=implicit-function-declaration'])
        symbols = subprocess.run(['nm', str(obj)], capture_output=True, text=True, check=True).stdout
        undefined = [line.split()[-1] for line in symbols.splitlines() if line.strip().startswith('U ')]
        assert not [name for name in undefined if name in ('isfinite',)], undefined


def test_no_game_unit_header_names_a_libm_function_the_game_unit_cannot_declare():
    """The compile test above only fails where glibc is the libc (the Linux release build); this scan holds on every host:
    the halo_ui_*.h headers the game unit includes call the compiler builtins, never the C99 classification macros (isfinite, isnan, ...), which glibc leaves out there"""
    import re
    names = re.compile(r'(?<![\w])(isfinite|isnan|isinf|isnormal|signbit|fpclassify)\s*\(')
    found = []
    for header in sorted((ROOT / 'port/runtime/include').glob('halo_ui_*.h')):
        for number, line in enumerate(header.read_text().splitlines(), 1):
            code = line.split('//')[0]
            if not code.lstrip().startswith(('*', '/*', '#define')) and names.search(code):
                found.append(f'{header.name}:{number}: {line.strip()}')
    assert not found, found


STRIP_ARROWS_PREAMBLE = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "halo_ui_strip_arrows.h"
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
typedef struct { short y0, x0, y1, x1; } rectangle2d;
typedef struct { short x, y; } point2d;
struct tag_reference { long index; };
struct ui_widget_definition { rectangle2d bounds, list_header_bounds, list_footer_bounds;
	struct tag_reference list_header_bitmap, list_footer_bitmap; };
struct widget_instance { int definition_tag_index; short horizontal_offset, vertical_offset; };
struct bitmap_data { int frame; int side; };
static struct ui_widget_definition definition;
static struct ui_widget_definition *ui_widget_definition_get(int index) { (void)index; return &definition; }
struct halo_menu_screen { long x0, y0, x1, y1, safe_x0, safe_y0, safe_x1, safe_y1; };
static void halo_screen_menu_screen_rect(int zoomed, struct halo_menu_screen *screen)
{ (void)zoomed; *screen = (struct halo_menu_screen){ -60, 0, 700, 480, -50, 0, 690, 480 }; }
static int controls;
static int halo_menu_pointer_controls(void) { return controls; }
enum { _ui_mouse_target_carousel_peek = 3, _ui_mouse_target_strip_arrow = 4 };
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind, button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 8
static struct ui_mouse_target ui_mouse_targets[UI_MOUSE_MAXIMUM_TARGETS];
static int ui_mouse_target_count;
/* the screen's answer (menu_functions.c's, from halo_ui_grid.h): which sides can step, and each arrow's x */
static int can_left, can_right;
static float asked_limit_x0, asked_limit_x1;
static boolean ui_widget_port_strip_arrow_x(struct widget_instance *strip, int side, float width, float limit_x0,
	float limit_x1, float *x)
{
	(void)strip;
	asked_limit_x0 = limit_x0;
	asked_limit_x1 = limit_x1;
	*x = side < 0 ? 10.0f - width : 600.0f;
	return side < 0 ? can_left : can_right;
}
static struct bitmap_data bitmaps[2][2];
static struct bitmap_data *bitmap_group_get_bitmap_from_sequence(long group, long sequence, long frame)
{ (void)sequence; return &bitmaps[group][frame]; }
static struct { int side, frame; rectangle2d bounds; } drawn[4];
static int drawn_count;
static void ui_list_arrow_draw(struct bitmap_data *bitmap, rectangle2d *bounds, rectangle2d *clip, real alpha)
{ (void)clip; (void)alpha; drawn[drawn_count].side = bitmap->side; drawn[drawn_count].frame = bitmap->frame;
  drawn[drawn_count++].bounds = *bounds; }
'''

STRIP_ARROWS_CHECKS = r'''
int main(void)
{
	struct widget_instance strip = { 0, 0, 7 };
	point2d offset = { 40, 3 };
	short flash = 0;
	int side, frame;

	for (side = 0; side < 2; side++)
		for (frame = 0; frame < 2; frame++)
			bitmaps[side][frame] = (struct bitmap_data){ frame, side ? 1 : -1 };
	definition.list_header_bitmap.index = 0;
	definition.list_footer_bitmap.index = 1;
	definition.list_header_bounds = (rectangle2d){ 131, 0, 301, 18 };
	definition.list_footer_bounds = (rectangle2d){ 131, 0, 301, 35 };
	/* the first column, a middle one and the last: only the arrows toward more columns, on every input but touch
	(controls 2); each the definition's size, at the screen's x for it moved by the screen's offset, its height the
	definition's moved by the offset and the strip's own */
	for (controls = 0; controls <= 2; controls++)
	{
		int ends[3][2] = { { 0, 1 }, { 1, 1 }, { 1, 0 } }, at;

		for (at = 0; at < 3; at++)
		{
			can_left = ends[at][0];
			can_right = ends[at][1];
			ui_mouse_target_count = drawn_count = 0;
			ui_large_arrows_draw(&strip, &definition, NULL, offset, 1.0f, ui_strip_arrow_bounds, &flash);
			ui_mouse_note_large_arrows(&strip, offset, ui_strip_arrow_bounds, _ui_mouse_target_strip_arrow);
			assert(drawn_count == ui_mouse_target_count);
			assert(drawn_count == (controls == 2 ? 0 : can_left + can_right));
			for (int index = 0; index < ui_mouse_target_count; index++)
			{
				struct ui_mouse_target *target = &ui_mouse_targets[index];
				rectangle2d bounds = target->bounds;

				assert(target->widget == &strip && target->kind == _ui_mouse_target_strip_arrow);
				assert(target->button_index == drawn[index].side);
				assert(bounds.x0 == drawn[index].bounds.x0 && bounds.y0 == drawn[index].bounds.y0);
				assert(bounds.y0 == 131 + 3 + 7 && bounds.y1 == 301 + 3 + 7);
				if (target->button_index < 0)
					assert(can_left && bounds.x0 == 10 - 18 + 40 && bounds.x1 - bounds.x0 == 18);
				else
					assert(can_right && bounds.x0 == 600 + 40 && bounds.x1 - bounds.x0 == 35);
			}
			/* (the screen is asked within the safe area, in the strip's units: without the screen's offset) */
			if (controls != 2)
				assert(asked_limit_x0 == -50 - 40 && asked_limit_x1 == 690 - 40);
		}
	}
	/* a step's mark draws its side's arrow pressed, then at rest */
	controls = 0;
	can_left = can_right = 1;
	flash = halo_ui_strip_arrow_flash(1);
	drawn_count = 0;
	ui_large_arrows_draw(&strip, &definition, NULL, offset, 1.0f, ui_strip_arrow_bounds, &flash);
	assert(drawn_count == 2 && drawn[0].side == -1 && drawn[0].frame == 0 && drawn[1].side == 1 && drawn[1].frame == 1);
	flash = 0;
	drawn_count = 0;
	ui_large_arrows_draw(&strip, &definition, NULL, offset, 1.0f, ui_strip_arrow_bounds, &flash);
	assert(drawn[0].frame == 0 && drawn[1].frame == 0);
	puts("strip arrows probe: ok");
	return 0;
}
'''


def test_the_strips_arrows_in_the_engine(tmp_path=None):
    """The tile strip's large arrows as ui_widget.c draws them and makes them targets: the carousel's drawing
    (ui_large_arrows_draw) and target noting (ui_mouse_note_large_arrows), with the strip's bounds
    (ui_strip_arrow_bounds): an arrow only toward more columns, at both ends and in the middle, on every input but
    touch, each where the screen's code puts it (halo_ui_grid_arrow_x, checked in menu_grid_probe.c), drawn and
    clickable in the same place, pressed after a step that way."""
    widget = (ROOT / 'source/interface/ui_widget.c').read_text()
    names = ('ui_large_arrows_for_input', 'ui_strip_arrow_bounds', 'ui_large_arrows_draw', 'ui_mouse_note_large_arrows')
    program = '\n'.join((STRIP_ARROWS_PREAMBLE,
                         *(source.function_in(widget, name, 'ui_widget.c') for name in names), STRIP_ARROWS_CHECKS))
    source.assert_extraction_closed(widget, program, names, 'ui_widget.c')
    with tempfile.TemporaryDirectory() as scratch:
        probe = Path(tmp_path or scratch) / 'strip-arrows-probe.c'
        binary = probe.with_suffix('')
        probe.write_text(program)
        cc.build([probe], output=binary, includes=[ROOT / 'port/runtime/include'], extra_warnings=True,
                 sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)


def test_the_strips_arrows_are_drawn_after_its_tiles_and_step_it():
    """A strip draws its arrows after its tiles, as the carousel draws its after its cards (one pushed against the
    screen's edge would otherwise sit under a peek); a click on one goes to the screen's code, which steps the strip
    a column with the rule a tap on a peek uses, and the screen's answers come from halo_ui_grid.h."""
    widget = ROOT / 'source/interface/ui_widget.c'
    render = source.function(widget, 'ui_strip_render')
    assert source.calls_in_order(render, 'widget_instance_render_recursive(strip', 'ui_large_arrows_draw(strip',
                                 'ui_mouse_note_large_arrows(strip'), 'the arrows draw after the tiles'
    source.assert_reaches(widget, 'ui_widgets_process_mouse', 'ui_widget_port_strip_step(', depth=0)
    functions = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(functions, 'ui_widget_port_strip_arrow_x', 'halo_ui_grid_can_step(', depth=0)
    source.assert_reaches(functions, 'ui_widget_port_strip_arrow_x', 'halo_ui_grid_arrow_x(', depth=0)
    source.assert_reaches(functions, 'ui_widget_port_strip_step', 'halo_ui_grid_strip_step_toward(', depth=0)
    source.assert_reaches(ROOT / 'port/runtime/include/halo_ui_grid.h', 'halo_ui_grid_tap',
                          'halo_ui_grid_strip_step_toward(', depth=0)


def test_every_built_in_map_name_fits_one_line_on_the_wide_tile_at_the_named_scale():
    """Steve Dec 15: tile names use one size (g.MAP_GRID_NAME_TEXT_SCALE_PERCENT of small_ui), chosen so that every
    built-in name is one line on the wide tile. Measured with the engine's own rule (menu_text_metrics.layout, the
    strict wrap rule): a scaled widget lays out in a box enlarged by 1/scale, rounded, as ui_widget.c does."""
    import re
    import menu_text_metrics as tm
    scale = g.MAP_GRID_NAME_TEXT_SCALE_PERCENT / 100.0
    box_width = g.MAP_GRID_WIDE_TILE_WIDTH - 2 * g.map_grid_name_inset(g.MAP_GRID_WIDE_TILE_WIDTH)
    layout_width = int(box_width / scale + 0.5)
    layout_height = int(g.MAP_GRID_NAME_HEIGHT / scale + 0.5)
    assert layout_height >= 2 * tm.line_height('ui\\small_ui'), 'wrapping stays on'
    names = re.findall(r'\{ "\w+", "([^"]+)", STOCK_MAP_(?!INTERFACE)',
                       (ROOT / 'port/runtime/stock_maps.h').read_text())
    assert len(names) >= 25, names
    for name in names:
        lines, complete = tm.layout('ui\\small_ui', name, layout_width, True)
        assert len(lines) == 1 and complete, (name, lines, layout_width)
    # the standard tile keeps the two-line wrap for long names
    assert g.map_grid_name_inset(g.MAP_GRID_TILE_WIDTH) == g.MAP_GRID_NAME_INSET
    assert g.MAP_GRID_NAME_LINES == 2


def test_no_text_is_scaled_except_the_named_tile_name_scale():
    scaled = {path: w.get('text_scale') for path, w in widgets().items() if w.get('text_scale')}
    assert scaled, 'the tile names carry the scale'
    assert set(scaled.values()) == {str(g.MAP_GRID_NAME_TEXT_SCALE_PERCENT)}, scaled
    assert all(path.rsplit('/', 1)[-1] in ('map_grid_name', 'map_grid_no_art_name') for path in scaled), scaled


if __name__ == '__main__':
    for name, test in sorted(globals().items()):
        if name.startswith('test_'):
            test()
