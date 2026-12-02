"""Every ok benchmark row carries GPU time, or names a real cause in reasons.toml (every benchmark run captures GPU time).

The check has no date cutoff. A blank ok row needs a `[no-gpu: code]` tag whose code is in `[no_gpu]`, allowed on the row's
platform (`[no_gpu_platforms]`); backlog codes (`[no_gpu_ceiling]`) may only shrink in count. A tag on a row that is not ok, or
that has GPU time, is also refused: such a note would show as the row's reason.
"""
import csv
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from perf_compare.charts import no_gpu_code  # noqa: E402

RESULTS = ROOT / "docs/benchmarks/results.csv"
REASONS = ROOT / "docs/benchmarks/reasons.toml"


def violations(rows, reasons):
    codes = reasons.get("no_gpu", {})
    platforms = reasons.get("no_gpu_platforms", {})
    ceilings = reasons.get("no_gpu_ceiling", {})
    bad, counts = [], Counter()
    for row in rows:
        name = "%s %s %s %s" % (row["port"], row["machine"], row["version"], row["window"])
        code = no_gpu_code(row)
        blank_ok = row["status"] == "ok" and not row["gpu_p50_ms"]
        if code and not blank_ok:
            bad.append("%s: [no-gpu: %s] on a row that is not an ok row without GPU time" % (name, code))
        elif blank_ok and not code:
            bad.append("%s: ok row without gpu_p50_ms or a [no-gpu: code] from reasons.toml" % name)
        elif blank_ok:
            if code not in codes:
                bad.append("%s: unknown code %s" % (name, code))
            elif code in platforms and row["platform"] not in platforms[code]:
                bad.append("%s: code %s is not valid on %s" % (name, code, row["platform"]))
            counts[code] += 1
    for table in ("no_gpu_platforms", "no_gpu_ceiling"):
        bad += ["%s lists %s, which is not a [no_gpu] code" % (table, code) for code in reasons.get(table, {}) if code not in codes]
    for code, ceiling in ceilings.items():
        if counts[code] != ceiling:   # equal, so a drop lowers the ceiling in the same commit and a new row cannot refill it
            bad.append("%s is used by %d rows but its ceiling is %d (a backlog code may only shrink; set the ceiling to the count)" % (code, counts[code], ceiling))
    return bad


def test_every_ok_row_has_gpu_time_or_a_named_reason():
    rows = list(csv.DictReader(RESULTS.open(encoding="utf-8")))
    assert violations(rows, tomllib.loads(REASONS.read_text(encoding="utf-8"))) == []


def test_the_check_catches_a_blank_and_accepts_a_named_reason():
    reasons = {"no_gpu": {"x": "t", "y": "u"}, "no_gpu_platforms": {"y": ["Apple TV"]}}
    capped = {**reasons, "no_gpu_ceiling": {"x": 1}}
    base = {"status": "ok", "date": "2020-01-01", "gpu_p50_ms": "", "notes": "", "port": "p", "machine": "m", "version": "v",
            "window": "c10", "platform": "Mac"}
    assert violations([base], reasons)
    assert not violations([{**base, "notes": "a [no-gpu: x] b"}], reasons)
    assert violations([{**base, "notes": "[no-gpu: made-up]"}], reasons)
    assert not violations([{**base, "gpu_p50_ms": "3.1"}], reasons)
    # A hook row (method "console bridge command-buffer hook", with the new fields) is a valid capture, saturated or not.
    hook = {**base, "gpu_p50_ms": "4.20", "method": "console bridge command-buffer hook", "gpu_union_ms": "3.80", "gpu_saturated": ""}
    assert not violations([hook], reasons)
    assert not violations([{**hook, "gpu_saturated": "true"}], reasons)
    assert violations([{**hook, "gpu_p50_ms": ""}], reasons)   # a hook row with no number is still a blank
    assert not violations([{**base, "status": "unavailable"}], reasons)
    # A code on the wrong platform, a tag where none belongs, and a backlog code past its ceiling.
    assert violations([{**base, "notes": "[no-gpu: y]"}], reasons)
    assert not violations([{**base, "notes": "[no-gpu: y]", "platform": "Apple TV"}], reasons)
    assert violations([{**base, "status": "unavailable", "notes": "[no-gpu: x]"}], reasons)
    assert violations([{**base, "gpu_p50_ms": "3.1", "notes": "[no-gpu: x]"}], reasons)
    assert not violations([{**base, "notes": "[no-gpu: x]"}], capped)
    assert violations([{**base, "notes": "[no-gpu: x]"}] * 2, capped)
    assert violations([], capped)   # a ceiling above the count is also refused
    assert violations([{**base, "notes": "[no-gpu: x]"}], {**reasons, "no_gpu_platforms": {"typo": ["Mac"]}})
