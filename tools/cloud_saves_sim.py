#!/usr/bin/env python3
"""Simulated devices that share one iCloud, against the iCloud saves engine (port/ios/tests/cloud_saves_sim.c).

    tools/cloud_saves_sim.py                         what tools/ios_test.py runs, the same work on every machine: every
                                                     written scenario, 100 seeded schedules, 4 more with the app ended at
                                                     every operation, and the mutants a scenario catches
    tools/cloud_saves_sim.py test --long             a seeded run and a sweep of 60 s each (or --seconds N), and every
                                                     mutant: for a change to the engine or to the simulator
    tools/cloud_saves_sim.py sim run 1 1000          the simulator itself, with its own arguments (see its usage)
    tools/cloud_saves_sim.py mutants [NAME...]       copies of the engine with one rule broken each: every one must be caught
    tools/cloud_saves_sim.py sim --break NAME[,NAME] scenario all   the simulator on such a copy

A failing schedule is shrunk, printed in the player's terms and saved under build/ios/cloud-saves-sim, where
`sim replay FILE` runs it again.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/ios/cloud-saves-sim"
ENGINE = "port/runtime/cloud_saves.c"
TESTS = "port/ios/tests"
RELEASED = f"{TESTS}/released_cloud_saves"
OPTIONS = {"includes": ["port/runtime"], "sanitize": True}
FASTER = ["-O1", "-g"]

# Scenarios that fail today, with the promise each breaks. A fix takes its line out.
OPEN: dict[str, str] = {}

# Schedules the engine passes and a copy of it with one rule broken does not.
# name: (what is broken, [(text of the engine, what takes its place)...], the simulator's arguments that catch it)
RANDOM = ["run", "1", "400"]
SCENARIOS = ["scenario", "all"]
MUTANTS: dict[str, tuple[str, list[tuple[str, str]], list[str]]] = {
    "no-copy-before-cloud-wins": (
        "a conflict the cloud wins replaces this device's version without setting it aside",
        [('\t\tstatus = unit_copy_local(engine, unit, "conflict");', "\t\tstatus = CLOUD_OK;")], RANDOM),
    "no-copy-before-local-wins": (
        "a conflict this device wins replaces the cloud's version without setting it aside",
        [('\t\t\tstatus = unit_copy_cloud(engine, &cloud, "conflict");', "\t\t\tstatus = CLOUD_OK;")], RANDOM),
    "delete-ignores-local-changes": (
        "a deletion elsewhere removes the local save even when it was played since",
        [("\t\t\tif (removable && (!strcmp(unit->hash, base) || !strcmp(unit->hash, held)))", "\t\t\tif (removable)")], RANDOM),
    "delete-ignores-cloud-changes": (
        "a local deletion marks the cloud's record deleted even when another device changed it",
        [("\t\t(!strcmp(record->hash, engine->deletes[index].hash) || !strcmp(content_of(engine, record), engine->deletes[index].hash)))",
          "\t\t1)")], RANDOM),
    "download-over-local-changes": (
        "a download replaces a local save that changed since the last sync",
        [("\t\tif (base[0] && !strcmp(unit->hash, base) && !(unproven && verdict > 0))\n\t\t{\n\t\t\t/* the cloud moved on",
          "\t\tif (base[0])\n\t\t{\n\t\t\t/* the cloud moved on")], RANDOM),
    "one-copy-kept": (
        "only one set-aside copy of a unit is kept",
        [("\t\tif (newer >= CLOUD_MAX_COPIES && !copy_awaited(engine, record))", "\t\tif (newer >= 1)")], RANDOM),
    "copies-by-clock": (
        "copies are ordered by the clock of the device that made them, which may be set back",
        [('\t\t\tmeta_number(engine->records[i].meta, "copied") >= when)', "\t\t\t0)")], SCENARIOS),
    "awaited-copy-pruned": (
        "the copy of a conflict nobody answered makes room for newer copies",
        [("newer >= CLOUD_MAX_COPIES && !copy_awaited(engine, record)", "newer >= CLOUD_MAX_COPIES")], SCENARIOS),
    "swap-drops-current": (
        "\"Use the other one\" replaces the cloud's current version without setting it aside",
        [('\t\tstatus = unit_copy_cloud(engine, current, "swap");', "\t\tstatus = CLOUD_OK;")], RANDOM),
    "writes-after-game-start": (
        "a download is written even when the game has started",
        [("\t\treceiving_drop(engine, record->unit);\n\t\treturn CLOUD_RETRY;\n\t}\n\tif (saved_game)", "\t}\n\tif (saved_game)")], RANDOM),
    "upload-without-the-tag": (
        "an upload reads the record's version again first, so it replaces whatever another device saved meanwhile",
        [("\tstatus = unit_save(engine, unit, unit->name, expected_tag, NULL);",
          "\tstruct cloud_record latest;\n\tuint8_t *unused = NULL;\n\tsize_t unused_size;\n"
          "\tif (engine->store.fetch(engine->store.context, unit->name, &latest, &unused, &unused_size) == CLOUD_OK)\n"
          "\t\texpected_tag = latest.tag;\n\tfree(unused);\n"
          "\tstatus = unit_save(engine, unit, unit->name, expected_tag, NULL);")], RANDOM),
    "writers-files-uploaded": (
        "the save writer's moved-aside saved game is taken for part of the profile",
        [("\t\t\tlocal->writers_files = 1;\n\t\t\tcontinue;\n", "\t\t\tlocal->writers_files = 1;\n")], RANDOM),
    "zone-not-told-apart": (
        "a device keeps its bases when the zone was deleted and begun again",
        [("\tif (status == CLOUD_OK)\n\t\tstatus = zone_check(engine);\n", "")], SCENARIOS),
    "note-outlives-its-zone": (
        "a device whose app ended in its first download keeps the note of it when the zone was begun again",
        [("\t\t\t\telse\n\t\t\t\t{\n\t\t\t\t\t/* also with no base", "\t\t\t\telse if (engine->base_count)\n\t\t\t\t{\n\t\t\t\t\t/* also with no base")],
        SCENARIOS),
    "older-builds-let-in": (
        "a zone begun again stays open to builds that cannot tell it from the one before",
        [("engine->epoch[0] || !engine->record_count ? CLOUD_MARKED_FORMAT : CLOUD_MIN_FORMAT", "CLOUD_MIN_FORMAT")], SCENARIOS),
    "delete-takes-unknown-saves": (
        "a profile's deletion takes along a saved game this device never knew",
        [("\t\tint known = !unknown;", "\t\tint known = 1;")], SCENARIOS),
    "delete-drops-unheld-saves": (
        "a profile's deletion takes along a saved game this device only saw listed, without setting it aside",
        [("\t\t\tstatus = saved_games_keep_unheld(engine, slot);", "\t\t\tstatus = CLOUD_OK;")], SCENARIOS),
    "delete-note-unnamed": (
        "a note left by an app that ended before removing it is read again, although the state file names it",
        [("!(note[0] && !strcmp(note, engine->deletes_note)) && fgets", "fgets")], SCENARIOS),
    "delete-note-read-again": (
        "a deletion note that could not be written off is read again by the same engine, after the profile was made anew "
        "(an earlier build's note, which has no name: a named one is also known by it)",
        [("\t\tif (line[0] == '#')\n", "\t\tif (0)\n"),
         ("\twhile (engine->deletes_taken || deletes_read(engine, taken))", "\twhile (deletes_read(engine, taken))")], SCENARIOS),
    "older-delete-trusted": (
        "a saved game goes with its profile although an older build deleted it without looking",
        [("\treturn by[0] && (!strcmp(by, knew) || !strcmp(by, made));", "\treturn 1;")], SCENARIOS),
    "older-replaces-unkept": (
        "a version that an older build wrote over without being able to read it is replaced on its own device too, "
        "with no copy",
        [("(cloud.min_format < engine->zone_format && verdict >= 0)", "0")], SCENARIOS),
    "question-asked-once": (
        "a question that was closed without an answer is not asked again",
        [("\tif (engine->paused)\n\t\tquestion_ask(engine);\n", "")], SCENARIOS),
    "download-not-noted": (
        "an app that ended in a download takes the files for progress made here (and a restored copy is removed, as it "
        "once was: the copy alone would save the version sent over)",
        [("\treceiving_settle(engine, unit->name, unit->local ? unit->hash : \"\");\n", ""),
         ("\t\t\tsent = unit_upload(engine, &unit, tag);\n", "\t\t\tsent = unit_upload(engine, &unit, tag);\n"
          "\t\t\tif (sent == CLOUD_OK)\n\t\t\t\tengine->store.remove(engine->store.context, chosen.name);\n")], SCENARIOS),
}


def broken(names: list[str]) -> str:
    """The engine's text with the named rules broken."""
    text = (ROOT / ENGINE).read_text()
    for name in names:
        for old, new in MUTANTS[name][1]:
            if text.count(old) != 1:
                raise SystemExit(f"cloud_saves_sim.py: the mutant {name} no longer fits {ENGINE}: {old.strip()[:80]!r}")
            text = text.replace(old, new)
    return text


