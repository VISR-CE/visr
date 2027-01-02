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
  (tools/system_link_bots.py --one-address), started once the host's log says it is hosting.

    python3 tools/soak.py --out soak-out                      # every scenario
    python3 tools/soak.py --out soak-out --set trial          # six of them
    python3 tools/soak.py --out soak-out --only campaign-b30 --only mp16-bloodgulch
    python3 tools/soak.py --list

One line per scenario, PASS or FAIL. A scenario passes only when the log shows that the map it names ran, the
scripted player moved (the positions debug.input_record and debug.input_replay_route log in the campaign, the
host's roster in hosted games) and every expected player was still in the roster at the end. A failure names the
game's own message (the failed assertion, when there is one) and prints the crashed thread's frames, the game's
own code named (tools/guest_symbolicate.py); the logs stay in OUT/NAME, and OUT/soak.json is written after each
scenario. Exit status 1 when any scenario failed, 130 when interrupted. Only game processes this tool started
are signaled, and it leaves a copy of the app that was already running alone.

It needs the game's maps (mac_run.py's --maps, or a seeded runner data folder), so it runs on a developer's Mac
or a job host, never in a hosted check.
"""

import argparse
import dataclasses
import json
import math
import os
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "perf_compare"))
import consolewin  # noqa: E402
import guest_symbolicate  # noqa: E402
import host_log  # noqa: E402
import mac_run  # noqa: E402

TICKS = consolewin.TICKS_PER_SECOND
CAMPAIGN = ("a10", "a30", "a50", "b30", "b40", "c10", "c20", "c40", "d20", "d40")
DOUBLED = ("a30", "b30", "d40")
MATCH_MAPS = ("bloodgulch", "sidewinder", "hangemhigh")
MATCH_PLAYERS = 16
ROUTE_EVERY = 30      # ticks between the position samples that show the player moving
MOVES_NEEDED = 5      # samples at a new position before the player counts as having acted
MOVED = 0.1           # world units, on the ground plane
HOST_PLAYERS = 4          # the most one machine has (split screen)
TRIAL = ("campaign-a10", "campaign-d40", "enemies2x-b30", "checkpoint-b30", "coop-split-a30", "mp16-bloodgulch")
SKIP_CINEMATIC = "visr_cinematic skip"
SAVE, REVERT = "game_save_totally_unsafe", "game_revert"
FRAMES_SHOWN = 16
GAME_LOGS = ("ios-runtime.log", "stderr.log")   # the host's lines, then the game's own
# the game's own words for a stop: a failed assertion or halt (host_crash.c), a crash line
HALTS = (re.compile(r"EXCEPTION halt in .*"), re.compile(r"the game halted.*"), re.compile(r"\bCRASH\b.*"))


@dataclasses.dataclass(frozen=True)
class Step:
    """a console line sent once the game has played to tick (drive); `reverts` expects the clock to go back after it"""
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
    log_needs: tuple = ()       # regular expressions the game's logs must match
    level: str = ""             # single player: the level whose recording must show the player moving
    hosts: str = ""             # hosted: the map the host must say it is hosting
    players: int = 0            # hosted: how many the host's last roster must list
    movers: tuple = ()          # hosted: the player numbers whose position must have changed

    @property
    def wall_seconds(self):
        """the real time a run may take before it is stopped: loading and the lobby, then the play itself"""
        return self.seconds * 2 + 120

    @property
    def least_ticks(self):
        """the ticks a run must have played to count as having played"""
        return self.seconds * TICKS


def text(value):
    return json.dumps(value)   # a TOML basic string: backslashes and quotes escaped


def proof():
    """the settings that log which level a single-player game is in and where its player is: a recording of the
    player's input ("debug.input_record: take NAME: LEVEL on ...") with a position every ROUTE_EVERY ticks"""
    return (("debug.input_record", text("auto")), ("debug.input_replay_route", str(ROUTE_EVERY)))


