"""One SELECT MAP picker, opened from everywhere a map is picked (spec 2026-12-06 select map everywhere).

Bug class: one choice made by several screens that drift apart. The game's split-screen map pick and both picks
between rounds were the disc's own card carousel while the host's CREATE had SELECT MAP, so the same choice looked and
worked two ways. Every game map picker now opens the one SELECT MAP screen, and only its entry differs: which tabs it
offers (halo_ui_map_tabs.h, probed in tools/test_chip_rows.py) and the step after a map (here).

- Every map picker wrapper of the game opens ours (the generated screen equivalences), so the carousel is reachable
  from nowhere.
- After a map, by entry: a host's multiplayer map goes on to the host's gametypes; split screen's to split screen's
  own; a campaign map goes to the game's own SELECT DIFFICULTY screen, as LOAD LEVEL does, with the next step declared
  by the flow that opened it: a host's sets the co-op game up and goes to Server Setup, the custom campaign entry's
  starts the campaign alone.
- The entry goes with its open and nothing else: an open that fails leaves no mark, so the next visit (a host's CREATE)
  opens as itself."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402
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
#include <wchar.h>
#include "halo_ui_map_tabs.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define PIN(x,a,b) ((x)<(a)?(a):(x)>(b)?(b):(x))
#define NUMBER_OF_GAME_DIFFICULTY_LEVELS 4
#define SOUND_FORWARD 2
#define SOUND_BACK 3
#define SOUND_ERROR 3
#define SERVER_SETUP_NAME "server setup"
#define NONE (-1)
struct widget_instance { int unused; };
struct event_record { int unused; };
struct player_profile { int unused; };
enum { MAP_KIND_SINGLEPLAYER, MAP_KIND_MULTIPLAYER, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_KIND_CUSTOM_MULTIPLAYER };
static short player_spawn_count = 1;
static void player_ui_set_single_player_local_player_controller(short player, short controller) { (void)player; (void)controller; }
/* fake: the game's map change. Naming a map queues an immediate change (the level starts under whatever menu is up)
until the deferral the disc pairs with it clears the queue */
static int map_change_pending;
static char const *map_named;
void main_set_map_name(char const *name) { map_named = name; map_change_pending = 1; }
void main_defer_map_map_change(void) { map_change_pending = 0; }
static struct { short kind; short map_count, first, chosen; enum halo_map_tabs_entry entry; } map_list;
static short map_entry_count(void) { return 3; }
static void map_open(struct widget_instance *list, short entry)
{ (void)list; map_list.chosen = entry; }
/* what the step after a map did: the screen opened, the map chosen for a game, the co-op set up, the level started */
static char const *opened;
static int map_chosen = -1, coop = -1, started = -1, connection = -1;
/* whether the co-op game sets up, and what a failed one did: the failure dialogs shown, the screens gone back from */
static int coop_ok = 1, dialogs, went_back;
static struct widget_instance *map_tabs_row(struct widget_instance *list) { (void)list; return NULL; } /* fake: no row */
static void map_tabs_map_chosen(short kind, short entry) { (void)kind; (void)entry; }
static char const *main_get_solo_level_name(short level) { (void)level; return "levels\\a10\\a10"; }
static char const *custom_map_level_name(short kind, short entry) { (void)kind; (void)entry; return "custom_maps\\immure"; }
static boolean campaign_profile(short controller, struct player_profile *profile) { (void)controller; (void)profile; return TRUE; } /* fake: a profile */
static boolean ui_widget_port_cooperative_level_choose(char const *map_name, short difficulty)
{ (void)map_name; if (!coop_ok) return FALSE; coop = difficulty; return TRUE; } /* fake: the co-op game set up, or not */
static boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *deleted)
{ (void)widget; opened = name; *deleted = TRUE; return TRUE; } /* fake: records the screen opened */
static boolean ui_widget_port_multiplayer_map_choose(short index) { map_chosen = index; return TRUE; } /* fake: chosen */
static short xbox_multiplayer_map_count(short count) { return count; }
static void ui_play_audio_feedback_sound(int sound) { (void)sound; }
static short main_get_difficulty(void) { return 2; }
static boolean campaign_fail(void) { return FALSE; }
static void display_error_text_deferred(wchar_t const *text, short local_player_index)
{ (void)text; (void)local_player_index; dialogs++; } /* fake: counts the failure dialogs */
void ui_widget_port_go_back(struct widget_instance *widget) { (void)widget; went_back++; } /* fake: counts */
/* PRODUCTION SET */
/* PRODUCTION */
/* the game's start (START on the difficulty screen): the disc's map, the connection and the solo switch */
static struct { char *map_name; } event_handler_functions = { "levels\\a10\\a10" };
static void main_set_difficulty(short difficulty) { (void)difficulty; }
static void game_connection_set(short value) { connection = value; }
static void main_menu_switch_to_single_player(void) { started = 1; }
static void player_ui_remember_player1_profile(boolean save) { (void)save; }
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-parameter" /* the game's handler signature */
/* SELECT DIFFICULTY STARTS */
#pragma clang diagnostic pop
static struct widget_instance list;
static boolean choose(int entry, int kind, short chosen)
{
    boolean deleted = FALSE;

    opened = NULL; map_named = NULL; map_change_pending = 0; map_chosen = coop = started = connection = -1;
    dialogs = went_back = 0;
    map_list.entry = (enum halo_map_tabs_entry)entry; map_list.kind = (short)kind;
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
        assert(choose(entry, MAP_KIND_MULTIPLAYER, 1) && map_chosen == 1);
        assert(split ? opened && !strcmp(opened, SPLIT_SCREEN_GAMETYPES_NAME) : opened == NULL);
        assert(choose(entry, MAP_KIND_CUSTOM_MULTIPLAYER, 1) && map_chosen == 14);
        assert(split ? opened != NULL : opened == NULL);
    }
    /* a host's campaign map: the game's own difficulty screen opens with Server Setup declared as its next step */
    for (entry = HALO_MAP_TABS_HOST; entry <= HALO_MAP_TABS_HOST_BETWEEN_ROUNDS; entry++)
    {
        boolean deleted = FALSE;
        int kind;

        for (kind = MAP_KIND_SINGLEPLAYER; kind <= MAP_KIND_CUSTOM_SINGLEPLAYER; kind += 2)
        {
            assert(choose(entry, kind, 1) && coop == -1 && started == -1);
            /* the difficulty screen is up over nothing queued: no map change runs under it */
            assert(!map_change_pending && !map_named);
            assert(opened && !strcmp(opened, DIFFICULTY_SCREEN_NAME) && difficulty_next.next == DIFFICULTY_NEXT_SERVER_SETUP);
            /* the screen's start: co-op set up at its difficulty, Server Setup opened */
            assert(ui_widget_port_difficulty_next(&list, &deleted) && coop == 2 && !strcmp(opened, SERVER_SETUP_NAME));
            /* BACK from Server Setup is this screen again, still the host's: its start sets the game up again at the
            difficulty now chosen, and never starts the campaign alone */
            opened = NULL; coop = -1;
            assert(ui_widget_port_difficulty_next(&list, &deleted) && coop == 2 && !strcmp(opened, SERVER_SETUP_NAME));
            /* leaving the picker ends the host's flow */
            assert(map_list_back(&list, &deleted) && !ui_widget_port_difficulty_next(&list, &deleted));
        }
    }
    /* the custom campaign entry's: its map is the game's, then the game's own SELECT DIFFICULTY screen (which starts it
    alone) opens; no difficulty list of ours, no co-op */
    assert(choose(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_KIND_CUSTOM_SINGLEPLAYER, 0));
    assert(coop == -1 && opened && !strcmp(opened, DIFFICULTY_SCREEN_NAME));
    /* the map is named for the difficulty screen's start, and no change is queued while that screen is up */
    assert(map_named && !strcmp(map_named, "custom_maps\\immure") && !map_change_pending);
    /* the custom map survives start_new_game: the start plays it, not the disc's level */
    assert(!strcmp(ui_widget_port_start_map_name("levels\\a10\\a10"), "custom_maps\\immure"));
    /* the start consumed it: a later disc start gets the disc's level */
    assert(!strcmp(ui_widget_port_start_map_name("levels\\a10\\a10"), "levels\\a10\\a10"));
    /* a solo custom start, then a new campaign: the new-campaign path forgets the name before naming the disc map */
    assert(choose(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_KIND_CUSTOM_SINGLEPLAYER, 0));
    ui_widget_port_forget_solo_map();
    assert(!strcmp(ui_widget_port_start_map_name("levels\\a10\\a10"), "levels\\a10\\a10"));
    assert(choose(HALO_MAP_TABS_CUSTOM_CAMPAIGN, MAP_KIND_CUSTOM_SINGLEPLAYER, 0));
    {
        boolean deleted = FALSE;

        assert(difficulty_next.next == DIFFICULTY_NEXT_START && !ui_widget_port_difficulty_next(&list, &deleted) && coop == -1);
    }
    /* a co-op start, then a flow that names a disc level: the level is its own */
    assert(choose(HALO_MAP_TABS_HOST, MAP_KIND_CUSTOM_SINGLEPLAYER, 1));
    {
        boolean deleted = FALSE;

        assert(ui_widget_port_difficulty_next(&list, &deleted));
        ui_widget_port_forget_solo_map();
        assert(!strcmp(ui_widget_port_start_map_name("levels\\a10\\a10"), "levels\\a10\\a10"));
    }
    /* a host's campaign map armed Server Setup, then the menus were torn down under SELECT DIFFICULTY (a join, a lost
    connection) with neither the start nor the picker's back run: a new campaign's start is the solo start, never the
    step a flow left behind */
    assert(choose(HALO_MAP_TABS_HOST, MAP_KIND_SINGLEPLAYER, 1));
    assert(difficulty_next.next == DIFFICULTY_NEXT_SERVER_SETUP);
    ui_widget_port_forget_solo_map();
    {
        boolean deleted = FALSE;

        coop = -1;
        opened = NULL;
        assert(difficulty_next.next == DIFFICULTY_NEXT_START);
        assert(!ui_widget_port_difficulty_next(&list, &deleted) && coop == -1 && !opened && !deleted);
    }
    /* every entry x every family and source it offers: choose, then the difficulty screen's own start (the function
    the disc's list runs on A and START, after its difficulty is set), starts exactly the chosen map with the chosen connection; a failed co-op setup starts nothing */
    for (entry = HALO_MAP_TABS_HOST; entry <= HALO_MAP_TABS_CUSTOM_CAMPAIGN; entry++)
    {
        int hosted_campaign;

        for (hosted_campaign = 0; hosted_campaign <= 1; hosted_campaign++)
        {
            struct halo_map_tabs_context context = halo_map_tabs_entry_context((enum halo_map_tabs_entry)entry, 1, 1,
                hosted_campaign);
            int family, origin;

            for (family = HALO_MAP_TABS_CAMPAIGN; family <= HALO_MAP_TABS_MULTIPLAYER; family++)
            for (origin = HALO_MAP_TABS_ORIGINAL; origin <= HALO_MAP_TABS_CUSTOM; origin++)
            {
                boolean campaign = family == HALO_MAP_TABS_CAMPAIGN, custom = origin == HALO_MAP_TABS_CUSTOM;
                int kind = campaign ? (custom ? MAP_KIND_CUSTOM_SINGLEPLAYER : MAP_KIND_SINGLEPLAYER) :
                    (custom ? MAP_KIND_CUSTOM_MULTIPLAYER : MAP_KIND_MULTIPLAYER);
                boolean deleted = FALSE;

                if (!(context.families & 1u << family) || !(context.sources & 1u << origin))
                    continue;
                assert(choose(entry, kind, 1));
                if (!campaign)
                {
                    /* a multiplayer map goes to game types: never the difficulty screen, never a solo start */
                    assert(!opened || strcmp(opened, DIFFICULTY_SCREEN_NAME));
                    assert(!map_named && started == -1 && connection == -1);
                    continue;
                }
                assert(opened && !strcmp(opened, DIFFICULTY_SCREEN_NAME));
                assert(SCREEN_START(&list, NULL, &deleted));
                if (entry == HALO_MAP_TABS_CUSTOM_CAMPAIGN)
                {
                    /* the solo flow: its custom map, started alone and offline */
                    assert(started == 1 && connection == 0 && coop == -1);
                    assert(map_named && !strcmp(map_named, "custom_maps\\immure"));
                    continue;
                }
                /* a host's flow: the co-op game set up, Server Setup next, nothing started alone */
                assert(coop == 2 && !strcmp(opened, SERVER_SETUP_NAME) && started == -1 && connection == -1 && !map_named);
                /* the same pick with a co-op setup that fails: one failure dialog, back to SELECT MAP, nothing started,
                and the next START is not a solo start of some other map */
                assert(choose(entry, kind, 1));
                coop_ok = 0;
                deleted = FALSE;
                assert(SCREEN_START(&list, NULL, &deleted) && deleted);
                coop_ok = 1;
                assert(dialogs == 1 && went_back == 1 && coop == -1);
                assert(started == -1 && connection == -1 && !map_named && !map_change_pending);
                assert(difficulty_next.next == DIFFICULTY_NEXT_START);
            }
        }
    }
    printf("map entries: ok\n");
    return 0;
}
"""


