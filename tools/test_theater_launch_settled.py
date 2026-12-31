"""visionOS: the immersive space never opens and the game's window is never put away before the launch settles.

The class: the main thread blocked for seconds on visionOS while the immersive space is the app's only scene, which
the system answers by killing the app for an unresponsive scene. The first map load blocks the main thread (the guest
runs there unless the game has its own thread), so opening the space or parking the launch window before it finishes
kills the app at launch. Both actions pass one gate, `launch_unsettled_defer`, built on the pure-C `host_launch_gate`,
whose behavior (defer before the settle, run once after it, nothing after a cancel) is proved by
`port/ios/tests/launch_gate_probe.c`, built and run here. These checks hold the wiring around it: both actions ask the gate first, the first ready presented
frame and a render replay settle the launch, the waiting work runs on a later main-queue turn, and leaving VR drops it.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

THEATER = "port/ios/host/host_theater.m"
DISPATCH = "port/ios/host/host_gpu_dispatch.c"
REPLAY = "port/ios/host/host_render_replay.c"
GATE = "launch_unsettled_defer"
GATED = ("space_open", "window_park")
SETTLE = "host_theater_launch_settled"
HIDES_WINDOW = r"\bwindow_hidden\s*\(\s*YES\s*\)"
CLOSES_SCENE = r"\brequestSceneSessionDestruction\b"
# what must wait for the launch: opening the space, hiding the window, closing its scene
HELD_BACK = re.compile(rf"\bhost_theater_open\s*\(|{HIDES_WINDOW}|{CLOSES_SCENE}")
# the gate as an `if` of its own whose branch always returns, after nothing but plain statements
GUARD = re.compile(rf"(?<=[{{;}}])\s*if\s*\(\s*(?P<gate>{GATE}\s*\([^()]*\))\s*\)\s*"
                   r"(?:return\s*;|\{(?:(?!\b(?:if|else|for|while|switch)\b)[^{}])*\breturn\s*;\s*\})")


def gate_guards(text, name):
    """`name` returns when the gate defers, and does so ahead of everything the gate holds back.

    The return value counts: a bare call to the gate, or one whose answer is dropped, guards nothing. Calls that are not
    in `HELD_BACK` (a log line, say) may come first.
    """
    body = probe_source.mask(probe_source.body_in(text, name, THEATER))
    held = [match.start() for match in HELD_BACK.finditer(body)]
    guard = GUARD.search(body)
    if not held or not guard or guard.end() > min(held):
        return False
    # the guard's own block encloses every held-back call: a guard inside a narrower `if` covers only that branch
    for position in held:
        depth = 0
        for character in body[guard.end():position]:
            depth += {"{": 1, "}": -1}.get(character, 0)
            if depth < 0:
                return False
    return True


def callers_of(text, pattern):
    """The functions of the file whose code matches the pattern, in order."""
    return [name for name, _, brace, end in probe_source.definitions(text)
            if re.search(pattern, probe_source.mask(text[brace:end]))]


def conditions_around(text, call):
    """The preprocessor conditions the one call of `call` sits under, outermost first; an #else reads as `!(...)`."""
    stack, found = [], []
    for line in probe_source.mask(text).splitlines():
        directive = re.match(r"\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b\s*(.*)", line)
        if directive:
            word, rest = directive[1], directive[2].strip()
            if word in ("if", "ifdef", "ifndef"):
                stack.append(rest if word == "if" else ("" if word == "ifdef" else "!") + f"defined({rest})")
            elif word == "endif":
                stack.pop()
            else:
                stack[-1] = f"!({stack[-1]})" + (f" && {rest}" if word == "elif" else "")
        elif re.search(rf"\b{call}\s*\(\s*\)\s*;", line):
            found.append(list(stack))
    assert len(found) == 1, f"expected one call of {call}, found {len(found)}"
    return found[0]


def settle_body(text):
    return probe_source.mask(probe_source.body_in(text, SETTLE, THEATER), strings=False)


def settles_on_a_later_turn(body):
    return probe_source.calls_in_order(body, "dispatch_async(dispatch_get_main_queue()", "host_launch_gate_settle",
                                       "space_open", "window_park")


def test_space_open_and_window_park_wait_for_the_one_gate():
    text = probe_source.read(THEATER)
    for name in GATED:
        assert gate_guards(text, name), f"{name} must return when {GATE} defers, before it acts"


