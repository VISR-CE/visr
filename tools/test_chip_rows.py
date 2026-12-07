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


def test_a_group_is_one_segmented_control_and_groups_stand_apart():
    """Bug class: two groups that read as four buttons of one set. A group's chips touch, its first and
    last draw the group's outer ends (solo, left, mid, right), groups stand CHIP_GROUP_GAP apart at least, and the
    last group ends at the row's right end (before the actions)."""
    for groups, actions, x, right in g.CHIP_ROWS:
        places = g.chip_places(x, groups, actions, right)
        tabs = [p for p in places if p[5] is not None]
        for left, after in zip(places, places[1:]):
            gap = after[3] - (left[3] + left[4])
            if left[5] is not None and left[5] == after[5]:
                assert gap == 0, ('a group touches', left, after)
            else:
                assert gap >= g.CHIP_GROUP_GAP, ('groups stand apart', left, after)
        for group in {p[5] for p in tabs}:
            members = [p for p in tabs if p[5] == group]
            expected = [g.chip_position(i, len(members)) for i in range(len(members))]
            assert [p[6] for p in members] == expected
        assert all(p[6] == 'solo' for p in places if p[5] is None)
        if actions:
            assert places[-1][3] + places[-1][4] == right
        if len(groups) > 1:
            end = (places[-len(actions)][3] - g.CHIP_GROUP_GAP) if actions else right
            assert tabs[-1][3] + tabs[-1][4] == end, 'the last group at the right end'
        assert all(p[3] >= x for p in places) and all(p[3] + p[4] <= right for p in places)


def test_art_for_every_width_and_place_with_five_frames():
    arts = g.chip_arts()
    for width, position in arts:
        for index in range(g.CHIP_FRAMES):
            path = ART / f'chip_{width}_{position}__{index}.png'
            assert path.is_file(), path
            assert menu_png.size(str(path)) == (width * 4, g.CHIP_HEIGHT * 4), path
    made = {tuple(path.stem.split('__')[0].split('_')[1:]) for path in ART.glob('chip_*__*.png')}
    assert made == {(str(w), p) for w, p in arts}, 'art for a chip no row uses'
    assert not list(ART.glob('chip_divider*')), 'no art for the dividers of the retired "divided" style'


def test_focus_is_the_outline_and_selection_the_fill():
    """The outline means focus, as on a menu row; the fill (and the white caption) means selected. So the
    focused frames differ from the unfocused ones, and the selected frames from the unselected ones, at every place."""
    for width, position in g.chip_arts():
        frames = [(ART / f'chip_{width}_{position}__{i}.png').read_bytes() for i in range(g.CHIP_FRAMES)]
        assert len(set(frames[:4])) == 4, (width, position, 'rest, selected, focused and both all differ')
        assert position != 'solo' or frames[g.CHIP_FRAME_DISABLED] != frames[0], (width, 'a lone disabled chip is grayed')


def roots():
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        yield ET.parse(path).getroot()


def test_chip_bitmaps_and_chips_agree():
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')
               if b.get('name', '').startswith('xbox/chips/')}
    assert set(bitmaps) == {f'xbox/chips/chip_{w}_{p}' for w, p in g.chip_arts()}
    for name, bitmap in bitmaps.items():
        width = int(name.split('_')[1])
        frames = bitmap.findall('frame')
        assert len(frames) == g.CHIP_FRAMES, name
        assert all((f.get('width'), f.get('height')) == (str(width), str(g.CHIP_HEIGHT)) for f in frames), name
    for root in roots():
        for element in root.iter('widget'):
            if element.get('chip'):
                assert element.get('bitmap', '').startswith(f"xbox/chips/chip_{element.get('width')}_"), element.get('name')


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
    """port/ios/tests/menu_map_tabs_probe.c: the Map screen's chip row with 0, 1 and 9 custom maps of each family:
    CUSTOM follows the family chosen, the kind listed is the chips' family and source, a choice in one group leaves the
    other's, and the start is the remembered choice, settled, or MULTIPLAYER and ORIGINAL"""
    import subprocess
    import tempfile

    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-map-tabs-probe'
        cc.build([ROOT / 'port/ios/tests/menu_map_tabs_probe.c'], output=binary,
                 includes=[ROOT / 'port/runtime/include'], extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)