HANDLERS = ROOT / 'source/interface/ui_widget_event_handler_functions.c'
DIFFICULTY_LIST = 'ui\\shell\\main_menu\\difficulty_select\\difficulty_select_list'


def handler_names():
    """The game's event handler functions in table order, which is how the disc's screens name them."""
    import re

    table = probe_source.block(HANDLERS, 'event_handler_function_list =')
    names = re.sub(r'/\*.*?\*/', '', table, flags=re.S).partition('=')[2].split('}')[0]
    return re.findall(r'\w+', names)


def difficulty_screen_starts():
    """{input: the function the disc's SELECT DIFFICULTY list runs for it that starts the game}: its last one, after
    the one that stores the difficulty."""
    import json

    disc = json.loads((ROOT / 'tools/fixtures/disc_menu_layout.json').read_text())
    names = handler_names()
    starts = {}
    for event in ('a', 'start'):
        run = [names[h['function']] for h in disc[DIFFICULTY_LIST]['handlers'] if h['event'] == event]
        assert run[0] == 'difficulty_set' and len(run) == 2, (event, run)
        starts[event] = run[1]
    return starts


def test_the_step_after_a_map_is_the_entrys(tmp_path=None):
    from probekit import cc, source

    production = source.region(ROOT / 'port/linux/game/menu_functions.c', 'map choose')
    production += '\n' + probe_source.function(ROOT / 'port/linux/game/menu_functions.c', 'map_list_back')
    setter = source.region(ROOT / 'port/linux/game/menu_functions.c', 'map set')
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_entries.c', directory / 'map_entries'
        starter = probe_source.function(HANDLERS, 'start_new_game')
        starts = difficulty_screen_starts()
        assert len(set(starts.values())) == 1, starts
        name = starts['a']
        if name != 'start_new_game':
            starter += '\n' + probe_source.function(HANDLERS, name)
        starter += f'\n#define SCREEN_START {name}\n'
        probe.write_text(HARNESS.replace('/* PRODUCTION SET */', setter).replace('/* PRODUCTION */', production)
                         .replace('/* SELECT DIFFICULTY STARTS */', starter))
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
    source.assert_reaches(handlers, 'solo_level_set_next_map_name', 'ui_widget_port_load_level_card_choose(', depth=0)
    source.assert_reaches(ROOT / 'source/interface/ui_widget_game_data_input_functions.c',
                          'solo_level_select_list_update_displayed_items', 'ui_widget_port_load_level_card_is_custom(',
                          depth=0)
    functions = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(functions, 'ui_widget_port_load_level_card_choose', 'ui_widget_port_map_list_open(', depth=0)
    menus = ET.parse(ROOT / 'port/assets/menus/xbox/main_menu.multiplayer_type_select.mp_map_select.xml').getroot()
    card = menus.find('strings[@name="xbox/main_menu/solo_level_select/custom_campaign_card"]')
    assert card is not None and len(card.findall('string')) == 2 and all(s.get('id') for s in card)


