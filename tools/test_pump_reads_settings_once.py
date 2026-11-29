"""A tripwire: the event pump reads settings only on its first call.

`platform_pump_events` looked `debug.test_input` up on every call from f3d3e9063 on, and builds with that per-call read were
killed on the Vision Pro about 26 s into a scripted multiplayer run, for a reason not yet understood (no thread was faulting in
the crash reports); builds without it were not. The settings the pump needs are read in its first-call block and kept in
statics. This checks only this function's own text, comments left out, not its callees, and a copy with the per-call read put
back is caught.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

FIRST_CALL = "if (exit_ticks == (Uint64)-1)"


def block_after(text, start):
    """The braced block that opens at the first '{' at or after start: (open, close) offsets."""
    opening = text.index("{", start)
    depth = 0
    for at in range(opening, len(text)):
        if text[at] == "{":
            depth += 1
        elif text[at] == "}":
            depth -= 1
            if depth == 0:
                return opening, at
    raise LookupError("unbalanced braces")


def without_comments(text):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.DOTALL)


def per_call_setting_reads(body):
    """The config_* calls in the pump's body outside its first-call block."""
    body = without_comments(body)
    start = body.index(FIRST_CALL)
    opening, close = block_after(body, start)
    outside = body[:start] + body[close + 1:]
    return re.findall(r"\bconfig_\w+\s*\(", outside)


def pump_body():
    return probe_source.function_in(probe_source.read("port/linux/src/sdl_platform.c"), "platform_pump_events")


def test_the_pump_reads_settings_only_on_its_first_call():
    body = pump_body()
    assert FIRST_CALL in body, "the pump's first-call block moved; update this test"
    assert per_call_setting_reads(body) == []


def test_a_per_call_read_is_caught():
    body = pump_body()
    # the read f3d3e9063 made on every call, put back
    broken = body.replace("exit_script_configured };", '*config_string("debug.test_input") != 0 };', 1)
    assert broken != body, "the exit state's initializer moved; update this test"
    assert per_call_setting_reads(broken) == ['config_string(']
