#!/usr/bin/env python3
"""Check that the simulation is a function of its inputs: the same recorded play gives the same game every time.

A game tick must not depend on what a local held before it was written, on where code and data lie, or on anything
else a build or a run changes by accident. The game writes a hash of each part ("system") of the simulation at the
end of every tick (debug.sim_digest, port/linux/game/sim_digest.c); this makes pairs of runs of one recorded take and
compares them tick by tick:

    repeat   the plain guest twice                                       what differs from run to run
    fill     stack locals cleared, against filled with a pattern         a read of a local nothing wrote
    layout   the plain guest against --guest-layout-pad's                a result that depends on addresses

    python3 tools/sim_determinism_check.py build --pairs repeat,fill,layout     # the guests the pairs need
    python3 tools/sim_determinism_check.py run --pairs repeat,fill,layout --out DIR
    python3 tools/sim_determinism_check.py compare A/sim-digest.txt B/sim-digest.txt

`run` replays each --case (a tools/route_checks/*.checks file: its recording, map, difficulty and length) on the
native Mac runner with debug.fixed_timestep, after one throwaway run per guest and case, since a first run fills
caches. It prints "identical" or the first tick and systems that differ. The builds of a pair are checked to be what
the pair says: each digest names its guest's build, and the layout pair's two images must have functions at other
addresses and frames of other sizes, or an agreement would prove nothing. A guest that halts is a finding (a pattern
that reached an assertion), reported with the log's last lines.

Exits 0 when every pair is identical, 1 when one differs or a guest halted, 2 when a run could not be made or a
result means nothing. It needs game data and a Mac that may run the app; the comparison alone needs neither.
"""
import argparse
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import ios_embed_guest  # noqa: E402
import mac_run  # noqa: E402
import route_check  # noqa: E402

DIGEST = "sim-digest.txt"
IDENTICAL, DIFFERENT, FAILED = 0, 1, 2
# two runs may end a moment apart; more than a second is a run that stopped early
END_SLACK_TICKS = 30
MINIMUM_TICKS = 300

# guest -> (tools/ios_build.py's options, what the guest says of itself)
GUESTS = {
    "plain": ([], "auto-init=off layout-pad=off"),
    "zero": (["--guest-auto-init", "zero"], "auto-init=zero layout-pad=off"),
    "pattern": (["--guest-auto-init", "pattern"], "auto-init=pattern layout-pad=off"),
    "padded": (["--guest-layout-pad"], "auto-init=off layout-pad=on"),
}
PAIRS = {"repeat": ("plain", "plain"), "fill": ("zero", "pattern"), "layout": ("plain", "padded")}


class DigestError(ValueError):
    """a digest file that cannot be compared"""


@dataclass
class Digest:
    build: str
    # (game time, whether a recording was playing, the systems' names, their hashes) for each tick, in order
    ticks: list = field(default_factory=list)


def parse_digest(text):
    lines = text.splitlines()
    if not lines or not lines[0].startswith("sim-digest 1 halo-guest-build "):
        raise DigestError("not a sim-digest.txt of format 1")
    if not text.endswith("\n"):
        lines.pop()  # the line being written when the game was ended
    digest, systems = Digest(lines[0].split("halo-guest-build ", 1)[1]), None
    for number, line in enumerate(lines[1:], 2):
        words = line.split()
        if words and words[0] == "systems":
            systems = tuple(words[1:])
        elif words and words[0] in ("play", "replay") and systems and len(words) == 2 + len(systems):
            digest.ticks.append((int(words[1]), words[0] == "replay", systems, tuple(words[2:])))
        else:
            raise DigestError(f"line {number} is not a tick of the systems named before it")
    # what happens before a recording starts (a menu, a loading screen) follows the run's own time
    if any(replayed for _, replayed, _, _ in digest.ticks):
        digest.ticks = [tick for tick in digest.ticks if tick[1]]
    return digest


def compare(a, b, minimum=MINIMUM_TICKS):
    """(IDENTICAL, DIFFERENT or FAILED, what to say) for two digests"""
    for index, (left, right) in enumerate(zip(a.ticks, b.ticks)):
        if left[2] != right[2]:
            return FAILED, f"the two games do not have the same systems at tick {left[0]}: not one source"
        if left[0] != right[0]:
            return DIFFERENT, f"the game time parts after {index} ticks: tick {left[0]} against {right[0]}"
        differing = [name for name, x, y in zip(left[2], left[3], right[3]) if x != y]
        if differing:
            return DIFFERENT, (f"first difference at tick {left[0]} (after {index} identical ticks): "
                               + ", ".join(differing))
    shared = min(len(a.ticks), len(b.ticks))
    if abs(len(a.ticks) - len(b.ticks)) > END_SLACK_TICKS:
        return DIFFERENT, (f"identical for {shared} ticks, then one run stopped: {len(a.ticks)} ticks against "
                           f"{len(b.ticks)}")
    if shared < minimum:
        return FAILED, f"only {shared} ticks to compare; {minimum} are needed for an answer"
    return IDENTICAL, f"identical: {shared} ticks of {len(a.ticks[0][2])} systems"


