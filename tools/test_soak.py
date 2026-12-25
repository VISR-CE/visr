"""tools/soak.py without the game: its scenarios, the runs it asks mac_run.py for, how it drives the script
console, and how it reads a finished run's logs into one line."""
import json
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import soak  # noqa: E402
import system_link_bots  # noqa: E402


class Clock:
    def __init__(self):
        self.time = 0.0

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds


class Game:
    """a script console whose clock advances `rate` ticks per query, ends at `last`, and obeys a revert"""

    def __init__(self, rate=150, reverts=True, save_tick=None):
        self.tick, self.rate, self.reverts = 0, rate, reverts
        self.saved = save_tick
        self.sent = []
        self.stopped = 0

    def alive(self):
        return not self.stopped

    def stop(self):
        self.stopped += 1

    def query(self, expression, clock, timeout=3.0, numeric=False):
        assert expression == "(game_time)"
        self.tick += self.rate
        return f"{self.tick}.000000"

    def send(self, line):
        self.sent.append(line)
        if line == soak.SAVE:
            self.saved = self.tick
        if line == soak.REVERT and self.reverts:
            self.tick = self.saved


def by_name(name):
    return next(scenario for scenario in soak.scenarios() if scenario.name == name)


def write_log(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ios-runtime.log").write_text(text)
    return folder


def recording(level, places=8):
    """the lines of a recording of level in which the player walks"""
    lines = [f"debug.input_record: take recordings/take-1: {level} on normal from tick 0"]
    lines += [f"debug.input_replay: route segment 0 tick {30 * n} at {n:.2f},2.00,0.50 (bsp 0)" for n in range(places)]
    return "\n".join(lines) + "\n"


def played(scenario, **changes):
    seen = {"ticks": scenario.seconds * soak.TICKS, "sent": [step.line for step in scenario.steps],
            "reverted": True if any(step.reverts for step in scenario.steps) else None, "ended": "played"}
    seen.update(changes)
    return seen


def test_the_set_covers_every_kind_asked_for():
    names = [scenario.name for scenario in soak.scenarios()]
    assert len(names) == len(set(names))
    assert [name for name in names if name.startswith("campaign-")] == [f"campaign-{level}" for level in soak.CAMPAIGN]
    assert len(soak.CAMPAIGN) == 10
    assert sum(name.startswith("mp16-") for name in names) == 3
    assert any(name.startswith("coop-split-") for name in names)
    assert any(name.startswith("enemies2x-") for name in names)
    assert any(name.startswith("checkpoint-") for name in names)
    # every scenario is a few minutes at most, plays a scripted player, and has a seed of its own
    seeds = [dict(scenario.settings)["debug.test_input"] for scenario in soak.scenarios()]
    assert len(set(seeds)) == len(seeds) and all(seed.startswith('"bot:') for seed in seeds)
    assert all(scenario.seconds <= 180 for scenario in soak.scenarios())


def test_trial_is_six_scenarios_one_of_each_kind():
    trial = soak.chosen(soak.scenarios(), named_set="trial")
    assert len(trial) == 6
    assert {scenario.name.split("-")[0] for scenario in trial} == {"campaign", "enemies2x", "checkpoint", "coop", "mp16"}


def test_only_picks_by_name_in_running_order_and_refuses_unknown_names():
    picked = soak.chosen(soak.scenarios(), only=["mp16-bloodgulch", "campaign-b30"])
    assert [scenario.name for scenario in picked] == ["campaign-b30", "mp16-bloodgulch"]
    with pytest.raises(ValueError, match="campaign-zz"):
        soak.chosen(soak.scenarios(), only=["campaign-zz"])


def settings_of(command):
    return dict(command[index + 1].split("=", 1) for index, word in enumerate(command) if word == "--set")


def test_every_run_draws_nothing_and_opens_the_script_console():
    for scenario in soak.scenarios():
        command = soak.run_command(scenario, Path("out"), 4242, maps=Path("maps"))
        settings = settings_of(command)
        assert settings["debug.null_renderer"] == "true"
        assert settings["debug.telnet_console"] == "true" and settings["debug.telnet_console_port"] == "4242"
        assert settings["audio.enabled"] == "false"
        # the tool stops the game itself; mac_run.py's own limits lie beyond that
        assert float(command[command.index("--exit-after") + 1]) > scenario.wall_seconds
        assert float(command[command.index("--time-limit") + 1]) > float(command[command.index("--exit-after") + 1])
        assert command[command.index("--maps") + 1] == "maps"
        # never the options that hide a halt or change what a release build would do
        assert "debug.halt_screen" not in settings


def test_picture_turns_the_null_renderer_off_and_maps_are_optional():
    command = soak.run_command(by_name("campaign-a10"), Path("out"), 1, picture=True)
    assert settings_of(command)["debug.null_renderer"] == "false"
    assert "--maps" not in command


def test_scenario_settings():
    assert settings_of(soak.run_command(by_name("enemies2x-b30"), Path("o"), 1))["debug.enemy_multiplier"] == "2.0"
    coop = settings_of(soak.run_command(by_name("coop-split-a30"), Path("o"), 1))
    assert json.loads(coop["debug.network_test"]) == "host:levels\\a30\\a30:coop"
    assert coop["debug.network_test_players"] == "2"
    match = by_name("mp16-bloodgulch")
    assert soak.HOST_PLAYERS + match.stand_ins == 16
    assert json.loads(settings_of(soak.run_command(match, Path("o"), 1))["debug.network_test"]) == "host:bloodgulch"
    campaign = soak.run_command(by_name("campaign-c40"), Path("o"), 1)
    assert campaign[campaign.index("--init") + 1] == "map_name c40"
    # a network game runs in real time: the stand-in machines do
    assert "debug.fixed_timestep" not in dict(match.settings)


def test_stand_ins_share_one_address():
    command = soak.stand_in_command(12, 170)
    assert command[command.index("--machines") + 1] == "12"
    # macOS configures no loopback address but 127.0.0.1
    assert "--one-address" in command and "--first-address" not in command


def test_drive_sends_each_step_at_its_tick_and_sees_the_revert():
    scenario = by_name("checkpoint-b30")
    game = Game(rate=150)
    seen = soak.drive(game, scenario, game.alive, Clock(), game.stop)
    assert game.sent == [soak.SKIP_CINEMATIC, soak.SAVE, soak.REVERT]
    assert seen["sent"] == game.sent and seen["reverted"] is True
    assert seen["ticks"] >= scenario.seconds * soak.TICKS and seen["ended"] == "played" and game.stopped == 1


def test_drive_stops_a_game_whose_clock_stands_still():
    scenario = by_name("campaign-a10")
    game, clock = Game(rate=0), Clock()
    seen = soak.drive(game, scenario, game.alive, clock, game.stop)
    assert seen["ended"] == "out of time" and game.stopped == 1 and seen["ticks"] == 0
    assert clock.now() >= scenario.wall_seconds
    assert not soak.verdict(scenario, 0, Path("nowhere"), seen)[0]


def test_drive_without_a_console_waits_and_stops_the_game():
    scenario = by_name("campaign-a10")
    game, clock = Game(), Clock()
    seen = soak.drive(None, scenario, game.alive, clock, game.stop)
    assert seen["ended"] == "out of time" and game.stopped == 1


def test_drive_tends_the_helper_every_round():
    scenario = by_name("mp16-bloodgulch")
    game, rounds = Game(rate=600), []
    soak.drive(game, scenario, game.alive, Clock(), game.stop, rounds.append)
    assert rounds[0] == 0 and rounds == sorted(rounds) and len(rounds) >= 6


class Process:
    def __init__(self, ended):
        self.ended = ended

    def poll(self):
        return 0 if self.ended else None


def stand_ins(tmp_path, clock, ended=False, machines=3, **options):
    started = []
    helper = soak.StandIns(machines, 100, tmp_path / "stand-ins.log", clock, tmp_path / "live.log",
                           popen=lambda command, **keywords: started.append(command) or Process(ended), **options)
    return helper, started


def host(tmp_path, line="network test: hosting\n"):
    (tmp_path / "live.log").write_text(line)


def test_stand_ins_wait_for_the_host_to_say_it_is_hosting(tmp_path):
    clock = Clock()
    helper, started = stand_ins(tmp_path, clock)
    for _ in range(100):
        helper.tend(450)            # the clock already runs at the menu: no reason to start
        clock.sleep(3)
    host(tmp_path, "halo-linux: the menu\n")
    helper.tend(450)
    assert not started and helper.failure is None
    host(tmp_path)                  # five minutes in: mac_run.py's seeding runs come first
    clock.sleep(3)
    helper.tend(450)
    assert len(started) == 1
    for _ in range(10):
        clock.sleep(3)
        helper.tend(900)
    assert len(started) == 1        # still running: never a second copy
    helper.process = None
    helper.end()
    assert helper.failure is None


def test_stand_ins_that_give_up_are_started_again_a_few_times(tmp_path):
    clock = Clock()
    host(tmp_path)
    helper, started = stand_ins(tmp_path, clock, ended=True, tries=3)
    for _ in range(20):
        helper.tend(0)
        clock.sleep(3)
    assert len(started) == 3


def test_a_host_that_never_hosts_is_a_clear_failure(tmp_path):
    for text, said in ((None, "never existed"), ("halo-linux: the menu\n", 'never said "network test: hosting"')):
        clock = Clock()
        if text:
            host(tmp_path, text)
        helper, started = stand_ins(tmp_path, clock)
        for _ in range(40):
            helper.tend(0)
            clock.sleep(3)
        helper.end()
        assert not started and said in helper.failure and str(tmp_path / "live.log") in helper.failure
    # it is the line shown, ahead of whatever else the log lacks
    scenario = by_name("mp16-bloodgulch")
    out = write_log(tmp_path, hosted("bloodgulch", 4, scenario))
    passed, line = soak.verdict(scenario, 0, out, played(scenario), helper_failure=helper.failure)
    assert not passed and line == helper.failure


def test_no_stand_ins_wanted_starts_nothing(tmp_path):
    clock = Clock()
    helper, started = stand_ins(tmp_path, clock, lambda: True, machines=0)
    helper.tend(0)
    assert not started and helper.failure is None


def test_says_reads_the_live_log(tmp_path):
    assert not soak.says(tmp_path / "stderr.log", soak.HOSTING)
    (tmp_path / "stderr.log").write_text("halo-linux: network test: hosting bloodgulch\n")
    assert soak.says(tmp_path / "stderr.log", soak.HOSTING)


def test_only_the_games_this_run_noted_are_signaled():
    running, signals = [41], []
    game = soak.GameProcesses(Path("VISR.app"), Clock(), pids=lambda app: list(running),
                              kill=lambda pid, number: signals.append((pid, number)))
    game.note()
    running.append(99)              # someone else's game, started afterward
    game.stop()
    assert signals == [(41, signal.SIGTERM)]


def test_a_game_that_ignores_sigterm_is_killed():
    running, signals, clock = [41], [], Clock()

    def kill(pid, number):
        signals.append(number)
        if number == signal.SIGKILL:
            running.remove(pid)

    game = soak.GameProcesses(Path("VISR.app"), clock, pids=lambda app: list(running), kill=kill, grace=5.0)
    game.note()
    game.end()
    assert signals == [signal.SIGTERM, signal.SIGKILL] and clock.now() >= 5.0


def test_drive_reports_a_revert_that_did_nothing():
    scenario = by_name("checkpoint-b30")
    game = Game(rate=150, reverts=False)
    seen = soak.drive(game, scenario, game.alive, Clock(), game.stop)
    assert seen["reverted"] is False
    passed, line = soak.verdict(scenario, 0, Path("nowhere"), seen)
    assert not passed


class DyingGame(Game):
    """the scripted player dies every `life` ticks after its checkpoint, and the game goes back to it"""

    def __init__(self, life, start=20, **options):
        super().__init__(save_tick=start, **options)
        self.life = life

    def query(self, expression, clock, timeout=3.0, numeric=False):
        if self.tick >= self.saved + self.life:
            self.tick = self.saved
        return super().query(expression, clock, timeout, numeric)


@pytest.mark.parametrize("name", ["campaign-c40", "checkpoint-c40"])
def test_drive_counts_the_ticks_played_when_deaths_keep_turning_the_clock_back(name):
    scenario = by_name(name)
    game = DyingGame(life=900, rate=10)
    seen = soak.drive(game, scenario, game.alive, Clock(), game.stop)
    assert game.sent == [step.line for step in scenario.steps]
    assert seen["ended"] == "played" and seen["ticks"] >= scenario.least_ticks
    assert seen["reverted"] is (True if name.startswith("checkpoint") else None)


def test_a_death_is_not_taken_for_a_revert_that_did_nothing():
    scenario = by_name("checkpoint-c40")
    game = DyingGame(life=600, rate=10, reverts=False)
    seen = soak.drive(game, scenario, game.alive, Clock(), game.stop)
    assert soak.REVERT in seen["sent"] and seen["reverted"] is False


def test_a_hosted_games_lobby_does_not_count_as_play():
    scenario = by_name("mp16-bloodgulch")
    game = DyingGame(life=10 ** 6, rate=10)
    game.tick, lobby = 2000, []

    def tend(ticks):
        lobby.append(ticks)
        if len(lobby) == 50:
            game.tick = 0       # the match loads
    soak.drive(game, scenario, game.alive, Clock(), game.stop, tend=tend)
    assert game.tick >= scenario.least_ticks


def test_a_revert_waits_until_its_own_drop_can_show():
    # the player dies just before the revert is due, and the next look at the clock comes late: a revert sent at
    # once would go back only a few ticks and be past them again when looked at
    scenario = by_name("checkpoint-c40")
    game = DyingGame(life=10 ** 6, rate=10)
    due, query, send, looks = scenario.steps[-1].tick, game.query, game.send, []

    def dies_when_due(*args, **options):
        looks.append(1)
        if len(looks) == due // game.rate:
            game.tick = game.saved
        value = query(*args, **options)
        game.rate = 10
        return value

    def send_then_look_late(line):
        send(line)
        if line == soak.REVERT:
            game.rate = 40
    game.query, game.send = dies_when_due, send_then_look_late
    assert soak.drive(game, scenario, game.alive, Clock(), game.stop)["reverted"] is True


def test_a10_starts_past_its_tutorial():
    # the level's script holds a lone player in the cryo tube on normal (and easy) until it has looked every way
    for scenario in soak.scenarios():
        if scenario.level == "a10":
            assert scenario.init.index("game_difficulty_set hard") < scenario.init.index("map_name a10")
    assert by_name("campaign-a30").init == ("map_name a30",)


def test_drive_outlasts_a_console_that_closes():
    class Closed(Game):
        def query(self, *arguments, **options):
            raise OSError("closed")
    game = Closed()
    seen = soak.drive(game, by_name("campaign-a10"), game.alive, Clock(), game.stop)
    assert seen["ticks"] == 0 and game.stopped == 1


def test_a_clean_run_passes(tmp_path):
    scenario = by_name("campaign-a10")
    out = write_log(tmp_path, recording("a10") + "game exit 0\n")
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert passed and line == f"tick {scenario.seconds * soak.TICKS}"


def test_a_failed_assertion_is_the_line_even_when_the_run_exits_cleanly(tmp_path):
    scenario = by_name("campaign-a10")
    log = ("12:00:01 loading\n12:00:09 EXCEPTION halt in units.c,#123: unit->unit.seat_index==NONE\n"
           "12:00:09 the game halted; its recent messages:\n")
    for status in (0, 1):
        passed, line = soak.verdict(scenario, status, write_log(tmp_path, log), played(scenario))
        assert not passed and line == "EXCEPTION halt in units.c,#123: unit->unit.seat_index==NONE"


def test_a_halt_with_no_assertion_and_a_crash_line(tmp_path):
    assert soak.halt_text("a\nthe game halted with no message\nb") == "the game halted with no message"
    assert soak.halt_text("a\nCRASH signal 11 at 0x1234\n").startswith("CRASH signal 11")
    assert soak.halt_text("crash reports: 5000 guest symbols, pid 12\ngame exit 0\n") is None


def test_failures_without_a_halt_message(tmp_path):
    scenario = by_name("campaign-a10")
    assert "never started" in soak.verdict(scenario, 1, tmp_path / "none", played(scenario))[1]
    out = write_log(tmp_path, "loading\n")
    assert "game exit None" in soak.verdict(scenario, 1, out, played(scenario))[1]
    assert "never gave the game's clock" in soak.verdict(scenario, 0, out, played(scenario, ticks=0))[1]
    passed, line = soak.verdict(scenario, 0, out, played(scenario, ticks=30))
    assert not passed and "30 of 3600 ticks" in line
    passed, line = soak.verdict(scenario, 0, out, played(scenario, sent=[]))
    assert not passed and soak.SKIP_CINEMATIC in line


def test_a_scenario_needs_its_log_lines(tmp_path):
    scenario = by_name("coop-split-a30")
    out = write_log(tmp_path, hosted("a30", 2, scenario, moving=(0, 1)))
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert not passed and "co-op" in line
    # the game's own lines are in stderr.log, the host's in ios-runtime.log: both are read
    (out / "stderr.log").write_text("halo-linux: network test: game 1, co-op\n")
    assert soak.verdict(scenario, 0, out, played(scenario))[0]
    checkpoint = by_name("checkpoint-b30")
    out = write_log(tmp_path / "checkpoint", recording("b30"))
    passed, line = soak.verdict(checkpoint, 0, out, played(checkpoint))
    assert not passed and "saved game" in line
    (out / "stderr.log").write_text("halo-linux: saved game: checkpoint, 1 bytes\n")
    assert soak.verdict(checkpoint, 0, out, played(checkpoint))[0]


@pytest.mark.parametrize("name", ["campaign-a10", "enemies2x-b30", "checkpoint-b30"])
def test_a_campaign_passes_only_if_its_level_ran_and_the_player_acted(tmp_path, name):
    scenario = by_name(name)
    level = scenario.level
    saved = "saved game: checkpoint, 1 bytes\n"
    # a game sitting in the menu has a clock that runs, and nothing else
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path / "menu", "main menu\n" + saved), played(scenario))
    assert not passed and f"{level} was played" in line
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path / "other", recording("d40") + saved), played(scenario))
    assert not passed and f"{level} was played" in line
    still = recording(level, places=1) + "debug.input_replay: route segment 0 tick 30 at 0.00,2.00,0.50 (bsp 0)\n" * 20
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path / "still", still + saved), played(scenario))
    assert not passed and "did not act" in line
    assert soak.verdict(scenario, 0, write_log(tmp_path / "walks", recording(level) + saved), played(scenario))[0]


