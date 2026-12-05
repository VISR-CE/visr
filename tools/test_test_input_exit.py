"""debug.exit_after and the debug.test_input kinds.

The class: a kind that holds the exit until its script begins but never reports a begin, so its run lasts until the
caller's time limit (the HDR capture's zoom view, Dec 4: about 148,000 frames). One rule says which kinds have a
script clock (`halo_test_input_has_script_clock`, halo_virtual_clock.h); the pump holds the exit for exactly those, and
`test_input_gamepad` gives the clock to exactly those. Checked here over every kind `test_input_gamepad` parses.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

INPUT = ROOT / "port/linux/src/xinput_sdl.c"
PLATFORM = ROOT / "port/linux/src/sdl_platform.c"


def kinds():
    body = probe_source.body(INPUT, "test_input_gamepad")
    rule = probe_source.body(ROOT / "port/linux/src/halo_virtual_clock.h", "halo_test_input_has_script_clock")
    # every kind's name, whatever compares it (strncmp, strcmp, a helper): the quoted lowercase words that end in a
    # colon, and the bare "bot"
    found = sorted(set(re.findall(r'"([a-z]+:)"', body + rule)) | set(re.findall(r'"(bot)"', body)))
    assert "press:" in found and "bot:" in found and "zoom:" in found, found
    return found


def clocked(kinds_found):
    rule = probe_source.body(ROOT / "port/linux/src/halo_virtual_clock.h", "halo_test_input_has_script_clock")
    return [kind for kind in kinds_found if f'"{kind}"' in rule]


def test_only_a_kind_with_a_script_clock_holds_the_exit_and_every_other_kind_ends_on_time():
    found = kinds()
    with_clock = clocked(found)
    assert with_clock == ["press:"], with_clock
    cases = "\n".join(f'    check("{kind}1,2,3", {int(kind in with_clock)});' for kind in found)
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / "kinds.c", Path(directory) / "kinds"
        c_file.write_text(r'''
#include <assert.h>
#include "halo_virtual_clock.h"
static void check(const char *setting, int clocked)
{
    /* a fixed-timestep run with exit_after 10 s (300 frames) whose script, if any, has not begun by frame 300 */
    struct halo_exit_state state = { 1, 300, 300, 0, 0, 0, 0, 0, 300, 0 };

    assert(halo_test_input_has_script_clock(setting) == clocked);
    state.script_pending = halo_test_input_has_script_clock(setting);
    /* a kind without a clock ends on time; a clocked one waits for its begin */
    assert(halo_exit_reached(&state) == !clocked);
}
int main(void)
{
''' + cases + r'''
    check("", 0);
    assert(!halo_test_input_has_script_clock(0));
    return 0;
}
''')
        cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"], includes=[ROOT / "port/linux/src"])
        subprocess.run([str(binary)], check=True)


def test_the_pump_and_the_scripted_input_ask_the_one_rule():
    probe_source.assert_reaches(PLATFORM, "platform_pump_events", "halo_test_input_has_script_clock", depth=1)
    probe_source.assert_reaches(INPUT, "test_input_gamepad", "halo_test_input_has_script_clock", depth=1)
    # the clocked kind reports its begin
    probe_source.assert_reaches(INPUT, "test_input_gamepad", "platform_exit_after_script_began", depth=1)


def test_the_mac_runner_gives_the_long_time_limit_to_exactly_the_kinds_with_a_clock():
    """mac_run.py's default time limit allows a slow host the script's frames only for a run whose script holds the
    exit: the same kinds as halo_test_input_has_script_clock, in either quoting"""
    import argparse
    import mac_run

    found = kinds()
    with_clock = clocked(found)
    for kind in found:
        for quote in ("'", '"'):
            args = argparse.Namespace(exit_after=100.0, set=[f"debug.test_input={quote}{kind}1{quote}"])
            assert (mac_run.default_time_limit(args) > 100.0 + 120) == (kind in with_clock), kind
    assert mac_run.default_time_limit(argparse.Namespace(exit_after=100.0, set=[])) == 220.0