# ---------- whether two guests are laid out differently

def frame_size(code):
    """the stack a function's first instructions take, in bytes: the pushes and subtractions from sp of an AArch64
    prologue"""
    size = 0
    for (word,) in struct.iter_unpack("<I", code):
        if word & 0xFF8003FF == 0xD10003FF:             # sub sp, sp, #n{, lsl #12}
            size += (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
        elif word & 0xFFC003E0 == 0xA98003E0:           # stp x, x, [sp, #-n]!
            size += (0x80 - (word >> 15 & 0x7F)) * 8
        elif word & 0xFFE00FE0 == 0xF8000FE0:           # str x, [sp, #-n]!
            size += 0x200 - (word >> 12 & 0x1FF)
    return size


def layout(elf):
    """name -> (address, frame size) for the functions of a guest image; a name used twice is left out"""
    data = Path(elf).read_bytes()
    start, end = ios_embed_guest.executable_range(data)
    sections = [s for s in ios_embed_guest.sections(data) if s[2] & 4 and s[5]]
    symbols = ios_embed_guest.code_symbols(data, start, end)
    found, twice = {}, set()
    for (address, name), following in zip(symbols, [address for address, _ in symbols[1:]] + [end]):
        section = next(s for s in sections if s[3] <= address < s[3] + s[5])
        offset = section[4] + address - section[3]
        length = min(16, (following - address) // 4) * 4    # (a prologue is over by then)
        if name in found:
            twice.add(name)
        found[name] = (address, frame_size(data[offset:offset + length]))
    return {name: value for name, value in found.items() if name not in twice}


def layout_problem(a, b):
    """why two images' agreement would say nothing about layout, or None; and what differs"""
    shared = a.keys() & b.keys()
    moved = sum(a[name][0] != b[name][0] for name in shared)
    reframed = sum(a[name][1] != b[name][1] for name in shared)
    said = f"{len(shared)} functions in both guests, {moved} at another address, {reframed} with another frame size"
    return (said if not moved or not reframed else None), said


# ---------- builds and runs

def app_folder(guest):
    """where a guest's app is kept: beside the one tools/ios_build.py makes, which a host may be set to allow"""
    return mac_run.native_app_default().parent / "determinism" / guest


def guests_of(pairs):
    return list(dict.fromkeys(guest for pair in pairs for guest in PAIRS[pair]))


def build(guests):
    for guest in guests:
        folder = app_folder(guest)
        command = [sys.executable, str(ROOT / "tools/ios_build.py"), "--mac", *GUESTS[guest][0]]
        print("+ " + " ".join(command), flush=True)
        if subprocess.run(command, cwd=ROOT).returncode:
            print(f"sim_determinism_check: the {guest} guest did not build")
            return FAILED
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        shutil.copytree(mac_run.native_app_default(), folder / "VISR.app", symlinks=True)
        shutil.copy2(ROOT / "build/ios/halo_guest.elf", folder / "halo_guest.elf")
        said = ios_embed_guest.build_description((folder / "halo_guest.elf").read_bytes())
        if said != GUESTS[guest][1]:
            print(f"sim_determinism_check: the {guest} guest says it is {said}, not {GUESTS[guest][1]}")
            return FAILED
    return 0


def run_command(app, case, out, maps=None):
    """one replay of a case (a route_check.RouteCheck) with the digest on"""
    settings = ["debug.sim_digest=true", "debug.fixed_timestep=true", "display.direct_camera=false",
                f"debug.input_replay_route={route_check.ROUTE_TICKS}", f'debug.input_replay="{case.recording.resolve()}"']
    return [sys.executable, str(ROOT / "tools/mac_run.py"), "run", "--runner", "native", "--app", str(app),
            "--out", str(out), "--init", f"game_difficulty_set {case.difficulty}", "--init", f"map_name {case.map}",
            "--exit-after", f"{case.exit_after:g}", *(["--maps", str(maps)] if maps else []),
            *(word for setting in settings for word in ("--set", setting))]


def replay(app, case, out, maps=None):
    """(the run's digest or None, why the run is no good or None, whether the game itself stopped)"""
    (out / DIGEST).unlink(missing_ok=True)
    command = run_command(app, case, out, maps)
    print("+ " + " ".join(command), flush=True)
    status = subprocess.run(command, cwd=ROOT).returncode
    path = out / DIGEST
    if not path.is_file():
        return None, f"no {DIGEST} (mac_run.py exit {status}); see {out}", False
    try:
        digest = parse_digest(path.read_text(errors="replace"))
    except DigestError as error:
        return None, f"{path}: {error}", False
    if status:
        log = out / "stderr.log"
        last = log.read_text(errors="replace").splitlines()[-12:] if log.is_file() else []
        at = f"tick {digest.ticks[-1][0]}" if digest.ticks else "no tick"
        return digest, "\n    ".join([f"the game ended with exit {status} after {at}; see {out}", *last]), True
    return digest, None, False


def check_pair(pair, case_name, runs):
    """a pair's status and what to say, from its two runs (replay's results)"""
    status, said = IDENTICAL, []
    for guest, (digest, problem, stopped) in zip(PAIRS[pair], runs):
        if digest is not None and digest.build != GUESTS[guest][1]:
            return FAILED, f"{case_name}: the {guest} guest says it is {digest.build}, not {GUESTS[guest][1]}"
        if problem:
            # (a guest that stopped is a finding; a run that could not be made is not)
            status = max(status, DIFFERENT if stopped else FAILED)
            said.append(f"the {guest} guest: {problem}")
    if all(digest is not None for digest, _, _ in runs):
        compared, text = compare(runs[0][0], runs[1][0])
        status = max(status, compared) if not said else status
        said.append(text)
    return status, f"{case_name}: " + "\n  ".join(said)


def run(pairs, cases, out, maps=None):
    guests = guests_of(pairs)
    apps = {guest: app_folder(guest) / "VISR.app" for guest in guests}
    for guest, app in apps.items():
        if not (app / "Contents/Info.plist").is_file():
            print(f"sim_determinism_check: no {guest} guest at {app}; make it with the build command")
            return FAILED
    verdicts = {}
    if "layout" in pairs:
        problem, said = layout_problem(*(layout(app_folder(guest) / "halo_guest.elf") for guest in PAIRS["layout"]))
        print(f"sim_determinism_check: layout: {said}", flush=True)
        if problem:
            print("sim_determinism_check: the padded guest is not laid out differently, so the pair would say nothing")
            return FAILED
    for name, path in cases.items():
        case = route_check.parse_checks(path.read_text())
        first = {}
        for guest in guests:
            replay(apps[guest], case, out / name / f"{guest}-warm-up", maps)
            first[guest] = replay(apps[guest], case, out / name / guest, maps)
        for pair in pairs:
            a, b = PAIRS[pair]
            second = replay(apps[b], case, out / name / f"{b}-again", maps) if a == b else first[b]
            verdicts[pair, name] = check_pair(pair, name, (first[a], second))
    for (pair, _), (status, said) in verdicts.items():
        print(f"sim_determinism_check: {pair}: {('ok', 'DIFFERENT', 'NO ANSWER')[status]}: {said}")
    if any(pair == "repeat" and status for (pair, _), (status, _) in verdicts.items()):
        print("sim_determinism_check: the same guest did not repeat itself, so the other pairs may differ for that reason")
    return max(status for status, _ in verdicts.values())


def pair_list(text):
    pairs = text.split(",")
    unknown = [pair for pair in pairs if pair not in PAIRS]
    if unknown:
        raise argparse.ArgumentTypeError(f"no pair {', '.join(unknown)}; there are {', '.join(PAIRS)}")
    return list(dict.fromkeys(pairs))


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    compare_parser = commands.add_parser("compare", help="compare two digests already made")
    compare_parser.add_argument("a", type=Path)
    compare_parser.add_argument("b", type=Path)
    build_parser = commands.add_parser("build", help="build the guests the pairs need, one after another")
    run_parser = commands.add_parser("run", help="make the pairs' runs and compare them")
    for each in (build_parser, run_parser):
        each.add_argument("--pairs", type=pair_list, default=list(PAIRS), help="repeat, fill, layout (default: all)")
    run_parser.add_argument("--out", type=Path, required=True, help="folder for each run's results")
    run_parser.add_argument("--case", type=Path, action="append",
                            help="a .checks file (repeatable; default: every one in tools/route_checks)")
    run_parser.add_argument("--maps", type=Path, help="a folder of extracted maps, for a new data folder")
    args = parser.parse_args(arguments)
    if args.command == "compare":
        try:
            a, b = (parse_digest(path.read_text(errors="replace")) for path in (args.a, args.b))
        except (OSError, DigestError) as error:
            print(f"sim_determinism_check: {error}")
            return FAILED
        print(f"A: {a.build}\nB: {b.build}")
        status, said = compare(a, b)
        print(said)
        return status
    if args.command == "build":
        return build(guests_of(args.pairs))
    paths = args.case or sorted((ROOT / "tools/route_checks").glob("*.checks"))
    return run(args.pairs, {path.stem: path for path in paths}, args.out, args.maps)


if __name__ == "__main__":
    sys.exit(main())