def bot(seed):
    return ("debug.test_input", text(f"bot:{seed}"))


# one tick a frame as fast as the Mac goes: two minutes of play take seconds
FAST = (("debug.fixed_timestep", "true"),)
# the same frames at the game's own speed, for scenarios that watch the clock or talk to other programs
PACED = (("debug.fixed_timestep", "true"), ("debug.fixed_timestep_paced", "true"))
SKIPS = (Step(60, SKIP_CINEMATIC), Step(300, SKIP_CINEMATIC))


def start(level):
    """The console commands that open a level. On normal, and on easy, a10 keeps a lone player in the cryo tube until
    he has looked every way and pressed the action button, which the scripted player does not do: it runs on hard."""
    difficulty = ("game_difficulty_set hard",) if level == "a10" else ()
    return difficulty + (f"map_name {level}",)


def campaign(level, seed):
    return Scenario(f"campaign-{level}", f"{level}: the first two minutes, a scripted player fighting",
                    settings=FAST + (bot(seed),) + proof(), init=start(level), steps=SKIPS, seconds=120,
                    level=level)


def doubled(level, seed):
    return Scenario(f"enemies2x-{level}", f"{level} with every squad twice as large",
                    settings=FAST + (bot(seed), ("debug.enemy_multiplier", "2.0")) + proof(),
                    init=start(level), steps=SKIPS, seconds=120, level=level)


def checkpoint(level, seed):
    return Scenario(f"checkpoint-{level}", f"{level}: a checkpoint at 40 s, a revert to it at 70 s",
                    settings=PACED + (bot(seed),) + proof(), init=start(level), seconds=100, level=level,
                    steps=(Step(60, SKIP_CINEMATIC), Step(40 * TICKS, SAVE), Step(70 * TICKS, REVERT, reverts=True)),
                    log_needs=(r"saved game: checkpoint, ",))


def coop_split(level, seed):
    return Scenario(f"coop-split-{level}", f"{level}: hosted co-op, two players on one machine",
                    settings=(bot(seed), ("debug.network_test", text(f"host:levels\\{level}\\{level}:coop")),
                              ("debug.network_test_players", "2"), ("debug.network_test_start", "10.0")),
                    seconds=120, log_needs=(r"network test: game 1, co-op",), hosts=level, players=2, movers=(0, 1))


def match(map_name, seed):
    return Scenario(f"mp16-{map_name}", f"{map_name}: a {MATCH_PLAYERS}-player slayer match",
                    settings=(bot(seed), ("debug.network_test", text(f"host:{map_name}")),
                              ("debug.network_test_players", str(HOST_PLAYERS)),
                              ("debug.network_test_start", "25.0"), ("debug.network_test_shoot", "5.0")),
                    seconds=120, stand_ins=MATCH_PLAYERS - HOST_PLAYERS, hosts=map_name, players=MATCH_PLAYERS,
                    movers=(0,))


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
            "--one-address", "--seconds", str(seconds)]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def connect(port, alive, clock, tries=240, ready=lambda: True):
    """the script console of a game that is starting, or None when it ended first or never listened. The tries
    are counted only once ready(): before that mac_run.py is still seeding the runner's data folder, which on
    a computer's first run clones the maps and plays the game twice."""
    while alive():
        if not ready():
            clock.sleep(1.0)
            continue
        if tries <= 0:
            break
        tries -= 1
        try:
            return consolewin.Console.attach(socket.create_connection(("127.0.0.1", port), timeout=2))
        except OSError:
            clock.sleep(1.0)
    return None


REVERT_TICKS = 3 * TICKS    # how soon after a step that reverts the clock must go back