def test_co_op_needs_both_players_on_its_level(tmp_path):
    scenario = by_name("coop-split-a30")
    game = "network test: game 1, co-op\n"
    for folder, log, said in (("alone", hosted("a30", 1, scenario), "1 of 2 players"),
                              ("idle", hosted("a30", 2, scenario), "player 1 hardly moved"),
                              ("elsewhere", hosted("b30", 2, scenario, moving=(0, 1)), "hosting a30")):
        passed, line = soak.verdict(scenario, 0, write_log(tmp_path / folder, log + game), played(scenario))
        assert not passed and said in line, folder


def roster(players, tick, moving=(0,)):
    """the host's roster line: the players in moving have walked on since the last one, the rest have not"""
    return f"halo-linux: network test: tick {tick}" + "".join(
        f" player {n}: ({tick / 30 if n in moving else 1.0} 2.0 3.0) s0 k0" for n in range(players))


def hosted(map_name, players, scenario, moving=(0,), before=()):
    """a host's log without "network test: starting the game" (the lobby's own countdown can start the match):
    before's player counts, then a roster of players each second up to the scenario's end"""
    end = scenario.seconds * soak.TICKS
    lines = [f"network test: hosting {map_name}"]
    counts = list(before) + [players] * 8
    lines += [roster(count, end - 30 * (len(counts) - 1 - n), moving) for n, count in enumerate(counts)]
    return "\n".join(lines) + "\n"


