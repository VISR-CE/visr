#!/usr/bin/env python3
"""Play the game for a few minutes in many ways, with nothing drawn, and say what halted.

The unit tests compile pieces of the game against stubs; none of them runs it. This does: each scenario is one
launch of a development build on a Mac (tools/mac_run.py, whose builds stop on a failed assertion), with
debug.null_renderer, a scripted player (debug.test_input) and the script console (debug.telnet_console), for at
most a few minutes:

- campaign-LEVEL: the first two minutes of every campaign level, the scripted player fighting;
- enemies2x-LEVEL: the same with every squad twice as large (debug.enemy_multiplier);
- checkpoint-LEVEL: a checkpoint in the middle and a revert to it later, which must turn the game's clock back;
- coop-split-LEVEL: two players on one machine in a hosted co-op game (debug.network_test, "coop");
- mp16-MAP: a hosted match with four players on the host and twelve stand-in machines
  (tools/system_link_bots.py). Each stand-in needs a loopback address of its own (127.0.0.2 and up); with fewer
  configured the match runs smaller and its line says so (--strict fails it instead).

    python3 tools/soak.py --out soak-out                      # every scenario
    python3 tools/soak.py --out soak-out --set trial          # six of them
    python3 tools/soak.py --out soak-out --only campaign-b30 --only mp16-bloodgulch
    python3 tools/soak.py --list

One line per scenario, PASS or FAIL. A failure names the game's own message (the failed assertion, when there
is one) and prints the crashed thread's frames, the game's own code named (tools/guest_symbolicate.py); the
logs stay in OUT/NAME. Exit status 1 when any scenario failed.

It needs the game's maps (mac_run.py's --maps, or a seeded runner data folder), so it runs on a developer's Mac
or a job host, never in a hosted check.
"""

import argparse
import dataclasses
import ipaddress
import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "perf_compare"))
import consolewin  # noqa: E402
import guest_symbolicate  # noqa: E402
import mac_run  # noqa: E402

TICKS = consolewin.TICKS_PER_SECOND
CAMPAIGN = ("a10", "a30", "a50", "b30", "b40", "c10", "c20", "c40", "d20", "d40")
DOUBLED = ("a30", "b30", "d40")
MATCH_MAPS = ("bloodgulch", "sidewinder", "hangemhigh")
MATCH_PLAYERS = 16
HOST_PLAYERS = 4          # the most one machine has (split screen)
FIRST_STAND_IN = "127.0.0.2"
TRIAL = ("campaign-a10", "campaign-d40", "enemies2x-b30", "checkpoint-b30", "coop-split-a30", "mp16-bloodgulch")
SKIP_CINEMATIC = "visr_cinematic skip"
SAVE, REVERT = "game_save_totally_unsafe", "game_revert"
FRAMES_SHOWN = 16
# the game's own words for a stop: a failed assertion or halt (host_crash.c), a crash line
HALTS = (re.compile(r"EXCEPTION halt in .*"), re.compile(r"the game halted.*"), re.compile(r"\bCRASH\b.*"))


@dataclasses.dataclass(frozen=True)
class Step:
    """a console line sent once the game's clock reaches tick; `reverts` expects the clock to go back after it"""
    tick: int
    line: str
    reverts: bool = False


@dataclasses.dataclass(frozen=True)
class Scenario:
    name: str
    what: str
    settings: tuple = ()        # (key, value in TOML syntax)
    init: tuple = ()            # init.txt's console commands
    steps: tuple = ()
    seconds: int = 150          # debug.exit_after: of game time when the clock is fixed, else of real time
    stand_ins: int = 0          # tools/system_link_bots.py machines wanted
    log_needs: tuple = ()       # regular expressions ios-runtime.log must match

    @property
    def least_ticks(self):
        """the clock a run must have reached to count as having played"""
        return self.seconds * TICKS // 3


def text(value):
    return json.dumps(value)   # a TOML basic string: backslashes and quotes escaped


def bot(seed):
    return ("debug.test_input", text(f"bot:{seed}"))


# one tick a frame as fast as the Mac goes: two minutes of play take seconds
FAST = (("debug.fixed_timestep", "true"),)
# the same frames at the game's own speed, for scenarios that watch the clock or talk to other programs
PACED = (("debug.fixed_timestep", "true"), ("debug.fixed_timestep_paced", "true"))
SKIPS = (Step(60, SKIP_CINEMATIC), Step(300, SKIP_CINEMATIC))