def test_the_map_screen_chip_row_sits_above_its_strip():
    """The Map screen's chip row (layout 1): the family group then the source group, above the strip, Down to the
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


MAP_TABS_HARNESS = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <wchar.h>
#include "halo_ui_map_tabs.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define PIN(x,a,b) MIN(MAX(x,a),b)
#define NUMBEROF(a) ((int)(sizeof(a)/sizeof((a)[0])))
#define ROW_TEXT_LENGTH 64
#define SOUND_FORWARD 2
enum halo_menu_focus_item { HALO_MENU_FOCUS_ROW, HALO_MENU_FOCUS_CARD, HALO_MENU_FOCUS_CHIP };
#define ustrncmp wcsncmp
#define _stricmp strcasecmp
struct widget_instance {
    char const *name;
    long definition_tag_index;
    struct widget_instance *parent,*child,*next,*focused_child;
    struct { struct { short selected_index; } list; } parameters;
    boolean visible,disabled;
    int type;
    short horizontal_offset;
    struct { short current_frame_index; } animation;
    wchar_t text[64];
};
enum halo_menu_chip { HALO_MENU_CHIP_NONE, HALO_MENU_CHIP_TAB, HALO_MENU_CHIP_ACTION };
struct halo_menu_meta { long chip_row; unsigned char chip, chip_group; };
/* the menus' data for the harness's tags: 10 the chip row (Down to 11, the list), 20-21 the family tabs, 22-23 the
source tabs */
static struct halo_menu_meta const *pc_menu_meta(long tag)
{
    static struct halo_menu_meta metas[32];
    for (int i=0;i<32;i++) metas[i].chip_row=NONE;
    metas[10].chip_row=11;
    for (int i=20;i<24;i++) { metas[i].chip=HALO_MENU_CHIP_TAB; metas[i].chip_group=(unsigned char)(i>=22); }
    return &metas[tag>=0 && tag<32 ? tag : 0];
}
static wchar_t const *pc_menu_widget_text(long tag) { (void)tag; return L"TAB"; }
static int logs;
static void platform_log(char const *format, ...) { (void)format; logs++; } /* fake: counts the logs */
static int pointer_controls; /* the input in use: 0 controller, 1 mouse, 2 touch */
static int halo_menu_pointer_controls(void) { return pointer_controls; } /* fake: the probe's input */
static void ui_play_audio_feedback_sound(int sound) { (void)sound; }
static void text_set(struct widget_instance *widget, wchar_t const *text) { if (widget) wcsncpy(widget->text,text,63); }
static void visible_set(struct widget_instance *widget, boolean visible) { if (widget) widget->visible=visible; }
static void usnprintf(wchar_t *text, int size, wchar_t const *format, ...)
{ va_list arguments; va_start(arguments,format); vswprintf(text,(size_t)size+1,format,arguments); va_end(arguments); }
static struct widget_instance *screen_of(struct widget_instance *w) { while (w->parent) w=w->parent; return w; }
/* the config: the two remembered tabs */
static char family[16], source_tab[16];
static char const *config_string(char const *name) { return !strcmp(name,"game.map_family") ? family : source_tab; } /* fake: the probe's remembered tabs */
static int config_write(char const *name, char const *value) { snprintf(!strcmp(name,"game.map_family") ? family : source_tab, 16, "%s", value); return 1; } /* fake: remembers the tabs */
/* the map lists: 10 levels, 13 multiplayer maps, and the custom maps the probe sets */
enum { MAP_KIND_SINGLEPLAYER, MAP_KIND_MULTIPLAYER, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_KIND_CUSTOM_MULTIPLAYER };
enum { MAP_STEP_MAPS, MAP_STEP_DIFFICULTIES };
static struct { short kind, step; short map_count, first, chosen; enum halo_map_tabs_entry entry; boolean hosted_campaign; } map_list;
static short customs[2];
static short custom_edition_maps_count(boolean campaign) { return customs[campaign ? 1 : 0]; }
static short map_kind_count(short kind, short count)
{ return kind == MAP_KIND_SINGLEPLAYER ? 10 : kind == MAP_KIND_MULTIPLAYER ? count : customs[kind == MAP_KIND_CUSTOM_SINGLEPLAYER]; }
static short map_step_count(void) { return map_list.step == MAP_STEP_DIFFICULTIES ? 4 : map_kind_count(map_list.kind, map_list.map_count); }
/* the campaign's levels, and the custom maps: a custom a10 among the custom campaign maps (the test fixture's name,
the stock a10's leaf too), so a map is known by its source as well as its name */
static char const *const solo_levels[] = { "levels\\a10\\a10", "levels\\a30\\a30", "levels\\a50\\a50", "levels\\b30\\b30",
    "levels\\b40\\b40", "levels\\c10\\c10", "levels\\c20\\c20", "levels\\c40\\c40", "levels\\d20\\d20", "levels\\d40\\d40" };
static char const *main_get_solo_level_name(short level) { return level >= 0 && level < 10 ? solo_levels[level] : NULL; }
static char const *const custom_campaign_names[] = { "custom_maps\\immure", "custom_maps\\a10" };
static char const *const custom_multiplayer_names[] = { "custom_maps\\bloodgulch", "custom_maps\\hugeass" };
#define NUMBER_OF_SINGLE_PLAYER_LEVELS 10
static boolean custom_edition_level_name(char const *name) { return name && !strncmp(name, "custom_maps\\", 12); }
static short custom_edition_maps_display_index_of(boolean campaign, short index)
{ return index < 0 || index >= customs[campaign ? 1 : 0] ? NONE : (short)((campaign ? 0x6000 : 0x4000) + index); } /* fake: the custom maps' display indices */
static short custom_edition_maps_display_index(char const *name)
{
    for (short i = 0; i < customs[1] && i < 2; i++) if (!strcmp(name, custom_campaign_names[i])) return (short)(0x6000 + i);
    for (short i = 0; i < customs[0] && i < 2; i++) if (!strcmp(name, custom_multiplayer_names[i])) return (short)(0x4000 + i);
    return NONE;
} /* fake: a custom map's display index, NONE for any other */
static char const *custom_map_level_name(short kind, short entry)
{ return kind == MAP_KIND_CUSTOM_SINGLEPLAYER ? custom_campaign_names[entry % 2] : custom_multiplayer_names[entry % 2]; }
static boolean custom_edition_maps_level_campaign(char const *name) { (void)name; return map_list.kind == MAP_KIND_CUSTOM_SINGLEPLAYER; }
/* the game this machine hosts, if the probe hosts one */
struct network_game { struct { char name[32]; } map; };
static struct network_game hosted_game;
static int hosting;
static void *global_network_game_server_get(void) { return hosting ? &hosted_game : NULL; } /* fake: the probe's server */
static struct network_game *network_game_server_get_game(void *server) { return server; } /* fake: its game */
static char const *const multiplayer_names[] = { "bloodgulch","damnation","prisoner","chillout","boarding","sidewinder",
    "ratrace","hangemhigh","derelict","beavercreek","longest","putput","wizard" };
static short ui_widget_port_multiplayer_maps(char const *const **names, short *last_used)
{ *names = multiplayer_names; if (last_used) *last_used = 0; return 13; }
/* the strip: the list's first child; opening a step focuses it, as the real one does */
static struct widget_instance *map_grid(struct widget_instance *list) { return list->child; }
static int opened;
static void focus_chain(struct widget_instance *widget);
static void map_grid_focus_list(struct widget_instance *list) { focus_chain(map_grid(list)); }
static void map_grid_reveal(void) {}
static void map_step_open(struct widget_instance *list, short step, short entry)
{ map_list.step = step; map_list.chosen = entry; opened++; if (step == MAP_STEP_MAPS) map_grid_focus_list(list); }
static int halo_ui_grid_holds_focus(int count) { return count > 0; }
static void focus_row(struct widget_instance *list, short row) { (void)list; (void)row; }
static void map_rows_focus(struct widget_instance *list, short first, short chosen) { (void)list; (void)first; (void)chosen; }
/* PRODUCTION */
"""