ENTRY_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "halo_ui_map_tabs.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define PIN(x,a,b) ((x)<(a)?(a):(x)>(b)?(b):(x))
struct widget_instance { int unused; };
static enum halo_map_tabs_entry seen = (enum halo_map_tabs_entry)NONE;
static boolean loads;
static enum halo_map_tabs_entry map_list_entry_now(void);
/* the screen's load: the list's created handler reads the entry inside it, as widget_instance_initialize runs it */
static struct widget_instance screen;
static struct widget_instance *ui_widget_load_by_name_or_tag(char const *name, long a, struct widget_instance *b,
    short c, long d, long e, short f)
{ (void)name; (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; if (!loads) return NULL; seen = map_list_entry_now(); return &screen; } /* fake: the load, failing when the probe says */
static boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *deleted)
{ (void)widget; if (!ui_widget_load_by_name_or_tag(name, NONE, NULL, NONE, NONE, NONE, NONE)) return FALSE; *deleted = TRUE; return TRUE; } /* fake: as the real one, a load */
/* PRODUCTION */
int main(void)
{
    struct widget_instance card;
    boolean deleted = FALSE;

    /* an open passes its entry to the visit it makes */
    loads = TRUE;
    assert(ui_widget_port_map_list_open(HALO_MAP_TABS_CUSTOM_CAMPAIGN, "map", &card, &deleted) && deleted);
    assert(seen == HALO_MAP_TABS_CUSTOM_CAMPAIGN);
    assert(ui_widget_port_map_list_open(HALO_MAP_TABS_HOST_BETWEEN_ROUNDS, "map", NULL, NULL));
    assert(seen == HALO_MAP_TABS_HOST_BETWEEN_ROUNDS);
    /* after it, a visit nothing declares is a host's CREATE */
    assert(map_list_entry_now() == HALO_MAP_TABS_HOST);
    /* a disc wrapper's load declares its entry (split screen's here) for the length of that load only */
    {
        int before = ui_widget_port_map_list_entry_save();
        ui_widget_port_map_list_declare(HALO_MAP_TABS_SPLIT_SCREEN);
        assert(map_list_entry_now() == HALO_MAP_TABS_SPLIT_SCREEN);
        ui_widget_port_map_list_entry_restore(before);
        assert(map_list_entry_now() == HALO_MAP_TABS_HOST);
    }
    /* an explicit open wins over the declaration of the wrapper it loads */
    {
        int before = ui_widget_port_map_list_entry_save();
        ui_widget_port_map_list_declare(HALO_MAP_TABS_SPLIT_SCREEN);
        ui_widget_port_map_list_entry_restore(before);
        assert(ui_widget_port_map_list_open(HALO_MAP_TABS_HOST_BETWEEN_ROUNDS, "map", NULL, NULL));
        assert(seen == HALO_MAP_TABS_HOST_BETWEEN_ROUNDS);
    }
    /* an open that fails leaves no mark: the next visit, a host's CREATE, opens as itself */
    loads = FALSE;
    assert(!ui_widget_port_map_list_open(HALO_MAP_TABS_CUSTOM_CAMPAIGN, "map", &card, &deleted));
    assert(!ui_widget_port_map_list_open(HALO_MAP_TABS_HOST_BETWEEN_ROUNDS, "map", NULL, NULL));
    assert(map_list_entry_now() == HALO_MAP_TABS_HOST);
    printf("map entry open: ok\n");
    return 0;
}
"""


def test_an_entry_goes_with_its_open_only(tmp_path=None):
    """Bug class: a one-shot mark that outlives its use. The Map screen's entry was a global mark its opener set and
    the next visit consumed, so an open that failed left it for an unrelated visit (a host's CREATE opening as the
    custom campaign entry). It is now set only for the length of the open (ui_widget_port_map_list_open), inside which
    the screen's handlers run. The probe opens as each entry, then fails an open and checks the next visit is a
    host's CREATE; every opener of ours goes through it."""
    from probekit import cc, source

    functions = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(functions, 'map_list_initialize', 'map_list_entry_now(', depth=0)
    for path, function in ((ROOT / 'source/interface/ui_widget.c', 'network_game_reset_to_pregame_ui'),
                           (functions, 'ui_widget_port_load_level_card_choose')):
        source.assert_reaches(path, function, 'ui_widget_port_map_list_open(', depth=0)
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_entry_open.c', directory / 'map_entry_open'
        probe.write_text(ENTRY_HARNESS.replace('/* PRODUCTION */', source.region(functions, 'map entry')))
        cc.build([probe], output=binary, includes=[ROOT / 'port/runtime/include'], extra_warnings=True,
                 sanitize=True, relaxed=['unused-function'])
        subprocess.run([str(binary)], check=True)


