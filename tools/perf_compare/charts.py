#!/usr/bin/env python3
"""Headline benchmark charts: the entry model, Mermaid source, and the page's default view.

The browser page (`docs/site/benchmarks/benchmarks.js`) implements the same model; `test_perf_compare_sheet.py`
checks that the two produce identical chart text for the committed snapshot.
"""
from __future__ import annotations

import argparse
import csv
from decimal import ROUND_HALF_UP, Context, Decimal
import html
import itertools
import math
import re
from pathlib import Path
import sys
import tomllib
from typing import NamedTuple
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "docs/benchmarks/results.csv"
SPECS = ROOT / "docs/benchmarks/charts"
REASONS = ROOT / "docs/benchmarks/reasons.toml"
DEVICES = ROOT / "docs/benchmarks/devices.toml"
SUITE_INFO = ROOT / "docs/benchmarks/suites.toml"
PAGE = ROOT / "docs/benchmarks.md"
BEGIN = "<!-- BEGIN CHARTS -->"
END = "<!-- END CHARTS -->"

SUITES = ("campaign", "combat", "cutscenes", "multiplayer", "co-op")
SUITE_CHOICES = ("overall", *SUITES)
SUITE_NAMES = {"campaign": "Campaign", "combat": "Combat", "cutscenes": "Cutscenes", "multiplayer": "Multiplayer",
               "co-op": "Split-screen co-op", "overall": "Overall"}
DEFAULT_SUITE = "campaign"


def load_snapshot(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _without_device(row: dict, group: list[dict]) -> str:
    """The row's label without a trailing " (device)", where the device is a host, machine or platform of the build's rows: the
    picker already names the device. Mirrored by `withoutDevice` in benchmarks.js."""
    names = {name for r in group for name in (r["host"], r.get("machine", ""), r["platform"]) if name}
    match = re.fullmatch(r"(.*) \((.+)\)", row["label"])
    return match[1] if match and match[2] in names else row["label"]


def device_id(row: dict) -> str:
    """The device a row was measured on: its machine and chip (the hosts of one device can differ in spelling), or the
    host when the row has neither. Mirrored by `deviceId` in benchmarks.js."""
    machine, chip = row.get("machine", ""), row.get("chip", "")
    return f"{machine}|{chip}" if machine or chip else row.get("host", "")


def devices(platform_rows: list[dict], first: str = "", device_text: dict | None = None) -> list[dict]:
    """The devices a platform's charts can show: those with a result in a suite the page shows, as `_all_devices`
    gives them. Mirrored by `devices` in benchmarks.js."""
    charted = {device_id(row) for row in platform_rows if row["status"] == "ok" and row["suite"] in SUITES}
    return [d for d in _all_devices(platform_rows, first, device_text) if d["id"] in charted]


def _all_devices(platform_rows: list[dict], first: str = "", device_text: dict | None = None) -> list[dict]:
    """The platform's devices as {id, label, name}, the one named `first` (a label or id) leading and the rest by name; the name is
    the `display` text devices.toml gives the device, else its label (the picker's pill). A device's
    label is its host name that starts with its chip (`M6 Mac mini`) when it has one, else the first host by name.
    Mirrored by `allDevices` in benchmarks.js."""
    hosts: dict[str, set[str]] = {}
    for row in platform_rows:
        hosts.setdefault(device_id(row), set()).add(row["host"])
    found = []
    for ident, names in hosts.items():
        chip = ident.partition("|")[2]
        named = sorted(name for name in names if chip and name.startswith(chip + " "))
        found.append({"id": ident, "label": (named or sorted(names))[0]})
    for d in found:
        d["name"] = (device_text or {}).get(d["label"], {}).get("display") or d["label"]
    found.sort(key=lambda d: (first not in (d["id"], d["label"]), d["name"]))
    return found


def pick_device(platform_rows: list[dict], wanted: str | None, device_text: dict | None = None) -> dict | None:
    """The device a chart shows: the one `wanted` names (a label or an id), else the platform's reference device (the rows
    flagged `reference_box`), else none. Mirrored by `pickDevice` in benchmarks.js."""
    found = devices(platform_rows, "", device_text)
    if wanted:
        return next((d for d in found if wanted in (d["id"], d["label"], d["name"])), None)
    flagged = next((row for row in platform_rows if row.get("reference_box", "").lower() == "true"), None)
    return next((d for d in found if flagged and d["id"] == device_id(flagged)), None)


def load_device_text(path: Path = DEVICES) -> dict:
    """How the page's text names a device and the rate it was held to, for the devices whose default wording is wrong."""
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def with_article(name: str) -> str:
    """`a Mac mini`, `an M1 iPad Pro`: M, N, F, H, L, R, S and X before a digit are read as letters. Mirrored by `withArticle`."""
    return ("an " if re.match(r"[AEIOUaeiou]|[MNFHLRSXmnfhlrsx]\d", name) else "a ") + name


def fill_device_text(text: str, label: str, device_text: dict, default_pace: str = "the display rate") -> str:
    """A paragraph's {device} and {pace} placeholders for the device shown. Mirrored by `fillDeviceText` in benchmarks.js."""
    info = device_text.get(label, {})
    return text.replace("{device}", info.get("name") or with_article(info.get("display") or label)).replace("{pace}", info.get("pace") or default_pace)


def visible_rows(platform_rows: list[dict], device_text: dict) -> list[dict]:
    """The platform's rows without those of a device that devices.toml marks `hidden` (merged into a similar device): such a
    device has no picker entry and its builds do not appear. The rows stay in the snapshot and the sheet. Mirrored by
    `visibleRows` in benchmarks.js."""
    hidden = {d["id"] for d in _all_devices(platform_rows) if device_text.get(d["label"], {}).get("hidden")}
    return [row for row in platform_rows if device_id(row) not in hidden]


def _on(row: dict, device: str) -> bool:
    return device_id(row) == device


def _has_value(row: dict, query: dict) -> bool:
    """Whether the row reports what the chart draws: its first metric, or for a `pair` chart (CPU and GPU time, two
    independent bars) either metric. Mirrored by `hasValue` in benchmarks.js."""
    names = query["metrics"] if query.get("pair") else query["metrics"][:1]
    return any(row.get(name, "") != "" for name in names)


def _reporters(spec: dict, rows: list[dict]) -> tuple[int, int]:
    """(ports, builds) with a value for the spec's first metric among the default device's rows its filter matches."""
    query = spec["query"]
    platform_rows = visible_rows([row for row in rows if row["platform"] == query["platform"]], load_device_text())
    chosen = pick_device(platform_rows, spec.get("box"), load_device_text())
    found = [row for row in platform_rows if chosen and _on(row, chosen["id"])
             and _matches(row, query["filter"]) and _has_value(row, query)]
    return len({row["port"] for row in found}), len({(row["port"], row["version"], row["build"]) for row in found})


def select_specs(specs: list[dict], rows: list[dict]) -> list[dict]:
    """The specs worth drawing for these rows. A spec marked `needs_data` (the frame-cost charts) is drawn when at least
    one build reports its metric. A platform with a drawn `frame_cost` chart leads with it and opens on the Frame Time
    view; a platform without one leads with the frame-rate chart (`primary_*` keys)."""
    counts = {spec["name"]: _reporters(spec, rows) for spec in specs if spec.get("needs_data")}
    kept = [spec for spec in specs if not spec.get("needs_data") or counts[spec["name"]][1] >= 1]
    leads = {spec["query"]["platform"] for spec in kept if spec.get("frame_cost") and counts[spec["name"]][0] >= 1}
    result = []
    for spec in kept:
        platform = spec["query"]["platform"]
        if spec.get("primary_heading") and platform not in leads:
            spec = {**spec, "sub": False, "order": spec["primary_order"], "heading": spec["primary_heading"],
                    "name": re.sub(r"-fps$", "", spec["name"]),
                    "paragraph": spec["primary_paragraph"].strip()
                                 + ("" if any(s.get("needs_data") and s["query"]["platform"] == platform for s in kept)
                                    else " GPU and CPU time per frame are not reported for " + spec["primary_heading"] + " builds yet.")
                                 + (" The Frame Time view shows median CPU time and median GPU time per frame in milliseconds, CPU above GPU for each build, "
                                    "on an axis that ends at the frame budget; a build that reports only one is drawn with that bar alone."
                                    if any(s.get("needs_data") and s["query"]["platform"] == platform for s in kept) else "")}
        elif spec.get("needs_data") and platform not in leads:
            spec = {**spec, "sub": True, "order": spec["sub_order"], "heading": spec.get("sub_heading", spec["heading"]),
                    "name": spec["name"] + "-ms"}
        elif spec.get("frame_cost") and platform in leads:
            spec = {**spec, "paragraph": spec["paragraph"].strip()
                    + " " + spec.get("fps_note", "The FPS view shows average fps with the 1% low fps directly below it.")}
        result.append(spec)
    return sorted(result, key=lambda spec: (spec.get("order", 1000), spec["name"]))


def load_specs(directory: Path, rows: list[dict] | None = None) -> list[dict]:
    """The chart specs in order; with the snapshot's rows, only those worth drawing (see `select_specs`)."""
    return select_specs(_load_specs(directory), rows) if rows is not None else _load_specs(directory)


def _load_specs(directory: Path) -> list[dict]:
    specs = []
    for path in sorted(directory.glob("*.chart.toml")):
        spec = tomllib.loads(path.read_text(encoding="utf-8"))
        spec["name"] = path.name.removesuffix(".chart.toml")
        specs.append(spec)
    return sorted(specs, key=lambda spec: (spec.get("order", 1000), spec["name"]))


def load_reasons(path: Path = REASONS) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def load_suite_info(path: Path = SUITE_INFO) -> dict:
    """Each suite's description and the windows (label and screenshot name) it samples, for the page's suite bar."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


NO_GPU_TAG = re.compile(r"\[no-gpu: ([^\]]+)\]")


def no_gpu_code(row: dict) -> str:
    """The code of a row's `[no-gpu: code]` tag, or an empty string. The one parser for the tag (the page's copy is in benchmarks.js)."""
    found = NO_GPU_TAG.search(row.get("notes", ""))
    return found[1] if found else ""


def no_gpu_sentence(group: list[dict], reasons: dict) -> str:
    """The page's sentence for why a build's ok rows carry no GPU time: the `[no-gpu: code]` tag the rows' notes keep as the
    machine-readable field, looked up in `reasons.toml`'s `no_gpu` table. Empty when no row is tagged or the code is unknown,
    so the raw tag never reaches a page."""
    for row in group:
        if row["status"] == "ok" and not row.get("gpu_p50_ms"):
            code = no_gpu_code(row)
            if code in reasons.get("no_gpu", {}):
                return reasons["no_gpu"][code]
    return ""


def plain_reason(reason: str, reasons: dict) -> str:
    """The page's sentence for a reason code; unknown codes and already-plain notes pass through."""
    if reason in reasons["exact"]:
        return reasons["exact"][reason]
    if reason.startswith("no ") and reason.endswith(" measurements yet"):
        return reasons["patterns"]["no_suite_data"].format(suite=SUITE_NAMES.get(reason[3:-len(" measurements yet")], reason[3:-len(" measurements yet")]).lower())
    match = re.fullmatch(r"not measured in (.+?): (.+)", reason)
    if match:
        return reasons["patterns"]["partial_suite"].format(suite=match[1], windows=match[2])
    if reason.startswith("missing "):
        return reasons["patterns"]["missing_suites"].format(suites=reason[len("missing "):])
    return reason


