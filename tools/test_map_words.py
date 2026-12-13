"""SELECT MAP's description line: the focused map's description under its name and facts (menu_functions.c's
"map words" region).

A campaign level shows the words LOAD LEVEL's card shows, read from the card's own string list, never from a copy
written for this screen; a multiplayer map shows the first lines of the disc's map screen text; a custom map, campaign
or multiplayer, shows its own description file's words (the `<name>.txt` beside it) and none without one. The disc's words are
broken into short lines for a narrow card, some inside a word ("Cove-" over "nant"), so they are flowed into one line
that the text box wraps in its own width.

Bug classes: a second copy of a text (the words here are found by the card's list), and text that passes its box
(every stock description fits the line's two lines whole; a longer one ends in the fit rule's ellipsis, which
tools/harness/tests/test_text_fit.py holds)."""
import json
import re
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree as ET

import menu_geometry as g
import menu_text_metrics

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus/xbox'
BASE = 'xbox/main_menu/multiplayer_type_select/mp_map_select'
CAMPAIGN_LIST = 'ui\\shell\\main_menu\\solo_level_select\\map_data'
MULTIPLAYER_LIST = 'ui\\shell\\main_menu\\multiplayer_type_select\\mp_map_select\\map_data'

# what SELECT MAP shows for each campaign level, in the campaign's order: LOAD LEVEL's cards' words
CAMPAIGN_WORDS = (
    'Escape intact as Covenant forces board your ship.',
    'Seek out surviving Marines and help them fight the Covenant.',
    'Board a Covenant ship in an attempt to rescue Captain Keyes.',
    'Search for the map room that will lead you to the secrets of Halo.',
    'Defend the Control Room against wave after wave of Covenant troops.',
    'Creep through a swamp to meet the only enemy the Covenant fear.',
    'Fight your way through an ancient security facility in search of the Index.',
    'Reactivate the weapon at the heart of Halo...and learn the truth.',
    'Stage a one-cyborg assault on a Covenant ship and bring back the Captain.',
    'Destroy Halo before Halo destroys all life in the galaxy.',
)
# and for some multiplayer maps (by their place in the disc's list): the first lines, never the player counts
MULTIPLAYER_WORDS = {0: 'Splash Splash Bang Bang', 1: 'Red Blood White Snow', 2: 'Covenant Hydro-Processing Center',
                     4: 'Get on Top', 9: 'The Quick and the Dead', 12: 'A long walk down a short hall...'}

HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
enum { MAP_KIND_SINGLEPLAYER, MAP_KIND_MULTIPLAYER, MAP_KIND_CUSTOM_SINGLEPLAYER, MAP_KIND_CUSTOM_MULTIPLAYER };
static long ustrncmp(wchar_t const *a, wchar_t const *b, unsigned long n) { return wcsncmp(a, b, n); } /* fake */
struct string_list { struct { long count; } strings; };
/* the disc's two lists, as the menus' sources have them, and whether the map in use has them (else ours stand in) */
static wchar_t const *const campaign[] = { %(campaign)s };
static wchar_t const *const multiplayer[] = { %(multiplayer)s };
static boolean disc_lists = TRUE;
static struct string_list lists[2] = { { { sizeof(campaign) / sizeof(campaign[0]) } },
    { { sizeof(multiplayer) / sizeof(multiplayer[0]) } } };