def test_a_shared_screen_takes_its_entry_from_the_flow_that_opened_it():
    """Bug class: a shared screen picks its continuation from ambient state instead of from the flow that opened it.
    Split screen's map pick is a disc wrapper the table redirects to the one Map screen, and the screen guessed split
    screen from network_game_is_splitscreen_local(), which is still false while the players pick: a split screen
    game's map went on to a network host's lobby. Each wrapper now declares its entry (the generated table in
    menu_equivalence.h) when its load is redirected, for the length of that load; nothing guesses from the game."""
    import re
    import xbox_menus

    # every disc wrapper the table sends to the Map screen declares an entry, and the entries are the enum's own
    target = 'pc/xbox/' + xbox_menus.MP + '/connected/connected_map_select_wrapper'
    redirected = {name for name, ours in xbox_menus.SCREEN_ALWAYS if ours == target}
    declared = dict(xbox_menus.MAP_PICKER_ENTRIES)
    assert redirected == set(declared), 'every wrapper redirected to the Map screen declares its entry'
    enum = probe_source.enumeration(ROOT / 'port/runtime/include/halo_ui_map_tabs.h', 'HALO_MAP_TABS_HOST')
    assert re.findall(r'HALO_MAP_TABS_(\w+)', enum) == list(xbox_menus.MAP_ENTRIES), \
        'the generated entry numbers follow enum halo_map_tabs_entry'
    assert declared['ui/shell/' + xbox_menus.MP + '/split_screen/splitscreen_map_select_wrapper'] == 'SPLIT_SCREEN'
    # the declaration is made where a redirected load is opened, and lasts for that load only
    probe_source.assert_reaches(ROOT / 'port/linux/game/menu_tags.c', 'pc_menu_screen_open', 'menu_screen_map_entry(')
    load = probe_source.body(ROOT / 'source/interface/ui_widget.c', 'ui_widget_load_by_name_or_tag')
    assert probe_source.calls_in_order(load, 'ui_widget_port_map_list_entry_save', 'pc_menu_screen_open',
                                       'ui_widget_port_map_list_entry_restore')
    # and the Map screen no longer reads the game to guess its entry
    region = probe_source.region(ROOT / 'port/linux/game/menu_functions.c', 'map entry')
    assert 'network_game_is_splitscreen_local' not in probe_source.mask(region)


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


