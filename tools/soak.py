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
  (tools/system_link_bots.py), started once the host's log says it is hosting. Players are counted from the
  host's own roster: a stand-in that never joined fails the scenario. Each stand-in needs a loopback address
  of its own (127.0.0.2 and up); with fewer configured the match runs smaller and its line says INCOMPLETE
  (--strict fails it instead).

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
import plistlib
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
GAME_LOGS = ("ios-runtime.log", "stderr.log")   # the host's lines, then the game's own
# the game's own words for a stop: a failed assertion or halt (host_crash.c), a crash line
# the game played, from its own once-a-second tick line. "network test: starting the game" is no proof: the lobby
# counts down by itself, and the scripted player's A presses shorten the countdown, so a match can begin before
# the test asks for it and the test then logs nothing
TICK_WITH_PLAYERS = r"network test: tick \d+ player \d+:"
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
    seconds: int = 150          # of the game's clock (30 ticks each) the scenario plays before it is stopped
    stand_ins: int = 0          # tools/system_link_bots.py machines wanted
    log_needs: tuple = ()       # regular expressions ios-runtime.log must match

    @property
    def wall_seconds(self):
        """the real time a run may take before it is stopped: loading and the lobby, then the play itself"""
        return self.seconds * 2 + 120

    @property
    def least_ticks(self):
        """the clock a run must have reached to count as having played"""
        return self.seconds * TICKS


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
                    settings=FAST + (bot(seed),), init=(f"map_name {level}",), steps=SKIPS, seconds=120)


def doubled(level, seed):
    return Scenario(f"enemies2x-{level}", f"{level} with every squad twice as large",
                    settings=FAST + (bot(seed), ("debug.enemy_multiplier", "2.0")), init=(f"map_name {level}",),
                    steps=SKIPS, seconds=120)


def checkpoint(level, seed):
    return Scenario(f"checkpoint-{level}", f"{level}: a checkpoint at 40 s, a revert to it at 70 s",
                    settings=PACED + (bot(seed),), init=(f"map_name {level}",), seconds=100,
                    steps=(Step(60, SKIP_CINEMATIC), Step(40 * TICKS, SAVE), Step(70 * TICKS, REVERT, reverts=True)),
                    log_needs=(r"saved game: ",))


def coop_split(level, seed):
    return Scenario(f"coop-split-{level}", f"{level}: hosted co-op, two players on one machine",
                    settings=(bot(seed), ("debug.network_test", text(f"host:levels\\{level}\\{level}:coop")),
                              ("debug.network_test_players", "2"), ("debug.network_test_start", "10.0")),
                    seconds=120, log_needs=(r"network test: game 1, co-op", TICK_WITH_PLAYERS))


def match(map_name, seed):
    return Scenario(f"mp16-{map_name}", f"{map_name}: a {MATCH_PLAYERS}-player slayer match",
                    settings=(bot(seed), ("debug.network_test", text(f"host:{map_name}")),
                              ("debug.network_test_players", str(HOST_PLAYERS)),
                              ("debug.network_test_start", "25.0"), ("debug.network_test_shoot", "5.0")),
                    seconds=120, stand_ins=MATCH_PLAYERS - HOST_PLAYERS)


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
               "--exit-after", str(scenario.wall_seconds + 60), "--time-limit", str(scenario.wall_seconds + 180)]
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


def drive(console, scenario, alive, clock, stop, tend=lambda ticks: None, every=0.25):
    """Watch the game's clock through its console, sending each step at its tick, and stop the game (stop())
    once it has played the scenario's seconds or, in real time, well past them (the first trial's games, drawing
    nothing, ran on past debug.exit_after until they were killed). tend(ticks) runs every round, for a helper
    program. Returns what was seen: the highest tick, the steps sent, for a step that reverts whether the
    clock went back, and whether the game played to the end or ran out of real time."""
    seen = {"ticks": 0, "sent": [], "reverted": None, "ended": None}
    pending = list(scenario.steps)
    before_revert = None
    deadline = clock.now() + scenario.wall_seconds
    while alive():
        tend(seen["ticks"])
        if seen["ticks"] >= scenario.seconds * TICKS or clock.now() >= deadline:
            seen["ended"] = "played" if seen["ticks"] >= scenario.seconds * TICKS else "out of time"
            stop()
            break
        try:
            tick = consolewin.number(console.query("(game_time)", clock, timeout=2.0, numeric=True)) if console else None
        except OSError:
            console, tick = None, None
        if tick is not None:
            if before_revert is not None and tick < before_revert:
                seen["reverted"], before_revert = True, None
            seen["ticks"] = max(seen["ticks"], int(tick))
            while pending and tick >= pending[0].tick:
                step = pending.pop(0)
                try:
                    console.send(step.line)
                except OSError:
                    console = None
                    break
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


