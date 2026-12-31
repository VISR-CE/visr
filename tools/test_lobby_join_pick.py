"""A second player choosing a profile in a lobby (START) must not still count as a player of the level after the game
starts, or the session ends, with that screen open: a lone gamepad would then be player 2's, and player 1 lose it."""

import subprocess

import pytest

from probekit import cc, source

MENU = 'port/linux/game/menu_functions.c'
PADS = 'port/linux/src/xinput_sdl.c'

PROBE = r"""
#include <stddef.h>
#include <stdio.h>
typedef unsigned char boolean;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_LOCAL_PLAYERS 4
#define PORT_COUNT 4
enum { _client_state_searching, _client_state_joining, _client_state_pregame, _client_state_ingame };
struct network_game { short maximum_players; };
struct advertised_game { boolean open; short player_count, maximum_player_count; };
/* fakes: the menus, the session and its game, this machine's players, the gamepads */
static boolean at_main_menu = TRUE, playing[MAXIMUM_LOCAL_PLAYERS] = { TRUE };
static struct network_game game = { 16 };
static struct advertised_game listed = { TRUE, 1, 16 };
static void *client = &game;
static short client_state = _client_state_pregame, player_spawn_count = 1, lobby_player_count = 1;
static boolean main_menu_is_active(void) { return at_main_menu; }
static void *global_network_game_client_get(void) { return client; }
static struct network_game *network_game_client_get_game(void *c) { return c; }
static short network_game_client_get_state(void *c, short *data) { return client_state; }
static struct advertised_game *preview_game(void) { return &listed; }
static boolean campaign_fail(void) { return FALSE; }
static void display_error_text_deferred(wchar_t const *text, short controller) { }
static boolean lobby_controller_playing(short controller) { return playing[controller]; }
static short lobby_local_player_count(void)
{
    short index, count = 0;
    for (index = 0; client && index < MAXIMUM_LOCAL_PLAYERS; index++)
        count += playing[index];
    return count;
}
static short players_port_local_player_count(void) { return lobby_local_player_count(); }
static struct { boolean adding; short controller; } lobby_join = { FALSE, NONE };
struct widget_instance { int id; };
enum { BUTTON_START };
static struct widget_instance *focused_leaf(struct widget_instance *widget) { return widget; }
static void ui_widget_port_dispatch_event(struct widget_instance *widget, int button, short controller,
    boolean *widget_deleted) { }
typedef struct { int id; } SDL_Gamepad;
static BOOL gamepad_idle(SDL_Gamepad *gamepad) { return TRUE; }
static BOOL lone_gamepad_split;
/* FUNCTIONS */
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
static SDL_Gamepad pad;
static SDL_Gamepad *pads[PORT_COUNT] = { &pad };
static int lone_pad_port(void) { return port_gamepad(pads, 1, 0) ? 0 : port_gamepad(pads, 1, 1) ? 1 : NONE; }
int main(void)
{
    int from_preview;
    boolean deleted = FALSE;

    for (from_preview = 0; from_preview < 2; from_preview++)
    {
        /* choosing a profile: the one gamepad is the player's being added, the keyboard player 1's */
        at_main_menu = TRUE; client = &game; client_state = from_preview ? _client_state_searching : _client_state_pregame;
        CHECK(lone_pad_port() == 0);
        CHECK(from_preview ? preview_add(NULL, 1, &deleted) : lobby_join_start(NULL, 1, &deleted));
        CHECK(pc_menu_split_players() && lone_pad_port() == 1);
        /* the game starts with the screen still open: one player plays it, on either */
        client_state = _client_state_ingame; at_main_menu = FALSE;
        CHECK(!pc_menu_split_players() && lone_pad_port() == 0);
        /* and it does not come back with the menus */
        at_main_menu = TRUE; client_state = _client_state_pregame;
        CHECK(!pc_menu_split_players());
        /* the session ends instead, and another begins */
        CHECK(from_preview ? preview_add(NULL, 1, &deleted) : lobby_join_start(NULL, 1, &deleted));
        client = NULL;
        CHECK(!pc_menu_split_players() && lone_pad_port() == 0);
        client = &game;
        CHECK(!pc_menu_split_players());
        /* ADD PLAYER waiting for its START ends with its lobby too */
        CHECK(lobby_add_player() && pc_menu_split_players());
        at_main_menu = FALSE;
        CHECK(!pc_menu_split_players() && lone_pad_port() == 0);
        at_main_menu = TRUE;
        CHECK(!pc_menu_split_players());
        /* a player really added counts in the level */
        playing[1] = TRUE; at_main_menu = FALSE;
        CHECK(pc_menu_split_players() && lone_pad_port() == 1);
        playing[1] = FALSE;
    }
    return 0;
}
"""


def run(tmp_path, name='probe'):
    if not cc.available():
        pytest.skip('A C compiler is required for the lobby join probe')
    functions = '\n'.join([source.function(MENU, name) for name in (
        'lobby_joining_controller', 'pc_menu_split_players', 'lobby_add_player', 'lobby_join_start',
        'preview_add')] +
        [source.function(PADS, 'port_gamepad')])
    probe, binary = tmp_path / f'{name}.c', tmp_path / name
    probe.write_text(PROBE.replace('/* FUNCTIONS */', functions))
    cc.build([probe], output=binary, std='gnu11', relaxed=['unused-function', 'unused-parameter'], sanitize=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_a_profile_pick_ends_with_its_lobby(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


GUARD = 'if (!main_menu_is_active() || !global_network_game_client_get())'


@pytest.mark.parametrize('before, after', [
    # never ended (as it was): the pick counts as a player of every level until the next lobby
    (GUARD, 'if (0)'),
    (GUARD, 'if (!main_menu_is_active())'),
    (GUARD, 'if (!global_network_game_client_get())'),
    ('{\n\t\tlobby_join.adding = FALSE;\n\t\tlobby_join.controller = NONE;\n\t}\n\treturn',
     '{\n\t\tlobby_join.controller = NONE;\n\t}\n\treturn'),
])
def test_negative_controls_fail(tmp_path, before, after):
    with source.mutating(MENU, before, after):
        result = run(tmp_path, 'mutant')
    assert result.returncode == 1 and 'FAIL' in result.stdout, result.stdout + result.stderr


def test_only_the_helper_reads_the_pick():
    """Every reader goes through lobby_joining_controller, so none sees a pick left by an ended lobby."""
    text = source.text(MENU)
    helper = source.function(MENU, 'lobby_joining_controller')
    rest = text.replace(helper, '')
    uses = [line.strip() for line in rest.splitlines() if 'lobby_join.controller' in line]
    assert uses and all(line.startswith('lobby_join.controller = ') for line in uses), uses