def map_tabs_program():
    """The Map screen's chip row code (menu_functions.c's "chip rows" and "map tabs" regions and the focus helpers)
    in MAP_TABS_HARNESS, with the probe's main appended by the caller."""
    from probekit import source

    path = ROOT / 'port/linux/game/menu_functions.c'
    production = '\n'.join([source.function(ROOT / 'source/interface/ui_widget.c', 'ui_widget_port_draws_focus'),
                            source.function(path, 'focus_child'), source.function(path, 'focus_chain'),
                            source.function(path, 'scenario_name'), source.function(path, 'campaign_level_of'),
                            source.function(path, 'map_kind_display_index'),
                            source.region(path, 'chip rows'), source.region(path, 'map tabs')])
    return MAP_TABS_HARNESS.replace('/* PRODUCTION */', production)


MAP_TABS_MAIN = r"""
static struct widget_instance wrapper, screen, list, grid, row, chips[4];
static int frame(int i) { return chips[i].animation.current_frame_index; }
/* the Map screen as the engine makes it: the list first (its created handler runs then, with no chip row yet), the
chip row after it */
static void make_screen(void)
{
    memset(&wrapper,0,sizeof(wrapper)); memset(&screen,0,sizeof(screen)); memset(&list,0,sizeof(list));
    memset(&grid,0,sizeof(grid)); memset(&row,0,sizeof(row)); memset(chips,0,sizeof(chips));
    wrapper.name="wrapper"; wrapper.child=&screen; screen.parent=&wrapper; screen.name="screen";
    list.name="list"; list.definition_tag_index=11; list.parent=&screen; list.child=&grid; grid.parent=&list; grid.name="grid";
    screen.child=&list;
    /* "mp level list initialize": a new visit (map_list_initialize calls this; nothing after the list exists) */
    map_tabs_restart(0);
    row.name="row"; row.definition_tag_index=10; row.parent=&screen; list.next=&row; row.child=&chips[0];
    for (int i=0;i<4;i++)
    {
        chips[i].name="chip"; chips[i].definition_tag_index=20+i; chips[i].parent=&row; chips[i].visible=TRUE;
        chips[i].horizontal_offset=(short)(48+100*i+(i>=2?16:0)); chips[i].next=i<3?&chips[i+1]:NULL;
    }
}
int main(void)
{
    short kind;

    /* nothing remembered, no custom maps: MULTIPLAYER and ORIGINAL, CUSTOM disabled */
    map_list.map_count = 13;
    make_screen();
    kind = map_tabs_update(&list, &row);
    assert(kind == MAP_KIND_MULTIPLAYER && map_list.kind == MAP_KIND_MULTIPLAYER);
    assert(frame(0) == 0 && frame(1) == 1 && frame(2) == 1 && frame(3) == HALO_UI_CHIP_FRAME_DISABLED);
    assert(screen.focused_child == &list && logs == 0);
    /* Up from the strip's top reaches the row, on the selected tab of the first live group */
    assert(map_list_up_out(&list) && screen.focused_child == &row && row.focused_child == &chips[1]);
    /* the focus outline: drawn on a controller, keyboard or mouse; on touch a chip draws none, its selection
    (frame 1, the white caption) is what shows */
    map_tabs_update(&list, &row);
    assert(frame(1) == 3 && frame(0) == 0);
    pointer_controls = 2;
    map_tabs_update(&list, &row);
    assert(frame(1) == 1 && frame(0) == 0);
    pointer_controls = 1;
    map_tabs_update(&list, &row);
    assert(frame(1) == 3);
    pointer_controls = 0;
    /* a second update does not start the row again */
    opened = 0; map_tabs_update(&list, &row); assert(opened == 0);
    /* the next visit starts from the remembered tabs: CAMPAIGN and CUSTOM, with custom campaign maps */
    snprintf(family,16,"campaign"); snprintf(source_tab,16,"custom"); customs[1] = 2;
    make_screen();
    kind = map_tabs_update(&list, &row);
    assert(kind == MAP_KIND_CUSTOM_SINGLEPLAYER && frame(0) == 1 && frame(1) == 0 && frame(2) == 0 && frame(3) == 1);
    /* the remembered CUSTOM with its last custom campaign map gone: ORIGINAL; every chip shows where it was laid out */
    customs[1] = 0;
    make_screen();
    kind = map_tabs_update(&list, &row);
    assert(kind == MAP_KIND_SINGLEPLAYER && frame(0) == 1 && frame(2) == 1 && frame(3) == HALO_UI_CHIP_FRAME_DISABLED);
    for (int i=0;i<4;i++) assert(chips[i].visible && chips[i].horizontal_offset == 48+100*i+(i>=2?16:0));
    /* A on MULTIPLAYER: its maps from the first, the focus kept on the row, and the choice remembered */
    map_list_up_out(&list);
    assert(chip_select(&chips[1]) && map_list.kind == MAP_KIND_MULTIPLAYER && map_list.chosen == 0);
    assert(screen.focused_child == &row && row.focused_child == &chips[1]);
    assert(!strcmp(family, "multiplayer") && !strcmp(source_tab, "original"));
    /* split screen: CAMPAIGN grayed whatever was remembered, and a choice there is not remembered */
    snprintf(family,16,"campaign"); snprintf(source_tab,16,"original"); customs[0] = 2;
    map_list.entry = HALO_MAP_TABS_SPLIT_SCREEN;
    make_screen();
    kind = map_tabs_update(&list, &row);
    assert(kind == MAP_KIND_MULTIPLAYER && frame(0) == HALO_UI_CHIP_FRAME_DISABLED && frame(1) == 1);
    map_list_up_out(&list);
    assert(chip_select(&chips[3]) && map_list.kind == MAP_KIND_CUSTOM_MULTIPLAYER);
    assert(!strcmp(family, "campaign") && !strcmp(source_tab, "original"));
    /* the custom campaign entry: the family group hidden on CAMPAIGN, CUSTOM selected, ORIGINAL grayed */
    customs[1] = 2;
    map_list.entry = HALO_MAP_TABS_CUSTOM_CAMPAIGN;
    make_screen();
    kind = map_tabs_update(&list, &row);
    assert(kind == MAP_KIND_CUSTOM_SINGLEPLAYER && !chips[0].visible && !chips[1].visible && chips[2].visible);
    assert(frame(2) == HALO_UI_CHIP_FRAME_DISABLED && frame(3) == 1);
    /* the hidden family group moves nothing: ORIGINAL and CUSTOM stay where the menus put them, at the row's right */
    for (int i=0;i<4;i++) assert(chips[i].horizontal_offset == 48+100*i+(i>=2?16:0));
    /* a hosted map starts the row on its own family and source, and the strip on it: the custom a10 is the custom
    campaign's second map, never the stock a10 (the campaign's first level), whatever was remembered */
    customs[1] = 2; hosting = 1;
    for (int between = 0; between < 2; between++)
    {
        map_list.entry = between ? HALO_MAP_TABS_HOST_BETWEEN_ROUNDS : HALO_MAP_TABS_HOST;
        map_list.hosted_campaign = TRUE;
        snprintf(hosted_game.map.name, 32, "custom_maps\\a10");
        snprintf(family,16,"multiplayer"); snprintf(source_tab,16,"original");
        make_screen();
        kind = map_tabs_update(&list, &row);
        assert(kind == MAP_KIND_CUSTOM_SINGLEPLAYER && map_list.chosen == 1);
        snprintf(hosted_game.map.name, 32, "levels\\a30\\a30");
        snprintf(family,16,"campaign"); snprintf(source_tab,16,"custom");
        make_screen();
        kind = map_tabs_update(&list, &row);
        assert(kind == MAP_KIND_SINGLEPLAYER && map_list.chosen == 1);
        snprintf(hosted_game.map.name, 32, "levels\\a10\\a10");
        make_screen();
        kind = map_tabs_update(&list, &row);
        assert(kind == MAP_KIND_SINGLEPLAYER && map_list.chosen == 0);
    }
    /* a map is never an entry of the other source's kinds */
    assert(map_kind_entry_of(MAP_KIND_CUSTOM_SINGLEPLAYER, multiplayer_names, "levels\\a10\\a10") == NONE);
    assert(map_kind_entry_of(MAP_KIND_SINGLEPLAYER, multiplayer_names, "custom_maps\\a10") == NONE);
    assert(map_kind_entry_of(MAP_KIND_CUSTOM_SINGLEPLAYER, multiplayer_names, "custom_maps\\a10") == 1);
    assert(map_kind_entry_of(MAP_KIND_CUSTOM_MULTIPLAYER, multiplayer_names, "bloodgulch") == NONE);
    assert(map_kind_entry_of(MAP_KIND_MULTIPLAYER, multiplayer_names, "levels\\test\\damnation\\damnation") == 1);
    hosting = 0; map_list.hosted_campaign = FALSE;
    map_list.entry = HALO_MAP_TABS_HOST;
    printf("map tabs start: ok\n");
    return 0;
}
"""