def campaign(level, seed):
    return Scenario(f"campaign-{level}", f"{level}: the first two minutes, a scripted player fighting",
                    settings=FAST + (bot(seed),), init=(f"map_name {level}",), steps=SKIPS)


def doubled(level, seed):
    return Scenario(f"enemies2x-{level}", f"{level} with every squad twice as large",
                    settings=FAST + (bot(seed), ("debug.enemy_multiplier", "2.0")), init=(f"map_name {level}",),
                    steps=SKIPS)


def checkpoint(level, seed):
    return Scenario(f"checkpoint-{level}", f"{level}: a checkpoint at 40 s, a revert to it at 70 s",
                    settings=PACED + (bot(seed),), init=(f"map_name {level}",), seconds=110,
                    steps=(Step(60, SKIP_CINEMATIC), Step(40 * TICKS, SAVE), Step(70 * TICKS, REVERT, reverts=True)),
                    log_needs=(r"saved game: ",))


def coop_split(level, seed):
    return Scenario(f"coop-split-{level}", f"{level}: hosted co-op, two players on one machine",
                    settings=(bot(seed), ("debug.network_test", text(f"host:levels\\{level}\\{level}:coop")),
                              ("debug.network_test_players", "2"), ("debug.network_test_start", "10.0")),
                    seconds=160, log_needs=(r"network test: game 1, co-op", r"network test: starting the game"))


def match(map_name, seed):
    return Scenario(f"mp16-{map_name}", f"{map_name}: a {MATCH_PLAYERS}-player slayer match",
                    settings=(bot(seed), ("debug.network_test", text(f"host:{map_name}")),
                              ("debug.network_test_players", str(HOST_PLAYERS)),
                              ("debug.network_test_start", "25.0"), ("debug.network_test_shoot", "5.0")),
                    seconds=170, stand_ins=MATCH_PLAYERS - HOST_PLAYERS,
                    log_needs=(r"network test: starting the game",))


def scenarios():
    """every scenario, in the order they run; seeds are fixed so a failure can be run again"""
    found = [campaign(level, 101 + index) for index, level in enumerate(CAMPAIGN)]
    found += [doubled(level, 201 + index) for index, level in enumerate(DOUBLED)]
    found += [checkpoint("b30", 301), checkpoint("c40", 302), coop_split("a30", 401), coop_split("b40", 402)]
    found += [match(map_name, 501 + index) for index, map_name in enumerate(MATCH_MAPS)]
    return found


def chosen(everything, only=(), named_set="all"):
    """the scenarios --only or --set names, in running order; raises ValueError for a name that is none"""
    names = list(only) or (list(TRIAL) if named_set == "trial" else [scenario.name for scenario in everything])
    unknown = sorted(set(names) - {scenario.name for scenario in everything})
    if unknown:
        raise ValueError(f"no scenario named {', '.join(unknown)}; --list shows them")
    return [scenario for scenario in everything if scenario.name in names]


def run_command(scenario, out, port, runner="appkit", maps=None, picture=False):
    """the tools/mac_run.py run of one scenario"""
    settings = (("audio.enabled", "false"), ("display.renderer", text("metal")),
                ("debug.null_renderer", "false" if picture else "true"),
                ("debug.telnet_console", "true"), ("debug.telnet_console_port", str(port))) + scenario.settings
    command = [sys.executable, str(ROOT / "tools/mac_run.py"), "run", "--runner", runner, "--out", str(out),
               "--exit-after", str(scenario.seconds), "--time-limit", str(scenario.seconds * 3 + 240)]
    if maps:
        command += ["--maps", str(maps)]
    for key, value in settings:
        command += ["--set", f"{key}={value}"]
    for line in scenario.init:
        command += ["--init", line]
    return command


def stand_in_command(machines, seconds):
    return [sys.executable, str(ROOT / "tools/system_link_bots.py"), "--machines", str(machines),
            "--first-address", FIRST_STAND_IN, "--seconds", str(seconds)]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def can_bind(address):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((address, 0))
        except OSError:
            return False
    return True


