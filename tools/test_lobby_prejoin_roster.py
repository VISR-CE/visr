"""Every lobby state with known players draws them.

Bug class: a lobby that knows its players and draws none of them. The pre-join lobby once drew an empty panel
because the listing's roster was never read; the game lobby draws the joined players. `preview_roster_entries` is
compiled in isolation with the listing's players and this machine's split-screen joiners: every listed player and
every local joiner must come out as an entry, on its team in a team game and in one list in a free-for-all. The
probe also checks the wiring: both the pre-join lobby (`preview_update`) and the game lobby (`lobby_roster_show`)
draw through the one `lobby_roster_draw`. That the pre-join lobby never opens without players to show is checked in
`test_join_warning.py`.
"""

from pathlib import Path
import subprocess

from probekit import cc, source as probe_source


ROOT = Path(__file__).resolve().parents[1]
MENU_FUNCTIONS = ROOT / "port/linux/game/menu_functions.c"

HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define MAXIMUM_LOCAL_PLAYERS 4
#define P2P_LISTING_MAXIMUM_ROSTER 16
struct p2p_roster_player { signed char team; char name[12]; };
struct player_profile { wchar_t player_name[12]; };
static struct { short preview_roster_count; struct p2p_roster_player preview_roster[P2P_LISTING_MAXIMUM_ROSTER]; } multiplayer;
static boolean playing[MAXIMUM_LOCAL_PLAYERS];
static boolean lobby_controller_playing(short controller) { return playing[controller]; }
static void player_ui_get_active_player_profile(short controller, struct player_profile *profile)
{
    swprintf(profile->player_name, NUMBEROF(profile->player_name), L"Local%%d", controller + 1);
}
static wchar_t *ustrncpy(wchar_t *to, wchar_t const *from, size_t count) { return wcsncpy(to, from, count); }
%(entry)s
%(name_set)s
%(production)s
static void listed(short index, signed char team, char const *name)
{
    multiplayer.preview_roster[index].team = team;
    snprintf(multiplayer.preview_roster[index].name, sizeof(multiplayer.preview_roster[index].name), "%%s", name);
}
static void dump(char const *label)
{
    struct lobby_roster_entry entries[P2P_LISTING_MAXIMUM_ROSTER + MAXIMUM_LOCAL_PLAYERS];
    boolean teams;
    short count = preview_roster_entries(entries, (short)NUMBEROF(entries), &teams), index;
    printf("%%s teams=%%d count=%%d", label, teams, count);
    for (index = 0; index < count; index++)
        printf(" %%ls/%%d/%%d", entries[index].name, entries[index].team, entries[index].own);
    printf("\n");
}
int main(void)
{
    /* a team game: three listed players, two local joiners going to the smaller team */
    multiplayer.preview_roster_count = 3;
    listed(0, 0, "Alpha"); listed(1, 1, "Bravo"); listed(2, 0, "Charlie");
    playing[0] = playing[2] = TRUE;
    dump("teams");
    /* a free-for-all (Delta's -1), a full listed roster and one local joiner */
    multiplayer.preview_roster_count = P2P_LISTING_MAXIMUM_ROSTER;
    for (short index = 0; index < P2P_LISTING_MAXIMUM_ROSTER; index++)
    {
        char name[12];
        snprintf(name, sizeof(name), "P%%02d", index);
        listed(index, -1, name);
    }
    playing[2] = FALSE;
    dump("ffa");
    /* local joiners alone */
    multiplayer.preview_roster_count = 0;
    playing[1] = TRUE;
    dump("local");
    return 0;
}
'''


def run(tmp_path) -> dict[str, str]:
    probe = tmp_path / "lobby_prejoin_roster.c"
    probe.write_text(HARNESS % {"entry": probe_source.structure(MENU_FUNCTIONS, "lobby_roster_entry"),
                                "name_set": probe_source.function(MENU_FUNCTIONS, "lobby_roster_name_set"),
                                "production": probe_source.function(MENU_FUNCTIONS, "preview_roster_entries")})
    program = cc.build([probe], output=tmp_path / "lobby_prejoin_roster", std="c11", extra_warnings=True)
    lines = subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout.splitlines()
    return {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in lines}


def test_prejoin_lobby_draws_every_known_player(tmp_path):
    results = run(tmp_path)
    # listed players keep their teams; local joiners fill the smaller team, one at a time
    assert results["teams"] == ("teams=1 count=5 Alpha/0/0 Bravo/1/0 Charlie/0/0 Local1/1/1 Local3/0/1"), results["teams"]
    # a free-for-all: one list, every listed player, then the local joiner
    ffa = results["ffa"].split()
    assert ffa[:2] == ["teams=0", "count=17"], results["ffa"]
    assert ffa[2:] == [f"P{index:02d}/0/0" for index in range(16)] + ["Local1/0/1"], results["ffa"]
    # with nothing listed, the local joiners still show
    assert results["local"] == "teams=0 count=2 Local1/0/1 Local2/0/1", results["local"]


def test_every_lobby_draws_through_the_one_roster():
    probe_source.assert_reaches(MENU_FUNCTIONS, "preview_update", "preview_roster_entries(", depth=1)
    probe_source.assert_reaches(MENU_FUNCTIONS, "preview_update", "lobby_roster_draw(", depth=1)
    probe_source.assert_reaches(MENU_FUNCTIONS, "lobby_roster_show", "lobby_roster_draw(", depth=1)


def test_fake_prejoin_lobby_stays_a_development_fixture():
    """The fake games' pre-join lobby (for screenshots) opens only in development builds with the fake list on, a
    fake never joins (it has no host behind it), and its names and rosters fit what a real listing can carry."""
    select = probe_source.body(MENU_FUNCTIONS, "lobby_browser_select")
    assert probe_source.calls_in_order(select, "config_boolean(\"debug.browser_fake_games\")",
                                       "host_development_hooks()", "prejoin_fake_open("), select
    # preview_join refuses the fake game, and the preview finds it
    probe_source.assert_reaches(MENU_FUNCTIONS, "preview_join", "prejoin_fake_game(", depth=1)
    probe_source.assert_reaches(MENU_FUNCTIONS, "preview_game", "prejoin_fake.game", depth=1)
    # a real game ends the fake's lobby (it clears the fake unless the game is the fake)
    probe_source.assert_reaches(MENU_FUNCTIONS, "prejoin_open_or_join", "prejoin_fake_game(", depth=1)
    # the fake rosters fit a listing
    for name in ("browser_fake_free_for_all", "browser_fake_teams"):
        table = probe_source.block(MENU_FUNCTIONS, f"{name}[] =")
        players = table.count("{ ")
        assert 0 < players <= 16, (name, players)
        for player in table.split("\"")[1::2]:
            assert 0 < len(player) <= 11, (name, player)
    # the fake games' names fit Halo's 15-character server name, so screenshots never show a cut name
    games = probe_source.block(MENU_FUNCTIONS, "fakes[] =")
    names = [row.split("\"")[1] for row in games.splitlines() if row.strip().startswith("{ \"")]
    assert len(names) > 10, names
    for game in names:
        assert 0 < len(game) <= 15, game


def test_one_opener_for_the_prejoin_lobby():
    """Only `prejoin_open_or_join` opens the pre-join lobby, so the rule it keeps (players known, or a direct join)
    holds for every way in: the browser, the fake games and Direct Link all go through it."""
    text = probe_source.mask(probe_source.read(MENU_FUNCTIONS), strings=False)
    users = [name for name, _, brace, end in probe_source.definitions(text, "menu_functions.c")
             if "PREVIEW_NAME" in text[brace:end]]
    assert users == ["prejoin_open_or_join"], users
    # nothing else names the screen: no other C source, and no menu XML opens it
    screen = "lobby\\\\preview_screen"
    for path in (ROOT / "port").rglob("*.[chm]"):
        source = probe_source.mask(path.read_text(errors="replace"), strings=False)
        if path != MENU_FUNCTIONS:
            assert screen not in source and "PREVIEW_NAME" not in source, path
    assert text.count(screen) == 1  # the define
    for path in (ROOT / "port/assets/menus").rglob("*.xml"):
        assert "lobby/preview_screen\"" not in path.read_text().replace('name="xbox/main_menu/multiplayer_type_select'
                                                                           '/lobby/preview_screen"', ""), path


def test_prejoin_lobby_runs_only_its_own_commands():
    """Every click target reachable from the pre-join lobby (its widgets, their children, and the lobby roster widgets
    it shares) runs nothing of the joined lobby's: a game not yet joined has no team to switch, no invite and no
    leave. The class: a widget shared between the two screens carrying a joined-lobby action."""
    import xml.etree.ElementTree as ET

    tree = ET.parse(ROOT / "port/assets/menus/xbox/main_menu.multiplayer_type_select.lobby.xml")
    widgets = {element.get("name"): element for element in tree.iter("widget")}
    preview = [name for name in widgets if name.endswith("/preview_screen")]
    assert len(preview) == 1, preview
    seen, pending, runs = set(), list(preview), []
    while pending:
        name = pending.pop()
        if name in seen or name not in widgets:
            continue
        seen.add(name)
        element = widgets[name]
        # (the screen's own "created" reset, port lobby open, is shared on purpose: it is not a click target)
        runs += [(name, on.get("run")) for on in element.iter("on") if on.get("run") and on.get("event") != "created"]
        runs += [(name, item.get("run")) for item in element.iter() if item.tag != "on" and item.get("run")]
        pending += [entry.get("widget") for entry in element.iter("child")]
    assert len(seen) > 20, len(seen)  # the roster panels and entries are reached, not only the screen
    joined = [(name, run) for name, run in runs
              if run.startswith("port lobby") and not run.startswith("port lobby preview")]
    assert not joined, joined
    # the switch targets stay in the joined lobby
    assert any(run == "port lobby team left" for _, run in
               ((w, on.get("run")) for w in widgets.values() for on in w.iter("on")))
