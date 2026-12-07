"""One SELECT MAP picker, opened from everywhere a map is picked (spec 2026-12-06 select map everywhere).

Bug class: one choice made by several screens that drift apart. The game's split-screen map pick and both picks
between rounds were the disc's own card carousel while the host's CREATE had SELECT MAP, so the same choice looked and
worked two ways. Every game map picker now opens the one SELECT MAP screen, and only its entry differs: which tabs it
offers (halo_ui_map_tabs.h, probed in tools/test_chip_rows.py) and the step after a map (here).

- Every map picker wrapper of the game opens ours (the generated screen equivalences), so the carousel is reachable
  from nowhere.
- After a map, by entry: a host's multiplayer map goes on to the host's gametypes; split screen's to split screen's
  own; a campaign map lists the difficulties, after which a host's is set up as co-op and goes to Server Setup, and
  the custom campaign entry's is played alone."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MP = 'ui\\shell\\main_menu\\multiplayer_type_select\\'
PICKERS = [MP + 'connected\\connected_map_select_wrapper', MP + 'connected\\connected_map_select_postgame_wrapper',
           MP + 'split_screen\\splitscreen_map_select_wrapper',
           MP + 'split_screen\\splitscreen_map_select_postgame_wrapper']
OURS = 'pc\\xbox\\main_menu\\multiplayer_type_select\\connected\\connected_map_select_wrapper'


def test_every_game_map_picker_opens_the_one_select_map_screen():
    import json
    import xbox_menus

    # (the table tools/xbox_menus.py writes menu_equivalence.h from)
    pairs = {a.replace('/', '\\'): b.replace('/', '\\') for a, b in xbox_menus.SCREEN_ALWAYS}
    assert (ROOT / 'port/linux/include/menu_equivalence.h').read_text() == xbox_menus.equivalence_header(), \
        'menu_equivalence.h is current (run tools/xbox_menus.py)'
    # (the disc's wrappers that hold its map carousel: every one is a picker the table sends to ours)
    disc = json.loads((ROOT / 'tools/fixtures/disc_menu_layout.json').read_text())
    carousel = MP + 'mp_map_select\\mp_map_select_screen'
    holders = {name for name, widget in disc.items()
               if any(child['widget'] == carousel for child in widget['children'])}
    wrappers = holders | {name for name, widget in disc.items()
                          if any(child['widget'] in holders for child in widget['children'])}
    assert wrappers == set(PICKERS), sorted(wrappers)
    for name in PICKERS:
        assert pairs.get(name) == OURS, name


HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "halo_ui_map_tabs.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define PIN(x,a,b) ((x)<(a)?(a):(x)>(b)?(b):(x))
#define NUMBER_OF_GAME_DIFFICULTY_LEVELS 4
#define SOUND_FORWARD 2
#define SERVER_SETUP_NAME "server setup"
struct widget_instance { int unused; };
struct player_profile { int unused; };
enum { MAP_KIND_SINGLEPLAYER, MAP_KIND_MULTIPLAYER, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_KIND_CUSTOM_MULTIPLAYER };
enum { MAP_STEP_MAPS, MAP_STEP_DIFFICULTIES };
static struct { short kind, step; short map_count, first, chosen, level; enum halo_map_tabs_entry entry; } map_list;
/* what the step after a map did: the screen opened, the map chosen for a game, the co-op set up, the level started */
static char const *opened;
static int map_chosen = -1, coop = -1, started = -1, stepped = -1;
static short map_step_count(void) { return map_list.step == MAP_STEP_DIFFICULTIES ? 4 : 3; }
static boolean campaign_fail(void) { return FALSE; }
static struct widget_instance *map_tabs_row(struct widget_instance *list) { (void)list; return NULL; } /* fake: no row */
static void map_tabs_map_chosen(short kind, short entry) { (void)kind; (void)entry; }
static char const *main_get_solo_level_name(short level) { (void)level; return "levels\\a10\\a10"; }
static char const *custom_map_level_name(short kind, short entry) { (void)kind; (void)entry; return "custom_maps\\immure"; }
static boolean campaign_profile(short controller, struct player_profile *profile) { (void)controller; (void)profile; return TRUE; } /* fake: a profile */
static void campaign_start(char const *map_name, short difficulty, short controller)
{ (void)map_name; (void)controller; started = difficulty; }
static boolean ui_widget_port_cooperative_level_choose(char const *map_name, short difficulty)
{ (void)map_name; coop = difficulty; return TRUE; } /* fake: the co-op game set up */
static boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *deleted)
{ (void)widget; opened = name; *deleted = TRUE; return TRUE; } /* fake: records the screen opened */
static boolean ui_widget_port_multiplayer_map_choose(short index) { map_chosen = index; return TRUE; } /* fake: chosen */
static short xbox_multiplayer_map_count(short count) { return count; }
static void ui_play_audio_feedback_sound(int sound) { (void)sound; }
static short main_get_difficulty(void) { return 2; }
static void map_step_open(struct widget_instance *list, short step, short entry)
{ (void)list; map_list.step = step; map_list.chosen = entry; stepped = step; }
/* PRODUCTION */
static struct widget_instance list;
static boolean choose(int entry, int kind, int step, short chosen)
{
    boolean deleted = FALSE;

    opened = NULL; map_chosen = coop = started = stepped = -1;
    map_list.entry = (enum halo_map_tabs_entry)entry; map_list.kind = (short)kind; map_list.step = (short)step;
    map_list.chosen = chosen; map_list.map_count = 13;
    return map_list_choose(&list, 0, &deleted);
}
int main(void)
{
    int entry;

    for (entry = HALO_MAP_TABS_HOST; entry <= HALO_MAP_TABS_SPLIT_SCREEN; entry++)
    {
        boolean split = entry == HALO_MAP_TABS_SPLIT_SCREEN;

        /* a multiplayer map: chosen, then the host's gametypes (TRUE: the list's own open), or split screen's */
        assert(choose(entry, MAP_KIND_MULTIPLAYER, MAP_STEP_MAPS, 1) && map_chosen == 1);
        assert(split ? opened && !strcmp(opened, SPLIT_SCREEN_GAMETYPES_NAME) : opened == NULL);
        assert(choose(entry, MAP_KIND_CUSTOM_MULTIPLAYER, MAP_STEP_MAPS, 1) && map_chosen == 14);
        assert(split ? opened != NULL : opened == NULL);
    }
    /* a campaign map: the difficulties, from the difficulty last played */
    assert(!choose(HALO_MAP_TABS_HOST, MAP_KIND_SINGLEPLAYER, MAP_STEP_MAPS, 1) && stepped == MAP_STEP_DIFFICULTIES);
    assert(map_list.chosen == 2 && map_list.level == 1);
    /* a host's difficulty: co-op set up, Server Setup opened */
    assert(choose(HALO_MAP_TABS_HOST, MAP_KIND_SINGLEPLAYER, MAP_STEP_DIFFICULTIES, 3) && coop == 3 && started == -1);
    assert(opened && !strcmp(opened, SERVER_SETUP_NAME));
    assert(choose(HALO_MAP_TABS_HOST_BETWEEN_ROUNDS, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_STEP_DIFFICULTIES, 1) && coop == 1);
    /* the custom campaign entry's: played alone, at the difficulty chosen, nothing opened, no co-op */
    assert(!choose(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_STEP_MAPS, 0) &&
        stepped == MAP_STEP_DIFFICULTIES);
    assert(!choose(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_STEP_DIFFICULTIES, 3));
    assert(started == 3 && coop == -1 && opened == NULL);
    printf("map entries: ok\n");
    return 0;
}
"""


