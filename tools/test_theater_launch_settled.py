"""visionOS: the immersive space never opens and the game's window is never put away before the first level is ready.

The class: the main thread blocked for seconds on visionOS while the immersive space is the app's only scene, which
the system answers by killing the app for an unresponsive scene. A map's first load blocks the main thread (the
guest runs there), so opening the space or parking the launch window before that load finishes kills the app at
launch. Both actions pass one gate, `launch_unsettled_defer`, which holds them until `host_theater_launch_settled`
runs; the guest signals that through `host_level_ready` at the end of every map load.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

THEATER = "port/ios/host/host_theater.m"
HOST_MAIN = "port/ios/host/host_main.m"
MAIN = "source/main/main.c"
GATE = "launch_unsettled_defer"
GATED = ("space_open", "window_park")
SETTLE = "host_theater_launch_settled"


def first_call(path, name):
    names = probe_source.called_names(probe_source.body(path, name))
    return names[0] if names else None


def settled_writers(text):
    """The functions in `text` that set the launch-settled mark."""
    masked = probe_source.mask(text)
    writers = set()
    for name, start, _, end in probe_source.definitions(text):
        if re.search(r"\blaunch_settled\s*=(?!=)", masked[start:end]):
            writers.add(name)
    return writers


def test_space_open_and_window_park_start_at_the_one_gate():
    for name in GATED:
        assert first_call(THEATER, name) == GATE, f"{name} must ask {GATE} before anything else"


def test_only_space_open_asks_swift_for_the_space():
    text = probe_source.read(THEATER)
    callers = [name for name, start, _, end in probe_source.definitions(text)
               if "host_theater_open" in probe_source.called_names(text[start:end]) and name != "host_theater_open"]
    assert callers == ["space_open"], f"the space opens only through space_open, not {callers}"


def test_only_the_settle_hook_sets_the_mark():
    assert settled_writers(probe_source.read(THEATER)) == {SETTLE}


def test_every_map_load_tells_the_host_its_level_is_ready():
    probe_source.assert_reaches(MAIN, "main_new_map", "host_level_ready")
    probe_source.assert_reaches(HOST_MAIN, "host_level_ready", SETTLE)
    imports = (ROOT / "port/runtime/host_imports.list").read_text().split()
    assert "host_level_ready" in imports, "the guest image cannot reach a host hook missing from host_imports.list"


def test_the_guards_catch_their_mutations():
    with probe_source.mutating(THEATER, "if (launch_unsettled_defer(&launch_deferred_open", "if (0 && (&launch_deferred_open"):
        assert first_call(THEATER, "space_open") != GATE
    text = probe_source.read(THEATER)
    stray = probe_source.mutated(text, "static void window_unpark(void)\n{",
                                 "static void window_unpark(void)\n{\n\tlaunch_settled = YES;")
    assert settled_writers(stray) == {SETTLE, "window_unpark"}
