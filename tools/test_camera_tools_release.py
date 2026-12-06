"""The camera tools (photo mode's keys, G's landmark ray among them) do nothing in a release build.

The class: a development tool reachable in an App Store or TestFlight package. The guest is built the same way for
every package (tools/test_ios_build.py, `test_guest_build_flags_are_identical_for_runner_and_app_store`), so its photo
keys are kept out of release builds by the host: `host_photo_mode_available` returns 1 only in a development AppKit
host (`HALO_DEVELOPMENT_HOOKS`), and `photo_mode_key` refuses every action without it. This probe runs the real
`photo_mode_key` for every photo action against a release host and a development one. The host side, the overlay that
draws the guides, the landmark count and the reticle, is checked by tools/host_syntax_check.py on the compiled release
objects (`DEVELOPMENT_ONLY_SYMBOLS`).
"""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc, source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PHOTO_MODE = 'port/linux/game/photo_mode.c'
GATE = '!host_photo_mode_available() ||'

PROBE = r'''
#include "photo_mode.h"
enum { _scenario_type_solo, _scenario_type_multiplayer, _scenario_type_main_menu };
enum { _game_connection_local, _game_connection_network_client, _game_connection_network_server };
static struct { int type; } scenario = { _scenario_type_solo }, *global_scenario = &scenario;
static int available, active = 1, pending;
static volatile int roll_left, roll_right;
/* fake: the host the probe stands in for, release (0) or development (1) */
static int host_photo_mode_available(void) { return available; }
/* fake: debug.photo_mode on, as a developer's config would have it */
static int config_boolean(const char *key) { (void)key; return 1; }
static int game_map_loaded(void) { return 1; }
static int game_connection(void) { return _game_connection_local; }
#define error(level, ...) ((void)0)

FUNCTION

int main(void)
{
	int action;
	(void)host_photo_mode_available; /* still referenced when the negative control removes the gate */
	/* a release host: no photo action is taken, held or posted to the game thread */
	for (action = PHOTO_TOGGLE; action <= PHOTO_LAST; action++)
	{
		available = 0; pending = 0; roll_left = roll_right = 0;
		if (photo_mode_key(action) || pending || roll_left || roll_right) return 10 + action;
	}
	/* a development host: G's landmark action reaches the game thread */
	available = 1; pending = 0;
	if (!photo_mode_key(PHOTO_LANDMARK) || pending != PHOTO_LANDMARK) return 1;
	return 0;
}
'''


def last_action():
    names = re.findall(r'\b(PHOTO_[A-Z_]+)\b', source.enumeration('port/linux/game/photo_mode.h', 'PHOTO_LANDMARK'))
    assert 'PHOTO_TOGGLE' in names and 'PHOTO_LANDMARK' in names
    return names[-1]


def run_probe(tmp_path):
    probe = tmp_path / 'camera-tools-release.c'
    probe.write_text(PROBE.replace('FUNCTION', source.function(PHOTO_MODE, 'photo_mode_key')))
    executable = tmp_path / 'camera-tools-release'
    cc.build([probe], output=executable, std='c99', includes=[ROOT / 'port/linux/game'],
             defines=[f'PHOTO_LAST={last_action()}'])
    return subprocess.run([str(executable)]).returncode


def test_release_host_takes_no_photo_action(tmp_path):
    assert run_probe(tmp_path) == 0


def test_probe_fails_when_the_host_gate_is_removed(tmp_path):
    # negative control: without the host check a release build would take every photo key, G included
    with source.mutating(PHOTO_MODE, GATE, ''):
        assert run_probe(tmp_path) != 0