def test_every_campaign_start_reaches_the_games_one_difficulty_screen():
    """Class: one question (which difficulty) asked by two screens. LOAD LEVEL opens the game's SELECT DIFFICULTY
    after a level; every start from SELECT MAP (the custom campaign entry, a host's co-op) opens that same screen, the
    flow declaring its next step; the screen's start reaches that declared step, by no name matching; and nothing of
    ours draws or answers a difficulty list."""
    from probekit import source

    from xml.etree import ElementTree as ET

    menus = ROOT / 'port/linux/game/menu_functions.c'
    handlers = ROOT / 'source/interface/ui_widget_event_handler_functions.c'
    opened = {e.get('open') for e in ET.parse(ROOT / 'tools/menu_sources/main_menu.xml').iter('on')}
    assert opened.issuperset({'main_menu/difficulty_select/difficulty_select_list_screen'})
    source.assert_reaches(menus, 'map_list_choose', 'DIFFICULTY_SCREEN_NAME', depth=0)
    source.assert_reaches(menus, 'map_list_choose', 'DIFFICULTY_NEXT_SERVER_SETUP', depth=0)
    # (every function the disc's screen runs to start, read from its bindings: a hook on a handler no screen binds
    # passes a probe that calls it and never runs in the game)
    for name in sorted({'start_new_game', *difficulty_screen_starts().values()}):
        source.assert_reaches(handlers, name, 'ui_widget_port_difficulty_next', depth=0)