static long tag_loaded(long group, char const *name)
{
    assert(group == 'ustr');
    if (!strcmp(name, "%(campaign_list)s")) return disc_lists ? 0 : NONE;
    if (!strcmp(name, "%(multiplayer_list)s")) return disc_lists ? 1 : NONE;
    if (!strcmp(name, "pc\\xbox\\main_menu\\solo_level_select\\map_data")) return 0;
    if (!strcmp(name, "pc\\xbox\\main_menu\\multiplayer_type_select\\mp_map_select\\map_data")) return 1;
    return NONE;
} /* fake: the two lists */
static struct string_list *unicode_string_list_definition_get(long tag) { return &lists[tag]; } /* fake */
static wchar_t const *unicode_string_list_get_string(long tag, short index)
{
    /* (the game's answers past a list's end with a built-in string: the words must never be that) */
    if (index >= lists[tag].strings.count) return L"A BUILT-IN STRING";
    return tag ? multiplayer[index] : campaign[index];
} /* fake */
/* custom maps by display index: 30 has a description file, 31 has none */
static wchar_t *custom_edition_maps_own_description(short display)
{
    static wchar_t own[] = L"Hold the ridge \r\nagainst the Flood.\r\n\r\n2-4 players";
    return display == 30 ? own : NULL;
} /* fake */
/* PRODUCTION */
static boolean COUNTS(wchar_t const *line) { return map_description_line_is_player_counts(line, line + wcslen(line)); }
static void expect(int kind, short entry, short display, wchar_t const *words)
{
    wchar_t text[MAP_WORDS_LENGTH];
    wmemset(text, L'#', MAP_WORDS_LENGTH);
    map_words(kind, entry, display, text, MAP_WORDS_LENGTH);
    if (wcscmp(text, words))
    {
        fprintf(stderr, "kind %%d entry %%d display %%d: \"%%ls\", not \"%%ls\"\n", kind, entry, display, text, words);
        assert(0);
    }
}
int main(void)
{
    static wchar_t const *const campaign_words[] = { %(campaign_words)s };
    wchar_t small[12];
    int pass;
    short index;
    /* with the disc's lists, and with ours standing in */
    for (pass = 0; pass < 2; pass++)
    {
        disc_lists = !pass;
        for (index = 0; index < 10; index++)
            expect(MAP_KIND_SINGLEPLAYER, index, 100 + index, campaign_words[index]);
%(multiplayer_checks)s
        /* past a list's end (a map the disc has no words for): none, never the game's built-in string */
        expect(MAP_KIND_SINGLEPLAYER, (short)(sizeof(campaign) / sizeof(campaign[0])), 0, L"");
        expect(MAP_KIND_MULTIPLAYER, 3, (short)(sizeof(multiplayer) / sizeof(multiplayer[0])), L"");
        expect(MAP_KIND_MULTIPLAYER, 3, NONE, L"");
    }
    /* a custom map, campaign or multiplayer: its own file's words, or none */
    expect(MAP_KIND_CUSTOM_SINGLEPLAYER, 0, 30, L"Hold the ridge against the Flood.");
    expect(MAP_KIND_CUSTOM_SINGLEPLAYER, 1, 31, L"");
    expect(MAP_KIND_CUSTOM_MULTIPLAYER, 0, 30, L"Hold the ridge against the Flood.");
    expect(MAP_KIND_CUSTOM_MULTIPLAYER, 1, 31, L"");
    /* the flow: breaks of every kind, a word put back together, a compound's hyphen kept, a dash kept */
    {
        wchar_t text[MAP_WORDS_LENGTH];
        map_words_flow(L"wea-\npon of \r\nHydro-\rProcessing -\nnow\n\n\nlater", text, MAP_WORDS_LENGTH);
        assert(!wcscmp(text, L"weapon of Hydro-Processing - now"));
        map_words_flow(L"\n\n  Leading blank lines \n4-16 players\nSupports vehicles", text, MAP_WORDS_LENGTH);
        assert(!wcscmp(text, L"Leading blank lines Supports vehicles"));
        /* the one player-counts check: digit first, " players" inside, eight characters at least */
        assert(COUNTS(L"2-8 players"));
        assert(COUNTS(L"16 players max"));
        assert(!COUNTS(L"Up to 16 players"));
        assert(!COUNTS(L"Two players here"));
        assert(!COUNTS(L"4 or more of them"));
        assert(!COUNTS(L"4 plays"));
        map_words_flow(NULL, text, MAP_WORDS_LENGTH);
        assert(!text[0]);
        /* never past the buffer */
        wmemset(small, L'#', 12);
        map_words_flow(L"Defend the Control Room", small, 8);
        assert(!wcscmp(small, L"Defend ") && small[8] == L'#');
    }
    printf("map words: ok\n");
    return 0;
}
"""


def c_string(text):
    return 'L"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def disc_strings(name):
    """A string list of the disc as the menus' sources have it (tools/menu_sources/strings.xml), line breaks real."""
    strings = ET.parse(ROOT / 'tools/menu_sources/strings.xml').getroot().find(f'strings[@name="{name}"]')
    return [string.get('text').replace('\\n', '\n') for string in strings]


