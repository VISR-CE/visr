"""The game lobby's roster reaches every one of 128 players.

Bug class: a roster capped by its layout. A panel shows a fixed number of entries, and a list whose window cannot
move past that number hides every player after it. `lobby_roster_first` is compiled in isolation and stepped a column
at a time, as "port lobby scroll down" steps it, for the largest rosters (64 + 64 players in a team game, 128 in a
free-for-all); every index must fall inside some window. The probe also checks the wiring: the roster draws from that
window, the dispatch runs the scroll, the lobby screen binds up/down and the right stick to it, and a wheel or drag
over entries that take no focus scrolls instead of hovering.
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

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
%(rows)s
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
    printf("teams %%d\n", unreached(lobby_roster_first, 64, 16));
    printf("free_for_all %%d\n", unreached(lobby_roster_first, 128, 24));
    printf("short %%d\n", unreached(lobby_roster_first, 5, 24));
    printf("upward %%d\n", lobby_roster_first(128, 24, -8));
    printf("broken %%d\n", unreached(roster_without_scrolling, 128, 24));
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


def test_every_one_of_128_players_is_reachable(tmp_path):
    probe = tmp_path / "lobby_roster_scroll.c"
    probe.write_text(HARNESS % {"rows": probe_source.macro(GEOMETRY, "MENU_K12_ENTRY_ROWS"),
                                "production": probe_source.function(MENU_FUNCTIONS, "lobby_roster_first"),
                                "broken": BROKEN})
    program = cc.build([probe], output=tmp_path / "lobby_roster_scroll", std="c11", extra_warnings=True)
    results = dict(line.split() for line in subprocess.run([str(program)], check=True, capture_output=True,
                                                            text=True).stdout.splitlines())
    assert results["teams"] == "0", "a 64-player team panel leaves players unreachable"
    assert results["free_for_all"] == "0", "a 128-player free-for-all roster leaves players unreachable"
    assert results["short"] == "0", "a roster shorter than its panel hides players"
    assert results["upward"] == "0", "scrolling up past the top does not stop at the first entry"
    # the harness catches the class: a roster that cannot scroll hides everyone past its panel
    assert results["broken"] == str(128 - 24)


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
