"""The two "?" pictures, each with its own meaning (halo_ui_map_art.h).

Bug class: one picture standing for two things. The Map screen's strip padded its page with the unknown-map picture
(a "?" over a gridded map), the picture that also stands for a real map with no thumbnail, so a player could not tell
an empty slot from a map. Now a map with no picture of its own shows the unknown-map picture and stays a map
(selectable, named), and a slot with no map shows the empty-slot picture (a "?" on the plain blue gradient) and is no
item. Both pictures are named once, in tools/menu_geometry.py (MAP_UNKNOWN_PICTURE, MAP_EMPTY_SLOT_PICTURE), which the
generated menus and the engine (menu_geometry.h) read; the strip and the server browser set a map's picture through
the one engine function, ui_widget_port_map_picture_set.

The probe runs the production rule, the engine's picture setter (ui_widget.c) and the strip's tile parts
(menu_functions.c's "map art" region) against fakes of the game's bitmaps."""
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree as ET

import menu_geometry as g

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus/xbox'
BASE = 'xbox/main_menu/multiplayer_type_select/mp_map_select'

HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#include "halo_ui_map_art.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MENU_MAP_UNKNOWN_FRAME %(unknown)d
#define MENU_MAP_EMPTY_SLOT_FRAME %(empty)d
struct bitmap_data { int unused; };
struct ui_widget_definition { struct { long index; } background_bitmap; };
struct widget_instance {
    char const *name;
    long definition_tag_index;
    struct widget_instance *child, *next;
    boolean visible, disabled;
    struct { short current_frame_index; } animation;
    wchar_t text[64];
};
/* the game's bitmaps: tag 1 the map pictures (frames 0..MENU_MAP_UNKNOWN_FRAME), tag 2 none at all */
static struct bitmap_data a_picture;
static struct ui_widget_definition definitions[3] = { { { NONE } }, { { 1 } }, { { 2 } } };
static struct ui_widget_definition *ui_widget_definition_get(long tag) { return &definitions[tag]; } /* fake: the probe's widgets */
static struct bitmap_data *bitmap_group_get_bitmap_from_sequence(long tag, int sequence, short frame)
{ (void)sequence; return tag == 1 && frame >= 0 && frame <= MENU_MAP_UNKNOWN_FRAME ? &a_picture : NULL; } /* fake: tag 1 has the disc's frames */
/* custom_edition_maps.c: display index 20 is a custom map with a rendered picture, 21 one without; any other frame
above the disc's is moved to the unknown one */
static struct bitmap_data *custom_edition_maps_picture(long tag, short *frame)
{
    if (tag != 1 || (*frame >= 0 && *frame <= MENU_MAP_UNKNOWN_FRAME))
        return NULL;
    boolean rendered = *frame == 20;
    *frame = MENU_MAP_UNKNOWN_FRAME;
    return rendered ? &a_picture : NULL;
} /* fake: two custom maps */
static struct widget_instance *named(struct widget_instance *parent, char const *name, long nth)
{
    (void)nth;
    for (struct widget_instance *child = parent ? parent->child : NULL; child; child = child->next)
        if (!strcmp(child->name, name))
            return child;
    return NULL;
}
static void visible_set(struct widget_instance *widget, boolean visible) { if (widget) widget->visible = visible; }
static void text_set(struct widget_instance *widget, wchar_t const *text) { if (widget) wcsncpy(widget->text, text, 63); }
/* PRODUCTION */
static struct widget_instance tile, parts[6];
static char const *const part_names[] = { "map_grid_picture", "map_grid_name", "map_grid_shade", "map_grid_no_art",
    "map_grid_no_art_name", "map_grid_empty" };