def program():
    from probekit import source

    multiplayer = disc_strings('main_menu/multiplayer_type_select/mp_map_select/map_data')
    checks = ''.join(f'        expect(MAP_KIND_MULTIPLAYER, 3, {index}, {c_string(words)});\n'
                     for index, words in MULTIPLAYER_WORDS.items())
    text = HARNESS % {
        'campaign': ', '.join(c_string(text) for text in disc_strings('main_menu/solo_level_select/map_data')),
        'multiplayer': ', '.join(c_string(text) for text in multiplayer),
        'campaign_list': CAMPAIGN_LIST.replace('\\', '\\\\'),
        'multiplayer_list': MULTIPLAYER_LIST.replace('\\', '\\\\'),
        'campaign_words': ', '.join(c_string(text) for text in CAMPAIGN_WORDS),
        'multiplayer_checks': checks,
    }
    return text.replace('/* PRODUCTION */', source.region(ROOT / 'port/linux/game/menu_functions.c', 'map words'))


def test_every_campaign_level_shows_load_levels_words_and_no_map_gets_written_words(tmp_path=None):
    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe, binary = directory / 'map_words.c', directory / 'map_words'
        probe.write_text(program())
        cc.build([probe], output=binary, extra_warnings=True, sanitize=True, relaxed=['unused-function'])
        subprocess.run([str(binary)], check=True)


def test_the_words_are_read_from_the_list_load_levels_cards_show():
    """Bug class: a second copy of a text. The campaign list the engine reads is the list of every LOAD LEVEL card's
    description widget on the disc, and the multiplayer one is the disc's map screen's; no menu file of ours holds
    the words for this line (the widget has no strings of its own)."""
    from probekit import source

    region = source.region(ROOT / 'port/linux/game/menu_functions.c', 'map words')
    layout = json.loads((ROOT / 'tools/fixtures/disc_menu_layout.json').read_text())
    cards = {name: widget['text_list'] for name, widget in layout.items()
             if isinstance(widget, dict) and '\\solo_level_select\\replay_level_' in name and name.endswith('_data')}
    assert len(cards) == 3 and set(cards.values()) == {CAMPAIGN_LIST}
    assert '#define MAP_WORDS_CAMPAIGN_LIST "%s"' % CAMPAIGN_LIST.replace('\\', '\\\\') in region
    assert MULTIPLAYER_LIST in {widget.get('text_list') for widget in layout.values() if isinstance(widget, dict)}
    assert '#define MAP_WORDS_MULTIPLAYER_LIST "%s"' % MULTIPLAYER_LIST.replace('\\', '\\\\') in region
    root = ET.parse(MENUS / 'main_menu.multiplayer_type_select.mp_map_select.xml').getroot()
    words = root.find(f'widget[@name="{BASE}/map_grid_info_words"]')
    assert words.get('string_list') is None and words.get('strings') is None
    # the line follows the map chosen each frame, with the name and the facts
    update = source.function(ROOT / 'port/linux/game/menu_functions.c', 'map_grid_info_update')
    assert re.search(r'\bmap_words\(map_list\.kind, map_list\.chosen, map_grid_display_index\(map_list\.chosen\), words,', update)
    assert re.search(r'-MENU_MAP_GRID_INFO_WORDS_RISE\b', update)


