"""A kept time is never one still to come.

The class: `p2p_now() | 1` (or `: 1`), written so that a time kept is not 0, which stands for never. On an even
millisecond it is the next one, and an unsigned time since it is 49.7 days: a join logged "no answer from the invite's
host" the moment a broker was reached. `p2p_stamp` (p2p_internal.h) is the one way to keep such a time.
"""
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import harness  # noqa: E402
import save_test_source as probe_source  # noqa: E402

P2P = "port/linux/src/p2p.c"


def function(path, name):
    return probe_source.function_in(harness.read(path), name, path)


def without_comments(text):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)


def run(directory, fault=None):
    body = "\n".join([function("port/linux/src/p2p_lobby.c", "p2p_join_stage"),
                      function(P2P, "join_stage"), function(P2P, "join_stage_text"),
                      function(P2P, "update_joining")])
    if fault:
        body = harness.mutated(body, *fault)
    template = (ROOT / "port/ios/tests/p2p_join_stage_probe.c").read_text()
    template = template.replace("/* JOIN_TIMEOUT */", str(harness.constant(harness.read(P2P), "JOIN_TIMEOUT")))
    source = Path(directory) / "probe.c"
    source.write_text(template.replace("/* PRODUCTION_FUNCTIONS */", body))
    executable = probe_source.build([source], Path(directory) / "probe", includes=[ROOT / "port/linux/src"], compiler="clang")
    return subprocess.run([str(executable)], capture_output=True, text=True)


def test_a_join_waits_for_its_answer(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("stamp", ["p2p_now() | 1", "p2p_now() ? p2p_now() : 1", "p2p_now()"])
def test_negative_control(tmp_path, stamp):
    result = run(tmp_path, ("p2p.join_broker_time = p2p_stamp();", f"p2p.join_broker_time = {stamp};"))
    assert result.returncode != 0, stamp


def test_no_time_is_forced_ahead():
    offenders = [f"{path.relative_to(ROOT)}: {match.group(0)}"
                 for path in sorted((ROOT / "port/linux").rglob("*.[ch]"))
                 for match in re.finditer(r"p2p_now\(\)\s*(?:\|\s*1\b|\?[^:;]*:\s*1\b)",
                                          without_comments(harness.read(path)))]
    assert not offenders, offenders
