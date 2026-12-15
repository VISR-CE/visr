"""Every player-count consumer in co-op counts only players still present."""
from pathlib import Path
import subprocess

from harness import function
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include <assert.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define HALO_PORT_MAXIMUM_NETWORK_MACHINES 4
#define MAXIMUM_LOCAL_PLAYERS 4
#define PLAYER_SLOTS 16
struct data_iterator { int next; long datum_index; };
static int player_data;
static long machine_players[HALO_PORT_MAXIMUM_NETWORK_MACHINES][MAXIMUM_LOCAL_PLAYERS];
static int slot_in_use[PLAYER_SLOTS];
static void data_iterator_new(struct data_iterator *it, int data) { (void)data; it->next = 0; it->datum_index = -1; }
static boolean data_iterator_next(struct data_iterator *it)
{
    while (it->next < PLAYER_SLOTS) {
        int slot = it->next++;
        if (slot_in_use[slot]) { it->datum_index = slot; return TRUE; }
    }
    return FALSE;
}
static long *machine_get_player_list(short machine_index) { return machine_players[machine_index]; }
static boolean coop_player_present(long player_index);
'''

CHECKS = r'''
int main(void)
{
    /* every combination of players in the table and players still on a machine */
    for (int in_table = 0; in_table <= 6; in_table++)
    for (int present = 0; present <= in_table; present++) {
        for (int m = 0; m < HALO_PORT_MAXIMUM_NETWORK_MACHINES; m++)
            for (int p = 0; p < MAXIMUM_LOCAL_PLAYERS; p++) machine_players[m][p] = -1;
        for (int s = 0; s < PLAYER_SLOTS; s++) slot_in_use[s] = s < in_table;
        /* the last (in_table - present) players quit: their entries stay, no machine lists them */
        for (int s = 0; s < present; s++) machine_players[s % 4][s / 4] = s;
        assert(coop_player_count() == present);
    }
    return 0;
}
'''


def test_coop_player_count_counts_only_present_players(tmp_path):
    source = (ROOT / 'port/linux/game/network_coop.c').read_text()
    production = function(source, 'coop_player_present') + function(source, 'coop_player_count')
    src, binary = tmp_path / 'count.c', tmp_path / 'count'
    src.write_text(HARNESS + production + CHECKS)
    cc.build([src], output=binary, std='gnu99', relaxed=['unused-but-set-variable', 'unused-function'], port_stubs=True)
    subprocess.run([str(binary)], check=True)