def test_the_line_is_inside_the_band_and_every_stock_description_fits_it_whole():
    root = ET.parse(MENUS / 'main_menu.multiplayer_type_select.mp_map_select.xml').getroot()
    widgets = {w.get('name').rsplit('/', 1)[-1]: w for w in root.iter('widget')}
    words, facts, name = widgets['map_grid_info_words'], widgets['map_grid_info_facts'], widgets['map_grid_info_name']
    font = words.get('font')
    left, top, width, height = (int(words.get(key)) for key in ('left', 'top', 'width', 'height'))
    # inside the info band, which ends above the bar's rule; under the facts line, which is under the name
    assert (left, top, width, height) == (g.MAP_GRID_X, g.MAP_GRID_INFO_WORDS_Y, g.MAP_GRID_WIDTH,
                                          g.MAP_GRID_INFO_WORDS_HEIGHT)
    assert g.MAP_GRID_INFO_Y <= top and top + height <= g.MAP_GRID_INFO_Y + g.MAP_GRID_INFO_HEIGHT <= g.RULE_Y
    line = menu_text_metrics.line_height(font)
    ink = menu_text_metrics.font(font)['ascending_height'] + menu_text_metrics.font(font)['descending_height']
    assert height == g.MAP_GRID_INFO_WORDS_LINES * line and menu_text_metrics.wraps(font, height)
    facts_top = int(facts.get('top'))
    assert facts_top == g.MAP_GRID_INFO_FACTS_Y and facts_top + ink <= top
    large = menu_text_metrics.font(name.get('font'))
    assert int(name.get('top')) + large['ascending_height'] + large['descending_height'] <= facts_top
    # (moved up to the facts line's place for a map without facts: still under the name)
    assert top - (g.MAP_GRID_INFO_WORDS_Y - g.MAP_GRID_INFO_FACTS_Y) == facts_top
    assert (words.get('color'), words.get('font')) == (facts.get('color'), facts.get('font'))
    # every stock description is drawn whole: at most the line's two lines, no word broken
    multiplayer = [text.split('\n\n')[0].replace(' \n', ' ').replace('-\n', '-').replace('\n', ' ')
                   for text in disc_strings('main_menu/multiplayer_type_select/mp_map_select/map_data')]
    for text in CAMPAIGN_WORDS + tuple(multiplayer):
        lines, complete = menu_text_metrics.layout(font, text, width, True)
        assert complete and len(lines) <= g.MAP_GRID_INFO_WORDS_LINES, (text, lines)
        assert menu_text_metrics.box_fits(font, text, width, height), text


OWN_DESCRIPTION = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef int boolean;
#define NONE -1
#define csmemcmp memcmp
struct custom_edition_map { wchar_t description[128]; };
%(default)s
/* maps by display index: 0 has its author's file, 1 has none (the default words), 2 is a campaign level listed as
a co-op map, and there is no map 3 */
static struct custom_edition_map maps[3] = { { L"Two bases \r\nin a canyon." }, { L"Halo Custom\r\nEdition map" },
    { L"A level's words" } };
static struct custom_edition_map *custom_edition_map_get(short index) { return index >= 0 && index < 3 ? &maps[index] : NULL; }
static short campaign_level_get(short index) { return index == 2 ? 4 : NONE; }
/* PRODUCTION */
%(function)s
int main(void)
{
    assert(!wcscmp(maps[1].description, default_description));
    assert(custom_edition_maps_own_description(0) == maps[0].description);
    assert(!custom_edition_maps_own_description(1));
    assert(!custom_edition_maps_own_description(2));
    assert(!custom_edition_maps_own_description(3) && !custom_edition_maps_own_description(NONE));
    printf("own description: ok\n");
    return 0;
}
"""


def test_a_custom_maps_own_description_is_its_file_and_never_the_default_words(tmp_path):
    """The words SELECT MAP shows for a custom map are the ones its author put in `<name>.txt`: a map without the
    file (which carries the default "Halo Custom Edition map") and a campaign level listed among the co-op maps have
    none, so the line is never filled with words nobody wrote for the map."""
    from probekit import cc, source

    maps = ROOT / 'port/linux/game/custom_edition_maps.c'
    text = OWN_DESCRIPTION % {'default': source.region(maps, 'default description'),
                              'function': source.function(maps, 'custom_edition_maps_own_description')}
    probe, binary = tmp_path / 'own_description.c', tmp_path / 'own_description'
    probe.write_text(text)
    cc.build([probe], output=binary, extra_warnings=True, sanitize=True)
    subprocess.run([str(binary)], check=True)


def test_one_helper_names_a_players_line_for_the_words_and_the_facts_line():
    source = (ROOT / 'port/linux/game/menu_functions.c').read_text()
    assert source.count('static boolean map_description_line_is_player_counts(') == 1
    grid = source[source.index('static void map_grid_player_counts('):]
    grid = grid[:grid.index('\n}\n')]
    flow = source[source.index('static void map_words_flow('):]
    flow = flow[:flow.index('\n}\n')]
    for body in (grid, flow):
        assert 'map_description_line_is_player_counts(' in body
        assert '" players"' not in body and "'p' &&" not in body
