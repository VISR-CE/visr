"""A tripwire: the event pump reads settings only on its first call.

`platform_pump_events` looked `debug.test_input` up on every call from f3d3e9063 on, and builds with that per-call read were
killed on the Vision Pro about 26 s into a scripted multiplayer run, for a reason not yet understood (no thread was faulting in
the crash reports); builds without it were not. The settings the pump needs are read in its first-call block and kept in
statics. This checks only the names this function calls itself, not its callees, and a copy with the per-call read put back is
caught.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

PUMP = "port/linux/src/sdl_platform.c"
FIRST_CALL = "if (exit_ticks == (Uint64)-1)"


def per_call_setting_reads(body):
    """The config_* functions the pump's body calls outside its first-call block."""
    first_call = probe_source.block_in(body, FIRST_CALL, PUMP)
    outside = body.replace(first_call, "", 1)
    return [name for name in probe_source.called_names(outside) if name.startswith("config_")]


def test_the_pump_reads_settings_only_on_its_first_call():
    body = probe_source.function(PUMP, "platform_pump_events")
    reads = per_call_setting_reads(body)
    assert not reads, f"platform_pump_events reads settings on every call: {reads}"


def test_a_per_call_read_is_caught():
    body = probe_source.function(PUMP, "platform_pump_events")
    # the read f3d3e9063 made on every call, put back
    broken = probe_source.mutated(body, "exit_span, exit_script_configured };",
                                  'exit_span, *config_string("debug.test_input") != 0 };')
    reads = per_call_setting_reads(broken)
    assert reads == ["config_string"], f"the negative control was not caught: {reads}"
