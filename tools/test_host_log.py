"""The tools read the values the game marks as private in its logs, and logs from before the marks."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import compile_ledger  # noqa: E402
import compile_proof  # noqa: E402
import host_log  # noqa: E402
import soak  # noqa: E402
from probekit import source  # noqa: E402

HEADER = "port/runtime/include/host_log_private.h"


def mark(value):
    """value as the game's own header marks it"""
    start, end = (source.macro(HEADER, f"HOST_LOG_PRIVATE_{name}").split('"')[1] for name in ("OPEN", "CLOSE"))
    return start + value + end.replace("\\x1f", "\x1f")


def test_marks_come_off():
    line = f"take {mark('/a b/take [2]')}: {mark('a30')} on ultra"
    assert host_log.unmarked(line) == "take /a b/take [2]: a30 on ultra"
    assert host_log.unmarked("bonjour: [private] at [address]") == "bonjour: [private] at [address]"
    assert host_log.unmarked("shader list a10: x") == "shader list a10: x"


def test_soak_reads_the_marked_map(tmp_path):
    for value in ("bloodgulch", mark("bloodgulch")):
        (tmp_path / soak.GAME_LOGS[0]).write_text(f"halo-linux: network test: hosting {value}\n")
        assert [soak.HOSTED_MAP.findall(log) for log in soak.read_logs(tmp_path)] == [["bloodgulch"]]
        (tmp_path / soak.GAME_LOGS[0]).write_text(f"debug.input_record: take {mark('/t/one')}: {value} on ultra from tick 3\n")
        assert [soak.TAKE_LINE.search(log).group(1) for log in soak.read_logs(tmp_path)] == ["bloodgulch"]


def test_the_compile_ledger_reads_the_marked_map():
    for value in ("a10", mark("a10")):
        made = compile_ledger.parse(f"shader list {value}: made while drawing: vs 13f0.1.0\n")["made"]
        assert made == [{"level": "a10", "kind": "vs", "record": "13f0.1.0"}]


def test_the_shared_shader_list_is_not_the_map_s():
    variant = next(name for name, value in compile_proof.VARIANTS.items() if value.vr_before_map)
    for shared, level in (("shared", "a10"), (mark("shared"), mark("a10"))):
        log = f"shader list {shared}: 3\nstereo: entered VR\nshader list {level}: 5\n"
        assert compile_proof.ordering_problem(variant, log) is None
        early = f"shader list {level}: 5\nstereo: entered VR\n"
        assert compile_proof.ordering_problem(variant, early).startswith("NOT MEASURED")
