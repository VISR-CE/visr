"""tools/soak.py without the game: its scenarios, the runs it asks mac_run.py for, how it drives the script
console, and how it reads a finished run's logs into one line."""
import json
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


def test_stand_in_command_and_loopback_count():
    command = soak.stand_in_command(12, 170)
    assert command[command.index("--machines") + 1] == "12"
    assert command[command.index("--first-address") + 1] == "127.0.0.2"
    assert soak.loopback_addresses(12, bindable=lambda address: address in ("127.0.0.2", "127.0.0.3", "127.0.0.5")) == 2
    assert soak.loopback_addresses(12, bindable=lambda address: True) == 12
    assert soak.loopback_addresses(12, bindable=lambda address: False) == 0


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
    passed, line = soak.verdict(scenario, 0, match_log(tmp_path, roster(4)), played(scenario), stand_ins=3,
                                helper_failure=helper.failure)
    assert not passed and line == helper.failure
    coop = by_name("coop-split-a30")
    assert soak.verdict(coop, 0, match_log(tmp_path), played(coop), helper_failure="no host")[1] == "no host"


def test_no_stand_ins_wanted_starts_nothing(tmp_path):
    clock = Clock()
    helper, started = stand_ins(tmp_path, clock, lambda: True, machines=0)
    helper.tend(0)
    assert not started and helper.failure is None


def test_says_reads_the_live_log(tmp_path):
    assert not soak.says(tmp_path / "stderr.log", soak.HOSTING)
    (tmp_path / "stderr.log").write_text("halo-linux: network test: hosting bloodgulch\n")
    assert soak.says(tmp_path / "stderr.log", soak.HOSTING)


def test_stop_app_signals_only_the_runner_app():
    calls = []
    soak.stop_app(Path("/somewhere/build/VISR.app"), run=calls.append)
    assert calls[0][:3] == ["pkill", "-TERM", "-f"] and calls[0][3].endswith("Contents/MacOS/VISR") and "/somewhere/build/" in calls[0][3]


def test_drive_reports_a_revert_that_did_nothing():
    scenario = by_name("checkpoint-b30")
    game = Game(rate=150, reverts=False)
    seen = soak.drive(game, scenario, game.alive, Clock(), game.stop)
    assert seen["reverted"] is False
    passed, line = soak.verdict(scenario, 0, Path("nowhere"), seen)
    assert not passed


def test_drive_outlasts_a_console_that_closes():
    class Closed(Game):
        def query(self, *arguments, **options):
            raise OSError("closed")
    game = Closed()
    seen = soak.drive(game, by_name("campaign-a10"), game.alive, Clock(), game.stop)
    assert seen["ticks"] == 0 and game.stopped == 1


def test_a_clean_run_passes(tmp_path):
    scenario = by_name("campaign-a10")
    out = write_log(tmp_path, "level loaded\ngame exit 0\n")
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
    assert not passed and "tick 30 of 3600" in line
    passed, line = soak.verdict(scenario, 0, out, played(scenario, sent=[]))
    assert not passed and soak.SKIP_CINEMATIC in line


def test_a_scenario_needs_its_log_lines(tmp_path):
    scenario = by_name("coop-split-a30")
    out = write_log(tmp_path, "network test: hosting\n")
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert not passed and "co-op" in line
    # the game's own lines are in stderr.log, the host's in ios-runtime.log: both are read
    # asking for the start is no proof of a game, and a game needs no such line: the tick line with players is
    (out / "stderr.log").write_text("halo-linux: network test: game 1, co-op\nhalo-linux: network test: starting the game\n")
    assert not soak.verdict(scenario, 0, out, played(scenario))[0]
    (out / "stderr.log").write_text("halo-linux: network test: game 1, co-op\n" + roster(2) + "\n")
    assert soak.verdict(scenario, 0, out, played(scenario))[0]
    checkpoint = by_name("checkpoint-b30")
    assert not soak.verdict(checkpoint, 0, out, played(checkpoint))[0]


def roster(players, tick=900):
    return f"halo-linux: network test: tick {tick}" + "".join(f" player {n}: (1.0 2.0 3.0) s0 k0" for n in range(players))


def match_log(folder, *rosters):
    """a host's log without "network test: starting the game": the lobby's own countdown can start the match"""
    return write_log(folder, "network test: hosting\n" + "\n".join(rosters) + "\n")


def test_players_are_counted_from_the_hosts_roster():
    assert soak.players_joined("no roster here\n") == 0
    assert soak.players_joined(roster(4)) == 4
    # the most at any tick: machines join after the first line
    assert soak.players_joined(roster(4, 30) + "\n" + roster(16, 60) + "\n" + roster(15, 90)) == 16
    # other lines that say "player" are not the roster
    assert soak.players_joined("network test: player 0 is named Player\nnetwork test: player 1 is named P2\n") == 0


def test_a_full_match_passes_with_its_player_count(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    passed, line = soak.verdict(scenario, 0, match_log(tmp_path, roster(16)), played(scenario), stand_ins=12)
    assert passed and line.endswith(", 16 players") and "INCOMPLETE" not in line


def test_stand_ins_that_never_joined_fail_the_match(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    # the second trial: one stand-in started, the host's roster only ever had its own four players
    passed, line = soak.verdict(scenario, 0, match_log(tmp_path, roster(4)), played(scenario), stand_ins=1)
    assert not passed and "4 of the 5 players started" in line and "0 of 1 stand-in machines joined" in line
    passed, line = soak.verdict(scenario, 0, match_log(tmp_path, roster(9)), played(scenario), stand_ins=12)
    assert not passed and "9 of the 16 players started" in line and "5 of 12 stand-in machines joined" in line
    # no roster at all is no players
    passed, line = soak.verdict(scenario, 0, match_log(tmp_path), played(scenario), stand_ins=12)
    assert not passed and "0 of the 16 players" in line


def test_a_match_short_of_addresses_is_incomplete_and_strict_fails_it(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    out = match_log(tmp_path, roster(5))
    passed, line = soak.verdict(scenario, 0, out, played(scenario), stand_ins=1)
    assert passed and "INCOMPLETE, 5 of 16 players" in line and "1 of the 12 loopback addresses" in line
    passed, line = soak.verdict(scenario, 0, out, played(scenario), stand_ins=1, strict=True)
    assert not passed and "INCOMPLETE, 5 of 16 players" in line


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


def test_the_tool_names_nothing_private():
    text = (Path(soak.__file__)).read_text()
    assert "/Users/" not in text and "192.168." not in text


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
