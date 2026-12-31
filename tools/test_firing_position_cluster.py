#!/usr/bin/env python3
"""A firing position whose cluster the structure does not have is tested by its line, instead of halting the game.

The class: an index from a map that the game checks only where it uses it, by ending the game. A scenario's firing
positions and move positions carry the cluster they stand in, written by the map's tools and never by the game. The
line of sight test skipped the visibility table only for "no cluster", so a community map with any other cluster the
structure lacks stopped the game the first time an actor weighed that position. Such a cluster now counts as no
cluster: the table is skipped and the line itself decides. A cluster the structure has is looked up as before.

The probe runs the real `scenario_cluster_index_valid` of `source/scenario/scenario.c` in front of a visibility
table that halts the way the game's does.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCENARIO = "source/scenario/scenario.c"
HELPER = "scenario_cluster_index_valid"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
typedef int boolean;
struct tag_block { long count; };
struct structure_bsp { struct tag_block clusters; };
static struct structure_bsp probe_structure = { { 4 } };
static struct structure_bsp *global_structure_bsp_get(void) { return &probe_structure; }
/* cluster 0 sees clusters 0 and 1; the others see only themselves */
static boolean scenario_test_pvs(short cluster_index0, short cluster_index1)
{
    struct structure_bsp *structure_bsp = global_structure_bsp_get();
    if (!(cluster_index0 >= 0 && cluster_index0 < structure_bsp->clusters.count)) { printf("halt: cluster_index>=0 && cluster_index<structure_bsp->clusters.count\n"); exit(3); }
    if (!(cluster_index1 >= 0 && cluster_index1 < structure_bsp->clusters.count)) { printf("halt: cluster_index1>=0 && cluster_index1<structure_bsp->clusters.count\n"); exit(3); }
    return cluster_index0 == cluster_index1 || (cluster_index0 == 0 && cluster_index1 == 1);
}
'''

MAIN = r'''
static void sight(char const *name, short p0_cluster_index, short p1_cluster_index)
{
    boolean obstructed;
#ifdef HAVE_HELPER
    obstructed = scenario_cluster_index_valid(p0_cluster_index) &&
        scenario_cluster_index_valid(p1_cluster_index) &&
        !scenario_test_pvs(p0_cluster_index, p1_cluster_index);
#else
    obstructed = p0_cluster_index != NONE && p1_cluster_index != NONE && !scenario_test_pvs(p0_cluster_index, p1_cluster_index);
#endif
    printf("%s: %s\n", name, obstructed ? "not visible" : "test the line");
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc > 1 && argv[1][0] == 'd')
    {
        sight("one past the last", 0, 4);
        sight("far past", 32000, 1);
        sight("negative", -2, 1);
        sight("both", -32768, 4);
    }
    else
    {
        sight("visible", 0, 1);
        sight("same", 3, 3);
        sight("hidden", 1, 0);
        sight("hidden far", 2, 3);
        sight("no cluster", NONE, 2);
        sight("no cluster either", 2, NONE);
    }
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE]
    if probe_source.defined_in(probe_source.read(SCENARIO), HELPER):
        parts += ["#define HAVE_HELPER 1\n", probe_source.function(SCENARIO, HELPER)]
    parts.append(MAIN)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)


def test_a_cluster_the_structure_has_is_looked_up_as_before(binary):
    result = run(binary, "usual")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "visible: test the line",
        "same: test the line",
        "hidden: not visible",
        "hidden far: not visible",
        "no cluster: test the line",
        "no cluster either: test the line",
    ]


def test_a_cluster_the_structure_lacks_counts_as_no_cluster(binary):
    result = run(binary, "damaged")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "one past the last: test the line",
        "far past: test the line",
        "negative: test the line",
        "both: test the line",
    ]


def test_the_line_of_sight_test_asks_the_helper():
    """The gate itself sits inside a function too large to run here, so its wiring is checked by name."""
    text = probe_source.function("source/ai/ai.c", "ai_test_line_of_sight")
    assert text.count("scenario_cluster_index_valid(") == 2
    assert "p0_cluster_index != NONE" not in text


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