def test_the_step_after_a_map_is_the_entrys(tmp_path=None):
    from probekit import cc, source

    production = source.region(ROOT / 'port/linux/game/menu_functions.c', 'map choose')
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_entries.c', directory / 'map_entries'
        probe.write_text(HARNESS.replace('/* PRODUCTION */', production))
        cc.build([probe], output=binary, includes=[ROOT / 'port/runtime/include'], extra_warnings=True,
                 sanitize=True, relaxed=['unused-function'])
        subprocess.run([str(binary)], check=True)


def test_load_levels_card_is_counted_drawn_and_opened_by_its_one_rule():
    """LOAD LEVEL is the game's own list: its count, its draw and its A each ask the card rule (halo_ui_map_tabs.h,
    probed in port/ios/tests/menu_map_tabs_probe.c) through the port's functions, and A on the card opens the Map
    screen's custom campaign entry; the card's caption and words are the generated menus' (their catalog entries)."""
    from xml.etree import ElementTree as ET

    from probekit import source

    handlers = ROOT / 'source/interface/ui_widget_event_handler_functions.c'
    source.assert_reaches(handlers, 'solo_level_initialize_list_single_player', 'ui_widget_port_load_level_cards(', depth=0)
    source.assert_reaches(handlers, 'solo_level_set_next_map_name', 'ui_widget_port_load_level_card_open(', depth=0)
    source.assert_reaches(ROOT / 'source/interface/ui_widget_game_data_input_functions.c',
                          'solo_level_select_list_update_displayed_items', 'ui_widget_port_load_level_card_is_custom(',
                          depth=0)
    functions = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(functions, 'ui_widget_port_load_level_card_open', 'ui_widget_port_map_list_entry(', depth=0)
    menus = ET.parse(ROOT / 'port/assets/menus/xbox/main_menu.multiplayer_type_select.mp_map_select.xml').getroot()
    card = menus.find('strings[@name="xbox/main_menu/solo_level_select/custom_campaign_card"]')
    assert card is not None and len(card.findall('string')) == 2 and all(s.get('id') for s in card)