def build(names: list[str] | tuple = ()) -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    shim = [*FASTER, "-include", f"{TESTS}/cloud_saves_sim_shim.h"]
    released, stem = BUILD / "released.o", "-".join(names) or "engine"
    engine, program, source = BUILD / f"{stem}.o", BUILD / f"sim-{stem}", ENGINE
    if names:
        source = BUILD / f"{stem}.c"
        source.write_text(broken(list(names)))
    if not names or not released.exists():
        cc.build([f"{RELEASED}/cloud_saves.c"], output=released, product="object", quiet=True,
                 options=[*shim, "-include", f"{RELEASED}/names.h"], **OPTIONS)
    cc.build([source], output=engine, product="object", options=shim, **OPTIONS,
             **({"quiet": True} if names else {"extra_warnings": True}))
    cc.build([f"{TESTS}/cloud_saves_sim.c", "port/runtime/save_writer.c", engine, released], output=program,
             options=FASTER, extra_warnings=True, libs=["z"], **OPTIONS)
    return program


def simulate(program: Path, arguments: list[str], quiet=False) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as folder:
        return subprocess.run([program, *arguments, "--tmp", folder, "--out", BUILD], cwd=ROOT, text=True,
                              stdout=subprocess.PIPE if quiet else None, stderr=subprocess.STDOUT if quiet else None)


