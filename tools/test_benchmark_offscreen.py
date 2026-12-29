"""debug.benchmark_offscreen: honored only in a suite named at launch, and never waits on the display."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess

import pytest
from probekit import cc
from probe_timeouts import PROBE_RUN_SECONDS
from probekit import source

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("no C compiler")
    program = tmp_path_factory.mktemp("offscreen") / "probe"
    cc.build([ROOT / "port/ios/tests/benchmark_offscreen_probe.c"], output=program, std="c99",
             includes=[ROOT / "port/ios/host"], port_stubs=True)
    return program


def run_case(probe, name):
    result = subprocess.run([str(probe), name], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_offscreen_ignored_outside_suite(probe):
    run_case(probe, "ignored_outside_suite")


def test_offscreen_active_in_suite(probe):
    run_case(probe, "active_in_suite")


def test_offscreen_ignored_on_stereo(probe):
    run_case(probe, "ignored_on_stereo")


def present_function():
    # gpu_metal_present stamps the producer's streams around present_frame, which does the frame's work
    return source.function("port/ios/host/gpu_metal.m", "present_frame")


def test_offscreen_frame_skips_the_display():
    body = present_function()
    # every drawable, display wait and Present sits behind the offscreen check
    acquire = body.index("drawable = frame_held || gave_up ? nil :")
    guard = body.rindex("if (offscreen)", 0, acquire)
    assert "offscreen_target(" in body[guard:acquire]
    # (the cap's sleep is told to the pacer as the game's own hold)
    assert re.search(r"if \(!offscreen\)\s*\n\s*frame_pacer_frame_held\(host_frame_rate_limit\(\)\);", body)
    assert re.search(r"if \(!offscreen\)\s*\n\s*frame_context_wait\(frame_pacer_aimed\(&paced\)\);", body)
    # the frame's GPU time is still counted: the same command buffer commits
    assert "commit(YES);" in body[acquire:]


KERNEL = "port/linux/src/xbox_kernel.c"


def kernel_function(name):
    return source.function(KERNEL, name)


def test_offscreen_forces_fixed_timestep():
    assert source.reach_contains(KERNEL, "platform_fixed_timestep_launch", "host_benchmark_offscreen_request(")
    # a presented run takes the launch onto real time for a while
    assert source.reach_contains(KERNEL, "platform_fixed_timestep", "clock_realtime")


def test_clock_switch_keeps_worker_accounting():
    kernel = (ROOT / "port/linux/src/xbox_kernel.c").read_text()
    # the load barrier counts workers by the launch's decision, so a switch never leaves one counted busy
    for line in kernel.splitlines():
        if "workers_add(" in line or "BOOL tracked" in line or "BOOL park" in line:
            continue
        if "platform_fixed_timestep()" in line and ("suspended" in line or "thread_is_worker" in line):
            raise AssertionError(line)
    assert source.reach_contains(KERNEL, "platform_clock_realtime", "halo_main_time_restart();")
    switch = kernel_function("platform_clock_realtime")
    assert "clock_realtime_offset =" in switch and "clock_frames_offset" in switch


def test_unpresented_pass_moves_the_clock():
    body = source.function("source/main/main.c", "main_loop")
    # (a profiling build's scope may wrap the present: profile_scope(section, main_present_frame();))
    assert re.search(r"main_present_frame\(\);\)?\s*\}\s*else\s*\{[^}]*platform_clock_unpresented_frame\(\);", body)


def test_presented_runs_follow_the_host():
    suite = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    assert "if (host_benchmark_presented(on))\n\t\tplatform_clock_realtime(on);" in suite
    host = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    assert "finished->stage != 'P'" in host and 'record[@"reality_check"]' in host
    assert "plan.reality_checks = plan.mode == BENCHMARK_UNIFIED && !cost_suite && host_benchmark_offscreen_requested();" in host
    imports = (ROOT / "port/runtime/host_imports.list").read_text().split()
    assert "host_benchmark_presented" in imports


def test_offscreen_timing_basis_in_report():
    source = (ROOT / "port/ios/host/host_benchmark_presentation.m").read_text()
    assert 'result[@"timing_basis"]' in source


def test_offscreen_suite_quits_at_its_end():
    source = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    # a scripted launch quits; a tester build goes back to real time and its menu
    assert "#ifndef HALO_TESTER_BUILD\n        if (host_benchmark_offscreen_requested()) completion_screen_requested = 0;" in source
    assert "if(plan.mode==BENCHMARK_UNIFIED && completion_screen_requested) {" in source


def test_offscreen_window_has_a_wall_time_cap():
    host = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    assert "#define OFFSCREEN_WINDOW_WALL_SECONDS 60.0" in host
    # only offscreen frames are cut; the report says so and how much was measured
    assert "host_benchmark_offscreen_active() &&\n            CFAbsoluteTimeGetCurrent() - window_started_at >= window_wall_cap()" in host
    assert 'record[@"capped"]' in host and 'record[@"measured_ticks"]' in host
    # the cap is configurable (default 60 s, bounded), a signed case may set it, and the report names it
    assert 'host_config_real("debug.offscreen_window_wall_seconds", OFFSCREEN_WINDOW_WALL_SECONDS)' in host
    assert "fmin(OFFSCREEN_WINDOW_WALL_MAX, fmax(OFFSCREEN_WINDOW_WALL_MIN, seconds))" in host
    assert 'record[@"window_wall_cap_seconds"]' in host
    catalog = (ROOT / "port/ios/host/host_benchmark_catalog.m").read_text()
    assert '[name isEqual:@"debug.offscreen_window_wall_seconds"]' in catalog
    assert "real_number(value, 30.0, 1800.0, &real)" in catalog
    suite = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    assert "control == 6 && suite.state == suite_measuring" in suite
    assert "if (suite.capped || state.tick - (long)suite.opened_ticks >= (long)(suite.seconds * 30.0))" in suite


def test_offscreen_lead_in_skips_drawing_but_presents():
    main = (ROOT / "source/main/main.c").read_text()
    # the world goes undrawn, but the frame is still presented, so the suite, the replay and the clock go on
    assert re.search(r"if \(!benchmark_suite_skips_drawing\(\)\)\s*\n\s*main_game_render\(", main)
    suite = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    assert "#define DRAWN_LEAD_TICKS 300.0" in suite
    assert "return (suite.state == suite_lead || (suite.state == suite_measuring && suite.shot_pass)) && suite.skip_drawing;" in suite
    host = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    assert "presented=%d offscreen=%d" in host


@pytest.mark.parametrize("name", ["progress_format", "progress_visibility", "map_pictures_import"])
def test_native_progress(probe, name):
    run_case(probe, name)


def test_progress_for_all_offscreen_suites():
    host = (ROOT / "port/ios/host/host_benchmark.m").read_text()
    assert "plan.mode==BENCHMARK_UNIFIED || host_benchmark_offscreen_requested()" in host
    # The UI hides before the renderer can submit a presented frame, without a timer delay.
    switch = source.function("port/ios/host/host_benchmark.m", "host_benchmark_presented")
    assert switch.index("host_benchmark_overlay_presented(on)") < switch.index("host_gpu_benchmark_realtime(on)")
    ui = (ROOT / "port/ios/host/host_benchmark_page.m").read_text()
    assert "self.view.hidden=progress.presented!=0;" in ui
    assert "host_main_sync(update)" in ui
    assert "host_benchmark_progress_visible(&progress)" in ui
    assert "scheduledTimerWithTimeInterval:0.25" in ui
    assert "scroll.contentLayoutGuide" in ui and "screen.safeAreaLayoutGuide" in ui
    source.assert_reaches("port/ios/host/host_benchmark_page.m", "buildProgressScreen",
                          "_text_benchmark_keep_open")


def test_progress_phase_bridge():
    guest = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    for state, phase in [("loading", 0), ("lead", 1), ("measuring", 2)]:
        assert f"state == suite_{state}) host_benchmark_phase({phase})" in guest
    assert "host_benchmark_phase" in (ROOT / "port/runtime/host_imports.list").read_text().split()


def test_overlay_window_lifecycle(tmp_path):
    """Execute the production window code with an inactive launch scene on macOS."""
    import sys

    if sys.platform != "darwin":
        pytest.skip("Objective-C Foundation probe requires macOS")
    if not cc.available(apple=True):
        pytest.skip("no Objective-C compiler")
    production = source.region("port/ios/host/host_benchmark_page.m", "benchmark-overlay")
    template = (ROOT / "port/ios/tests/benchmark_overlay_probe.m").read_text()
    probe_file = tmp_path / "overlay.m"
    probe_file.write_text(template.replace("// PRODUCTION_OVERLAY", production))
    program = tmp_path / "overlay"
    cc.build([probe_file, ROOT / "port/ios/host/host_main_thread.c"], output=program, apple=True,
             includes=[ROOT / "port/ios/host"], options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"],
             host_stubs=True)
    subprocess.run([str(program)], check=True, timeout=PROBE_RUN_SECONDS)
