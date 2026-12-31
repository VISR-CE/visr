"""SETTINGS opened from a pause menu edits the profile of the player who opened it, not player 1's."""
from __future__ import annotations

import subprocess

import pytest

from probekit import cc, source

MENU = 'port/linux/game/menu_functions.c'

PROBE = r"""
#include <stdio.h>
#include <string.h>
typedef char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_LOCAL_PLAYERS 4
struct player_profile { int progress; };
/* fakes: the profile being edited (NONE after a file that cannot be read, as player_ui.c leaves it) */
static long edit_index = NONE, unreadable = -1, player_one = 2;
static int have_profile = 1, logs;
static long player_ui_get_edit_profile_index(void) { return edit_index; }
static void player_ui_begin_editing_profile(long index) { edit_index = index == unreadable ? NONE : index; }
/* fakes: the players here and their profiles (NONE: none chosen), who opened SETTINGS, and where the game is */
static long player_profiles[MAXIMUM_LOCAL_PLAYERS] = { 2, NONE, NONE, NONE };
static short settings_player;
static int at_main_menu;
static boolean main_menu_is_active(void) { return (boolean)at_main_menu; }
static long player_ui_get_active_player_profile_index(short local_player) { return player_profiles[local_player]; }
/* fakes: what pc_menu_split_players counts. Co-op here spawns two (player_spawn_count); a split-screen network game
spawns one and has its players in the port's count; a player being added in the lobby is lobby_join's */
static short player_spawn_count = 1, lobby_players, port_players = 1, joining = NONE;
static struct { boolean adding; } lobby_join;
static short lobby_joining_controller(void) { return joining; }
static short lobby_local_player_count(void) { return lobby_players; }
static short players_port_local_player_count(void) { return port_players; }
/* fakes: the controller the one player here plays on, and the one the profile was last put on */
static short single_controller = NONE, profile_controller = NONE;
static short player_ui_get_single_player_local_player_controller(short local_player) { return single_controller; }
static boolean campaign_profile(short controller, struct player_profile *profile)
{
    profile_controller = controller;
    return (boolean)have_profile;
}
static void platform_log(const char *format, ...) { logs++; }
unsigned char pc_menu_split_players(void);
/* FUNCTIONS */
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define BEGINS(index) CHECK(pc_menu_profile_edit_begin() && edit_index == (index))
int main(void)
{
    short player;

    /* a split-screen network game: one spawned, the players are the port's */
    port_players = 4;
    for (player = 1; player < MAXIMUM_LOCAL_PLAYERS; player++)
    {
        player_profiles[player] = 3 + player; settings_player = player;
        BEGINS(3 + player);
    }
    /* player 1 opening it afterward gets player 1's */
    settings_player = 0;
    BEGINS(player_one);
    /* a player with no profile, one player here, and the main menu: player 1's */
    settings_player = 2; player_profiles[2] = NONE;
    BEGINS(player_one);
    player_profiles[2] = 5; port_players = 1;
    BEGINS(player_one);
    /* each way a game has several players here: co-op, the lobby's players, one being added, one joining */
    player_spawn_count = 2;
    BEGINS(5);
    player_spawn_count = 1; edit_index = NONE; lobby_players = 2;
    BEGINS(5);
    lobby_players = 0; edit_index = NONE; lobby_join.adding = TRUE;
    BEGINS(5);
    lobby_join.adding = FALSE; edit_index = NONE; joining = 1;
    BEGINS(5);
    joining = NONE; port_players = 2; at_main_menu = 1;
    BEGINS(player_one);
    at_main_menu = 0;
    /* the opening player's file cannot be read: player 1's, logged */
    unreadable = 5; logs = 0;
    BEGINS(player_one);
    CHECK(logs == 1);
    /* player 1's is put on the controller the game is played on, 0 when none is set */
    settings_player = 0; unreadable = -1;
    CHECK(pc_menu_profile_edit_begin() && profile_controller == 0);
    single_controller = 1;
    CHECK(pc_menu_profile_edit_begin() && profile_controller == 1);
    /* no profile at all: nothing to edit */
    have_profile = 0;
    CHECK(!pc_menu_profile_edit_begin());
    return 0;
}
"""


def run(tmp_path, name='probe'):
    if not cc.available():
        pytest.skip('A C compiler is required for the settings probe')
    functions = '\n'.join(source.function(MENU, name) for name in
                          ('pc_menu_split_players', 'settings_player_profile', 'pc_menu_profile_edit_begin'))
    probe, binary = tmp_path / f'{name}.c', tmp_path / name
    probe.write_text(PROBE.replace('/* FUNCTIONS */', functions))
    cc.build([probe], output=binary, std='gnu11', relaxed=['unused-function', 'unused-parameter', 'unused-variable'],
             sanitize=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_settings_edit_the_opening_players_profile(tmp_path):
    source.assert_reaches(MENU, 'profile_edit_begin', 'pc_menu_profile_edit_begin')
    assert 'settings_player = widget ? controller_of(widget) : 0;' in source.function(MENU, 'profile_edit_begin')
    result = run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('before, after', (
    # the opening player's profile: never asked, or asked for player 1
    ('long players = settings_player_profile();', 'long players = NONE;'),
    ('return player_ui_get_active_player_profile_index(settings_player);',
     'return player_ui_get_active_player_profile_index(0);'),
    # several players here not counted, or counted by co-op's spawn count alone
    ('main_menu_is_active() ||\n\t\t!pc_menu_split_players())', 'main_menu_is_active())'),
    ('main_menu_is_active() ||\n\t\t!pc_menu_split_players())',
     'main_menu_is_active() ||\n\t\tplayer_spawn_count < 2)'),
    # settings opened with nothing to edit after a file that could not be read
    ('if (player_ui_get_edit_profile_index() == players)\n\t\t\treturn TRUE;', 'return TRUE;'),
    # a campaign begun on the second controller moved to the first
    ('controller == NONE ? 0 : controller, &profile)', 'controller == NONE ? 0 : 0, &profile)'),
))
def test_negative_controls_fail(tmp_path, before, after):
    with source.mutating(MENU, before, after):
        result = run(tmp_path, 'mutant')
    assert result.returncode == 1 and 'FAIL' in result.stdout, result.stdout + result.stderr