# the reserved ranges in order, each with its first index as halo_ui_display_indices.h defines it
DISPLAY_RANGES = (('TAGS', '0'), ('CAMPAIGN_LEVELS', '0x3000'), ('CUSTOM_MULTIPLAYER', '0x4000'),
                  ('CUSTOM_CAMPAIGN', '0x6000'), ('SPINNER_EXTRAS', '0x7000'), ('LOAD_LEVEL_CARD', '0x7100'))


def test_the_reserved_index_ranges_never_meet(tmp_path=None):
    """Bug class: reserved index ranges picked one at a time. The menus show things their tags do not have through
    string list and display indices past the tags' own (Custom Edition maps, campaign levels in co-op, spinner extras,
    LOAD LEVEL's card); the card's first range sat inside the CE multiplayer maps'. Every range is now in
    halo_ui_display_indices.h, whose compile-time check fails if two meet. The test compiles the table, then the
    table with each range moved onto the next one, which must not compile."""
    from probekit import cc

    header = (ROOT / 'port/runtime/include/halo_ui_display_indices.h').read_text()
    lines = [f'#define HALO_DISPLAY_{name}_FIRST {first}\n' for name, first in DISPLAY_RANGES]
    assert all(header.count(line) == 1 for line in lines), 'DISPLAY_RANGES is the header\'s table, in its order'
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)

        def compiles(text, label):
            (directory / 'halo_ui_display_indices.h').write_text(text)
            probe = directory / f'{label}.c'
            probe.write_text('#include "halo_ui_display_indices.h"\nint main(void) { return 0; }\n')
            try:
                cc.build([probe], output=directory / label, includes=[directory])
            except (subprocess.CalledProcessError, AssertionError, RuntimeError):
                return False
            return True

        assert compiles(header, 'table')
        for (name, _), line, (_, following) in zip(DISPLAY_RANGES, lines, DISPLAY_RANGES[1:]):
            moved = header.replace(line, f'#define HALO_DISPLAY_{name}_FIRST ({following} - 1)\n')
            assert not compiles(moved, f'moved_{name.lower()}'), f'{name} moved onto the next range still compiles'