def loopback_addresses(wanted, first=FIRST_STAND_IN, bindable=can_bind):
    """how many of the wanted stand-in addresses, counting up from first, this computer has"""
    start = ipaddress.IPv4Address(first)
    count = 0
    while count < wanted and bindable(str(start + count)):
        count += 1
    return count


def connect(port, alive, clock, tries=240):
    """the script console of a game that is starting, or None when it ended first or never listened"""
    for _ in range(tries):
        if not alive():
            return None
        try:
            return consolewin.Console.attach(socket.create_connection(("127.0.0.1", port), timeout=2))
        except OSError:
            clock.sleep(1.0)
    return None


def drive(console, scenario, alive, clock, every=0.25):
    """Watch the game's clock through its console until the game ends, sending each step at its tick.
    Returns what was seen: the highest tick, the steps sent, and for a step that reverts whether the clock
    went back."""
    seen = {"ticks": 0, "sent": [], "reverted": None}
    pending = list(scenario.steps)
    before_revert = None
    while alive():
        try:
            tick = consolewin.number(console.query("(game_time)", clock, timeout=2.0, numeric=True))
        except OSError:
            break
        if tick is not None:
            if before_revert is not None and tick < before_revert:
                seen["reverted"], before_revert = True, None
            seen["ticks"] = max(seen["ticks"], int(tick))
            while pending and tick >= pending[0].tick:
                step = pending.pop(0)
                try:
                    console.send(step.line)
                except OSError:
                    return seen
                seen["sent"].append(step.line)
                if step.reverts:
                    seen["reverted"], before_revert = False, tick
        clock.sleep(every)
    return seen


def halt_text(log):
    """the game's last message that names a stop (a failed assertion first of all), or None"""
    lines = log.splitlines()
    for pattern in HALTS:
        for line in reversed(lines):
            found = pattern.search(line)
            if found:
                return found.group(0).strip()
    return None


def crashed_frames(lines, limit=FRAMES_SHOWN):
    """of a named crash report's lines (guest_symbolicate.py), its heading (exception, reason) and the crashed
    thread's first frames"""
    heading = [line for line in lines if line.startswith(("exception:", "reason", "warning:"))]
    for index, line in enumerate(lines):
        if line.startswith("thread ") and "(crashed)" in line:
            frames = []
            for frame in lines[index + 1:]:
                if not frame.startswith("  "):
                    break
                frames.append(frame)
            return heading + [line] + frames[:limit]
    return heading


def backtrace(out, symbols):
    """the crashed thread of the run's crash report with the game's frames named, else the runtime log's CRASH
    lines named; [] when the run left neither"""
    try:
        table = guest_symbolicate.Symbols.load(symbols) if symbols else None
    except (OSError, ValueError, SystemExit):
        table = None
    if table is None:
        return []
    reports = sorted((out / "crash-reports").glob("*.ips")) if (out / "crash-reports").is_dir() else []
    for report in reports:
        lines = guest_symbolicate.symbolicate(report.read_text(errors="replace"), table)
        (out / "backtrace.txt").write_text("\n".join(lines) + "\n")
        return crashed_frames(lines)
    log = out / "ios-runtime.log"
    if log.is_file():
        lines = guest_symbolicate.symbolicate(log.read_text(errors="replace"), table)
        return [line for line in lines if "CRASH" in line][:FRAMES_SHOWN]
    return []


def verdict(scenario, status, out, seen, stand_ins=0, strict=False):
    """(passed, the line's text) for a finished run: mac_run.py's exit status, its result folder and what
    drive() saw"""
    log_path = out / "ios-runtime.log"
    log = log_path.read_text(errors="replace") if log_path.is_file() else ""
    halted = halt_text(log)
    if halted:
        return False, halted
    if status != 0:
        exited = mac_run.game_exit(log)
        return False, ("the game never started (no ios-runtime.log)" if not log else
                       f"the run failed (mac_run.py status {status}, game exit {exited}) with no halt message")
    if seen is None:
        return False, "the script console never answered"
    if seen["ticks"] < scenario.least_ticks:
        return False, f"the game's clock reached tick {seen['ticks']}, short of {scenario.least_ticks}: it did not play"
    missing = [step.line for step in scenario.steps if step.line not in seen["sent"]]
    if missing:
        return False, f"never reached the tick to send: {'; '.join(missing)}"
    if seen["reverted"] is False:
        return False, f"{REVERT} did not turn the game's clock back"
    for pattern in scenario.log_needs:
        if not re.search(pattern, log):
            return False, f"the log has no line matching {pattern!r}"
    note = f"tick {seen['ticks']}"
    if scenario.stand_ins:
        players = HOST_PLAYERS + stand_ins
        note += f", {players} players"
        if stand_ins < scenario.stand_ins:
            short = (f"{players} of {MATCH_PLAYERS} players: this computer has {stand_ins} of the "
                     f"{scenario.stand_ins} loopback addresses from {FIRST_STAND_IN}")
            if strict:
                return False, short
            note = f"tick {seen['ticks']}, REDUCED to {short}"
    return True, note