ROSTER_LINE = re.compile(r"network test: tick \d+.*")
ROSTER_PLAYER = re.compile(r"\bplayer (\d+):")
HOSTING = "network test: hosting"


def players_joined(log):
    """the most players the host's own once-a-second roster line (network_test.c) ever listed; 0 without one"""
    return max((len(set(ROSTER_PLAYER.findall(line))) for line in ROSTER_LINE.findall(log)), default=0)


def verdict(scenario, status, out, seen, stand_ins=0, strict=False, helper_failure=None):
    """(passed, the line's text) for a finished run: mac_run.py's exit status, its result folder and what
    drive() saw"""
    log = "".join((out / name).read_text(errors="replace") for name in GAME_LOGS if (out / name).is_file())
    halted = halt_text(log)
    if halted:
        return False, halted
    if status != 0:
        exited = mac_run.game_exit(log)
        return False, ("the game never started (it left no log)" if not log else
                       f"the run failed (mac_run.py status {status}, game exit {exited}) with no halt message")
    if seen["ticks"] == 0:
        return False, "the script console never gave the game's clock: the level did not start, or no console"
    if seen["ticks"] < scenario.least_ticks:
        return False, (f"the game's clock reached tick {seen['ticks']} of {scenario.least_ticks} in "
                       f"{scenario.wall_seconds} s of real time")
    missing = [step.line for step in scenario.steps if step.line not in seen["sent"]]
    if missing:
        return False, f"never reached the tick to send: {'; '.join(missing)}"
    if seen["reverted"] is False:
        return False, f"{REVERT} did not turn the game's clock back"
    if helper_failure:
        return False, helper_failure
    for pattern in scenario.log_needs:
        if not re.search(pattern, log):
            return False, f"the log has no line matching {pattern!r}"
    note = f"tick {seen['ticks']}"
    if scenario.stand_ins:
        # the host's roster says who played: a stand-in that was started and never joined is a failure, a
        # computer without the addresses for all of them an incomplete run
        joined, started = players_joined(log), HOST_PLAYERS + stand_ins
        if joined < started:
            return False, (f"{joined} of the {started} players started were in the game "
                           f"({max(joined - HOST_PLAYERS, 0)} of {stand_ins} stand-in machines joined)")
        note += f", {joined} players"
        if joined < MATCH_PLAYERS:
            short = (f"INCOMPLETE, {joined} of {MATCH_PLAYERS} players: this computer has {stand_ins} of the "
                     f"{scenario.stand_ins} loopback addresses from {FIRST_STAND_IN}")
            if strict:
                return False, short
            note = f"tick {seen['ticks']}, {short}"
    return True, note


def stop_app(app, run=subprocess.run):
    """ask the app this run started to quit (it exits cleanly on the signal)"""
    run(["pkill", "-TERM", "-f", mac_run.native_pattern(app)])


