"""tools/compile_ledger.py reads the backend's ledger lines as it writes them, and its gate fails on any request in
play. The lines come from the ledger itself (port/ios/tests/compile_ledger_probe.c checks the same texts), so a
changed format fails here before a run's gate passes for the wrong reason: finding nothing."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import compile_ledger  # noqa: E402
from probekit import cc  # noqa: E402

PROGRAM = r"""
#include "metal_compile_ledger.h"
static struct metal_compile_ledger ledger = METAL_COMPILE_LEDGER_INITIALIZER;
static char text[8192];
static void note(int kind, const char *name) { if (metal_ledger_note(&ledger, kind, name, 0.0125, text, sizeof(text)) >= METAL_LEDGER_MENU) puts(text); }
static void frames(int count) { while (count--) if (metal_ledger_frame(&ledger, text, sizeof(text))) puts(text); }
static void context(int menu, const char *level) { if (metal_ledger_context(&ledger, menu, level, text, sizeof(text))) fputs(text, stdout); }
int main(int argc, char **argv)
{
	/* clean, dirty, or a rebuild: "early" before a frame of the level is shown, "late" after */
	int clean = argc > 1 && argv[1][0] != 'd', early = argc > 1 && argv[1][0] == 'e', late = argc > 1 && argv[1][0] == 'l';
	/* "flood": more early rebuild requests than a launch has event lines, then one late */
	int flood = argc > 1 && argv[1][0] == 'f', index;
	note(METAL_LEDGER_LIBRARY, "utilities");
	metal_ledger_warming(&ledger, 1); note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline"); metal_ledger_warming(&ledger, 0);
	context(1, "ui"); frames(700);
	metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_BEGIN); note(METAL_LEDGER_LIBRARY, "game-shader");
	context(0, "a10"); metal_ledger_screen(&ledger, METAL_LEDGER_SCREEN_FIRST_FRAME);
	if (early || late) { metal_ledger_rebuilding(&ledger, 1); metal_ledger_warming(&ledger, 1); note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline"); metal_ledger_warming(&ledger, 0); metal_ledger_rebuilding(&ledger, 0); }
	if (flood) { metal_ledger_rebuilding(&ledger, 1); for (index = 0; index < METAL_LEDGER_EVENTS + 90; index++) note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline"); metal_ledger_rebuilding(&ledger, 0); }
	frames(650);
	if (flood) { metal_ledger_rebuilding(&ledger, 1); note(METAL_LEDGER_RENDER_PIPELINE, "quad"); metal_ledger_rebuilding(&ledger, 0); }
	if (late) { metal_ledger_rebuilding(&ledger, 1); note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline"); note(METAL_LEDGER_RENDER_PIPELINE, "quad"); metal_ledger_rebuilding(&ledger, 0); }
	if (!clean) { note(METAL_LEDGER_RENDER_PIPELINE, "game-pipeline-hud"); note(METAL_LEDGER_FUNCTION, "anti-aliasing"); }
	frames(700);
	context(0, "b30"); frames(100); if (!clean) note(METAL_LEDGER_COMPUTE_PIPELINE, "ambient-occlusion");
	context(0, "a10"); frames(650);
	metal_ledger_table(&ledger, text, sizeof(text)); fputs(text, stdout);
	return 0;
}
"""


def ledger_lines(clean, mode=None):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "lines.c"
        source.write_text(PROGRAM)
        cc.build([source], output=source.with_suffix(""), includes=[ROOT / "port/ios/host"], options=["-O1", "-pthread"])
        output = subprocess.run([str(source.with_suffix("")), mode or ("clean" if clean else "dirty")], check=True, capture_output=True,
                                text=True).stdout
    # as a run's log has them: after a time stamp, among other lines
    return "\n".join(f"12:00:0{index % 10}.123 {line}" for index, line in enumerate(output.splitlines())) + "\nMetal: frames\n"


def test_the_ledger_counts_by_phase_under_the_sanitizers(tmp_path):
    """port/ios/tests/compile_ledger_probe.c: every request counted in the phase the game was in, from several
    threads (tools/test_metal_compile_calls.py keeps every request going through the ledger)"""
    probe = ROOT / "port/ios/tests/compile_ledger_probe.c"
    for name, options in (("address", {"sanitize": True}), ("thread", {"options": ["-O2", "-fsanitize=thread"]})):
        binary = tmp_path / f"compile-ledger-probe-{name}"
        cc.build([probe], output=binary, apple=True, includes=[ROOT / "port/ios/host"], extra_warnings=True, **options)
        assert "compile-ledger-probe: ok" in subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout


def test_a_run_without_requests_in_play_passes():
    ledger = compile_ledger.parse(ledger_lines(clean=True))
    assert compile_ledger.problems(ledger) == []
    assert ledger["levels"]["a10"]["play"]["frames"] >= 1800, ledger["levels"]
    assert sum(ledger["levels"]["a10"]["play"]["requests"].values()) == 0
    assert not ledger["events"]
    assert {"class": "game-shader", "phase": "load"}.items() <= {key: value for row in ledger["table"]
                                                                   if row["class"] == "game-shader" for key, value in row.items()}.items()


def test_a_request_in_play_fails_and_names_its_class():
    ledger = compile_ledger.parse(ledger_lines(clean=False))
    found = compile_ledger.problems(ledger)
    assert len(found) == 2, found
    assert any(re.match(r"a10: 2 compile requests in play \(1 anti-aliasing function, 1 game-pipeline-hud "
                        r"render-pipeline\)", problem) for problem in found), found
    # b30 was left before a summary was due: its request is known from its event alone
    assert any(problem.startswith("b30: 1 compile requests in play (1 ambient-occlusion compute-pipeline)") for problem in found)
    assert compile_ledger.classes(ledger, "play")[("game-pipeline-hud", "render-pipeline")] == 1
    # the level entered twice: its visits add up
    assert ledger["levels"]["a10"]["play"]["frames"] >= 1800


def test_a_list_built_again_fails_only_once_frames_of_the_level_were_shown():
    """the class: compiles the gate cannot see. A kept list built again for other formats was entered as a load, so
    a wait in the middle of play passed; it has its own phase, and its requests say how many frames were shown"""
    early = compile_ledger.parse(ledger_lines(True, "early"))
    assert compile_ledger.problems(early) == []
    assert [(event["phase"], event["frame"]) for event in early["events"]] == [("rebuild", 0)]
    assert sum(early["levels"]["a10"]["play"]["requests"].values()) == 0
    late = compile_ledger.parse(ledger_lines(True, "late"))
    assert compile_ledger.problems(late) == [
        "a10: 2 compile requests in a rebuild after frames of the level were shown (1 game-pipeline render-pipeline, "
        "1 quad render-pipeline)"]
    assert any(row["phase"] == "rebuild" and row["class"] == "quad" for row in late["table"])


def test_a_late_rebuild_fails_whatever_the_launch_logged_before_it():
    """the class: a verdict read from capped lines. More early requests than a launch has event lines used to leave
    none for a later one; the ledger counts late rebuilds itself and prints the count in the play summary"""
    text = ledger_lines(True, "flood")
    ledger = compile_ledger.parse(text)
    assert sum(event["frame"] == 0 for event in ledger["events"]) == 512, "the early events no longer reach the cap"
    assert compile_ledger.problems(ledger) == [
        "a10: 1 compile requests in a rebuild after frames of the level were shown (1 quad render-pipeline)"]
    # and with the late event's own line lost, the summary's count alone fails the run
    silent = compile_ledger.parse("\n".join(line for line in text.splitlines() if "class=quad" not in line or "event" not in line))
    assert compile_ledger.problems(silent) == ["a10: 1 compile requests in a rebuild after frames of the level were shown"]
    assert ledger["levels"]["a10"]["play"]["late_rebuilds"] == 1


def test_a_late_rebuild_on_a_level_with_menu_frames_only_fails():
    """the class: a count carried by one phase's summary alone. The main menu has no play summary, so its late
    rebuilds ride on the menu summary, and the reader takes the level's count from either"""
    text = ledger_lines(clean=True)
    line = next(line for line in reversed(text.splitlines()) if "summary level=ui phase=menu" in line)
    assert line.endswith(" late-rebuild=0"), "the menu summary no longer carries the level's late rebuilds"
    late = compile_ledger.parse(text.replace(line, line[:-1] + "1"))
    assert late["levels"]["ui"]["menu"]["late_rebuilds"] == 1
    assert compile_ledger.problems(late) == ["ui: 1 compile requests in a rebuild after frames of the level were shown"]


def test_a_run_that_never_reached_play_fails():
    text = "\n".join(line for line in ledger_lines(clean=True).splitlines() if "phase=play" not in line)
    found = compile_ledger.problems(compile_ledger.parse(text))
    assert found and "proves nothing" in found[0]
    assert compile_ledger.problems(compile_ledger.parse("no ledger here\n"))


def test_the_menu_counts_only_when_asked():
    text = ledger_lines(clean=True) + ("compile ledger: event level=ui phase=menu kind=render-pipeline class=quad ms=1.00 frame=3\n")
    ledger = compile_ledger.parse(text)
    assert compile_ledger.problems(ledger) == []
    assert any(problem.startswith("ui: 1 compile requests in menu") for problem in compile_ledger.problems(ledger, menu=True))


def test_a_request_before_any_map_is_loaded_fails_and_names_the_clear_pipeline():
    """the class: a draw made before any map's list is warmed. It fails a run whether or not the menu counts, and a
    request once a map is loaded still counts only when asked"""
    before = ("compile ledger: event level=none phase=menu kind=library class=game-shader ms=380.00 frame=1\n"
              "compile ledger: event level=none phase=menu kind=render-pipeline class=clear ms=1.80 frame=1\n")
    ledger = compile_ledger.parse(ledger_lines(clean=True) + before)
    assert compile_ledger.problems(ledger) == [
        "2 compile requests on a frame drawn before any map was loaded (1 clear render-pipeline, 1 game-shader library)"]
    in_load = "compile ledger: event level=none phase=load kind=library class=game-shader ms=380.00 frame=0\n"
    assert compile_ledger.problems(compile_ledger.parse(ledger_lines(clean=True) + in_load)) == []


def test_missed_list_lines_are_kept():
    ledger = compile_ledger.parse("shader list a10: made while drawing: pipeline 13f0.1.0 4328 1 4 5 0 7 0 0 0404 4 5\n")
    assert ledger["made"] == [{"level": "a10", "kind": "pipeline", "record": "13f0.1.0 4328 1 4 5 0 7 0 0 0404 4 5"}]
