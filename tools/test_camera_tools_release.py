"""The camera tools (photo mode's keys, G's landmark ray among them) do nothing in a release build.

The class: a development tool reachable in an App Store or TestFlight package. The guest is built the same way for
every package (tools/test_ios_build.py, `test_guest_build_flags_are_identical_for_runner_and_app_store`), so its photo
keys are kept out of release builds by the host: `host_photo_mode_available` returns 1 only in a development AppKit
host (`HALO_DEVELOPMENT_HOOKS`), and `photo_mode_key` refuses every action without it. One probe compiles the real
`host_photo_mode_available` in every host configuration; the other runs the real `photo_mode_key` for every photo
action against a release host and a development one. Each has a negative control. The host side, the overlay that
draws the guides, the landmark count and the reticle, is checked by tools/host_syntax_check.py on the compiled release
objects (`DEVELOPMENT_ONLY_SYMBOLS`).

In a development build, leaving photo mode always gives the player control back (`exit_failures`).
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


HOST_GATE = 'port/ios/host/host_benchmark.m'
GATE_PROBE = r'''
FUNCTION
int main(void) { return host_photo_mode_available() == EXPECTED ? 0 : 1; }
'''


def gate_fails(tmp_path, function):
    """the configurations (native Mac, development hooks) in which `function` does not return 1 exactly when both
    are on"""
    wrong = []
    for native in (0, 1):
        for hooks in (0, 1):
            probe = tmp_path / f'gate-{native}{hooks}.c'
            probe.write_text(GATE_PROBE.replace('FUNCTION', function))
            executable = tmp_path / f'gate-{native}{hooks}'
            defines = [f'HALO_NATIVE_MAC={native}', f'EXPECTED={int(native and hooks)}']
            if hooks:
                defines.append('HALO_DEVELOPMENT_HOOKS=1')
            cc.build([probe], output=executable, std='c99', defines=defines)
            if subprocess.run([str(executable)]).returncode:
                wrong.append((native, hooks))
    return wrong


def test_the_host_gate_opens_only_in_a_development_mac_host(tmp_path):
    assert gate_fails(tmp_path, source.function(HOST_GATE, 'host_photo_mode_available')) == []


def test_gate_probe_fails_when_the_hooks_condition_is_dropped(tmp_path):
    # negative control: a gate that forgets the development hooks would open photo mode in the shipped Mac app
    function = source.mutated(source.function(HOST_GATE, 'host_photo_mode_available'),
                              ' && defined(HALO_DEVELOPMENT_HOOKS)', '')
    assert gate_fails(tmp_path, function) == [(1, 0)]


def exit_failures(text):
    """what `photo_mode_end` would leave of a cutscene or an input lock that was running at entry"""
    body = source.function_in(text, 'photo_mode_end')
    steps = [body.find(step) for step in ('*cinematic_globals = saved_cinematic;', 'cinematic_stop();',
                                          '*director_camera_scripted = FALSE;')]
    failures = []
    if -1 in steps or steps != sorted(steps):
        failures.append('the restored cinematic is not ended')
    if re.search(r'= saved_(input|scripted)\b|player_input_enable\(saved_input\)', body):
        failures.append('the input or camera lock of the entry comes back')
    if not re.search(r'game_time_set_speed\(saved_speed > 0 \?', body):
        failures.append('a stopped game stays stopped')
    return failures


def test_leaving_photo_mode_gives_the_player_control():
    """photo mode erases the AI that a cutscene's script waits for, so nothing else would end the cutscene"""
    text = (ROOT / PHOTO_MODE).read_text()
    assert exit_failures(text) == []
    assert exit_failures(text.replace('cinematic_stop();', '')) != []
    assert exit_failures(text.replace('saved_speed > 0 ? saved_speed : 1', 'saved_speed')) != []