class StandIns:
    """tools/system_link_bots.py beside a hosted match: started when the host's log says it is hosting (a
    host that is not hosting yet closes the connection), started again a few times if it gives up. The log is
    watched for as long as the run lasts, because mac_run.py makes its own seeding runs before the game, and a
    host that never hosted is a failure that names the log"""

    def __init__(self, machines, seconds, log_path, clock, watched=None, popen=subprocess.Popen, wait=3.0, tries=5):
        self.machines, self.seconds, self.log_path, self.clock, self.popen = machines, seconds, log_path, clock, popen
        self.watched, self.wait, self.tries = watched, wait, tries
        self.process, self.starts, self.failure = None, 0, None
        self.next_try, self.hosted, self.seen_log = clock.now(), False, False

    def tend(self, ticks):
        now = self.clock.now()
        if not self.machines or now < self.next_try:
            return
        self.next_try = now + self.wait
        if not self.hosted:
            self.seen_log = self.seen_log or self.watched.is_file()
            self.hosted = says(self.watched, HOSTING)
            if not self.hosted:
                return
        if (self.process is None or self.process.poll() is not None) and self.starts < self.tries:
            with open(self.log_path, "a") as log:
                self.process = self.popen(stand_in_command(self.machines, self.seconds), stdout=log,
                                          stderr=subprocess.STDOUT)
            self.starts += 1

    def end(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait()
        if self.machines and not self.hosted:
            said = f"never said \"{HOSTING}\"" if self.seen_log else "never existed"
            self.failure = f"the stand-in machines were not started: the host's log {self.watched} {said}"


def live_log(app, runner):
    """the game's own log while it runs: stderr.log in the runner's data folder (mac_run.py copies it to the
    result folder afterward)"""
    with (app / "Contents/Info.plist").open("rb") as file:
        bundle_id = plistlib.load(file)["CFBundleIdentifier"]
    return mac_run.native_data_folder(bundle_id, runner=runner) / "stderr.log"


def says(path, needle):
    try:
        return needle in path.read_text(errors="replace")
    except OSError:
        return False


def run_scenario(scenario, out, args, clock):
    """one launch; (passed, text, backtrace lines, seconds it took, what drive() saw)"""
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    stand_ins = loopback_addresses(scenario.stand_ins) if scenario.stand_ins else 0
    watched = None
    if stand_ins:
        watched = live_log(args.app, args.runner)
        watched.unlink(missing_ok=True)     # an earlier run's "hosting" line must not start them
        print(f"{scenario.name}: the stand-in machines wait for \"{HOSTING}\" in {watched}", flush=True)
    helper = StandIns(stand_ins, scenario.wall_seconds, out / "stand-ins.log", clock, watched)
    with (out / "mac_run.log").open("w") as log:
        process = subprocess.Popen(run_command(scenario, out, port, args.runner, args.maps, args.picture),
                                   stdout=log, stderr=subprocess.STDOUT)
        alive = lambda: process.poll() is None  # noqa: E731
        console = connect(port, alive, clock)
        seen = drive(console, scenario, alive, clock, lambda: stop_app(args.app), helper.tend)
        helper.end()
        try:
            status = process.wait(300)
        except subprocess.TimeoutExpired:
            process.kill()
            status = process.wait()
    passed, line = verdict(scenario, status, out, seen, stand_ins, args.strict, helper.failure)
    frames = [] if passed else backtrace(out, args.symbols)
    return passed, line, frames, time.monotonic() - started, seen


def result_line(name, passed, line, seconds):
    return f"{'PASS' if passed else 'FAIL'} {name} ({seconds:.0f} s): {line}"


def runner_app(runner):
    """the app mac_run.py runs for the runner; it also carries the game's symbols (guest_symbolicate.py)"""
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
    args.app = runner_app(args.runner)
    args.symbols = args.symbols or args.app
    clock = consolewin.RealClock()
    results = []
    for scenario in selected:
        passed, line, frames, seconds, seen = run_scenario(scenario, args.out / scenario.name, args, clock)
        print(result_line(scenario.name, passed, line, seconds), flush=True)
        for frame in frames:
            print(f"    {frame}", flush=True)
        results.append({"name": scenario.name, "passed": passed, "text": line, "backtrace": frames,
                        "seconds": round(seconds, 1), "seen": seen})
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "soak.json").write_text(json.dumps(results, indent=1) + "\n")
    failed = [result["name"] for result in results if not result["passed"]]
    print(f"soak: {len(results) - len(failed)} of {len(results)} passed" +
          (f"; failed: {', '.join(failed)}" if failed else ""), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
