#!/usr/bin/env python3
"""Count the requests made of Metal's compiler during play, scene by scene, graphics mode by graphics mode.

Each case is one launch of the game on a runner (tools/mac_run.py): a scene (a level and a recorded route
through it, or the main menu), a graphics mode (display.graphics) and a variant (settings that change which
pipelines a frame needs: stereo, anti-aliasing, traced shadows, ...). The launch starts cold: the runner keeps
no pipeline archive, and each case records its own missed shaders in a new folder, so nothing an earlier run
compiled is warmed. tools/compile_ledger.py then reads the run's compile ledger.

    python3 tools/compile_proof.py --out FOLDER [--runner appkit] [--maps DIR] [--scenes "a10 b30 c40"]
        [--modes "hardcore classic enhanced"] [--variants "base stereo ..."] [--gate]

FOLDER gets a folder for each case (the run's logs and its recorded shader lists, which
tools/shader_lists.py merge takes), proof.json and proof.md. With --gate the exit status is 1 when any case
has a request in play or never reached play: the target is none, in every mode.

The classes a platform adds (the Vision Pro's stereo HUD layer, a phone GPU's formats) need that platform's
runner: --simulator UDID runs the same cases in a simulator.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import compile_ledger  # noqa: E402
import host_log  # noqa: E402

RECORDINGS = ROOT / "port/benchmark/recordings"
# name: (level, difficulty, recording or None, seconds of game time)
SCENES = {
    "menu": (None, None, None, 40),
    "a10": ("a10", "hard", "a10-bench", 110),
    "b30": ("b30", "hard", "b30-beach", 90),
    "c40": ("c40", "easy", "c40-bench", 70),
    # (no recorded route: the level's opening, with no input. Maps whose lists no proof run has added to, so what a
    # shared list covers shows in them)
    "a30-idle": ("a30", "hard", None, 40),
    "c10-idle": ("c10", "hard", None, 40),
}
MODES = ("hardcore", "classic", "enhanced")
# the variants a recording of the shared lists runs every mode in: mono and stereo (--shared)
SHARED_VARIANTS = ("base", "stereo")
MONO, STEREO, BOTH = ("mono",), ("stereo",), ("mono", "stereo")
# a variant: its settings, the modes it applies to (None for all), what its frames are drawn in (without stereo, in
# stereo, or both in one run: what a recording of the shared lists counts the case as, tools/shader_lists.py
# merge-shared, said here and not guessed from a setting's name), and whether the run only shows what it claims when
# VR is open before the launch's map has its shader list (read from the log: see ordering_problem)
class Variant(NamedTuple):
    settings: list
    modes: Optional[tuple]
    draws: tuple
    vr_before_map: bool = False


VARIANTS = {k: Variant(*v) for k, v in {
    "base": ([], None, MONO),
    "stereo": (['display.stereo="side_by_side"'], None, STEREO),
    # (Apple Vision Pro, or its simulator: the head-tracked view, whose HUD is a layer of its own)
    "head": (['display.stereo="head"', "display.immersive=true"], None, STEREO),
    # (the same, entered while the game runs: debug.test_theater_reopen enters, leaves and enters again every 900
    # polls, so the space opens in play and again after the first opening's pipelines exist)
    "head-late": (['display.stereo="head"', "display.immersive=false", "debug.test_theater_reopen=true"], None, STEREO),
    # (the headset as it ships: display.stereo off, the game in the window, and the player enters VR while it runs,
    # which turns the mode to head-tracked stereo in play; leaves, and enters again)
    "head-entered": (["display.immersive=false", "debug.test_theater_reopen=true"], None, BOTH),
    # (the other direction: VR is entered at the first poll, to have the launch's map warmed in VR with display.stereo
    # off, and the next switch leaves VR. The space opens after the map's list is written, so today's run does NOT
    # show that: vr_before_map makes the proof say NOT MEASURED until the map's load is held for the space)
    "head-left": (["display.immersive=false", "debug.test_theater_reopen=true", "debug.test_theater_first=1"], None, BOTH,
                  True),
    "fxaa": (['display.anti_aliasing="fxaa"'], ("classic", "enhanced"), MONO),
    "smaa": (['display.anti_aliasing="smaa"'], ("classic", "enhanced"), MONO),
    "precision16": (["display.scene_precision=16"], ("classic", "enhanced"), MONO),
    "dynamic": (["display.dynamic_resolution=true", "display.render_height=1080"], ("classic", "enhanced"), MONO),
    "metalfx": (['display.upscaler="metalfx"', "display.render_height=720"], ("classic", "enhanced"), MONO),
    "traced": (["display.traced_shadows=true", "display.traced_lights=2"], ("enhanced",), MONO),
    "crt": (["display.crt_effect=true"], ("hardcore",), MONO),
}.items()}


def cases(scenes, modes, variants):
    for scene in scenes:
        for mode in modes:
            for variant in variants:
                only = VARIANTS[variant].modes
                if only is None or mode in only:
                    yield scene, mode, variant


def command(case, out, args):
    scene, mode, variant = case
    level, difficulty, recording, seconds = SCENES[scene]
    run = [sys.executable, str(ROOT / "tools/mac_run.py"), "run", "--out", str(out), "--exit-after", str(seconds),
           "--time-limit", str(seconds * args.slowdown + 420), "--record-shader-lists",
           "--set", 'display.renderer="metal"', "--set", f'display.graphics="{mode}"',
           "--set", "debug.fixed_timestep=true"]
    if args.simulator:
        run += ["--simulator", args.simulator]
    else:
        run += ["--runner", args.runner]
    if args.app:
        run += ["--app", str(args.app)]
    if args.bundle_id:
        run += ["--bundle-id", args.bundle_id]
    if args.maps:
        run += ["--maps", str(args.maps)]
    for setting in VARIANTS[variant].settings + args.set:
        run += ["--set", setting]
    if level:
        run += ["--init", f"game_difficulty_set {difficulty}", "--init", f"map_name {level}"]
        if recording:
            run += ["--set", f'debug.input_replay="{(RECORDINGS / (recording + ".input")).resolve()}"',
                    "--set", "display.direct_camera=false"]
    return run


def ordering_problem(variant, log_text):
    """for a variant that needs VR open before the map's list is written: why the log does not show it, else None"""
    if not VARIANTS[variant].vr_before_map:
        return None
    lines = host_log.unmarked(log_text).splitlines()
    entered = next((n for n, line in enumerate(lines) if "stereo: entered VR" in line), None)
    listed = next((n for n, line in enumerate(lines) if "shader list " in line and "shader list shared" not in line), None)
    if entered is None or listed is None or entered > listed:
        return ("NOT MEASURED: the map's shader list is written before \"stereo: entered VR\" "
                f"(log lines {listed} and {entered}), so the map was not warmed in VR")
    return None


