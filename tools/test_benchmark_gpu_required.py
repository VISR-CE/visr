"""Every new ok benchmark row carries GPU time, or names a real can't-trace cause (every benchmark run captures GPU time).

Rows dated before GRANDFATHERED_BEFORE predate the rule and keep their blanks; the cutoff is a date, so rows added later cannot
slip in by being left out of a list.
"""
import csv
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRANDFATHERED_BEFORE = "2026-12-02"
RESULTS = ROOT / "docs/benchmarks/results.csv"
REASONS = ROOT / "docs/benchmarks/reasons.toml"


def violations(rows, codes, cutoff=GRANDFATHERED_BEFORE):
    bad = []
    for row in rows:
        if row["status"] != "ok" or row["date"] < cutoff or row["gpu_p50_ms"]:
            continue
        match = re.search(r"\[no-gpu: ([^\]]+)\]", row["notes"])
        if not match or match.group(1) not in codes:
            bad.append("%s %s %s %s: ok row without gpu_p50_ms or a [no-gpu: code] from reasons.toml" % (row["port"], row["machine"], row["version"], row["window"]))
    return bad


def test_new_ok_rows_have_gpu_time_or_a_named_reason():
    rows = list(csv.DictReader(RESULTS.open(encoding="utf-8")))
    codes = set(tomllib.loads(REASONS.read_text(encoding="utf-8")).get("no_gpu", {}))
    assert violations(rows, codes) == []


def test_the_check_catches_a_blank_and_accepts_a_named_reason():
    base = {"status": "ok", "date": "2026-12-05", "gpu_p50_ms": "", "notes": "", "port": "p", "machine": "m", "version": "v", "window": "c10"}
    assert violations([base], {"x"})
    assert not violations([{**base, "notes": "a [no-gpu: x] b"}], {"x"})
    assert violations([{**base, "notes": "[no-gpu: made-up]"}], {"x"})
    assert not violations([{**base, "gpu_p50_ms": "3.1"}], {"x"})
    assert not violations([{**base, "date": "2026-12-01"}], {"x"})
    assert not violations([{**base, "status": "unavailable"}], {"x"})