static struct widget_instance *part(char const *name) { return named(&tile, name, 0); }
static void make_tile(void)
{
    memset(&tile, 0, sizeof(tile)); memset(parts, 0, sizeof(parts));
    tile.name = "tile"; tile.child = &parts[0];
    for (int i = 0; i < 6; i++) { parts[i].name = part_names[i]; parts[i].next = i < 5 ? &parts[i + 1] : NULL; }
    parts[0].definition_tag_index = 1;
}
int main(void)
{
    /* the rule */
    assert(halo_ui_map_art(0, 1, 1) == HALO_UI_MAP_ART_EMPTY_SLOT && halo_ui_map_art(0, 0, 0) == HALO_UI_MAP_ART_EMPTY_SLOT);
    assert(halo_ui_map_art(1, 1, 0) == HALO_UI_MAP_ART_PICTURE);
    assert(halo_ui_map_art(1, 0, 1) == HALO_UI_MAP_ART_UNKNOWN_MAP && halo_ui_map_art(1, 0, 0) == HALO_UI_MAP_ART_BARE);
    assert(!halo_ui_map_art_is_item(HALO_UI_MAP_ART_EMPTY_SLOT) && halo_ui_map_art_is_item(HALO_UI_MAP_ART_UNKNOWN_MAP));
    /* the setter: a disc map's own frame, a custom map's rendered picture, a custom map with none, a map no one has */
    make_tile();
    assert(ui_widget_port_map_picture_set(part("map_grid_picture"), 3) == HALO_UI_MAP_ART_PICTURE);
    assert(part("map_grid_picture")->animation.current_frame_index == 3);
    assert(ui_widget_port_map_picture_set(part("map_grid_picture"), 20) == HALO_UI_MAP_ART_PICTURE);
    assert(part("map_grid_picture")->animation.current_frame_index == 20);
    assert(ui_widget_port_map_picture_set(part("map_grid_picture"), 21) == HALO_UI_MAP_ART_UNKNOWN_MAP);
    assert(part("map_grid_picture")->animation.current_frame_index == MENU_MAP_UNKNOWN_FRAME);
    assert(ui_widget_port_map_picture_set(part("map_grid_picture"), MENU_MAP_UNKNOWN_FRAME) == HALO_UI_MAP_ART_UNKNOWN_MAP);
    /* (no map pictures in the player's game at all: nothing to draw) */
    part("map_grid_picture")->definition_tag_index = 2;
    assert(ui_widget_port_map_picture_set(part("map_grid_picture"), 3) == HALO_UI_MAP_ART_BARE);
    /* the tile: a map with no picture is a named, selectable map on the unknown-map picture */
    make_tile();
    map_tile_show(&tile, HALO_UI_MAP_ART_UNKNOWN_MAP, L"Immure");
    assert(!tile.disabled && part("map_grid_picture")->visible && part("map_grid_name")->visible);
    assert(!part("map_grid_empty")->visible && !part("map_grid_no_art")->visible);
    assert(!wcscmp(part("map_grid_name")->text, L"Immure"));
    /* an empty slot is the empty-slot picture alone, and no item */
    make_tile();
    map_tile_show(&tile, HALO_UI_MAP_ART_EMPTY_SLOT, L"");
    assert(tile.disabled && part("map_grid_empty")->visible);
    assert(part("map_grid_empty")->animation.current_frame_index == MENU_MAP_EMPTY_SLOT_FRAME);
    assert(!part("map_grid_picture")->visible && !part("map_grid_name")->visible && !part("map_grid_no_art")->visible);
    /* a map whose pictures cannot be drawn: its name in the box */
    make_tile();
    map_tile_show(&tile, HALO_UI_MAP_ART_BARE, L"Wizard");
    assert(!tile.disabled && part("map_grid_no_art")->visible && !part("map_grid_picture")->visible);
    assert(!part("map_grid_empty")->visible && !wcscmp(part("map_grid_no_art_name")->text, L"Wizard"));
    printf("map art: ok\n");
    return 0;
}
"""


def program():
    from probekit import source

    production = '\n'.join([source.function(ROOT / 'source/interface/ui_widget.c', 'ui_widget_port_map_picture_set'),
                            source.region(ROOT / 'port/linux/game/menu_functions.c', 'map art')])
    text = HARNESS % {'unknown': g.MAP_UNKNOWN_PICTURE[1], 'empty': g.MAP_EMPTY_SLOT_PICTURE[1]}
    return text.replace('/* PRODUCTION */', production)


def test_a_map_without_a_picture_and_an_empty_slot_get_their_own_pictures(tmp_path=None):
    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_art.c', directory / 'map_art'
        probe.write_text(program())
        cc.build([probe], output=binary, includes=[ROOT / 'port/runtime/include'], extra_warnings=True,
                 sanitize=True, relaxed=['unused-function'])
        subprocess.run([str(binary)], check=True)


def test_the_menus_draw_each_picture_from_its_one_definition():
    """The strip's empty slot draws MAP_EMPTY_SLOT_PICTURE's bitmap, whole, cropped as the map pictures are; the
    server browser's map picture frames past the disc's maps are MAP_UNKNOWN_PICTURE's frame; the engine's header
    carries both frames."""
    roots = [ET.parse(path).getroot() for path in sorted(MENUS.glob('*.xml'))]
    widgets = {w.get('name'): w for root in roots for w in root.iter('widget')}
    bitmaps = {b.get('name'): b for root in roots for b in root.iter('bitmap')}
    empty = widgets[BASE + '/map_grid_empty']
    tag, _ = g.MAP_EMPTY_SLOT_PICTURE
    assert empty.get('bitmap') == 'xbox/map_whole/' + tag.replace('\\', '/')
    whole = bitmaps[empty.get('bitmap')]
    assert whole.get('whole') == 'true' and whole.find('frame').get('map') == tag
    picture = widgets[BASE + '/map_grid_picture']
    assert (empty.get('picture_width'), empty.get('picture_height')) == (picture.get('picture_width'),
                                                                         picture.get('picture_height'))
    for slot in range(g.MAP_GRID_SLOTS):
        parts = [c.get('widget') for c in widgets[f'{BASE}/map_grid_tile_{slot}'].findall('child')]
        assert BASE + '/map_grid_empty' in parts and BASE + '/map_grid_picture' in parts
    unknown_tag, unknown_frame = g.MAP_UNKNOWN_PICTURE
    frames = bitmaps['xbox/browser/preview_mp'].findall('frame')
    assert all(f.get('map') == unknown_tag for f in frames)
    assert [int(f.get('index')) for f in frames[unknown_frame:]] == [unknown_frame] * (len(frames) - unknown_frame)
    header = (ROOT / 'port/linux/include/menu_geometry.h').read_text()
    assert "MENU_MAP_UNKNOWN_FRAME" in header and "MENU_MAP_EMPTY_SLOT_FRAME" in header
