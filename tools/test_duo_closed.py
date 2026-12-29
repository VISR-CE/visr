"""Catch a closed Duo that pauses a game other machines are in: closing it pauses a local game only
(halo_duo_closed_paused), so a game is local unless another machine is in it, or may join it."""
import subprocess

from probekit import cc
from probekit import source as probe_source

OTHERS = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
#define HALO_PORT_MAXIMUM_NETWORK_PLAYERS 128
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef int boolean;
struct network_player { int valid, local; };
struct network_game { short machine_count; struct network_player players[HALO_PORT_MAXIMUM_NETWORK_PLAYERS]; };
static struct { void *client, *server; boolean accept_remote_connections; } bss_004566dc;
static boolean network_game_is_active(void) { return bss_004566dc.client || bss_004566dc.server; }
static struct network_game *network_game_server_get_game(void *server) { return server; }
static boolean network_player_is_valid(struct network_player *player) { return player->valid; }
static boolean network_game_player_is_local(struct network_player *player) { return player->local; }
/* FUNCTIONS */
int main(void)
{
    static struct network_game game;
    static int client;
    CHECK(!network_game_is_shared());                      /* campaign and split-screen campaign co-op */
    bss_004566dc.client = &client;
    CHECK(network_game_is_shared());                       /* somebody else's game */
    bss_004566dc.server = &game;
    game.machine_count = 1;
    game.players[0] = game.players[1] = (struct network_player){1, 1};
    CHECK(!network_game_is_shared());                      /* split-screen multiplayer */
    bss_004566dc.accept_remote_connections = TRUE;
    CHECK(network_game_is_shared());                       /* a system link or internet host nobody has come to yet */
    bss_004566dc.accept_remote_connections = FALSE;
    game.machine_count = 2;
    CHECK(network_game_is_shared());                       /* a machine that joined, its players not yet in */
    game.machine_count = 1;
    game.players[127] = (struct network_player){1, 0};
    CHECK(network_game_is_shared());                       /* a player whose machine has gone stays until removed */
    return 0;
}
'''


def test_a_game_is_local_unless_another_machine_is_in_it_or_may_join_it(tmp_path):
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(OTHERS.replace("/* FUNCTIONS */",
        probe_source.function("source/networking/network_game_globals.c", "network_game_is_shared")))
    cc.build([source], output=binary)
    subprocess.run([str(binary)], check=True)