def test_a_full_match_passes_with_its_player_count(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    out = write_log(tmp_path, hosted("bloodgulch", 16, scenario, before=(4, 4)))
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert passed and line.endswith(", 16 players at the end")


def test_a_match_is_judged_by_its_last_roster_not_its_fullest(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    out = write_log(tmp_path, hosted("bloodgulch", 15, scenario, before=(4, 16, 16)))
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert not passed and "15 of 16 players" in line and "at most 16" in line


@pytest.mark.parametrize("players", [0, 4, 5, 15])
def test_a_match_short_of_players_fails(tmp_path, players):
    scenario = by_name("mp16-bloodgulch")
    log = hosted("bloodgulch", players, scenario) if players else "network test: hosting bloodgulch\n"
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path, log), played(scenario))
    assert not passed and "INCOMPLETE" not in line
    assert (f"{players} of 16 players" in line) if players else ("no roster" in line)


@pytest.mark.parametrize("late, passes", [(False, False), (True, True)])
def test_a_player_who_quit_before_the_end_is_not_counted(tmp_path, late, passes):
    """the host's roster goes on listing a player who left, as quit1 with his tick"""
    scenario = by_name("mp16-bloodgulch")
    quit_tick = scenario.least_ticks if late else 1000
    log = hosted("bloodgulch", 16, scenario)
    lines = [re.sub(r"(player (\d+): [^p]*? k0)", lambda found: found[1] + (
        " quit0/-1" if int(found[2]) < 13 else f" quit1/{quit_tick}"), line) for line in log.splitlines()]
    assert "quit1/" in lines[-1] and "quit0/-1" in lines[-1]
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path, "\n".join(lines) + "\n"), played(scenario))
    assert passed == passes and ("16 players at the end" if passes else "13 of 16 players") in line