def test_the_map_screen_row_starts_on_its_first_update(tmp_path=None):
    """Bug class: a setup handler that looks up a sibling made after it. The Map screen's list is made before its chip
    row, so the list's "created" handler cannot find the row; the row starts on its first update instead. The probe
    makes the screen in the engine's order and checks the first update starts the row (selection from the remembered
    tabs or the defaults, CUSTOM disabled with no custom maps), that Up from the strip reaches it, that later updates
    do not start it again, and that A on a tab lists its maps from the first and remembers the choice. It also runs
    the one focus rule (ui_widget_port_draws_focus) on the row, the browser's chips' too: a focused chip draws its
    focus outline on a controller, keyboard or mouse and none on touch, where its white caption shows its selection."""
    import subprocess
    import tempfile

    from probekit import cc, source

    # (the list's created handler is where a visit starts: it only notes it, as the probe's make_screen does)
    source.assert_reaches(ROOT / 'port/linux/game/menu_functions.c', 'map_list_initialize', 'map_tabs_restart(', depth=0)
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_tabs_start.c', directory / 'map_tabs_start'
        probe.write_text(map_tabs_program() + MAP_TABS_MAIN)
        cc.build([probe], output=binary, includes=[ROOT / 'port/runtime/include'], extra_warnings=True,
                 sanitize=True, relaxed=['unused-function'])
        subprocess.run([str(binary)], check=True)