def row(name, ledger, found):
    play = {"frames": 0, "requests": 0}
    menu = {"frames": 0, "requests": 0}
    for phases in ledger["levels"].values():
        for phase, total in (("play", play), ("menu", menu)):
            total["frames"] += phases.get(phase, {}).get("frames", 0)
            total["requests"] += sum(phases.get(phase, {}).get("requests", {}).values())
    load = sum(entry[kind]["requests"] for entry in ledger["table"] if entry["phase"] == "load"
               for kind in compile_ledger.KINDS)
    return {"case": name, "play_frames": play["frames"], "play_requests": play["requests"],
            "menu_frames": menu["frames"], "menu_requests": menu["requests"], "load_requests": load,
            "play_classes": {f"{requester} {kind}": count for (requester, kind), count in
                             sorted(compile_ledger.classes(ledger, "play").items())},
            "menu_classes": {f"{requester} {kind}": count for (requester, kind), count in
                             sorted(compile_ledger.classes(ledger, "menu").items())},
            "missed_list_lines": len(ledger["made"]), "problems": found}


def markdown(rows):
    lines = ["| Case | Play frames | Requests in play | Classes in play | Menu requests | Load requests | Result |",
             "|---|---:|---:|---|---:|---:|---|"]
    for entry in rows:
        named = ", ".join(f"{count} {name}" for name, count in entry["play_classes"].items()) or "none"
        lines.append(f"| {entry['case']} | {entry['play_frames']} | {entry['play_requests']} | {named} | "
                     f"{entry['menu_requests']} | {entry['load_requests']} | "
                     f"{'ok' if not entry['problems'] else 'FAIL: ' + '; '.join(entry['problems'])} |")
    totals = {}
    for entry in rows:
        for name, count in entry["play_classes"].items():
            totals[name] = totals.get(name, 0) + count
    lines += ["", "Requests in play by class, all cases: " +
              (", ".join(f"{count} {name}" for name, count in sorted(totals.items(), key=lambda item: -item[1])) or "none")]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runner", default="appkit", choices=("appkit", "catalyst"))
    parser.add_argument("--simulator", metavar="UDID", help="run in this simulator instead of a Mac runner")
    parser.add_argument("--app", type=Path, help="the app to run (default: the runner's own build)")
    parser.add_argument("--bundle-id")
    parser.add_argument("--maps", type=Path, help="a folder of extracted maps, for a new data folder")
    parser.add_argument("--scenes", default="a10 b30 c40")
    parser.add_argument("--modes", default=" ".join(MODES))
    parser.add_argument("--variants", default="base")
    parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE",
                        help="a setting for every case (repeatable)")
    parser.add_argument("--slowdown", type=float, default=3.0,
                        help="how many seconds a second of game time may take (a simulator needs more)")
    parser.add_argument("--shared", action="store_true",
                        help="the recording set for the shared lists: the scenes in every graphics mode, in mono and "
                             "in stereo (tools/shader_lists.py merge-shared takes the folder and refuses less)")
    parser.add_argument("--menu", action="store_true", help="a request in the main menu fails a case too")
    parser.add_argument("--gate", action="store_true", help="exit 1 when a case has a request in play")
    parser.add_argument("--keep", action="store_true", help="keep each run's whole folder (default: its logs and lists)")
    args = parser.parse_args()
    # (commas too: a job argument with a space in it is split again on a remote host)
    scenes, modes, variants = (text.replace(",", " ").split() for text in (args.scenes, args.modes, args.variants))
    if args.shared:
        # (what a launch draws before any map differs by mode and by stereo: every mode, each way. A simulator of
        # the headset adds its head-tracked view, the launch into the space)
        modes = list(MODES)
        variants = [*SHARED_VARIANTS, *(["head", "head-entered"] if args.simulator else [])]
    for names, known, what in ((scenes, SCENES, "scene"), (modes, MODES, "mode"), (variants, VARIANTS, "variant")):
        unknown = [name for name in names if name not in known]
        if unknown:
            parser.error(f"no {what} {', '.join(unknown)} ({what}s: {', '.join(known)})")
    args.out.mkdir(parents=True, exist_ok=True)
    rows, ledgers = [], {}
    for case in cases(scenes, modes, variants):
        name = "-".join(case)
        out = args.out / name
        shutil.rmtree(out, ignore_errors=True)
        run = command(case, out, args)
        print("+", " ".join(run), flush=True)
        status = subprocess.run(run, cwd=ROOT).returncode
        log = out / "stderr.log"
        ledger = compile_ledger.parse(log.read_text(errors="replace") if log.is_file() else "")
        found = compile_ledger.problems(ledger, menu=args.menu or case[0] == "menu")
        if case[0] == "menu":
            # (the menu's case has no play to reach)
            found = [problem for problem in found if "proves nothing" not in problem]
            if sum(phases.get("menu", {}).get("frames", 0) for phases in ledger["levels"].values()) < 600:
                found.append("fewer than 600 frames of the menu logged: the run proves nothing")
        ordering = ordering_problem(case[2], log.read_text(errors="replace") if log.is_file() else "")
        if ordering:
            found.append(ordering)
        if status:
            found.append(f"mac_run.py exit {status}")
        rows.append(row(name, ledger, found))
        ledgers[name] = ledger
        print(f"compile proof: {name}: {rows[-1]['play_frames']} play frames, {rows[-1]['play_requests']} requests in "
              f"play, {'ok' if not found else 'FAIL: ' + '; '.join(found)}", flush=True)
        if not args.keep and out.is_dir():
            # (a run's folder holds the data folder's copies: only its logs and recorded lists are evidence)
            for path in out.iterdir():
                if path.name not in ("stderr.log", "ios-runtime.log", "config.toml", "runner", "runner.txt"):
                    shutil.rmtree(path) if path.is_dir() else path.unlink()
            for path in (out / "runner").iterdir() if (out / "runner").is_dir() else []:
                if path.name != "shader-lists":
                    shutil.rmtree(path) if path.is_dir() else path.unlink()
        (args.out / "proof.json").write_text(json.dumps({"rows": rows, "ledgers": ledgers}, indent=1) + "\n")
        (args.out / "proof.md").write_text(markdown(rows))
    print(markdown(rows))
    failed = [entry["case"] for entry in rows if entry["problems"]]
    print(f"compile proof: {len(rows) - len(failed)} of {len(rows)} cases have no compile requests in play")
    return 1 if args.gate and failed else 0


if __name__ == "__main__":
    sys.exit(main())