def test_the_ad_hoc_difficulty_step_is_gone():
    from probekit import source

    menus = ROOT / 'port/linux/game/menu_functions.c'
    text = menus.read_text()
    for retired in ('MAP_STEP_DIFFICULTIES', 'MAP_STEP_MAPS', 'map_step_open', 'map_step_count', 'map_difficulty_text'):
        assert retired not in text, f'{retired} came back: the game has one SELECT DIFFICULTY screen'
    assert source.reach(menus, 'map_list_choose', 1).keys().isdisjoint({'campaign_start'})


def test_the_load_level_card_slot_is_the_one_constant_not_a_literal():
    """Bug class: the card slot written as 10 and 11 beside HALO_LOAD_LEVEL_LEVELS, so a change to the constant leaves
    the level list's array, its availability mark and its open rule on the old slot. The sites name the constant."""
    import re
    source = ROOT / 'source/interface'
    handler = (source / 'ui_widget_event_handler_functions.c').read_text()
    data = (source / 'ui_widget_game_data_input_functions.c').read_text()
    lines = [l for l in handler.splitlines() + data.splitlines()
             if 'single_player_level_data' in l or 'generated_count >' in l or 'level_index !=' in l]
    assert lines
    for line in lines:
        assert not re.search(r'(?<![\w.])1[01](?![\w.])', line.replace('0x58', '')), \
            f'a literal card slot instead of HALO_LOAD_LEVEL_LEVELS: {line.strip()}'
    named = [l for l in lines if 'HALO_LOAD_LEVEL_LEVELS' in l]
    assert len(named) >= 4, 'the array size, availability mark, open rule and extern all name the constant'