# lookups that search the whole screen from its root: at a child's creation, the siblings after it do not exist yet
SCREEN_LOOKUPS = ('screen_of(', 'chip_row_above(', 'chip_row_of(', 'panel_of(', 'map_tabs_row(')


def test_no_child_created_handler_looks_across_its_screen():
    """Bug class: a setup handler that looks up a sibling made after it (the Map screen's list looked for its chip row
    as it was made). For every "created" handler on a widget that is another widget's child, in every menu file, the
    function the menus' code runs for it must not reach a lookup across the whole screen; a screen's own handler (on
    the screen, made with its children) may."""
    from probekit import source

    path = ROOT / 'port/linux/game/menu_functions.c'
    # (the menus' functions by their names: the dispatcher's branches)
    text = source.body(path, 'pc_menu_event_function_invoke')
    checked = 0
    for menu in sorted((MENUS / 'xbox').glob('*.xml')):
        root = ET.parse(menu).getroot()
        widgets = {w.get('name'): w for w in root.iter('widget')}
        children = {c.get('widget') for w in widgets.values() for c in w.findall('child')}
        for name, element in widgets.items():
            for handler in element.findall('on[@event="created"]'):
                start = text.find('"' + (handler.get('run') or '') + '"')
                if name not in children or not handler.get('run') or start < 0:
                    continue
                # (the branch that runs it: to the next branch of the dispatcher)
                end = text.find('\n\t\telse if', start)
                checked += 1
                for called in set(source.called_names(text[start:end if end > 0 else len(text)])):
                    if not source.defined(path, called):
                        continue
                    for reached, body in source.reach(path, called, depth=4).items():
                        lookups = [lookup for lookup in SCREEN_LOOKUPS if lookup in body]
                        assert not lookups, (menu.name, name, handler.get('run'), reached, lookups)
    assert checked, 'no child created handler was checked'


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
            assert member.get('bitmap', '').startswith(f"xbox/chips/chip_{member.get('width')}_"), member.get('name')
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