def test_a_match_that_stopped_early_fails(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    log = "network test: hosting bloodgulch\n" + "\n".join(roster(16, 30 * n) for n in range(1, 9))
    passed, line = soak.verdict(scenario, 0, write_log(tmp_path, log), played(scenario))
    assert not passed and "did not run to the end" in line


class Runner:
    """mac_run.py as run_scenario sees it: it runs until it is told to end, and may refuse to"""

    def __init__(self, ends=True):
        self.returncode, self.ends, self.killed = None, ends, False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.ends and not self.killed:
            raise subprocess.TimeoutExpired("mac_run.py", timeout)
        self.returncode = 0
        return 0

    def kill(self):
        self.killed = True


class Running:
    """the game processes of a run"""

    def __init__(self, pids=()):
        self.pids, self.ended = list(pids), 0

    def running(self):
        return self.pids

    def note(self):
        pass

    def stop(self):
        pass

    def end(self):
        self.ended += 1


class Arguments:
    app, runner, maps, picture, symbols = Path("VISR.app"), "appkit", None, False, None


@pytest.fixture
def bare(monkeypatch, tmp_path):
    """run_scenario without a game: no console, and drive() sees a whole run"""
    monkeypatch.setattr(soak, "live_log", lambda app, runner: tmp_path / "data" / "stderr.log")
    monkeypatch.setattr(soak, "free_port", lambda: 1)
    monkeypatch.setattr(soak, "connect", lambda *arguments, **options: None)
    monkeypatch.setattr(soak, "drive", lambda console, scenario, *arguments: played(scenario))
    return tmp_path


@pytest.mark.parametrize("fault", [RuntimeError("broke"), KeyboardInterrupt()])
def test_a_failure_while_driving_still_ends_the_game_and_the_runner(bare, monkeypatch, fault):
    def drive(*arguments):
        raise fault
    monkeypatch.setattr(soak, "drive", drive)
    game, runner = Running(), Runner(ends=False)
    with pytest.raises(type(fault)):
        soak.run_scenario(by_name("campaign-a10"), bare / "out", Arguments, Clock(), lambda *a, **k: runner, game)
    assert game.ended == 1 and runner.killed


def test_a_runner_that_never_finishes_is_killed(bare):
    game, runner = Running(), Runner(ends=False)
    soak.run_scenario(by_name("campaign-a10"), bare / "out", Arguments, Clock(), lambda *a, **k: runner, game)
    assert game.ended == 1 and runner.killed


def test_a_stand_in_program_that_ignores_sigterm_is_killed(tmp_path):
    class Stubborn(Runner):
        def terminate(self):
            pass
    clock, program = Clock(), Stubborn(ends=False)
    host(tmp_path, "network test: hosting bloodgulch\n")
    helper = soak.StandIns(3, 100, tmp_path / "stand-ins.log", clock, tmp_path / "live.log",
                           popen=lambda *a, **k: program)
    helper.tend(0)
    helper.end()
    assert program.killed and helper.failure is None


def test_a_game_that_is_already_running_is_left_alone(bare):
    watched = bare / "data" / "stderr.log"
    watched.parent.mkdir()
    watched.write_text("the other game's log\n")
    game = Running(pids=[7])
    passed, line = soak.run_scenario(by_name("mp16-bloodgulch"), bare / "out", Arguments, Clock(), None, game)[:2]
    assert not passed and "already running" in line and game.ended == 0 and watched.is_file()


def test_an_earlier_runs_crash_is_not_reported_as_this_ones(bare):
    out = write_log(bare / "out", "EXCEPTION halt in units.c,#123: old\n")
    (out / "crash-reports").mkdir()
    (out / "crash-reports" / "old.ips").write_text("old")
    passed, line, frames = soak.run_scenario(by_name("campaign-a10"), out, Arguments, Clock(),
                                             lambda *a, **k: Runner(), Running())[:3]
    assert not passed and "never started" not in line and "old" not in line and frames == []
    assert not (out / "crash-reports").exists() and not (out / "ios-runtime.log").exists()


def test_the_consoles_tries_start_only_once_the_game_is_launched(monkeypatch):
    def refuse(*arguments, **options):
        raise OSError("refused")
    monkeypatch.setattr(soak.socket, "create_connection", refuse)
    clock = Clock()
    assert soak.connect(1, lambda: True, clock, tries=3, ready=lambda: clock.now() >= 500) is None
    assert 503 <= clock.now() <= 505


def test_results_are_written_as_each_scenario_ends(tmp_path, monkeypatch):
    def run(scenario, out, args, clock):
        if scenario.name == "campaign-a30":
            raise RuntimeError("broke")
        if scenario.name == "campaign-b30":
            saved = json.loads((tmp_path / "soak.json").read_text())
            assert [result["name"] for result in saved] == ["campaign-a10", "campaign-a30"]
            raise KeyboardInterrupt
        return True, "tick 1", [], 1.0, {}
    monkeypatch.setattr(soak, "run_scenario", run)
    monkeypatch.setattr(soak, "runner_app", lambda runner: Path("VISR.app"))
    names = ["campaign-a10", "campaign-a30", "campaign-b30", "campaign-c10"]
    order = [scenario.name for scenario in soak.chosen(soak.scenarios(), only=names)]
    assert order[:3] == names[:3], "the fake above goes by this order"
    code = soak.main(["--out", str(tmp_path)] + [word for name in names for word in ("--only", name)])
    results = json.loads((tmp_path / "soak.json").read_text())
    assert code == 130 and [result["passed"] for result in results] == [True, False, False]
    assert "the soak tool failed: RuntimeError: broke" == results[1]["text"] and results[2]["text"] == "interrupted"


def test_crashed_frames_keeps_the_heading_and_the_crashed_thread():
    lines = ["exception: EXC_BREAKPOINT SIGTRAP", "reason: units.c,#123", "thread 3 (crashed): game",
             *[f"  {index:2d}  0x{index:016x}  frame_{index}" for index in range(40)],
             "thread 0: main", "   0  0x0000000000000001  other"]
    kept = soak.crashed_frames(lines)
    assert kept[:3] == lines[:3]
    assert len(kept) == 3 + soak.FRAMES_SHOWN and kept[-1].endswith(f"frame_{soak.FRAMES_SHOWN - 1}")
    assert soak.crashed_frames(["exception: X", "thread 0: main", "   0  a"]) == ["exception: X"]


def test_backtrace_without_symbols_or_reports_is_empty(tmp_path):
    assert soak.backtrace(tmp_path, tmp_path / "no-such-symbols.txt") == []
    assert soak.backtrace(tmp_path, None) == []


def test_result_line_and_list(capsys):
    assert soak.result_line("campaign-a10", True, "tick 4500", 12.4) == "PASS campaign-a10 (12 s): tick 4500"
    assert soak.result_line("campaign-a10", False, "EXCEPTION halt in x.c,#1: y", 3).startswith("FAIL campaign-a10 (3 s): EXC")
    assert soak.main(["--list", "--set", "trial"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 6


@pytest.mark.parametrize("words, bound", [
    ([], [("127.0.0.2", system_link_bots.CLIENT_PORT), ("127.0.0.3", system_link_bots.CLIENT_PORT)]),
    (["--one-address"], [("127.0.0.1", 0), ("127.0.0.1", 0)]),
])
def test_one_address_puts_every_stand_in_machine_on_loopback(monkeypatch, words, bound):
    made = []

    class Stop(Exception):
        pass

    class Machine:
        def __init__(self, index, address, host, log, udp_port=system_link_bots.CLIENT_PORT):
            made.append((address, udp_port))

    def halt():
        raise Stop
    monkeypatch.setattr(system_link_bots, "Machine", Machine)
    monkeypatch.setattr(system_link_bots.selectors, "DefaultSelector", halt)
    monkeypatch.setattr(sys, "argv", ["system_link_bots.py", "--machines", "2"] + words)
    with pytest.raises(Stop):
        system_link_bots.main()
    assert made == bound
