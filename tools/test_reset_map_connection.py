"""A map is started over only where the players can be made again.

The class of bug: a request that only a local game can carry out (starting the map over) reaches a network game or a
film, and the frame loop that carries it out asserts. The real requests run here: `main_reset_map`,
`game_state_revert` and the network co-op host's `main_coop_host_revert`.
"""
import subprocess

from probekit import source
from test_profile_game_hooks import compile_probe

MAIN = "source/main/main.c"
STATE = "source/saved games/game_state.c"

PROBE = r'''
#include <assert.h>
#include <string.h>
typedef int boolean;
#define NONE (-1)
#define FALSE 0
#define TRUE 1
#define TEST_FLAG(value, bit) ((value) & (1U << (bit)))
#define MAIN_CPU_PHASE(...) ((void)0)
#define _error_silent 0
#define error(...) (logged++)
enum { _object_dead_bit, CONFIG_PROFILE_LOCAL_RESPAWN = 5 };
@CONNECTIONS@
static struct {
    boolean main_menu_scenario_loaded, saving_map, reset_map, lost_map; long switch_to_structure_bsp_index;
} main_globals;
static struct { boolean saved_game_valid; } game_state_globals;
static boolean recover_saved_games_hack;
static int connection, logged, read_ok, reads, before, after, reverting, reverted, unpaused;
static struct { int unit_index; struct { unsigned damage_flags; } object; } thing;
#define player_get(index) ((void)(index), &thing)
#define object_get(index) ((void)(index), &thing)
static int game_connection(void) { return connection; }
static long game_time_get(void) { return 100; }
static int local_player_get_player_index(int slot) { (void)slot; return NONE; }
static void config_profile_game_safe_point(int point) { (void)point; }
static void game_state_note_event(const char *name) { (void)name; }
static void game_state_call_before_load_procs(void) { before++; }
static void game_state_call_after_load_procs(void) { after++; }
static boolean game_state_read_from_file(void) { reads++; return read_ok; }
static boolean game_state_port_saved_game_valid(void) { return game_state_globals.saved_game_valid; }
static void network_objects_coop_reverting(void) {}
static void network_coop_reverting(void) { reverting++; }
static void network_coop_reverted(long now) { assert(now == 100); reverted++; }
static void ui_widgets_disable_pause_game(int ticks) { (void)ticks; unpaused++; }
@FUNCTIONS@
static void start(int new_connection, boolean valid, boolean readable) {
    connection = new_connection; read_ok = readable; game_state_globals.saved_game_valid = valid;
    logged = reads = before = after = reverting = reverted = unpaused = 0;
    memset(&main_globals, 0, sizeof(main_globals));
    main_globals.switch_to_structure_bsp_index = 3; main_globals.saving_map = main_globals.lost_map = TRUE;
}
static boolean untouched(void) {
    return !main_globals.reset_map && main_globals.saving_map && main_globals.lost_map
        && main_globals.switch_to_structure_bsp_index == 3;
}
static boolean starts_over(void) {
    return main_globals.reset_map && !main_globals.saving_map && !main_globals.lost_map
        && main_globals.switch_to_structure_bsp_index == NONE;
}
int main(void) {
    static const int shared[] = { _game_connection_network_client, _game_connection_network_server,
        _game_connection_film_playback };
    unsigned i;

    /* a local game starts over: asked for, with no checkpoint, and with one that cannot be read */
    start(_game_connection_local, FALSE, FALSE); main_reset_map(); assert(starts_over() && !logged);
    start(_game_connection_local, FALSE, FALSE); game_state_revert(); assert(starts_over() && !reads);
    start(_game_connection_local, TRUE, FALSE); game_state_revert();
    assert(starts_over() && reads == 1 && !game_state_globals.saved_game_valid && after == 1);
    start(_game_connection_local, TRUE, TRUE); game_state_revert(); assert(untouched() && reads == 1);

    for (i = 0; i < sizeof(shared) / sizeof(*shared); i++) {
        start(shared[i], FALSE, FALSE); main_reset_map(); assert(untouched() && logged == 1);
        start(shared[i], FALSE, FALSE); game_state_revert(); assert(untouched());
        start(shared[i], TRUE, FALSE); game_state_revert(); assert(untouched() && after == 1);
        /* the main menu makes its players whatever the connection is */
        start(shared[i], FALSE, FALSE); main_globals.main_menu_scenario_loaded = TRUE;
        main_reset_map(); assert(starts_over() && !logged);
    }

    /* a co-op host that has no readable checkpoint says so, so that its caller brings the players back another way;
       what was set aside for the load is still put back */
    start(_game_connection_network_server, FALSE, TRUE); assert(!main_coop_host_revert() && !reverting && !reads);
    start(_game_connection_network_server, TRUE, FALSE); assert(!main_coop_host_revert());
    assert(untouched() && reverting == 1 && reverted == 1 && unpaused == 1);
    assert(!main_coop_host_revert() && reads == 1); /* and the second time does not read it again */
    start(_game_connection_network_server, TRUE, TRUE); assert(main_coop_host_revert());
    assert(untouched() && reverted == 1 && !logged);
    return 0;
}
'''


def test_only_a_local_game_starts_the_map_over(tmp_path):
    functions = "\n".join((source.function(MAIN, "main_reset_map"), source.function(STATE, "game_state_revert"),
                           source.function(MAIN, "main_coop_host_revert")))
    connections = source.enumeration("source/game/game.h", "_game_connection_film_playback")
    program = PROBE.replace("@CONNECTIONS@", connections).replace("@FUNCTIONS@", functions)
    subprocess.run([str(compile_probe(tmp_path, program))], check=True)