def drive(console, scenario, alive, clock, stop, tend=lambda ticks: None, every=0.25):
    """Watch the game's clock through its console, sending each step at its tick, and stop the game (stop())
    once it has played the scenario's seconds or, in real time, well past them (a game drawing nothing
    can run on past debug.exit_after). tend(ticks) runs every round, for a helper
    program. Returns what was seen: the ticks played, the steps sent, for a step that reverts whether the
    clock went back, and whether the game played to the end or ran out of real time.

    A level's clock goes back to its checkpoint every time the player dies, so a level counts the ticks it
    played and not the clock, or a deadly stretch would never reach its later steps. A hosted game counts its
    clock: that goes back only when the lobby gives way to the match, and the lobby is not play.

    A death turns the clock back as a revert does, so only a drop within REVERT_TICKS of the step is the step's,
    and the step waits until the clock is far enough past the last checkpoint for its own drop to show."""
    seen = {"ticks": 0, "sent": [], "reverted": None, "ended": None}
    pending = list(scenario.steps)
    before_revert = last = went_back_to = None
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
            if last is not None and tick < last:
                went_back_to = tick
            if before_revert is not None and tick < before_revert:
                seen["reverted"], before_revert = True, None
            elif before_revert is not None and tick > before_revert + REVERT_TICKS:
                before_revert = None
            if scenario.hosts:
                seen["ticks"] = max(seen["ticks"], int(tick))
            else:
                seen["ticks"] += max(0, int(tick) - (last or 0))
            last = int(tick)
            while pending and seen["ticks"] >= pending[0].tick:
                if pending[0].reverts and went_back_to is not None and tick < went_back_to + REVERT_TICKS:
                    break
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


ROSTER_LINE = re.compile(r"network test: tick (\d+) (player \d+:[^|\n]*)")
ROSTER_PLAYER = re.compile(r"\bplayer (\d+): (?:\((-?[\d.]+) (-?[\d.]+) -?[\d.]+\)|dead)?")
# the roster keeps a player who left, marked with the tick he quit at (network_test.c); quit0/-1 is one who has not
ROSTER_QUIT = re.compile(r"\bplayer (\d+): (?:(?!\bplayer \d+:).)*?\bquit[01]/(\d+)")
HOSTING = "network test: hosting"
HOSTED_MAP = re.compile(HOSTING + r" (\S+)")
TAKE_LINE = re.compile(r"debug\.input_record: take \S+: (\S+) on ")
ROUTE_LINE = re.compile(r"debug\.input_replay: route segment (\d+) tick \d+ at (-?[\d.]+),(-?[\d.]+),")


def read_logs(out):
    """the text of each of the game's logs in a result folder; they repeat lines, so each is judged alone"""
    return [host_log.unmarked((out / name).read_text(errors="replace")) for name in GAME_LOGS if (out / name).is_file()]


def route_moves(log, level):
    """how often the player's position changed from one route sample to the next while level was being
    recorded; None when the log has no recording of level"""
    current, moves, last, seen = None, 0, {}, False
    for line in log.splitlines():
        take = TAKE_LINE.search(line)
        if take:
            current, last = take.group(1), {}
            seen = seen or current == level
            continue
        sample = ROUTE_LINE.search(line)
        if sample and current == level:
            segment, point = sample.group(1), (float(sample.group(2)), float(sample.group(3)))
            if segment in last and math.dist(last[segment], point) > MOVED:
                moves += 1
            last[segment] = point
    return moves if seen else None


def rosters(log, least_ticks):
    """the host's once-a-second roster lines (network_test.c) as (tick, {player number: (x, y) or None}), without
    the players who quit before least_ticks; one who quit later stayed for as long as the scenario asks"""
    found = []
    for tick, players in ROSTER_LINE.findall(log):
        gone = {int(number) for number, quit_tick in ROSTER_QUIT.findall(players) if int(quit_tick) < least_ticks}
        found.append((int(tick), {int(number): (float(x), float(y)) if x else None
                                  for number, x, y in ROSTER_PLAYER.findall(players) if int(number) not in gone}))
    return found


def roster_moves(lines, number):
    places = [players[number] for _, players in lines if players.get(number)]
    return sum(math.dist(a, b) > MOVED for a, b in zip(places, places[1:]))


