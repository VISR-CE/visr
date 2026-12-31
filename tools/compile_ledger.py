#!/usr/bin/env python3
"""Read a run's compile ledger and fail on a request made of Metal's compiler during play.

The Metal backend enters every library compiled, function specialized and pipeline made in its compile ledger
(port/ios/host/metal_compile_ledger.h) with the phase the game was in: launch, load, menu, play or rebuild. It logs each
request made in a menu or in play ("compile ledger: event ..."), a summary of the level's counts every 600
frames and when the level changes ("compile ledger: summary ..."), and the launch's table by requester
("compile ledger: class=..."). The target is no request in play, in every graphics mode, on every platform:
a request there is a frame that waits or a draw that is skipped.

    python3 tools/compile_ledger.py LOG [LOG...] [--json OUT] [--menu] [--minimum-frames N]

Exit 1 if a log has a request in play (with --menu, in a menu too), or never logged --minimum-frames frames of
play (default 600: a run that did not reach play proves nothing). A count does not depend on what the machine
compiled before: a pipeline read from the binary archive is entered like one compiled.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import host_log

KINDS = ("library", "function", "render-pipeline", "compute-pipeline")
EVENT = re.compile(r"compile ledger: event level=(\S+) phase=(\S+) kind=(\S+) class=(\S+) ms=([\d.]+) frame=(\d+)")
SUMMARY = re.compile(r"compile ledger: summary level=(\S+) phase=(\S+) frames=(\d+) " +
                     " ".join(f"{kind}=(\\d+)" for kind in KINDS) + r"(?: late-rebuild=(\d+))?")
TABLE = re.compile(r"compile ledger: class=(\S+) phase=(\S+) " + " ".join(f"{kind}=(\\d+)/([\\d.]+)" for kind in KINDS))
# the front end's line for a game shader or pipeline a draw made that the map's list did not have
MADE = re.compile(r"shader list (\S+): made while drawing: (vs|ps|pipeline) (.*)")


def parse(text):
    """{"levels": {level: {phase: {"frames", "requests": {kind: n}}}}, "events": [...], "table": {...}, "made": [...]}

    A level's summaries count up from its first frame; a count that goes back is the level entered again, and
    the visits add up."""
    visits = {}   # (level, phase) -> [finished visits' (frames, counts)..., current]
    events, table, made = [], {}, []
    for line in host_log.unmarked(text).splitlines():
        if "compile ledger:" not in line and "made while drawing" not in line:
            continue
        match = EVENT.search(line)
        if match:
            level, phase, kind, requester, milliseconds, frame = match.groups()
            events.append({"level": level, "phase": phase, "kind": kind, "class": requester,
                           "ms": float(milliseconds), "frame": int(frame)})
            continue
        match = SUMMARY.search(line)
        if match:
            level, phase, frames, *counts, late = match.groups()
            # (the rebuild requests made after a frame was shown ride with the counts, as a fifth)
            current = (int(frames), [int(count) for count in counts] + [int(late or 0)])
            history = visits.setdefault((level, phase), [])
            if history and history[-1][0] <= current[0]:
                history[-1] = current
            else:
                history.append(current)
            continue
        match = TABLE.search(line)
        if match:
            requester, phase, *numbers = match.groups()
            # (the table is the launch's so far: the last one logged stands)
            table[(requester, phase)] = {kind: {"requests": int(numbers[2 * index]), "ms": float(numbers[2 * index + 1])}
                                         for index, kind in enumerate(KINDS)}
            continue
        match = MADE.search(line)
        if match:
            made.append({"level": match.group(1), "kind": match.group(2), "record": match.group(3).strip()})
    levels = {}
    for (level, phase), history in visits.items():
        levels.setdefault(level, {})[phase] = {
            "frames": sum(frames for frames, _counts in history),
            "requests": {kind: sum(counts[index] for _frames, counts in history) for index, kind in enumerate(KINDS)},
            "late_rebuilds": sum(counts[len(KINDS)] for _frames, counts in history)}
    # an event is logged when it happens, a summary up to 600 frames later: a run ended in between has events
    # its last summary lacks, so a level's count is the larger of the two
    for (level, phase), count in Counter((event["level"], event["phase"]) for event in events).items():
        entry = levels.setdefault(level, {}).setdefault(phase, {"frames": 0, "requests": dict.fromkeys(KINDS, 0),
                                                                "late_rebuilds": 0})
        by_kind = Counter(event["kind"] for event in events if (event["level"], event["phase"]) == (level, phase))
        if count > sum(entry["requests"].values()):
            entry["requests"] = {kind: by_kind.get(kind, 0) for kind in KINDS}
    return {"levels": levels, "events": events, "made": made,
            "table": [{"class": requester, "phase": phase, **kinds} for (requester, phase), kinds in sorted(table.items())]}


def classes(ledger, phase):
    """{(class, kind): requests} of the events of a phase"""
    return Counter((event["class"], event["kind"]) for event in ledger["events"] if event["phase"] == phase)


# the ledger's name for the time before any map is loaded (metal_compile_ledger.h)
NO_LEVEL = "none"


def problems(ledger, minimum_frames=600, menu=False):
    """why the run does not show that play compiles nothing; empty when it does"""
    found = []
    play_frames = sum(phases.get("play", {}).get("frames", 0) for phases in ledger["levels"].values())
    if play_frames < minimum_frames:
        found.append(f"{play_frames} frames of play logged, fewer than {minimum_frames}: the run proves nothing")
    for phase in ("play", "menu") if menu else ("play",):
        for level, phases in sorted(ledger["levels"].items()):
            requests = sum(phases.get(phase, {}).get("requests", {}).values())
            if requests:
                named = ", ".join(f"{count} {requester} {kind}" for (requester, kind), count in
                                  sorted(Counter((event["class"], event["kind"]) for event in ledger["events"]
                                                 if event["level"] == level and event["phase"] == phase).items()))
                found.append(f"{level}: {requests} compile requests in {phase}" + (f" ({named})" if named else ""))
    # a frame drawn before any map was loaded (the ledger's level "none"): no map's list covers it, so the shared
    # list has to (halo_shader_list_warm's launch warm-up), whether or not the menu counts. The events name the
    # classes, the clear pipeline among them
    early = Counter((event["class"], event["kind"]) for event in ledger["events"]
                    if event["level"] == NO_LEVEL and event["phase"] in ("menu", "play"))
    if early:
        named = ", ".join(f"{count} {requester} {kind}" for (requester, kind), count in sorted(early.items()))
        problem = f"{sum(early.values())} compile requests on a frame drawn before any map was loaded ({named})"
        if not any(found_problem.startswith(f"{NO_LEVEL}: ") for found_problem in found):
            found.append(problem)
    # a kept list built again for other formats once frames of the level were shown: the game waited in play. The
    # ledger's own count (a summary's late-rebuild) is the authority, since event lines are capped; the events
    # name the classes, and stand in for a level left before a summary was due
    late = Counter((event["level"], event["class"], event["kind"]) for event in ledger["events"]
                   if event["phase"] == "rebuild" and event["frame"] > 0)
    # (one count for the level, said on its menu and its play summary: either carries it)
    counted = {level: max(phases.get(phase, {}).get("late_rebuilds", 0) for phase in ("menu", "play"))
               for level, phases in ledger["levels"].items()}
    for level in sorted({level for level, _requester, _kind in late} | {level for level, count in counted.items() if count}):
        named = ", ".join(f"{count} {requester} {kind}" for (found_level, requester, kind), count in sorted(late.items())
                          if found_level == level)
        requests = max(counted.get(level, 0), sum(count for (found_level, _r, _k), count in late.items() if found_level == level))
        found.append(f"{level}: {requests} compile requests in a rebuild after frames of the level were shown"
                     + (f" ({named})" if named else ""))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+", type=Path, help="a run's stderr.log (tools/mac_run.py's --out folder)")
    parser.add_argument("--json", type=Path, help="write every log's ledger here")
    parser.add_argument("--menu", action="store_true", help="a request in the main menu fails the run too")
    parser.add_argument("--minimum-frames", type=int, default=600)
    args = parser.parse_args()
    failed, everything = False, {}
    for log in args.logs:
        ledger = parse(log.read_text(errors="replace"))
        everything[str(log)] = ledger
        found = problems(ledger, args.minimum_frames, args.menu)
        failed |= bool(found)
        for level, phases in sorted(ledger["levels"].items()):
            for phase, entry in sorted(phases.items()):
                print(f"{log}: {level} {phase}: {entry['frames']} frames, {sum(entry['requests'].values())} requests")
        for problem in found:
            print(f"{log}: FAIL {problem}")
        if not found:
            print(f"{log}: ok, no compile requests in play")
    if args.json:
        args.json.write_text(json.dumps(everything, indent=1) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
