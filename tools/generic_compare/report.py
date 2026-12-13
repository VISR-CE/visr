#!/usr/bin/env python3
"""Summarize a generic_compare run (run.sh's OUT folder) as Markdown: the comparison by math mode and key set, the
cases that are not exact with their first differing pixel, and the timing tables.

report.py OUT
report.py --verdict OUT: exit status 1 unless every math mode's check meets the library's rule (`verdict`)
"""
import collections
import json
import sys
from pathlib import Path


def check_section(path, lines):
    report = json.loads(path.read_text())
    lines.append(f"## Comparison, {report['math']} math ({report['device']})")
    lines.append("")
    lines.append(f"{len(report['cases'])} cases, {report['input_sets']} input sets of {report['target']}x{report['target']} pixels each.")
    lines.append("")
    by_set = collections.defaultdict(collections.Counter)
    for case in report["cases"]:
        for name in {label.split(":")[0] for label in case["sets"]}:
            by_set[name][case["status"]] += 1
        by_set["every case"][case["status"]] += 1
    statuses = sorted({status for counts in by_set.values() for status in counts})
    lines.append("| Keys from | " + " | ".join(statuses) + " |")
    lines.append("|---|" + "---|" * len(statuses))
    for name in sorted(by_set):
        lines.append(f"| {name} | " + " | ".join(str(by_set[name][status]) for status in statuses) + " |")
    lines.append("")
    others = [case for case in report["cases"] if case["status"] != "exact"]
    if others:
        lines.append(f"Over the cases that differ: largest difference of a color component "
                     f"{max(case.get('largest_difference', 0) for case in others):.3g}; "
                     f"{sum(case.get('pixels_differing_8bit', 0) for case in others)} pixels would differ in an 8-bit target "
                     f"and {sum(case.get('pixels_differing_depth', 0) for case in others)} in depth, of "
                     f"{sum(case.get('pixels', 0) for case in others)} drawn.")
        lines.append("")
        lines.append("Not exact:")
        lines.append("")
        for case in others[:60]:
            line = f"- `{case['name']}` (exact borders {case['exact_borders']}, {','.join(sorted({s.split(':')[0] for s in case['sets']}))}): {case['status']}"
            first = case.get("first_difference")
            if first:
                ulp = f" ({case['largest_ulp']} ulp)" if "largest_ulp" in case else ""
                line += (f", largest difference {case.get('largest_difference', 0):.3g}{ulp}, "
                         f"{case.get('pixels_differing_8bit', 0)} pixels differ at 8 bits "
                         f"(at most {case.get('largest_8bit_levels', '?')} levels), "
                         f"{case.get('pixels_differing_depth', 0)} in depth"
                         f", {case['pixels_differing']} of {case['pixels']} pixels; first at inputs {first['inputs']} "
                         f"({first['x']}, {first['y']}): translator {first['translator']} / generic {first['generic']}")
            elif case.get("detail"):
                line += ": " + case["detail"].splitlines()[0][:200]
            lines.append(line)
        if len(others) > 60:
            lines.append(f"- and {len(others) - 60} more")
        lines.append("")


# The library makes only pixel shaders no list held (`shader_library_wanted`), and those come from community maps,
# which have no reference picture. The rule, for every math mode the app uses, is about what a player sees: a fixture
# key (the shipped maps' and the tests' shaders) draws bit for bit what its translated source draws; any other key,
# written to an 8-bit target, moves no color channel by more than LEVEL_BOUND levels, changes at most
# CHANGED_SHARE_BOUND of the pixels it draws, never changes depth, and never discards where the source drew or the
# reverse (compare.m counts that as 255 levels). Ulp distances on the float target are reported, not judged: a few
# ulp near zero are thousands of ulp apart and still the same 8-bit level.
LEVEL_BOUND = 1
CHANGED_SHARE_BOUND = 0.01