def test_menu_code_names_the_solo_map_only_through_the_deferring_helper():
    """main_set_map_name queues an immediate map change once a ui map is loaded, so a menu that only names the map for a
    later step (the difficulty screen) must defer it: one helper does both, and no menu code calls the setter itself."""
    menus = 'port/linux/game/menu_functions.c'
    helper = 'ui_widget_port_set_solo_map'
    probe_source.assert_reaches(menus, helper, 'main_set_map_name(', depth=1)
    probe_source.assert_reaches(menus, helper, 'main_defer_map_map_change', depth=1)
    # ui_set_next_level starts the level after a won map, so its immediate change is the intent
    # benchmark_scenario_load is a headless benchmark loader, not a menu: it loads its recorded map at once
    allowed = {('source/interface/ui_widget.c', 'ui_set_next_level'),
               ('port/linux/game/benchmark_scenario.c', 'benchmark_scenario_load')}
    callers = set()
    # vendored libraries are not our menu code (and do not all parse)
    ours = [p for p in sorted((ROOT / 'port').rglob('*.c')) if 'third_party' not in p.relative_to(ROOT).parts]
    for path in sorted((ROOT / 'source/interface').glob('*.c')) + ours:
        rel, text = str(path.relative_to(ROOT)), probe_source.read(path)
        for name, *_ in probe_source.definitions(text, rel):
            if probe_source.reach_contains(path, name, 'main_set_map_name(', depth=0):
                callers.add((rel, name))
    assert callers - allowed == {(menus, helper)}, callers


def test_a_new_campaign_forgets_the_custom_map_before_naming_the_disc_map():
    """difficulty_next.map_name outlives a solo custom start; the new-campaign path must clear it before it names the
    disc map, or start_new_game would load the stale custom map instead of the first level."""
    probe_source.assert_reaches('source/interface/ui_widget_event_handler_functions.c', 'new_campaign_decision',
                                'ui_widget_port_forget_solo_map', depth=0)
