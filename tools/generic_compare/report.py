#!/usr/bin/env python3
"""Summarize a generic_compare run (run.sh's OUT folder) as Markdown: the comparison by math mode and key set, the
cases that are not exact with their first differing pixel, and the timing tables.

report.py OUT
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
                line += (f", largest difference {case.get('largest_difference', 0):.3g}, "
                         f"{case.get('pixels_differing_8bit', 0)} pixels differ at 8 bits, "
                         f"{case.get('pixels_differing_depth', 0)} in depth"
                         f", {case['pixels_differing']} of {case['pixels']} pixels; first at inputs {first['inputs']} "
                         f"({first['x']}, {first['y']}): translator {first['translator']} / generic {first['generic']}")
            elif case.get("detail"):
                line += ": " + case["detail"].splitlines()[0][:200]
            lines.append(line)
        if len(others) > 60:
            lines.append(f"- and {len(others) - 60} more")
        lines.append("")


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