def test_the_gate_is_the_probed_c_gate():
    assert "host_launch_gate_defer" in probe_source.body(THEATER, GATE), \
        f"{GATE} must defer through host_launch_gate, which launch-gate-probe exercises"


def test_only_space_open_asks_swift_for_the_space():
    callers = callers_of(probe_source.read(THEATER), r"\bhost_theater_open\s*\(")
    assert callers == ["space_open"], f"the space opens only through space_open, not {callers}"


def test_only_window_park_puts_the_game_window_away():
    text = probe_source.read(THEATER)
    assert callers_of(text, HIDES_WINDOW) == ["window_park"]
    # scenes_close closes the scenes its caller picks (the space, spare windows), so it never waits for the launch
    assert callers_of(text, CLOSES_SCENE) == ["window_park", "scenes_close"], \
        "a scene closes only in window_park, behind the gate, or through scenes_close"


def test_the_settle_runs_the_waiting_work_on_a_later_main_queue_turn():
    body = settle_body(probe_source.read(THEATER))
    assert settles_on_a_later_turn(body), \
        f"{SETTLE} must settle the gate inside dispatch_async on the main queue, then open the space and park"
    # (host_main_async runs its work at once when the caller is on the main thread)
    for hop in ("host_main_sync", "host_main_async"):
        assert hop not in body, f"{SETTLE} must never run the waiting work inline"


def test_the_first_ready_presented_frame_settles_the_launch():
    probe_source.assert_reaches(DISPATCH, "data_updates_presented", SETTLE)
    assert conditions_around(probe_source.read(DISPATCH), SETTLE) == ["TARGET_OS_VISION"], \
        "the settle call must be compiled on visionOS"


def test_a_render_replay_settles_before_it_holds_the_main_thread():
    assert probe_source.calls_in_order(probe_source.body(REPLAY, "host_render_replay"), SETTLE, "gpu_replay_run")


def test_leaving_vr_drops_what_waited():
    probe_source.assert_reaches(THEATER, "host_theater_close", "host_launch_gate_cancel")


def test_the_gate_defers_until_the_settle_runs_once_and_drops_canceled_work():
    with tempfile.TemporaryDirectory(prefix="launch-gate-") as tmp:
        binary = Path(tmp) / "launch-gate-probe"
        cc.build([ROOT / "port/ios/tests/launch_gate_probe.c", ROOT / "port/ios/host/host_launch_gate.c"],
                 output=binary, sanitize=True, includes=[ROOT / "port/ios/host"])
        run = subprocess.run([str(binary)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "launch-gate-probe: ok" in run.stdout


def test_the_guards_catch_their_mutations():
    text = probe_source.read(THEATER)
    for name in GATED:
        body = probe_source.body_in(text, name, THEATER)
        guard = GUARD.search(body)
        faults = {"the gate's answer is ignored": body.replace(guard[0], guard["gate"] + ";"),
                  "the gate is gone": body.replace(guard[0], ""),
                  "the guard covers one branch": body.replace(guard[0], "if (parked_window) { " + guard[0] + " }"),
                  "the window goes before the gate": body.replace(guard[0], "window_hidden(YES); " + guard[0])}
        for what, faulty in faults.items():
            assert faulty != body and not gate_guards(probe_source.mutated(text, body, faulty), name), (name, what)
        harmless = body.replace(guard[0], 'host_logf(HOST_LOG_INFO, "theater: asked"); ' + guard[0])
        assert gate_guards(probe_source.mutated(text, body, harmless), name), f"{name}: a log line is harmless"
    dispatch = probe_source.read(DISPATCH)
    assert conditions_around(re.sub(rf"#if TARGET_OS_VISION(?=[^#]*{SETTLE})", "#if !TARGET_OS_VISION", dispatch),
                             SETTLE) == ["!TARGET_OS_VISION"]
    inline = probe_source.mutated(text, "dispatch_async(dispatch_get_main_queue(), ^{\n\t\tunsigned run",
                                  "host_main_sync(^{\n\t\tunsigned run")
    assert not settles_on_a_later_turn(settle_body(inline))
    with probe_source.mutating(DISPATCH, "        host_theater_launch_settled();\n", "\n"):
        try:
            probe_source.assert_reaches(DISPATCH, "data_updates_presented", SETTLE)
        except AssertionError:
            pass
        else:
            raise AssertionError("dropping the settle from data_updates_presented went unnoticed")
