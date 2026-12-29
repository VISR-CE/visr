"""How a replay's fidelity to its take is counted and reported (port/runtime/benchmark_replay.h)."""
import json
import subprocess
from pathlib import Path

import pytest

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]

PROBE = r'''
#include "benchmark_replay.h"
#include <stdio.h>
#include <stdlib.h>
/* argv: route file, then found/recorded seed pairs, tick by tick from 100 */
int main(int count, char **argument) {
    struct benchmark_replay replay = {0};
    char line[256], json[BENCHMARK_REPLAY_JSON_SIZE], text[256];
    FILE *route = fopen(argument[1], "r");
    int index;
    if (!route) return 2;
    while (fgets(line, sizeof(line), route)) benchmark_replay_route_line(&replay, line);
    fclose(route);
    for (index = 2; index + 1 < count; index += 2)
        benchmark_replay_seed(&replay, 3, 100 + (index - 2) / 2, strtoul(argument[index], 0, 0),
            strtoul(argument[index + 1], 0, 0));
    if (!benchmark_replay_json(&replay, getenv("DISTANCE") ? atof(getenv("DISTANCE")) : 1.25, 0, json, sizeof(json))) return 3;
    benchmark_replay_text(&replay, text, sizeof(text));
    printf("%s\n%s\n", json, text);
    return 0;
}
'''


@pytest.fixture(scope="module")
def replay_probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("replay-probe")
    source, binary = folder / "probe.c", folder / "probe"
    source.write_text(PROBE)
    cc.build([source], output=binary, extra_warnings=True, sanitize=True, includes=[ROOT / "port/runtime"])

    def run(route, *seeds, distance=1.25):
        take = folder / "take.route"
        take.write_text(route)
        out = subprocess.run([binary, take, *map(str, seeds)], capture_output=True, text=True, check=True,
                             env={"DISTANCE": str(distance)}).stdout
        report, text = out.splitlines()
        return json.loads(report), text
    return run


def test_a_replay_of_another_fight_says_so_with_the_build_the_take_was_recorded_on(replay_probe):
    """the route's distance stays small (1.25) while the seeds differ: distance alone calls this replay good"""
    report, text = replay_probe("version = 20261021.004712\n0 1.0 2.0 3.0\n", 7, 7, 8, 9, 10, 11)
    assert report == {"recorded_build": "20261021.004712", "seed_checks": 3, "seed_misses": 2,
                      "first_seed_miss": {"segment": 3, "tick": 101}, "worst_route_distance": 1.25,
                      "left_route": False}
    assert "20261021.004712" in text and "2 of 3" in text and "tick 101" in text


def test_a_replay_that_kept_every_seed_is_not_called_drift(replay_probe):
    report, text = replay_probe("version = 20261021.004712\n", 7, 7, 8, 8)
    assert (report["seed_checks"], report["seed_misses"], report["first_seed_miss"]) == (2, 0, None)
    assert "LEFT" not in text and "all 2" in text


def test_a_take_without_a_route_to_compare_is_not_called_on_its_route(replay_probe):
    """most takes have no .checks beside them: a distance of 0 and "did not leave" would claim a check that never ran"""
    report, _ = replay_probe("version = 20261021.004712\n", 7, 8, distance=-1)
    assert report["worst_route_distance"] is None and report["left_route"] is None
    report, _ = replay_probe("version = 20261021.004712\n", 7, 8, distance=0)
    assert report["worst_route_distance"] == 0 and report["left_route"] is False
    suite = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    assert "suite.worst_distance = BENCHMARK_REPLAY_NO_ROUTE;" in suite


@pytest.mark.parametrize("route", ["", "0 1.0 2.0 3.0\n", "version = unknown\n", 'version = 1"2\n', "version = \n"])
def test_an_old_or_odd_route_has_no_build_and_still_reports(replay_probe, route):
    report, text = replay_probe(route)
    assert report["recorded_build"] is None and report["seed_checks"] == 0
    assert "unknown" in text and "no random seeds" in text


def test_a_run_record_carries_the_replay_and_the_next_run_starts_without_it():
    host = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    assert "NSDictionary *fidelity = replay_fidelity;" in host and 'record[@"replay"] = fidelity;' in host
    reset = host[host.index("static void reset_run_record"):]
    assert "replay_fidelity = nil" in reset[:reset.index("\n}")]
