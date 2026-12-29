"""Catch a count of this machine's players that is not those taking part: the Duo's camera starts, and is asked for, by
two of them (host_duo_dual_decide), so a co-op choice nobody has joined, a player who left, or a pick left behind when the game started must not count, and a
player who picked a profile for split screen counts from that pick (the cover comes on then, not at the lobby) until
they back out."""
from pathlib import Path
import subprocess

from probekit import cc
from probekit import source as probe_source
from harness import function

ROOT = Path(__file__).resolve().parents[1]


def test_local_players_are_those_taking_part(tmp_path):
    menu = (ROOT / "port/linux/game/menu_functions.c").read_text()
    program = r'''
#include <stdio.h>
#include <stdlib.h>
#define NONE -1
#define MAXIMUM_LOCAL_PLAYERS 4
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
static struct { short controller; } lobby_join;
static int on_main_menu, in_session;
static int main_menu_is_active(void) { return on_main_menu; }
static void *global_network_game_client_get(void) { return in_session ? &in_session : 0; }
static short player_spawn_count, in_lobby, in_game, second, picked;
/* fake: the profile picks, the first `picked` controllers' */
static int player_ui_local_player_wants_to_play_multiplayer(short controller) { return controller < picked; }
static short lobby_local_player_count(void) { return in_lobby; }
static short players_port_local_player_count(void) { return in_game; }
static short player_ui_get_single_player_local_player_controller(short player) { (void)player; return second; }
''' + function(menu, "lobby_joining_controller") + function(menu, "picked_local_player_count") + function(menu, "pc_menu_local_players") + r'''
int main(void) {
    for (in_game = 0; in_game <= 4; in_game++)
    for (in_lobby = 0; in_lobby <= 4; in_lobby++)
    for (short joiner = -1; joiner <= 1; joiner++)
    for (int place = 0; place < 4; place++)   /* the pick lasts only on the main menu, in a session */
    for (player_spawn_count = 1; player_spawn_count <= 2; player_spawn_count++)
    for (second = -1; second <= 1; second++)
    for (picked = 0; picked <= 4; picked++) {
        int joining = joiner != NONE && place == 3;
        lobby_join.controller = joiner;
        on_main_menu = place & 1, in_session = place >> 1;
        int want = in_game;
        if (in_lobby + joining > want) want = in_lobby + joining > 4 ? 4 : in_lobby + joining;
        if (player_spawn_count == 2 && second != NONE && want < 2) want = 2;
        if (picked > want) want = picked;   /* split screen's second pick: two, before any lobby; a back-out: one */
        if (pc_menu_local_players() != want) { fprintf(stderr, "want %d\\n", want); return 1; }
    }
    return 0;
}
'''
    source = tmp_path / "probe.c"
    binary = tmp_path / "probe"
    source.write_text(program)
    cc.build([source], output=binary)
    subprocess.run([str(binary)], check=True)


def test_backing_out_of_the_profile_screen_ends_the_picks():
    # the screen before split screen's profiles forgets every pick, as the main menu does, so the cover goes off
    for screen in ("multiplayer_type_menu_initialize", "main_menu_initialize"):
        probe_source.assert_reaches("source/interface/ui_widget_event_handler_functions.c", screen,
                                    "player_ui_clear_multiplayer_joins(")