def hosted_map(log):
    """the map's short name from the host's "hosting" line, or None"""
    found = HOSTED_MAP.findall(log)
    return found[-1].split(":")[0].replace("/", "\\").split("\\")[-1] if found else None


def unproven_level(logs, level):
    """why the logs do not show the scripted player acting in level, or None"""
    moves = [count for count in (route_moves(log, level) for log in logs) if count is not None]
    if not moves:
        return f"the log does not show that {level} was played (no recording of it was started)"
    if max(moves) < MOVES_NEEDED:
        return (f"the scripted player did not act: its position changed {max(moves)} times in {level}, "
                f"{MOVES_NEEDED} needed")
    return None


def unproven_hosted(logs, scenario):
    """why the logs do not show the hosted game on its map, with everyone still in it at the end and the
    host's players acting, or None"""
    hosted = next((name for name in map(hosted_map, logs) if name), None)
    if hosted != scenario.hosts:
        return f"the host did not say it was hosting {scenario.hosts} (it said {hosted or 'nothing'})"
    lines = max((rosters(log, scenario.least_ticks) for log in logs), key=lambda found: found[-1][0] if found else -1, default=[])
    if not lines:
        return "the host's log has no roster: no game started"
    tick, players = lines[-1]
    if len(players) < scenario.players:
        most = max(len(found) for _, found in lines)
        stand_ins = f", {scenario.stand_ins} of them stand-in machines" if scenario.stand_ins else ""
        return (f"{len(players)} of {scenario.players} players{stand_ins} were in the game at the last roster "
                f"(tick {tick}; at most {most})")
    if tick < scenario.least_ticks - 5 * TICKS:
        return f"the last roster is from tick {tick}: the game did not run to the end"
    still = [number for number in scenario.movers if roster_moves(lines, number) < MOVES_NEEDED]
    if still:
        return f"the scripted player did not act: player {', '.join(map(str, still))} hardly moved"
    return None


def verdict(scenario, status, out, seen, helper_failure=None):
    """(passed, the line's text) for a finished run: mac_run.py's exit status, its result folder and what
    drive() saw"""
    logs = read_logs(out)
    log = "".join(logs)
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
        return False, (f"the game played {seen['ticks']} of {scenario.least_ticks} ticks in "
                       f"{scenario.wall_seconds} s of real time")
    missing = [step.line for step in scenario.steps if step.line not in seen["sent"]]
    if missing:
        return False, f"never reached the tick to send: {'; '.join(missing)}"
    if seen["reverted"] is False:
        return False, f"{REVERT} did not turn the game's clock back"
    if helper_failure:
        return False, helper_failure
    unproven = (unproven_level(logs, scenario.level) if scenario.level else
                unproven_hosted(logs, scenario) if scenario.hosts else
                "the scenario names no map to prove")
    if unproven:
        return False, unproven
    for pattern in scenario.log_needs:
        if not re.search(pattern, log):
            return False, f"the log has no line matching {pattern!r}"
    note = f"tick {seen['ticks']}"
    if scenario.players:
        note += f", {scenario.players} players at the end"
    return True, note


class GameProcesses:
    """the game processes one run started. They are noted by PID while its mac_run.py is alive, and only
    those are ever signaled."""

    def __init__(self, app, clock, pids=mac_run.native_pids, kill=os.kill, grace=15.0):
        self.app, self.clock, self.pids, self.kill, self.grace = app, clock, pids, kill, grace
        self.own = set()

    def running(self):
        return self.pids(self.app)

    def note(self):
        self.own.update(self.running())

    def left(self):
        return [pid for pid in self.running() if pid in self.own]

    def signal(self, number):
        for pid in self.left():
            try:
                self.kill(pid, number)
            except ProcessLookupError:
                pass

    def stop(self):
        """ask the game to end"""
        self.signal(signal.SIGTERM)

    def end(self):
        """ask, wait grace seconds, then kill"""
        self.stop()
        deadline = self.clock.now() + self.grace
        while self.left() and self.clock.now() < deadline:
            self.clock.sleep(0.5)
        self.signal(signal.SIGKILL)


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
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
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


