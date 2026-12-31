#!/usr/bin/env python3
"""A cluster the structure does not have is visible from nowhere, instead of halting the game.

The class: an assert in front of the port's own guard for a map's bad data. `structure_bsp_get_cluster_pvs` returns an
empty visibility table for a cluster that is not the structure's or whose table is not in the map's data, but the
asserts above that guard ended the game first. The lookups in `source/scenario/scenario.c` had only the asserts. Every
answer for a cluster the structure has is checked against the table itself.

The probe runs the real functions of both files. An assert that fires ends the probe as it ends the game.
"""
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

STRUCTURE = "source/structures/structure_bsp_definitions.c"
SCENARIO = "source/scenario/scenario.c"
LOOKUPS = ("scenario_cluster_index_valid", "scenario_test_pvs", "scenario_location_potentially_visible_local",
           "scenario_location_potentially_visible")

PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
#define long int
#define LONG_BITS 32
#define LONG_BITS_BITS 5
#define MAXIMUM_CLUSTERS_PER_STRUCTURE 512
#define TEST_FLAG(flags, bit) (((flags) & (1u << (bit))) != 0)
#define BIT_VECTOR_SIZE_IN_LONGS(bit_count) (((bit_count) + (LONG_BITS - 1)) >> LONG_BITS_BITS)
#define BIT_VECTOR_SIZE_IN_BYTES(bit_count) (sizeof(long) * BIT_VECTOR_SIZE_IN_LONGS(bit_count))
#define BIT_VECTOR_TEST_FLAG(bit_vector, bit) \
    (TEST_FLAG((bit_vector)[(bit) >> LONG_BITS_BITS], ((bit) & (LONG_BITS - 1))))
#define match_assert(file, line, condition) \
    do { if (!(condition)) { printf("halt: %s\n", #condition); fflush(stdout); exit(3); } } while (0)
typedef unsigned char boolean;
typedef unsigned char byte;
struct tag_block { long count; };
struct tag_data { long size; void *address; };
struct structure_bsp { struct tag_block clusters; struct tag_data cluster_data; };
struct location { long leaf_index; short cluster_index; };
static unsigned long structure_bsp_empty_cluster_pvs[BIT_VECTOR_SIZE_IN_LONGS(MAXIMUM_CLUSTERS_PER_STRUCTURE)];
/* 40 clusters, two longs each: cluster i sees itself and cluster 39 */
#define CLUSTERS 40
static unsigned long probe_table[CLUSTERS][2];
static struct structure_bsp probe_structure = { { CLUSTERS }, { sizeof(probe_table), probe_table } };
static struct structure_bsp *global_structure_bsp_get(void) { return &probe_structure; }
static unsigned long const *players_get_combined_pvs(void) { return probe_table[5]; }
static unsigned long const *players_get_combined_pvs_local(void) { return probe_table[7]; }
'''

MAIN = r'''
int main(int argc, char **argv)
{
    static short const bad[] = { NONE, -2, -32768, CLUSTERS, 511, 32767 };
    int i, j, seen = 0;

    for (i = 0; i < CLUSTERS; i++)
    {
        probe_table[i][i >> 5] |= 1u << (i & 31);
        probe_table[i][1] |= 1u << (39 - 32);
    }
    if (argc > 1 && argv[1][0] == 'v')
    {
        for (i = 0; i < CLUSTERS; i++)
        {
            struct location location = { 0, (short)i };
            if (structure_bsp_get_cluster_pvs(&probe_structure, (short)i) != probe_table[i]) return 4;
            for (j = 0; j < CLUSTERS; j++)
                if (scenario_test_pvs((short)i, (short)j) != (i == j || j == 39)) return 5;
            if (scenario_location_potentially_visible(&location) != (i == 5 || i == 39)) return 6;
            if (scenario_location_potentially_visible_local(&location) != (i == 7 || i == 39)) return 7;
        }
    }
    else if (argc > 1 && argv[1][0] == 's')
    {
        /* the table of the last cluster is cut short */
        probe_structure.cluster_data.size -= 4;
        seen = scenario_test_pvs(39, 39) + !scenario_test_pvs(38, 38);
    }
    else
    {
        int const which = argv[1][0] - '0';
        for (i = 0; i < (int)(sizeof(bad) / sizeof(bad[0])); i++)
        {
            struct location location = { 0, bad[i] };
            if (which == 0) seen += scenario_test_pvs(bad[i], 39);
            if (which == 1) seen += scenario_test_pvs(3, bad[i]);
            if (which == 2) seen += scenario_location_potentially_visible(&location);
            if (which == 3) seen += scenario_location_potentially_visible_local(&location);
        }
    }
    printf("seen %d\n", seen);
    return 0;
}
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cluster-visibility")
    source = folder / "probe.c"
    real = [probe_source.function(STRUCTURE, "structure_bsp_get_cluster_pvs")]
    real += [probe_source.function(SCENARIO, name) for name in LOOKUPS]
    source.write_text(PRELUDE + "\n".join(real) + MAIN)
    binary = folder / "probe"
    cc.build([source], output=binary, std="c11", extra_warnings=True, sanitize=True,
             relaxed=["unused-function", "sign-compare"])
    return binary


@pytest.mark.parametrize("case", ["0", "1", "2", "3", "short"], ids=[
    "from a bad cluster", "to a bad cluster", "a bad location", "a bad location, local players", "a short table"])
def test_a_cluster_the_structure_lacks_is_not_visible(probe, case):
    done = subprocess.run([str(probe), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, check=False)
    assert (done.returncode, done.stdout) == (0, "seen 0\n"), done.stdout + done.stderr


def test_every_cluster_the_structure_has_is_looked_up_as_before(probe):
    done = subprocess.run([str(probe), "valid"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
