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


def gate_first(text, name):
    """`name` asks the gate before it calls anything else (the main-thread hop aside)."""
    names = [called for called in probe_source.called_names(probe_source.body_in(text, name, THEATER))
             if called != "host_main_async"]
    return bool(names) and names[0] == GATE


def settle_body(text):
    return probe_source.mask(probe_source.body_in(text, SETTLE, THEATER), strings=False)


def settles_on_a_later_turn(body):
    return probe_source.calls_in_order(body, "dispatch_async(dispatch_get_main_queue()", "host_launch_gate_settle",
                                       "space_open", "window_park")


def test_space_open_and_window_park_ask_the_one_gate_first():
    text = probe_source.read(THEATER)
    for name in GATED:
        assert gate_first(text, name), f"{name} must ask {GATE} before anything else"


def test_the_gate_is_the_probed_c_gate():
    assert "host_launch_gate_defer" in probe_source.body(THEATER, GATE), \
        f"{GATE} must defer through host_launch_gate, which launch-gate-probe exercises"


def test_only_space_open_asks_swift_for_the_space():
    text = probe_source.read(THEATER)
    callers = [name for name, start, _, end in probe_source.definitions(text)
               if "host_theater_open" in probe_source.called_names(text[start:end]) and name != "host_theater_open"]
    assert callers == ["space_open"], f"the space opens only through space_open, not {callers}"


def test_the_settle_runs_the_waiting_work_on_a_later_main_queue_turn():
    body = settle_body(probe_source.read(THEATER))
    assert settles_on_a_later_turn(body), \
        f"{SETTLE} must settle the gate inside dispatch_async on the main queue, then open the space and park"
    # (host_main_async runs its work at once when the caller is on the main thread)
    for hop in ("host_main_sync", "host_main_async"):
        assert hop not in body, f"{SETTLE} must never run the waiting work inline"


def test_the_first_ready_presented_frame_settles_the_launch():
    probe_source.assert_reaches(DISPATCH, "data_updates_presented", SETTLE)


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
    skipped = probe_source.mutated(text, "if (launch_unsettled_defer(HOST_LAUNCH_PARK", "if (0 && (HOST_LAUNCH_PARK")
    assert not gate_first(skipped, "window_park")
    for name in GATED:
        body = probe_source.body_in(text, name, THEATER)
        early = body.replace("host_main_async(^{", "host_main_async(^{ host_theater_open();", 1)
        assert early != body and not gate_first(probe_source.mutated(text, body, early), name)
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