def mutants(names: list[str]) -> int:
    missed = 0
    for name in names or MUTANTS:
        result = simulate(build([name]), MUTANTS[name][2], quiet=True)
        found = [line for line in result.stdout.splitlines() if line.startswith("=>") and "every promise held" not in line]
        caught = result.returncode == 1 and found
        missed += not caught
        print(f"mutant {name}: {found[0][3:140] if caught else 'NOT CAUGHT (exit %d)' % result.returncode}", flush=True)
    return missed


def test(seconds: int) -> int:
    """The default run (seconds 0: fixed counts, small enough for a slow hosted Mac) or the long one."""
    program, failures = build(), 0
    result = simulate(program, ["scenario", "all"], quiet=True)
    for line in result.stdout.splitlines():
        if line.startswith("=> "):
            name, _, said = line[3:].partition(": ")
            wrong = not said.startswith(OPEN[name] + ":") if name in OPEN else said != "every promise held"
            failures += wrong
            print(f"scenario {name}: {said[:160]}{' (known)' if name in OPEN and not wrong else ''}{' <- WRONG' if wrong else ''}")
    if result.returncode not in (0, 1) or "=> " not in result.stdout:
        print(result.stdout)
        failures += 1
    allow = ["--allow", ",".join(sorted(set(OPEN.values())))] if OPEN else []
    for command, count in (("run", "100"), ("sweep", "4")):
        amount = ["100000", "--seconds", str(seconds)] if seconds else [count]
        failures += simulate(program, [command, "1", *amount, *allow]).returncode != 0
    if OPEN:
        print("mutants: not run, since the engine itself does not pass their schedules yet")
    else:
        for name in MUTANTS:
            broken([name])  # each still fits the engine, those the long run alone tries too
        failures += mutants([name for name in MUTANTS if seconds or MUTANTS[name][2] == SCENARIOS])
    print(f"cloud_saves_sim.py: {'ok' if not failures else f'{failures} failures'}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    one = commands.add_parser("test", help="the scenarios, a seeded run, a kill sweep and mutants (the default)")
    one.add_argument("--long", action="store_const", const=60, default=0, dest="seconds", help="60 s of each, and every mutant")
    one.add_argument("--seconds", type=int, help="the long run, with N s for the seeded run and again for the sweep", metavar="N")
    commands.add_parser("mutants", help="every mutant must be caught").add_argument("names", nargs="*", metavar="NAME")
    sim = commands.add_parser("sim", help="the simulator with its own arguments")
    sim.add_argument("--break", dest="names", default="", metavar="NAME[,NAME]", help="rules to break first")
    sim.add_argument("arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if options.command == "mutants":
        return 1 if mutants(options.names) else 0
    if options.command == "sim":
        return simulate(build([name for name in options.names.split(",") if name]), options.arguments).returncode
    return 1 if test(getattr(options, "seconds", 0)) else 0


if __name__ == "__main__":
    sys.exit(main())
