"""The game lobby's roster reaches every one of 128 players.

Bug class: a roster capped by its layout. A panel shows a fixed number of entries, and a list whose window cannot
move past that number hides every player after it. `lobby_roster_first` is compiled in isolation and stepped a column
at a time, as "port lobby scroll down" steps it, for the largest rosters (64 + 64 players in a team game, 128 in a
free-for-all); every index must fall inside some window. The probe also checks the wiring: the roster draws from that
window, the dispatch runs the scroll, the lobby screen binds up/down and the right stick to it, and a wheel or drag
over entries that take no focus scrolls instead of hovering.

A second probe steps `lobby_scroll` itself for each input kind (a controller on either team, the keyboard with no
local player, a mouse, a touch) over team games split across the teams and all on one team, and a full
free-for-all: every entry on both panels must come into view, and scrolling up must return both panels to the top.
Without a pointer, a team game's two panels scroll together a page at a time; a pointer scrolls the panel under it.
"""

from pathlib import Path
import re
import subprocess

from probekit import cc, source as probe_source


ROOT = Path(__file__).resolve().parents[1]
MENU_FUNCTIONS = ROOT / "port/linux/game/menu_functions.c"
UI_WIDGET = ROOT / "source/interface/ui_widget.c"
LOBBY_XML = ROOT / "port/assets/menus/xbox/main_menu.multiplayer_type_select.lobby.xml"
GEOMETRY = ROOT / "port/linux/include/menu_geometry.h"
GEOMETRY_MACROS = ("MENU_K12_ENTRY_ROWS", "MENU_K12_FFA_COLUMNS", "MENU_K12_RED_X", "MENU_K12_BLUE_X")

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
%(geometry)s
#define TEAM_CAP (2 * MENU_K12_ENTRY_ROWS)
#define FFA_CAP (MENU_K12_FFA_COLUMNS * MENU_K12_ENTRY_ROWS)
%(production)s
%(broken)s
/* steps a window down a column at a time until it stops moving and prints the entries it never showed */
static int unreached(short (*first_of)(short, short, short), short total, short cap)
{
    char seen[256] = { 0 };
    short first = first_of(total, cap, 0), previous = -1, steps = 0, index, missing = 0;
    while (first != previous && steps++ < 1000)
    {
        for (index = first; index < first + cap && index < total; index++)
            seen[index] = 1;
        previous = first;
        first = first_of(total, cap, (short)(first + MENU_K12_ENTRY_ROWS));
    }
    for (index = 0; index < total; index++)
        missing += !seen[index];
    return missing;
}
int main(void)
{
    printf("teams %%d\n", unreached(lobby_roster_first, 64, TEAM_CAP));
    printf("one_team %%d\n", unreached(lobby_roster_first, 128, TEAM_CAP));
    printf("free_for_all %%d\n", unreached(lobby_roster_first, 128, FFA_CAP));
    printf("short %%d\n", unreached(lobby_roster_first, 5, FFA_CAP));
    printf("upward %%d\n", lobby_roster_first(128, FFA_CAP, -MENU_K12_ENTRY_ROWS));
    printf("broken %%d\n", unreached(roster_without_scrolling, 128, FFA_CAP));
    printf("broken_expected %%d\n", 128 - FFA_CAP);
    return 0;
}
'''

BROKEN = '''
/* the bug class: a window that never leaves the top */
static short roster_without_scrolling(short total, short cap, short offset)
{
    (void)total; (void)cap; (void)offset;
    return 0;
}
'''


def geometry() -> str:
    return "\n".join(probe_source.macro(GEOMETRY, name) for name in GEOMETRY_MACROS)


def test_every_one_of_128_players_is_reachable(tmp_path):
    probe = tmp_path / "lobby_roster_scroll.c"
    probe.write_text(HARNESS % {"geometry": geometry(),
                                "production": probe_source.function(MENU_FUNCTIONS, "lobby_roster_first"),
                                "broken": BROKEN})
    program = cc.build([probe], output=tmp_path / "lobby_roster_scroll", std="c11", extra_warnings=True)
    results = dict(line.split() for line in subprocess.run([str(program)], check=True, capture_output=True,
                                                            text=True).stdout.splitlines())
    assert results["teams"] == "0", "a 64-player team panel leaves players unreachable"
    assert results["one_team"] == "0", "a 128-player team panel leaves players unreachable"
    assert results["free_for_all"] == "0", "a 128-player free-for-all roster leaves players unreachable"
    assert results["short"] == "0", "a roster shorter than its panel hides players"
    assert results["upward"] == "0", "scrolling up past the top does not stop at the first entry"
    # the harness catches the class: a roster that cannot scroll hides everyone past its panel
    assert results["broken"] == results["broken_expected"]


SCROLL_HARNESS = r'''
#include <stdio.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
%(geometry)s
#define TEAM_CAP (2 * MENU_K12_ENTRY_ROWS)
#define FFA_CAP (MENU_K12_FFA_COLUMNS * MENU_K12_ENTRY_ROWS)
struct network_player { char team_index; };
static short lobby_scroll_first[2], lobby_scroll_total[2], lobby_scroll_cap;
static boolean lobby_scrolled[2], lobby_scroll_teams;
static int pointer_controls;
static short pointer_x;
static struct network_player local_player;
static struct network_player *local;
static int halo_menu_pointer_controls(void) { return pointer_controls; }
static short ui_widget_port_pointer_x(void) { return pointer_x; }
static struct network_player *lobby_local_player(short controller) { (void)controller; return local; }
%(roster_first)s
%(production)s
/* the bug class: without a pointer, only the player's own team panel scrolls */
static boolean lobby_scroll_own_team(short controller, short direction)
{
    short panel = 0;
    if (lobby_scroll_teams && halo_menu_pointer_controls() != 0)
        panel = (short)(ui_widget_port_pointer_x() >= MENU_K12_BLUE_X);
    else if (lobby_scroll_teams)
    {
        struct network_player *player = lobby_local_player(controller);
        panel = (short)(player && player->team_index == 1);
    }
    lobby_scrolled[panel] = TRUE;
    lobby_scroll_first[panel] = lobby_roster_first(lobby_scroll_total[panel], lobby_scroll_cap,
        (short)(lobby_scroll_first[panel] + direction * MENU_K12_ENTRY_ROWS));
    return TRUE;
}
enum { CONTROLLER_RED, CONTROLLER_BLUE, KEYBOARD, MOUSE, TOUCH, KINDS };
static const char *kind_names[KINDS] = { "controller_red", "controller_blue", "keyboard", "mouse", "touch" };
/* marks what each panel shows now */
static void mark(char seen[2][256], short panels)
{
    short panel, index;
    for (panel = 0; panel < panels; panel++)
        for (index = lobby_scroll_first[panel];
             index < lobby_scroll_first[panel] + lobby_scroll_cap && index < lobby_scroll_total[panel]; index++)
            seen[panel][index] = 1;
}
/* steps the scroll down (with the pointer over each panel in turn for a pointer) until nothing moves, then back up;
   prints the entries never shown on either panel and whether scrolling up returned both panels to the top */