def verdict(report):
    """The cases of one check report that break the rule, as (name, reason) pairs; empty when it holds."""
    broken = []
    for case in report["cases"]:
        status = case["status"]
        if status == "exact":
            continue
        if any(label.split(":")[0] == "fixture" for label in case["sets"]):
            broken.append((case["name"], f"fixture key {status}"))
        elif status != "differs":
            broken.append((case["name"], status))
        elif "largest_8bit_levels" not in case:
            broken.append((case["name"], "differs; no 8-bit level distance in this report"))
        elif case["largest_8bit_levels"] > LEVEL_BOUND:
            broken.append((case["name"], f"{case['largest_8bit_levels']} levels apart at 8 bits (bound {LEVEL_BOUND})"))
        elif case.get("pixels_differing_depth", 0):
            broken.append((case["name"], f"{case['pixels_differing_depth']} pixels differ in depth"))
        elif case.get("pixels_differing_8bit", 0) > CHANGED_SHARE_BOUND * case["pixels"]:
            broken.append((case["name"], f"{case['pixels_differing_8bit']} of {case['pixels']} pixels change at 8 bits "
                           f"(bound {CHANGED_SHARE_BOUND:.0%})"))
    return broken


def verdict_main(out):
    failed = False
    for mode in ("safe", "relaxed", "fast"):
        path = out / f"check-{mode}.json"
        if not path.exists():
            continue
        broken = verdict(json.loads(path.read_text()))
        print(f"verdict {mode}: {'holds' if not broken else f'{len(broken)} cases break it'}")
        for name, reason in broken[:20]:
            print(f"  {name}: {reason}")
        failed |= bool(broken)
    return 1 if failed else 0


def row(label, entry):
    def cell(part):
        stats = entry[part]
        if not stats.get("count"):
            return "-"
        return f"{stats['mean_ms']:.1f} / {stats['median_ms']:.1f} / {stats['p95_ms']:.1f}"
    return f"| {label} | {entry['front'].get('count', 0)} | {cell('front')} | {cell('pipeline')} | {cell('total')} | {entry['failed']} |"


def time_section(path, lines):
    report = json.loads(path.read_text())
    lines.append(f"## Timing, {path.stem} ({report['device']}, {report['math']} pixel math)")
    lines.append("")
    lines.append("Per shader, milliseconds, mean / median / 95th percentile. First step: source compile and function "
                 "(translator) or specialization (generic).")
    lines.append("")
    lines.append("| | Shaders | First step | Pipeline | Total | Failed |")
    lines.append("|---|---|---|---|---|---|")
    for kind in ("pixel", "vertex"):
        entry = report.get(f"{kind}_one_at_a_time")
        if entry:
            lines.append(row(f"{kind}, translator source", entry["translator"]))
            lines.append(row(f"{kind}, generic library", entry["generic"]))
    lines.append("")
    lines.append("All at once, wall time in milliseconds:")
    lines.append("")
    lines.append("| Set | Shaders | Translator source | Generic library | Ratio |")
    lines.append("|---|---|---|---|---|")
    for name, entry in sorted(report.get("pixel_at_once", {}).items()):
        lines.append(f"| pixel, {name} | {entry['shaders']} | {entry['translator_wall_ms']:.0f} | {entry['generic_wall_ms']:.0f} | "
                     f"{entry['translator_wall_ms'] / max(entry['generic_wall_ms'], 1e-9):.1f}x |")
    entry = report.get("vertex_at_once")
    if entry:
        lines.append(f"| vertex programs | {entry['programs']} | {entry['translator_wall_ms']:.0f} | {entry['generic_wall_ms']:.0f} | "
                     f"{entry['translator_wall_ms'] / max(entry['generic_wall_ms'], 1e-9):.1f}x |")
    lines.append("")


def main():
    if sys.argv[1] == "--verdict":
        sys.exit(verdict_main(Path(sys.argv[2])))
    out = Path(sys.argv[1])
    lines = ["# generic_compare", ""]
    chip = out / "chip.txt"
    if chip.exists():
        lines += ["Host: " + chip.read_text().strip().replace("\n", "; "), ""]
    for mode in ("safe", "relaxed", "fast"):
        path = out / f"check-{mode}.json"
        if path.exists():
            check_section(path, lines)
    for path in sorted(out.glob("time-*.json")):
        time_section(path, lines)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
