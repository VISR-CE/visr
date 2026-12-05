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
    found = sorted(set(re.findall(r'str(?:n)?cmp\(setting, "([a-z]+:?)"', body + rule)))
    assert "press:" in found and "bot:" in found and "zoom:" in found, found
    return found


def test_only_a_kind_with_a_script_clock_holds_the_exit_and_every_other_kind_ends_on_time():
    found = kinds()
    cases = "\n".join(f'    check("{kind}1,2,3", {int(kind == "press:")});' for kind in found)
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