static void reach(boolean (*scroll)(short, short), const char *name, boolean teams, short red, short blue, int kind)
{
    char seen[2][256] = { { 0 } };
    short panels = teams ? 2 : 1, target, panel, index, steps, missing = 0, before[2];
    lobby_scroll_teams = teams;
    lobby_scroll_cap = teams ? TEAM_CAP : FFA_CAP;
    lobby_scroll_total[0] = teams ? red : (short)(red + blue);
    lobby_scroll_total[1] = teams ? blue : 0;
    lobby_scroll_first[0] = lobby_scroll_first[1] = 0;
    pointer_controls = kind == MOUSE || kind == TOUCH;
    local_player.team_index = kind == CONTROLLER_BLUE;
    local = kind == KEYBOARD ? NULL : &local_player;
    for (target = 0; target < (pointer_controls ? panels : 1); target++)
    {
        pointer_x = (short)(target ? MENU_K12_BLUE_X + 1 : MENU_K12_RED_X + 1);
        mark(seen, panels);
        for (steps = 0; steps < 1000; steps++)
        {
            before[0] = lobby_scroll_first[0];
            before[1] = lobby_scroll_first[1];
            scroll(0, 1);
            mark(seen, panels);
            if (before[0] == lobby_scroll_first[0] && before[1] == lobby_scroll_first[1])
                break;
        }
        for (steps = 0; steps < 1000; steps++)
            scroll(0, -1);
    }
    for (panel = 0; panel < panels; panel++)
        for (index = 0; index < lobby_scroll_total[panel]; index++)
            missing += !seen[panel][index];
    printf("%%s_%%s_%%d_%%d_%%s %%d %%d\n", name, teams ? "teams" : "ffa", red, blue, kind_names[kind], missing,
        lobby_scroll_first[0] == 0 && lobby_scroll_first[1] == 0);
}
int main(void)
{
    static const short teams_cases[][2] = { { 64, 64 }, { 128, 0 }, { 0, 128 }, { 100, 28 }, { 5, 3 } };
    int kind;
    unsigned c;
    for (kind = 0; kind < KINDS; kind++)
    {
        for (c = 0; c < sizeof teams_cases / sizeof teams_cases[0]; c++)
        {
            reach(lobby_scroll, "production", TRUE, teams_cases[c][0], teams_cases[c][1], kind);
            reach(lobby_scroll_own_team, "broken", TRUE, teams_cases[c][0], teams_cases[c][1], kind);
        }
        reach(lobby_scroll, "production", FALSE, 128, 0, kind);
    }
    return 0;
}
'''


def test_every_input_reaches_every_player_on_both_panels(tmp_path):
    probe = tmp_path / "lobby_scroll_inputs.c"
    probe.write_text(SCROLL_HARNESS % {"geometry": geometry(),
                                       "roster_first": probe_source.function(MENU_FUNCTIONS, "lobby_roster_first"),
                                       "production": probe_source.function(MENU_FUNCTIONS, "lobby_scroll")})
    program = cc.build([probe], output=tmp_path / "lobby_scroll_inputs", std="c11", extra_warnings=True)
    results = {}
    for line in subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout.splitlines():
        name, missing, back_to_top = line.split()
        results[name] = (int(missing), back_to_top == "1")
    production = {name: value for name, value in results.items() if name.startswith("production_")}
    assert len(production) == 5 * 6, sorted(production)
    for name, (missing, back_to_top) in production.items():
        assert missing == 0, f"{name}: {missing} players can never be reached"
        assert back_to_top, f"{name}: scrolling up does not return both panels to the top"
    # the harness catches the class: scrolling only the player's own panel strands the other team on a controller
    for name in ("broken_teams_64_64_controller_red", "broken_teams_0_128_controller_red",
                 "broken_teams_128_0_controller_blue", "broken_teams_64_64_keyboard"):
        assert results[name][0] > 0, f"{name}: the broken scroll reached everyone"


def test_roster_scrolling_is_wired():
    probe_source.assert_reaches(MENU_FUNCTIONS, "lobby_roster_show", "lobby_roster_first(", depth=1)
    probe_source.assert_reaches(MENU_FUNCTIONS, "lobby_scroll", "lobby_roster_first(", depth=1)
    dispatch = probe_source.body(MENU_FUNCTIONS, "pc_menu_event_function_invoke")
    for command in ("port lobby scroll up", "port lobby scroll down"):
        assert f'"{command}"' in dispatch, f"the dispatch does not run {command!r}"
    probe_source.assert_reaches(MENU_FUNCTIONS, "pc_menu_event_function_invoke", "lobby_scroll(", depth=1)
    bindings = set(re.findall(r'<on event="([a-z_]+)" run="port lobby scroll (up|down)"', LOBBY_XML.read_text()))
    assert bindings == {("up", "up"), ("down", "down"), ("right_stick_up", "up"), ("right_stick_down", "down")}, (
        f"the lobby screen's scroll bindings are {sorted(bindings)}")
    probe_source.assert_reaches(UI_WIDGET, "ui_widgets_process_mouse", "_widget_dont_focus_a_specific_child_bit",
                                depth=1)
