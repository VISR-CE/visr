"""An automated test host can start its game from the same random numbers in every launch and every build.

Bug class: state that starts differently in each build leaks into a comparison of builds. The local random numbers start
from the clock and from `rand()`, and a hosted game draws the players' names, their armor colors and its own seed from
them, so two builds' pictures of one co-op scene differed everywhere with nothing changed. The probe compiles the game's
own `network_test_pin_random_numbers`.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

SOURCE = "port/linux/game/network_test.c"

PROBE = r"""
#include <stdio.h>
#include <string.h>
static unsigned long local_seed;
static int setting;
static unsigned long *get_global_local_random_seed_address(void) { return &local_seed; }
/* fake: serves the seed setting the probe sets per case */
static int config_integer(const char *name) { return strcmp(name, "debug.network_test_seed") ? -1 : setting; }
#define platform_log(...) ((void)0)

PRODUCTION

static unsigned long hosted_from(unsigned long start, int seed)
{
	local_seed = start;
	setting = seed;
	network_test_pin_random_numbers();
	return local_seed;
}

int main(void)
{
	/* two launches that started differently host from the same value */
	if (hosted_from(111, 7) != 7 || hosted_from(222, 7) != 7)
		return 1;
	/* off, the game keeps the value its launch gave it */
	if (hosted_from(111, 0) != 111 || hosted_from(222, 0) != 222)
		return 2;
	puts("ok");
	return 0;
}
"""


def test_a_pinned_host_starts_from_the_same_random_numbers_in_every_launch():
    with tempfile.TemporaryDirectory() as tmp:
        source, program = Path(tmp) / "probe.c", Path(tmp) / "probe"
        source.write_text(PROBE.replace("PRODUCTION", probe_source.function(SOURCE, "network_test_pin_random_numbers")))
        cc.build([source], output=program, port_stubs=True)
        result = subprocess.run([str(program)], capture_output=True, text=True)
        assert result.returncode == 0 and result.stdout.strip() == "ok", (result.returncode, result.stdout, result.stderr)


def test_the_numbers_are_pinned_before_the_host_draws_from_them():
    body = probe_source.body(SOURCE, "network_test_update")
    host = body[body.index("case _network_test_host:"):]
    assert probe_source.calls_in_order(host, "network_test_pin_random_numbers", "player_ui_fast_setup_network_server")
