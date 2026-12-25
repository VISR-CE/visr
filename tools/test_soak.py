"""tools/soak.py without the game: its scenarios, the runs it asks mac_run.py for, how it drives the script
console, and how it reads a finished run's logs into one line."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import soak  # noqa: E402


class Clock:
    def __init__(self):
        self.time = 0.0

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds


class Game:
    """a script console whose clock advances `rate` ticks per query, ends at `last`, and obeys a revert"""

    def __init__(self, rate=150, last=4000, reverts=True, save_tick=None):
        self.tick, self.rate, self.last, self.reverts = 0, rate, last, reverts
        self.saved = save_tick
        self.elapsed = 0
        self.sent = []

    def alive(self):
        return self.elapsed < self.last

    def query(self, expression, clock, timeout=3.0, numeric=False):
        assert expression == "(game_time)"
        self.tick += self.rate
        self.elapsed += self.rate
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
            "reverted": True if any(step.reverts for step in scenario.steps) else None}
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
        assert command[command.index("--exit-after") + 1] == str(scenario.seconds)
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
    game = Game(rate=150, last=3300)
    seen = soak.drive(game, scenario, game.alive, Clock())
    assert game.sent == [soak.SKIP_CINEMATIC, soak.SAVE, soak.REVERT]
    assert seen["sent"] == game.sent and seen["reverted"] is True
    assert seen["ticks"] >= 70 * soak.TICKS


def test_drive_reports_a_revert_that_did_nothing():
    scenario = by_name("checkpoint-b30")
    game = Game(rate=150, last=3300, reverts=False)
    seen = soak.drive(game, scenario, game.alive, Clock())
    assert seen["reverted"] is False
    passed, line = soak.verdict(scenario, 0, Path("nowhere"), seen)
    assert not passed


def test_drive_stops_when_the_console_closes():
    class Closed(Game):
        def query(self, *arguments, **options):
            raise OSError("closed")
    game = Closed()
    assert soak.drive(game, by_name("campaign-a10"), game.alive, Clock())["ticks"] == 0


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
    assert "never started" in soak.verdict(scenario, 1, tmp_path / "none", None)[1]
    out = write_log(tmp_path, "loading\n")
    assert "game exit None" in soak.verdict(scenario, 1, out, played(scenario))[1]
    assert soak.verdict(scenario, 0, out, None) == (False, "the script console never answered")
    passed, line = soak.verdict(scenario, 0, out, played(scenario, ticks=30))
    assert not passed and "did not play" in line
    passed, line = soak.verdict(scenario, 0, out, played(scenario, sent=[]))
    assert not passed and soak.SKIP_CINEMATIC in line


def test_a_scenario_needs_its_log_lines(tmp_path):
    scenario = by_name("coop-split-a30")
    out = write_log(tmp_path, "network test: hosting\n")
    passed, line = soak.verdict(scenario, 0, out, played(scenario))
    assert not passed and "co-op" in line
    out = write_log(tmp_path, "network test: game 1, co-op\nnetwork test: starting the game\n")
    assert soak.verdict(scenario, 0, out, played(scenario))[0]
    checkpoint = by_name("checkpoint-b30")
    assert not soak.verdict(checkpoint, 0, out, played(checkpoint))[0]


def test_a_smaller_match_says_so_and_strict_fails_it(tmp_path):
    scenario = by_name("mp16-bloodgulch")
    out = write_log(tmp_path, "network test: starting the game\n")
    passed, line = soak.verdict(scenario, 0, out, played(scenario), stand_ins=12)
    assert passed and line.endswith("16 players")
    passed, line = soak.verdict(scenario, 0, out, played(scenario), stand_ins=1)
    assert passed and "REDUCED to 5 of 16 players" in line
    passed, line = soak.verdict(scenario, 0, out, played(scenario), stand_ins=1, strict=True)
    assert not passed and "5 of 16 players" in line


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