def clear_previous(out):
    """remove what an earlier run left in out, so that it cannot be taken for this one's"""
    for name in GAME_LOGS + ("stand-ins.log", "mac_run.log"):
        (out / name).unlink(missing_ok=True)
    shutil.rmtree(out / "crash-reports", ignore_errors=True)


def run_scenario(scenario, out, args, clock, popen=subprocess.Popen, game=None):
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    clear_previous(out)
    game = game or GameProcesses(args.app, clock)
    if game.running():
        return (False, f"{args.app} was already running; it was left alone and nothing was launched", [],
                time.monotonic() - started, {})
    port = free_port()
    watched = live_log(args.app, args.runner)
    helper = None
    if scenario.stand_ins:
        watched.unlink(missing_ok=True)   # an earlier run's "hosting" line would start them too early
        print(f"{scenario.name}: the stand-in machines wait for {watched}", flush=True)
        helper = StandIns(scenario.stand_ins, scenario.wall_seconds, out / "stand-ins.log", clock, watched)
    seeded = watched.parent / mac_run.SEED_MARKER
    process = None
    with (out / "mac_run.log").open("w") as log:
        try:
            process = popen(run_command(scenario, out, port, args.runner, args.maps, args.picture),
                            stdout=log, stderr=subprocess.STDOUT)

            def alive():
                running = process.poll() is None
                if running:
                    game.note()
                return running

            console = connect(port, alive, clock, ready=seeded.is_file)
            seen = drive(console, scenario, alive, clock, game.stop, helper.tend if helper else lambda ticks: None)
            if helper:
                helper.end()
            try:
                process.wait(timeout=300)   # it collects the logs after the game ends
            except subprocess.TimeoutExpired:
                pass
        finally:
            try:
                if helper:
                    helper.end()
            finally:
                end_run(process, game)
    status = process.returncode
    passed, line = verdict(scenario, status, out, seen, helper.failure if helper else None)
    frames = [] if passed else backtrace(out, args.symbols)
    return passed, line, frames, time.monotonic() - started, seen


def end_run(process, game):
    """end this run's game if it is still running, then its mac_run.py"""
    if process is not None and process.poll() is None:
        game.note()
    game.end()
    if process is not None and process.poll() is None:
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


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
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "soak.json").unlink(missing_ok=True)
    results, interrupted = [], False
    for scenario in selected:
        started = time.monotonic()
        try:
            outcome = run_scenario(scenario, args.out / scenario.name, args, clock)
        except KeyboardInterrupt:
            interrupted = True
            outcome = (False, "interrupted", [], time.monotonic() - started, {})
        except Exception as error:   # one scenario's trouble does not stop the rest
            traceback.print_exc()
            outcome = (False, f"the soak tool failed: {type(error).__name__}: {error}", [],
                       time.monotonic() - started, {})
        passed, line, frames, seconds, seen = outcome
        print(result_line(scenario.name, passed, line, seconds), flush=True)
        for frame in frames:
            print(f"    {frame}", flush=True)
        results.append({"name": scenario.name, "passed": passed, "text": line, "backtrace": frames,
                        "seconds": round(seconds, 1), "seen": seen})
        write_results(args.out / "soak.json", results)
        if interrupted:
            break
    failed = [result["name"] for result in results if not result["passed"]]
    print(f"soak: {len(results) - len(failed)} of {len(selected)} passed" +
          (f"; failed: {', '.join(failed)}" if failed else ""), flush=True)
    if interrupted:
        return 130
    return 1 if failed else 0


def write_results(path, results):
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(results, indent=1) + "\n")
    partial.replace(path)


def interrupt(number, frame):
    """a job runner's SIGTERM or a closed terminal ends the run the way Ctrl+C does, cleanup included"""
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    sys.exit(main())