def _matches(row: dict, filters: dict) -> bool:
    return all(row.get(column, "") in [str(v) for v in (wanted if isinstance(wanted, list) else [wanted])]
               for column, wanted in filters.items())


def _nice_ceiling(value: float) -> float:
    if value <= 0:
        return 1
    magnitude = 10 ** math.floor(math.log10(value))
    for step in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if step * magnitude >= value:
            return step * magnitude
    return 10 * magnitude


def _mean(values) -> float:
    """Arithmetic mean summed left to right, as the page's `mean` does: `statistics.fmean` and Python 3.12's `sum` compensate the sum, so the two can differ by an ulp, which flips a displayed digit at an exact tie."""
    values = list(values)
    total = 0.0
    for value in values:  # not `sum`: Python 3.12 sums floats with compensation
        total += value
    return total / len(values)


def _to_fixed(value: float, places: int) -> str:
    """Format like JavaScript's `toFixed`: an exact tie rounds away from zero, not to even."""
    return str(Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _geometric_mean(values) -> float:
    """The page's `geometricMean`: `exp` of the left-to-right mean of the logs, snapped to 12 significant digits, a tie rounding up as `toPrecision` does. `exp(log(x))` lands an ulp or so from `x` and V8 and the platform's libm land on different sides, which would decide the last shown digit of a tie (a one-window suite showing 2.65 at one decimal)."""
    return float(Context(prec=12, rounding=ROUND_HALF_UP).create_decimal(math.exp(_mean(math.log(v) for v in values))))


def _summarize(column: str, values) -> float:
    """How a suite's windows (or an Overall's suites) combine for a details column. Mirrored by `summarize` in benchmarks.js."""
    return (_geometric_mean if DETAILS[column].geometric else _mean)(values)


def _number(value: float) -> str:
    """Like the page's `number`: one decimal, a tie rounding as JavaScript's `toFixed` does."""
    return _to_fixed(value, 1).removesuffix(".0")


def version_key(entry: dict) -> tuple:
    """Orders a port's builds, newest last: the numbers in the version (0.6.1, v1.0.2, build-314), then the measurement
    date, then the build id. A version with no numbers (main) sorts first. Mirrored by `versionKey` in benchmarks.js."""
    return (tuple(int(n) for n in re.findall(r"\d+", entry["version"])), entry["date"], entry["build"])


def entry_key(entry: dict) -> str:
    return "@".join((entry["port"], entry["version"], entry["build"]))


# Extra per-build figures a chart spec can list under `query.details`, shown in the caption beside the fps bars:
# column -> how it reads and combines. Frame times combine as a geometric mean, shares as a mean. Mirrors DETAILS in benchmarks.js.
class Detail(NamedTuple):
    unit: str
    description: str
    geometric: bool
    places: int


DETAILS = {"p95_ms": Detail(" ms", "95th-percentile frame time", True, 1),
           "on_time_pct": Detail("%", "of frames on time", False, 1),
           "gpu_p50_ms": Detail(" ms", "median GPU time per rendered frame", True, 2),
           "gpu_p90_ms": Detail(" ms", "90th-percentile GPU time per rendered frame", True, 2),
           "cpu_p50_ms": Detail(" ms", "median CPU time per frame", True, 2)}


def _details(rows: list[dict], query: dict) -> dict:
    """The listed detail columns for the windows, each None unless every window reports it."""
    found = {}
    for column in query.get("details", []):
        values = [row.get(column, "") for row in rows]
        if any(value == "" for value in values):
            found[column] = None
        else:
            numbers = [float(value) for value in values]
            found[column] = _summarize(column, numbers)
    return found


def _suite_value(group: list[dict], query: dict, suite: str, device: str) -> tuple[dict | None, str, str]:
    """Average and 1% low for one suite on the chosen device, or None with the reason and its kind
    (`not_measured`, or `not_supported` when the port lacks what the suite needs)."""
    box = [row for row in group if _on(row, device)]
    unsupported = [row for row in group if row["suite"] == suite and row["status"] == "not_supported"]
    if unsupported:
        return None, unsupported[0]["notes"] or "not supported", "not_supported"
    if not box:
        # A build measured on another device is simply not run here; another device's unavailable note is not this one's reason.
        measured_elsewhere = any(row["status"] == "ok" for row in group)
        gone = [] if measured_elsewhere else [row["notes"] for row in group if row["status"] == "unavailable" and row["notes"]]
        return None, gone[0] if gone else "not measured on this device", "not_measured"
    mine = [row for row in box if row["suite"] == suite]
    if not mine:
        return None, f"no {suite} measurements yet", "not_measured"
    # A port with no run on the device that meets `filter` (an app that cannot run uncapped) is drawn from the runs that meet
    # `fallback_filter`, marked as such: its numbers are comparable but its label and notes say how they were taken.
    fallback = query.get("fallback_filter")
    primary = [r for r in box if _matches(r, query["filter"]) and _has_value(r, query)]
    use_fallback = bool(fallback) and not primary
    wanted = fallback if use_fallback else query["filter"]
    usable = {}
    for row in sorted((r for r in mine if _matches(r, wanted) and _has_value(r, query)), key=lambda r: r["date"]):
        usable[row["window"]] = row
    if not usable:
        skipped = [row for row in mine if row["status"] in ("not_measured", "unavailable") and row["notes"]]
        if skipped:
            return None, skipped[0]["notes"], "not_measured"
        return None, query.get("no_data_reason", "no matching measurement"), "not_measured"
    required = query.get("suite_windows", {}).get(suite, [])
    missing = [name for name in required if name not in usable]
    if missing:
        # A suite bar covers the same windows for every port: a build with only some of them is listed, not drawn.
        return None, f"not measured in {SUITE_NAMES[suite]}: {', '.join(missing)}", "not_measured"
    rows = list(usable.values())
    # The first metric is the main bar series and the optional second one (a 1% low, or a 90th percentile) the next.
    second = query["metrics"][1] if len(query["metrics"]) > 1 else None
    main = query["metrics"][0]
    # A `pair` chart's two values are independent: each is None unless every window reports it.
    value = {"avg": (_geometric_mean(float(r[main]) for r in rows) if not query.get("pair") or all(r.get(main, "") != "" for r in rows) else None),
             "low": (_geometric_mean(float(r[second]) for r in rows)
                     if second and all(r.get(second, "") != "" for r in rows) else None),
             "details": _details(rows, query), "windows": sorted(usable), "rows": rows}
    if value["avg"] is None and value["low"] is None:
        return None, query.get("no_data_reason", "no matching measurement"), "not_measured"
    if use_fallback:
        value["fallback"] = _fallback(rows, query)
    return value, "", ""


def _fallback(rows: list[dict], query: dict) -> dict:
    """How a fallback build's runs were taken: the display rate (else the frame cap), the settings preset, and the sentence for
    the table's notes. Mirrored by `fallbackInfo` in benchmarks.js."""
    cap = next((r["display_hz"] for r in rows if r.get("display_hz", "")), "") or next((r["cap_fps"] for r in rows if r.get("cap_fps", "") not in ("", "0")), "")
    cap = _number(float(cap)) if cap else ""
    presets = sorted({r.get("quality_preset", "") for r in rows if r.get("quality_preset", "")})
    matched = query["filter"].get("quality_preset", "")
    note = f"{cap} Hz display (presents once per refresh)" if cap else "presents once per display refresh"
    if presets and presets != [matched]:
        note += f"; {', '.join(presets)} settings, not {matched}" if matched else f"; {', '.join(presets)} settings"
    return {"cap": cap, "preset": ", ".join(presets), "note": note}


def _default_builds(entries: list[dict], overall: bool) -> dict[str, dict]:
    """The build each port draws by default: its newest version with data for the suite. For Overall, each port draws
    its newest version that has every suite of the set `overall_suites` picks with older versions allowed, so the default
    selection and the drawn set agree; a port with no such version, or whose pick the drawn set still leaves out, keeps
    its newest. Mirrored by `defaultBuilds` in benchmarks.js."""
    candidates: dict[str, list[dict]] = {}
    for entry in sorted(entries, key=version_key, reverse=True):
        if entry["value"] is not None:
            candidates.setdefault(entry["port"], []).append(entry)
    picked = {port: items[0] for port, items in candidates.items()}
    if overall:
        _, fits = overall_suites(list(candidates.values()))
        for port, entry in zip(candidates, fits):
            if entry is not None:
                picked[port] = entry
        for e in overall_split([e for e in entries if picked.get(e["port"]) is e])[2]:
            picked[e["port"]] = candidates[e["port"]][0]
    return picked


def model(rows: list[dict], query: dict, suite: str, device: str | None = None, device_text: dict | None = None,
          reasons: dict | None = None) -> dict:
    """Every build of the platform's ports as an entry, with its values for the suite on the device (a label or an id; the
    platform's reference device when omitted) or the reason it has none."""
    device_text = load_device_text() if device_text is None else device_text
    reasons = load_reasons() if reasons is None else reasons
    platform_rows = visible_rows([row for row in rows if row["platform"] == query["platform"]], device_text)
    shown = pick_device(platform_rows, device, device_text)
    device_key = shown["id"] if shown else "\0"
    groups: dict[tuple, list[dict]] = {}
    for row in platform_rows:
        groups.setdefault((row["port"], row["version"], row["build"]), []).append(row)
    entries = []
    for (port, version, build), group in groups.items():
        # A build measured on several devices is named and dated by its rows on the one shown (its labels can carry the device).
        here = [row for row in group if _on(row, device_key)]
        base = {"port": port, "port_name": group[0]["port_name"], "version": version, "build": build,
                "label": _without_device((here or group)[0], group), "date": max(row["date"] for row in here or group),
                "url": next((row.get("release_url", "") for row in group if row.get("release_url", "")), ""),
                "gpu_note": query.get("no_gpu_notes", {}).get(port, "") or no_gpu_sentence(here or group, reasons),
                "port_note": query.get("build_notes", {}).get(port, "")}
        if suite == "overall":
            # Which suites count is decided per chart, from the builds drawn (see `_drawn`); here each build keeps
            # its own suite values. A build with none is listed with the first suite's reason.
            parts = {name: _suite_value(group, query, name, device_key) for name in SUITES}
            found = {name: part[0] for name, part in parts.items() if part[0] is not None}
            if found:
                value, reason, kind = {"avg": 0.0, "low": None, "details": {}, "rows": []}, "", ""
            else:
                first = parts[SUITES[0]]
                value, reason = None, first[1]
                kind = "not_supported" if {part[2] for part in parts.values()} == {"not_supported"} else "not_measured"
            base["suites"] = found
        else:
            value, reason, kind = _suite_value(group, query, suite, device_key)
        entries.append({**base, "value": value, "reason": reason, "kind": kind})
    order = query.get("port_order", [])
    entries.sort(key=lambda e: (order.index(e["port"]) if e["port"] in order else len(order), e["port"],
                                tuple(-ord(c) for c in e["date"]), e["version"], e["build"]))
    chosen = _default_builds(entries, suite == "overall")
    for entry in entries:
        entry["default"] = chosen.get(entry["port"]) is entry
    built = {"overall": suite == "overall", "pair": bool(query.get("pair")), "entries": entries, "box": shown["label"] if shown else "", "name": shown["name"] if shown else "",
             "device": shown["id"] if shown else ""}
    if query.get("budget"):
        info = device_text.get(shown["label"] if shown else "", {})
        built["budget_ms"] = _budget_ms(platform_rows, query, device_key, info.get("play_fps"))
    return built


def group_defaults(spec: dict, specs: list[dict], rows: list[dict], suite: str, device: str | None = None, device_text: dict | None = None) -> set[str]:
    """The builds ticked by default in every chart of the spec's platform: each chart's own defaults together, so the
    charts share one selection. A chart draws those of them it has a value for. Mirrored by `requestedBuilds` in benchmarks.js."""
    group = [s for s in specs if s["query"]["platform"] == spec["query"]["platform"]]
    return {entry_key(entry) for s in group
            for entry in model(rows, s["query"], suite, device or s.get("box"), device_text)["entries"] if entry["default"]}


def _whole(rate: float) -> int:
    """A rate to the nearest whole number: a 60 Hz display can report 59.8. Mirrored by `Math.round` in benchmarks.js."""
    return math.floor(rate + 0.5)


def _budget_ms(platform_rows: list[dict], query: dict, device: str, play_fps: float | None = None) -> float | None:
    """The frame budget in milliseconds for a per-frame-cost chart: 1000 divided by the lowest rate the charted
    runs on the device that report the charted metric were held to (the frame cap, else the display rate), or of the device's
    `play_fps` from devices.toml when it names one (a device whose runs hold different caps for play and cutscenes).
    Mirrored by `budgetMs` in benchmarks.js."""
    rates = []
    for row in platform_rows:
        if not _on(row, device) or not _matches(row, query["filter"]) or not _has_value(row, query):
            continue
        for column in ("cap_fps", "display_hz"):
            try:
                rate = float(row.get(column, ""))
            except ValueError:
                continue
            if rate > 0:
                rates.append(_whole(rate))
                break
    if play_fps and rates:
        return 1000 / play_fps
    return 1000 / min(rates) if rates else None


def _round1(value: float) -> float:
    return math.floor(value * 10 + 0.5) / 10


def build_groups(built: dict) -> list[dict]:
    """The builds list, one group per port in the model's order. A group's `primary` is the build drawn by default (the
    newest version with data for the suite), or the newest version when none has data; `others` are the remaining builds,
    newest first, offered as other versions, with their reasons where they have no data. Mirrored by `buildGroups` in
    benchmarks.js."""
    groups: dict[str, list[dict]] = {}
    for entry in built["entries"]:
        groups.setdefault(entry["port"], []).append(entry)
    result = []
    for items in groups.values():
        ordered = sorted(items, key=version_key, reverse=True)
        primary = next((e for e in ordered if e["default"]), ordered[0])
        result.append({"port": items[0]["port"], "port_name": items[0]["port_name"], "primary": primary,
                       "others": [e for e in ordered if e is not primary]})
    return result


OVERALL_MIN_SUITES = 2


# The tag on a build Overall leaves out, and the start of its caption sentence. Mirrors NOT_IN_OVERALL in benchmarks.js.
NOT_IN_OVERALL = "not enough data for overall score"
# Every non-empty set of suites, smallest first, each in `SUITES` order: the order ties are broken in. Mirrors SUITE_SETS in benchmarks.js.
SUITE_SETS = [names for size in range(1, len(SUITES) + 1) for names in itertools.combinations(SUITES, size)]


def overall_suites(groups: list[list[dict]]) -> tuple[list[str], list[dict | None]]:
    """The suites Overall covers for groups of candidate builds, and for each group its first build that has all of them
    (None when none does). The set keeps the most groups among sets of at least `OVERALL_MIN_SUITES` suites (any set
    only when no build has that many), then keeps the most groups at their first (newest) build, then has the most suites,
    then comes first in suite order. Mirrored by `overallSuites` in benchmarks.js."""
    best, best_key = [], None
    for names in SUITE_SETS:
        fits = [next((e for e in group if all(e["suites"].get(n) for n in names)), None) for group in groups]
        kept = sum(e is not None for e in fits)
        if not kept:
            continue
        newest = sum(bool(group) and e is group[0] for group, e in zip(groups, fits))
        key = (len(names) >= OVERALL_MIN_SUITES, kept, newest, len(names))
        if best_key is None or key > best_key:
            best, best_key = (list(names), fits), key
    return best if best else ([], [None] * len(groups))


def overall_split(pool: list[dict]) -> tuple[list[str], list[dict], list[dict]]:
    """(suites, builds drawn, builds left out) for Overall. Overall covers a set of at least two suites (fewer only
    when no build has two) and draws the builds that have all of them; of those sets it takes the one that draws the
    most builds, then the largest, then the first in suite order. Mirrored by `overallSplit` in benchmarks.js."""
    suites, fits = overall_suites([[e] for e in pool])
    kept = [e for e in fits if e is not None]
    return suites, kept, [e for e in pool if e not in kept]


def _overall_value(entry: dict, covered: list[str]) -> dict:
    parts = [entry["suites"][name] for name in covered]
    details = {}
    for column in {c for p in parts for c in (p.get("details") or {})}:
        values = [(p.get("details") or {}).get(column) for p in parts]
        details[column] = None if any(v is None for v in values) else (
            _summarize(column, values))
    return {"avg": (_geometric_mean(p["avg"] for p in parts) if all(p["avg"] is not None for p in parts) else None), "details": details,
            "low": (_geometric_mean(p["low"] for p in parts) if all(p["low"] is not None for p in parts) else None),
            "rows": [r for p in parts for r in p["rows"]]}


def _pool(built: dict, selected: set[str] | None) -> list[dict]:
    return [e for e in built["entries"] if e["value"] is not None
            and (entry_key(e) in selected if selected is not None else e["default"])]


def _drawn(built: dict, selected: set[str] | None) -> list[dict]:
    """The builds a chart draws. For Overall, the geometric mean runs over the suites above, for the builds that
    have all of them."""
    pool = _pool(built, selected)
    if not built.get("overall"):
        return pool
    suites, kept, _ = overall_split(pool)
    if not suites:
        return []
    return [{**e, "value": _overall_value(e, suites)} for e in kept]


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def overall_note(built: dict, selected: set[str] | None = None) -> str:
    """The caption sentences naming the suites Overall covers and the ticked builds it leaves out, or "" for any
    other suite."""
    if not built.get("overall"):
        return ""
    suites, kept, left = overall_split(_pool(built, selected))
    if not kept:
        return ""
    note = "Overall covers " + _names([SUITE_NAMES[name] for name in suites]) + "."
    for e in left:
        note += f" {e['label']}: {NOT_IN_OVERALL}. It lacks a suite the other builds share."
    return note


def list_status(built: dict, selected: set[str] | None = None) -> dict[str, dict]:
    """Why each build that the chart does not draw is unavailable, by entry key: {"kind", "tag", "reason"}. A build
    with no data for the suite carries its own reason. For Overall, a build that has data but lacks a suite the other
    builds cover is unavailable too, and so is an unticked build that ticking would leave out. Every other build is
    available, and the available ticked builds are exactly the ones drawn. Mirrored by `listStatus` in benchmarks.js."""
    status = {}
    pool = _pool(built, selected)
    keys = {entry_key(e) for e in pool}
    for entry in built["entries"]:
        key = entry_key(entry)
        if entry["value"] is None:
            tag = "not supported" if entry["kind"] == "not_supported" else "not measured here"
            status[key] = {"kind": entry["kind"], "tag": tag, "reason": entry["reason"]}
        elif built.get("overall"):
            trial = pool if key in keys else [*pool, entry]
            suites, kept, _ = overall_split(trial)
            if entry not in kept:
                status[key] = {"kind": "not_in_overall", "tag": NOT_IN_OVERALL,
                               "reason": "Overall averages at least two suites that the most drawn builds share, and this build lacks one of them."}
    return status


def chart_title(spec: dict, built: dict, suite: str) -> str:
    box = built.get("name") or built["box"] or spec.get("box", "")
    unit = spec.get("chart", {}).get("title_unit", "uncapped fps")
    if built.get("budget_ms"):
        unit += f" against the {_number(built['budget_ms'])} ms frame budget"
    return f"{SUITE_NAMES[suite]}: {unit}, {box}".replace('"', "'")


# Mermaid xychart reserves `plotReservedSpacePercent` (default 50, min 30) of chart width for the plot area; when
# a horizontal chart's left axis (title, ticks, padding, and widest label) exceeds the remaining share, Mermaid drops
# every label on that axis. Mirrors the matching constants and helpers in benchmarks.js.
PLOT_RESERVED_SPACE_PERCENT = 30
LEFT_AXIS_MAX_SHARE = 0.62  # stays below (100 - PLOT_RESERVED_SPACE_PERCENT)% with margin for wide glyphs
DEFAULT_CANVAS_WIDTH = 520
DEFAULT_X_LABEL_FONT = 14
MIN_X_LABEL_FONT = 9
LEFT_AXIS_TITLE_OVERHEAD = 48
LEFT_AXIS_PLAIN_OVERHEAD = 20
GLYPH_EXTRA_WIDE_CENTS = 85
GLYPH_WIDE_CENTS = 75
GLYPH_NORMAL_CENTS = 58
WRAP_MAX_EM = 13.5
WRAP_LINE_HEIGHT_FACTOR = 1.15
WRAP_LINE_PAD = 8
ROW_BAND_HEIGHT = 26
BASE_CHART_HEIGHT = 120

X_AXIS_RE = re.compile(r'^\s*x-axis\s+"([^"]*)"\s+\[((?:"[^"]*"(?:,\s*)?)*)\][ \t]*$', re.MULTILINE)
VERSION_TOKEN_RE = re.compile(r"(?:v\d.*|[a-z]+-v?\d.*|\d+(?:\.\d+)+.*|\d+|b(?=.*\d)[0-9a-f]{6,}|(?=.*\d)[0-9a-f]{7,})")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(\r?\n|\Z)", re.DOTALL)
_TIER_COST = {1: 1, 2: 10, 3: 100, 4: 1000}
_UNSET = object()


def _glyph_cents(text: str) -> int:
    total = 0
    for ch in text:
        if ch in "MWmw@%&+=":
            total += GLYPH_EXTRA_WIDE_CENTS
        elif "A" <= ch <= "Z":
            total += GLYPH_WIDE_CENTS
        else:
            total += GLYPH_NORMAL_CENTS
    return total


def _glyph_em(text: str) -> float:
    return _glyph_cents(text) / 100


def _is_version_token(token: str) -> bool:
    return VERSION_TOKEN_RE.fullmatch(token) is not None


def wrap_label(label: str, max_em: float = WRAP_MAX_EM) -> list[str]:
    """Break a long axis label across natural boundaries (before version, before parenthetical, then spaces)."""
    tokens = label.split()
    if len(tokens) <= 1:
        return [label]
    max_cents = round(max_em * 100)
    if _glyph_cents(" ".join(tokens)) <= max_cents:
        return [label]
    tiers = [0]
    paren_depth = 0
    for i in range(1, len(tokens)):
        prev = tokens[i - 1]
        paren_depth = max(0, paren_depth + prev.count("(") - prev.count(")"))
        cur = tokens[i]
        if _is_version_token(cur) and not _is_version_token(prev):
            tiers.append(1)
        elif cur.startswith("("):
            tiers.append(2)
        elif paren_depth > 0:
            tiers.append(4)
        else:
            tiers.append(3)
    n = len(tokens)
    dp: list[tuple[int, int, int, int]] = [(0, 0, 0, -1)] + [(10**9, 10**9, 10**9, -1)] * n
    for end in range(1, n + 1):
        for start in range(end):
            line = " ".join(tokens[start:end])
            cents = _glyph_cents(line)
            if cents > max_cents and end - start > 1:
                continue
            cost = _TIER_COST[tiers[start]] if start > 0 else 0
            cand = (dp[start][0] + 1, dp[start][1] + cost, max(dp[start][2], cents))
            if cand < dp[end][:3]:
                dp[end] = (*cand, start)
    lines: list[str] = []
    idx = n
    while idx > 0:
        start = dp[idx][3]
        lines.append(" ".join(tokens[start:idx]))
        idx = start
    lines.reverse()
    return lines


def left_axis_fit(canvas_width: int, labels: list[str] | tuple[str, ...], has_title: bool,
                  max_font: int = DEFAULT_X_LABEL_FONT) -> tuple[int, int]:
    """Canvas width and x-axis label font size so Mermaid's left axis stays inside its space budget."""
    if not labels:
        return canvas_width, max_font
    overhead = LEFT_AXIS_TITLE_OVERHEAD if has_title else LEFT_AXIS_PLAIN_OVERHEAD
    widest = max((_glyph_em(line) for label in labels for line in wrap_label(label)), default=0.0)
    if widest <= 0:
        return canvas_width, max_font
    font = min(max_font, math.floor((canvas_width * LEFT_AXIS_MAX_SHARE - overhead) / widest))
    if font >= MIN_X_LABEL_FONT:
        return canvas_width, font
    width = max(canvas_width, math.ceil((overhead + widest * MIN_X_LABEL_FONT) / LEFT_AXIS_MAX_SHARE))
    return width, MIN_X_LABEL_FONT


def _parse_yaml_mapping(block: str) -> dict:
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in block.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if ":" not in stripped:
            continue
        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()
        key, _, rest = stripped.partition(":")
        key = key.strip()
        rest = rest.strip()
        if rest == "{}":
            stack[-1][1][key] = {}
        elif rest == "":
            child: dict = {}
            stack[-1][1][key] = child
            stack.append((indent, child))
        else:
            stack[-1][1][key] = rest
    return root


def _dump_yaml_mapping(mapping: dict, indent: int = 0) -> list[str]:
    lines: list[str] = []
    pad = " " * indent
    for key, value in mapping.items():
        if isinstance(value, dict):
            if not value:
                lines.append(f"{pad}{key}: {{}}")
            else:
                lines.append(f"{pad}{key}:")
                lines.extend(_dump_yaml_mapping(value, indent + 2))
        else:
            lines.append(f"{pad}{key}: {value}")
    return lines


def update_xy_config(text: str, *, width=_UNSET, height=_UNSET, title_font_size=_UNSET,
                     plot_reserved_space_percent=_UNSET, x_label_font=_UNSET, y_label_font=_UNSET) -> str:
    """Update `config.xyChart` fields inside the `--- ... ---` frontmatter block without disturbing other keys."""
    match = FRONTMATTER_RE.match(text)
    if match:
        data = _parse_yaml_mapping(match.group(1))
        tail = match.group(2) + text[match.end():]
    else:
        data = {}
        tail = ("\n" + text) if text else ""
    config = data.get("config")
    if not isinstance(config, dict):
        config = {}
        data["config"] = config
    xy = config.get("xyChart")
    if not isinstance(xy, dict):
        xy = {}
        config["xyChart"] = xy

    for key, val in (("width", width), ("height", height), ("titleFontSize", title_font_size),
                     ("plotReservedSpacePercent", plot_reserved_space_percent)):
        if val is not _UNSET:
            if val is None:
                xy.pop(key, None)
            else:
                xy[key] = str(val)

    for axis_key, font in (("xAxis", x_label_font), ("yAxis", y_label_font)):
        if font is _UNSET:
            continue
        axis = xy.get(axis_key)
        if font is not None and font < DEFAULT_X_LABEL_FONT:
            if not isinstance(axis, dict):
                axis = {}
                xy[axis_key] = axis
            axis["labelFontSize"] = str(font)
        elif isinstance(axis, dict):
            axis.pop("labelFontSize", None)
            if not axis:
                xy.pop(axis_key, None)

    if not xy:
        config.pop("xyChart", None)
    front = "---\n" + "\n".join(_dump_yaml_mapping(data)) + "\n---"
    return front + tail


def header_text(chart: dict, rows: int = 0, labels: list[str] | tuple[str, ...] = (), has_title: bool = True) -> str:
    """The hand-written Mermaid frontmatter with the light-mode bar colors filled in. The canvas grows with the number of
    bar rows (`rows`) and wrapped label lines, so each row keeps readable thickness; horizontal charts reserve room for
    their longest wrapped axis line."""
    palette = chart.get("palette", [])
    text = chart.get("header", "").strip().replace("__PALETTE__", ", ".join(palette))
    match = FRONTMATTER_RE.match(text)
    xy = _parse_yaml_mapping(match.group(1)).get("config", {}).get("xyChart", {}) if match else {}
    if not isinstance(xy, dict):
        xy = {}
    base_width = int(xy["width"]) if str(xy.get("width", "")).isdigit() else DEFAULT_CANVAS_WIDTH
    base_height = int(xy["height"]) if str(xy.get("height", "")).isdigit() else BASE_CHART_HEIGHT
    if chart.get("horizontal") and labels:
        width, font = left_axis_fit(base_width, labels, has_title)
        max_lines = max((len(wrap_label(label)) for label in labels), default=1)
        band_height = max_lines * math.ceil(font * WRAP_LINE_HEIGHT_FACTOR) + WRAP_LINE_PAD if max_lines > 1 else ROW_BAND_HEIGHT
        height = max(base_height, ROW_BAND_HEIGHT * rows + BASE_CHART_HEIGHT, len(labels) * band_height + BASE_CHART_HEIGHT)
        return update_xy_config(text, width=width, height=height,
                                plot_reserved_space_percent=PLOT_RESERVED_SPACE_PERCENT, x_label_font=font)
    height = max(base_height, ROW_BAND_HEIGHT * rows + BASE_CHART_HEIGHT)
    return update_xy_config(text, height=height) if rows > 0 or "height" in xy else text


def source(spec: dict, built: dict, suite: str, selected: set[str] | None = None) -> str | None:
    """Mermaid text for the ticked entries that have values, or None when there is nothing to draw. Each build is
    one band with two series (average, then 1% low or 90th percentile)."""
    drawn = _drawn(built, selected)
    if not drawn:
        return None
    chart, rename = spec["chart"], spec.get("rename", {})
    labels = [(f"{rename.get(e['port_name'], e['port_name'])} {e['version']}"
               + (" (pre-release)" if e["label"].endswith("(pre-release)") else "")).replace('"', "'") for e in drawn]
    # A pair chart's missing value is a bar that is not drawn: Mermaid gets 0 and the page hides a zero-length bar.
    averages = [e["value"]["avg"] if e["value"]["avg"] is not None else 0 for e in drawn]
    known = [e["value"]["low"] for e in drawn if e["value"]["low"] is not None]
    # The 1% low never exceeds the average, so a low that rounds above it (a capped run) is drawn at the average.
    # A time series has no such ceiling: the 90th percentile is above the median by definition.
    lower = _lower_is_better(spec["query"]["metrics"][0])
    with_lows = bool(known) or bool(built.get("pair"))
    if "y_max" in chart:
        y_max = chart["y_max"]
    elif built.get("budget_ms"):
        # The axis spans the frame budget, so a bar's length is its share of the budget; a bar over budget stretches it.
        y_max = max(_round1(built["budget_ms"]), math.ceil(max(averages + known) * 1.05 * 10) / 10)
    else:
        y_max = _nice_ceiling(max(averages + known) * 1.25)
    head = "xychart-beta horizontal" if chart.get("horizontal") else "xychart-beta"
    labels_text = ", ".join('"' + label + '"' for label in labels)
    # Both series share one band per build; the page splits each band between the two bars (`groupBars` in benchmarks.js).
    lows = [(e["value"]["low"] if lower else min(e["value"]["low"], e["value"]["avg"])) if e["value"]["low"] is not None else 0 for e in drawn]
    lines = [header_text(chart, len(labels) * (2 if with_lows else 1), labels if chart.get("horizontal") else (), bool(chart.get("x_label"))),
             head, f'    title "{chart_title(spec, built, suite)}"',
             f'    x-axis "{chart.get("x_label", "")}" [{labels_text}]',
             f'    y-axis "{chart.get("y_label", "")}" {_number(chart.get("y_min", 0))} --> {_number(y_max)}',
             f"    bar [{', '.join(_number(v) for v in averages)}]",
             f"    bar [{', '.join(_number(v) for v in lows)}]" if with_lows else ""]
    return "\n".join(line for line in lines if line)


def _lower_is_better(column: str) -> bool:
    return column.endswith("_ms") or column.startswith(("gpu_", "cpu_", "frame_cost"))


def direction_note(spec: dict, built: dict | None = None, selected: set[str] | None = None) -> str:
    """"Higher is better." or "Lower is better." from the charted metrics; a chart that mixes directions says which
    series each applies to. With `built`, a chart that draws no 1% low series leaves it out."""
    columns = list(spec["query"]["metrics"])
    labels = spec["series_labels"]
    if built is not None and not has_lows(built, selected):
        columns, labels = columns[:1], labels[:1]
    lower = [_lower_is_better(column) for column in columns]
    if all(lower):
        return "Lower is better."
    if not any(lower):
        return "Higher is better."
    higher_names = ", ".join(label for label, flag in zip(labels, lower) if not flag)
    lower_names = ", ".join(label for label, flag in zip(labels, lower) if flag)
    return f"Higher is better for {higher_names}; lower is better for {lower_names}."


def has_lows(built: dict, selected: set[str] | None = None) -> bool:
    """Whether any drawn build has a 1% low, so the second bar series is drawn."""
    drawn = _drawn(built, selected)
    return bool(built.get("pair") and drawn) or any(e["value"]["low"] is not None for e in drawn)


def legend(spec: dict, built: dict | None = None, selected: set[str] | None = None) -> str:
    marks = spec["chart"].get("marks", [])
    names = spec["series_labels"] if built is None or has_lows(built, selected) else spec["series_labels"][:1]
    return " ".join(f"{marks[i % len(marks)]} {name}" for i, name in enumerate(names))


def _detail_text(entry: dict, columns: list[str]) -> str:
    parts = []
    for column in columns:
        value = (entry["value"].get("details") or {}).get(column)
        if value is not None:
            detail = DETAILS[column]
            text = _to_fixed(value, detail.places)
            text = text.rstrip("0").rstrip(".") if "." in text else text
            parts.append(f"{text} ms {detail.description}" if detail.unit == " ms" else f"{text}% {detail.description}")
    if parts:
        return ", ".join(parts)
    if entry.get("gpu_note") and all(column.startswith("gpu_") for column in columns):
        return entry["gpu_note"]
    what = ("on-time share" if columns == ["on_time_pct"] else "GPU times"
            if all(column.startswith("gpu_") for column in columns) else "frame times")
    return f"no {what} reported"


def _fallback_text(entry: dict) -> str:
    fallback = (entry.get("value") or {}).get("fallback")
    return f"; {fallback['note']}" if fallback else ""


def _missing_windows(entry: dict, windows: list[str]) -> str:
    """"; b30 not measured yet" for the windows a chart expects and a build has no result for."""
    have = entry["value"].get("windows")
    missing = [name for name in windows if have is not None and name not in have]
    return f"; {', '.join(missing)} not measured yet" if missing else ""


def caption_parts(built: dict, selected: set[str] | None = None, columns: list[str] | None = None,
                  windows: list[str] | None = None) -> list[tuple[str, str]]:
    """The caption as (text, url) pieces; a piece with a url is a build's label, linked to its release page."""
    drawn = _drawn(built, selected)
    if not drawn:
        return []
    columns = columns or []
    # With no windows listed in the spec, a build that lacks a window another drawn build has is flagged.
    windows = windows or sorted({name for e in drawn for name in (e["value"].get("windows") or [])})
    note = overall_note(built, selected)
    parts = [(note + " " if note else "", "")]
    for index, e in enumerate(drawn):
        parts.append((e["label"], e.get("url", "")))
        parts.append((f" (build {e['build'] or 'unknown'}, measured {e['date']}"
                      + (f"; {_detail_text(e, columns)}" if columns else "") + _fallback_text(e) + _missing_windows(e, windows) + ")"
                      + ("; " if index < len(drawn) - 1 else "."), ""))
    return parts


# Column headings for the per-build figures in the table under a chart.
DETAIL_HEADINGS = {"p95_ms": "95th-percentile frame time (ms)", "on_time_pct": "On time", "gpu_p50_ms": "Median GPU time (ms)",
                   "gpu_p90_ms": "90th-percentile GPU time (ms)",
                   "cpu_p50_ms": "Median CPU time (ms)"}


def _detail_cells(entry: dict, columns: list[str]) -> tuple[list[str], str]:
    """One cell per detail column ("-" where the build has none) and the note for a build with none at all."""
    cells = []
    for column in columns:
        value = (entry["value"].get("details") or {}).get(column)
        if value is None:
            cells.append("\u2013")
            continue
        detail = DETAILS[column]
        text = _to_fixed(value, detail.places)
        text = text.rstrip("0").rstrip(".") if "." in text else text
        cells.append(text + ("%" if detail.unit == "%" else ""))
    note = _detail_text(entry, columns) if columns and all(cell == "\u2013" for cell in cells) else ""
    return cells, note


def caption_table(built: dict, selected: set[str] | None = None, columns: list[str] | None = None,
                  windows: list[str] | None = None) -> dict | None:
    """The per-build figures under a chart as a table: a header line (the Overall note), column headings and one row
    per drawn build. Mirrored by `captionTable` in benchmarks.js."""
    drawn = _drawn(built, selected)
    if not drawn:
        return None
    columns = columns or []
    windows = windows or sorted({name for e in drawn for name in (e["value"].get("windows") or [])})
    rows = []
    for e in drawn:
        cells, note = _detail_cells(e, columns)
        gaps = _missing_windows(e, windows).removeprefix("; ")
        port_note = e.get("port_note", "")
        if note.endswith(" reported") and note.removesuffix(" reported") in port_note:
            note = ""  # the port's own note already says it
        fallback = (e.get("value") or {}).get("fallback")
        parts = [part.rstrip(".") for part in (port_note, fallback["note"] if fallback else "", note, gaps) if part]
        rows.append({"label": e["label"], "url": e.get("url", ""), "build": e["build"] or "unknown", "measured": e["date"],
                     "cells": cells, "notes": "; ".join(parts)})
    return {"box": built["box"], "note": overall_note(built, selected), "headings": [DETAIL_HEADINGS[c] for c in columns], "rows": rows}


def caption(built: dict, selected: set[str] | None = None, columns: list[str] | None = None, links: str = "",
            windows: list[str] | None = None) -> str:
    """The caption text; `links` is "markdown" or "" (plain)."""
    return "".join(f"[{text}]({url})" if url and links == "markdown" else text
                   for text, url in caption_parts(built, selected, columns, windows))


def empty_text(spec: dict, built: dict) -> str:
    """The explanation for a platform with no builds, or for a selection with nothing to draw."""
    if not built["entries"]:
        return spec["empty"].strip()
    if built.get("overall") and any(e["value"] is not None for e in built["entries"]):
        return "No build in this chart has a suite to average."
    return "No build has data for this suite yet."


def _link(entry: dict) -> str:
    return f"[{entry['label']}]({entry['url']})" if entry.get("url") else entry["label"]


def section_paragraph(spec: dict, built: dict, device_text: dict | None = None) -> str:
    """The spec's paragraph with the device it is showing named in it. Mirrored by `sectionParagraph` in benchmarks.js."""
    return fill_device_text(spec["paragraph"].strip(), built["box"] or spec.get("box", ""),
                            load_device_text() if device_text is None else device_text)


def render_section(spec: dict, rows: list[dict], suite: str = DEFAULT_SUITE, reasons: dict | None = None, specs: list[dict] | None = None) -> str:
    """The Markdown for one platform's default view: the chart if any build has data, else why not. `specs` holds the
    page's charts, whose defaults on the same platform are ticked together."""
    reasons = reasons or load_reasons()
    built = model(rows, spec["query"], suite, spec.get("box"))
    parts = [("####" if spec.get("sub") else "###") + f" {spec['heading']}", "", section_paragraph(spec, built), ""]
    selected = group_defaults(spec, specs or [spec], rows, suite)
    text = source(spec, built, suite, selected)
    if text is None:
        parts.extend([empty_text(spec, built), ""])
    else:
        parts.extend(["```mermaid", text, "```", "", legend(spec, built, selected), "", direction_note(spec, built, selected), "", caption(built, selected, spec["query"].get("details"), "markdown", spec["query"].get("windows")), ""])
    for kind, heading in (("not_supported", "Not supported"), ("not_measured", "Not measured")):
        skipped = [e for e in built["entries"] if e["value"] is None and e["kind"] == kind]
        if skipped:
            parts.extend([heading + ": " + "; ".join(f"{_link(e)} ({plain_reason(e['reason'], reasons)})" for e in skipped) + ".", ""])
    return "\n".join(parts)


def render_all(rows: list[dict], specs: list[dict], suite: str = DEFAULT_SUITE, reasons: dict | None = None) -> str:
    reasons = reasons or load_reasons()
    return "\n".join(render_section(spec, rows, suite, reasons, specs) for spec in specs).rstrip() + "\n"


def apply(page: str, block: str) -> str:
    """Replace the text between the chart markers."""
    start, end = page.find(BEGIN), page.find(END)
    if start < 0 or end < start:
        raise ValueError("the page has no chart markers")
    return page[:start + len(BEGIN)] + "\n\n" + block.rstrip() + "\n\n" + page[end:]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--specs", type=Path, default=SPECS)
    parser.add_argument("--page", type=Path, default=PAGE, help="page with chart markers to update")
    parser.add_argument("--suite", default=DEFAULT_SUITE, choices=SUITE_CHOICES)
    parser.add_argument("--check", action="store_true", help="fail when the page's charts are stale")
    parser.add_argument("--stdout", action="store_true", help="print the chart section instead of editing the page")
    args = parser.parse_args()
    rows = load_snapshot(args.snapshot)
    block = render_all(rows, load_specs(args.specs, rows), args.suite)
    if args.stdout:
        sys.stdout.write(block)
        return 0
    page = args.page.read_text(encoding="utf-8")
    updated = apply(page, block)
    if args.check:
        if updated != page:
            print(f"stale charts: {args.page.name}", file=sys.stderr)
            return 1
        return 0
    args.page.write_text(updated, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())


STATIC_STAMP = "data-source-sha256"


def static_source_stamp(source_text: str) -> str:
    """The hash `static_charts.py` writes into each SVG: of the chart source it rendered."""
    import hashlib
    return hashlib.sha256(source_text.encode("utf-8")).hexdigest()


# One repository published under two names on purpose: bitmoda/MeshCE carries the MeshCE builds and the earlier OpenCE for Mac builds.
SHARED_UPSTREAMS = {"bitmoda/MeshCE"}


def label_problems(rows: list[dict[str, str]]) -> list[str]:
    """Row-labeling faults: a release row built from a "-dev" engine must say "pre-release" in its label or notes, and one upstream
    (the release_url repository, or the port id) must carry a single display name."""
    problems = []
    for row in rows:
        if row.get("release_kind") == "release" and "-dev" in row.get("build", "") and "pre-release" not in row.get("notes", "") + row.get("label", ""):
            problems.append(f'{row["label"]}: release row with build "{row["build"]}" lacks "pre-release" in its label or notes')
    for field, key in (("release_url repository", lambda r: "/".join(r.get("release_url", "").split("/")[3:5])), ("port", lambda r: r.get("port", ""))):
        names: dict[str, set[str]] = {}
        for row in rows:
            if key(row):
                names.setdefault(key(row), set()).add(row.get("port_name", ""))
        for upstream, shown in sorted(names.items()):
            if len(shown) > 1 and upstream not in SHARED_UPSTREAMS:
                problems.append(f'{field} {upstream} has {len(shown)} display names: {", ".join(sorted(shown))}')
    return problems


def static_svg_problems(source_text: str | None, svg: str | None) -> list[str]:
    """What a pre-rendered chart SVG got wrong compared with the chart source it should show.

    The browser render is not byte-stable across machines, so each SVG carries the hash of the source it was rendered
    from. A missing chart is only right when the source draws none.
    """
    if source_text is None:
        return [] if svg is None else ["chart source draws nothing but an SVG exists"]
    if svg is None:
        return ["no SVG for a chart that is drawn"]
    if f'{STATIC_STAMP}="{static_source_stamp(source_text)}"' not in svg:
        return ["rendered from a different chart source (rerun tools/perf_compare/static_charts.py)"]
    axis = X_AXIS_RE.search(source_text)
    if axis:
        expected = re.findall(r'"([^"]*)"', axis.group(2))
        horizontal = bool(re.search(r"^\s*xychart-beta\s+horizontal\b", source_text, re.MULTILINE))
        axis_class = "left-axis" if horizontal else "bottom-axis"
        texts: set[str] = set()
        try:
            root = ET.fromstring(svg)
        except ET.ParseError:
            return ["invalid SVG markup"]
        for elem in root.iter():
            if not elem.tag.endswith("g") or axis_class not in elem.attrib.get("class", "").split():
                continue
            for child in elem.iter():
                if not child.tag.endswith("g") or "label" not in child.attrib.get("class", "").split():
                    continue
                for text_el in child:
                    if not text_el.tag.endswith("text"):
                        continue
                    tspans = [ts for ts in text_el if ts.tag.endswith("tspan")]
                    if tspans:
                        texts.add(" ".join("".join(ts.itertext()) for ts in tspans))
                    else:
                        texts.add("".join(text_el.itertext()))
        missing = [label for label in expected if label not in texts]
        if missing:
            return [f"missing axis labels in rendered SVG: {', '.join(missing)}"]
    return []