def run_scenario(scenario, out, args, clock):
    """one launch; (passed, text, backtrace lines, seconds it took)"""
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    stand_ins = loopback_addresses(scenario.stand_ins) if scenario.stand_ins else 0
    with (out / "mac_run.log").open("w") as log:
        process = subprocess.Popen(run_command(scenario, out, port, args.runner, args.maps, args.picture),
                                   stdout=log, stderr=subprocess.STDOUT)
        helper = None
        alive = lambda: process.poll() is None  # noqa: E731
        console = connect(port, alive, clock)
        if console and stand_ins:
            with (out / "stand-ins.log").open("w") as helper_log:
                helper = subprocess.Popen(stand_in_command(stand_ins, scenario.seconds), stdout=helper_log,
                                          stderr=subprocess.STDOUT)
        seen = drive(console, scenario, alive, clock) if console else None
        try:
            status = process.wait(scenario.seconds * 3 + 360)
        except subprocess.TimeoutExpired:
            process.kill()
            status = process.wait()
        if helper:
            helper.terminate()
            helper.wait()
    passed, line = verdict(scenario, status, out, seen, stand_ins, args.strict)
    frames = [] if passed else backtrace(out, args.symbols)
    return passed, line, frames, time.monotonic() - started


def result_line(name, passed, line, seconds):
    return f"{'PASS' if passed else 'FAIL'} {name} ({seconds:.0f} s): {line}"


def default_symbols(runner):
    """the build's own table of the game's symbols: the app carries it (guest_symbolicate.py takes the app)"""
    return mac_run.APPKIT_APP if runner == "appkit" else mac_run.native_app_default()


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="folder for each scenario's logs and soak.json")
    parser.add_argument("--set", dest="named_set", choices=("all", "trial"), default="all",
                        help="trial: six scenarios, one of each kind")
    parser.add_argument("--only", action="append", default=[], metavar="NAME", help="run this scenario (repeatable)")
    parser.add_argument("--list", action="store_true", help="name the scenarios and stop")
    parser.add_argument("--runner", choices=("appkit", "catalyst"), default="appkit",
                        help="mac_run.py's runner (appkit: tools/macos_build.py's app)")
    parser.add_argument("--maps", type=Path, help="mac_run.py's --maps")
    parser.add_argument("--symbols", type=Path, help="guest-symbols.txt or the app, for backtraces (the runner's app)")
    parser.add_argument("--picture", action="store_true", help="draw the game (debug.null_renderer off)")
    parser.add_argument("--strict", action="store_true", help="fail a match that ran with fewer players than asked")
    args = parser.parse_args(arguments)
    try:
        selected = chosen(scenarios(), args.only, args.named_set)
    except ValueError as error:
        parser.error(str(error))
    if args.list:
        for scenario in selected:
            print(f"{scenario.name}: {scenario.what}")
        return 0
    if not args.out:
        parser.error("--out is required")
    args.symbols = args.symbols or default_symbols(args.runner)
    clock = consolewin.RealClock()
    results = []
    for scenario in selected:
        passed, line, frames, seconds = run_scenario(scenario, args.out / scenario.name, args, clock)
        print(result_line(scenario.name, passed, line, seconds), flush=True)
        for frame in frames:
            print(f"    {frame}", flush=True)
        results.append({"name": scenario.name, "passed": passed, "text": line, "backtrace": frames,
                        "seconds": round(seconds, 1)})
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "soak.json").write_text(json.dumps(results, indent=1) + "\n")
    failed = [result["name"] for result in results if not result["passed"]]
    print(f"soak: {len(results) - len(failed)} of {len(results)} passed" +
          (f"; failed: {', '.join(failed)}" if failed else ""), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
