#!/usr/bin/env python3
"""Run the asset-free Python/tooling checks used by GitHub Actions.

Native Apple probes run separately through ios_test.py. ``--apple`` runs the
files whose tests skip themselves without Apple's tools, on a Mac, and
``--guest-build`` the tests that read a configured guest build. Every one of these,
and ``--linux``, fails when a test skips itself, except the tests ALLOWED_SKIPS
lets the Linux jobs skip. The extracted-source
harness (tools/harness) needs a 32-bit C runtime and runs as its own job in
ci.yml. ``--shard N/M`` runs one of M parts of the suite, balanced by
ci_test_weights.json; with no argument everything runs. See docs/ci.md.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree

ROOT = Path(__file__).resolve().parents[1]
# These compile through xcrun and run in native Apple test jobs.
APPLE_PROBES = {
    "test_controller_glyphs.py",
    "test_controller_glyph_raster.py",
    "test_astc_rewrite.py",
    "test_astc_encode.py",
    "test_host_stubs.py",
    "test_benchmark_menu.py",
    "test_frame_workgroup_uikit.py",
    "test_menu_cancel.py",
    "test_menu_builder_loads.py",
    "test_menu_display_rate.py",
    "test_loading_progress.py",
    "test_replay_control.py",
    "test_network_light_state.py",
    "test_network_shader_warmup.py",
    "test_shader_list_warmup.py",
    "test_shader_list_record.py",
    "test_metal_border.py",
    "test_checkpoint_timing.py",
    "test_portal_clip_nan.py",
    "test_dead_spectator_head.py",
    "test_stereo_passenger.py",
    "test_stereo_scope_guest.py",
    "test_tag_loaded_null.py",
}
# These are standalone programs, not pytest modules.
STANDALONE = {"test_death_timing.py", "test_light_storage.py", "test_text_scale_clip.py"}
# The ones that link and run a 32-bit x86 Linux program. `--apple` runs the others on a Mac too.
LINUX_ONLY = {"test_light_storage.py"}
# The ones that compile through xcrun.
MAC_ONLY = {"test_text_scale_clip.py"}


STRICT = ROOT / "tools/probekit/strict"
# Measured seconds per test file (Python 3.11 on the CI runner), used only to balance `--shard`. A file that is not listed,
# including every new one, still runs: it counts as DEFAULT_WEIGHT. Refresh from the `tooling-python-*` JUnit reports when
# the parts drift apart.
WEIGHTS = ROOT / "tools/ci_test_weights.json"
DEFAULT_WEIGHT = 0.3


def test_files() -> list[str]:
    return sorted(str(path.relative_to(ROOT)) for path in (ROOT / "tools").glob("test_*.py")
                  if path.name not in APPLE_PROBES | STANDALONE)


# Files with a test that skips itself anywhere but on a Mac, or without a tool only the Apple job installs, which no other step of the Apple job runs.
# test_every_test_runs.py fails when a file with such a skip is missing here.
APPLE_FILES = (
    "test_app_version.py",
    "test_array_bounds.py",
    "test_benchmark_graphics_state.py",
    "test_benchmark_host_mp_scenes.py",
    "test_benchmark_offscreen.py",
    "test_benchmark_report_fields.py",
    "test_benchmark_report_metadata.py",
    "test_benchmark_upscaler.py",
    "test_c_locale.py",
    "test_cloud_saves_preferences.py",
    "test_cloud_state_write_error.py",
    "test_compile_ledger.py",
    "test_console_config.py",
    "test_draw_layers.py",
    "test_draw_roles.py",
    "test_dsound_mixer.py",
    "test_frame_timeline.py",
    "test_graphics_modes.py",
    "test_harness_tmp_clean.py",
    "test_hdr_gate_and_limit.py",
    "test_hdr_light_arithmetic.py",
    "test_hdr_quad.py",
    "test_hdr_report.py",
    "test_lifecycle_scene.py",
    "test_linux_strict.py",
    "test_log_private_text.py",
    "test_look_hold.py",
    "test_macos_pause.py",
    "test_menu_build_number.py",
    "test_menu_delete.py",
    "test_menu_input_switch.py",
    "test_menu_line_text.py",
    "test_menu_row_bands.py",
    "test_menu_row_conditions.py",
    "test_menu_text_prompt_wait.py",
    "test_number_locale.py",
    "test_present_stall.py",
    "test_quit_fallback.py",
    "test_release_unsigned.py",
    "test_report_text.py",
    "test_secondary_drawables.py",
    "test_settings_profile_prompt.py",
    "test_sim_experiments.py",
    "test_spatial_second_controller.py",
    "test_test_input_exit.py",
    "test_theater_frame_finished.py",
    "test_theater_window_returns.py",
    "test_traced_shadows.py",
    "test_tv_upload.py",
)


# Files with such a skip that another step of the Apple job runs by name (ios_test.py, run_tests.py or ios.yml).
OTHER_APPLE_RUNS = (
    "test_host_syntax_check.py",
    "test_loading_cadence.py",
    "test_menu_art_decode.py",
    "test_menu_patches.py",
    "test_render_replay.py",
)

# Tests that read a configured guest build. The iOS workflow runs them with --guest-build once it has made one.
GUEST_BUILD_TESTS = (
    "test_array_bounds.py::test_every_configured_guest_compile_of_our_own_refuses_it",
    "test_profile.py::test_new_files_are_empty_in_a_normal_build",
    "test_profile.py::test_normal_build_has_no_profiling_symbols",
)
GUEST_OBJECTS = "build/ios/guest/obj"

# Test, without its parameters, and why the Linux jobs may skip it. Any other skip fails them, unless the Apple job
# runs the test. Add a test here only when no job can run it: a missing tool belongs in ci.yml instead.
GAME_FILES = "reads the game's own files, which CI does not have"
ALLOWED_SKIPS = {
    "test_cache_file_formats.py::test_real_maps_convert_as_recorded": GAME_FILES,
    "test_cache_file_formats.py::test_real_maps_every_stock_map_loads_with_a_matching_checksum": GAME_FILES,
    "test_cache_file_formats.py::test_real_maps_opensauce_caches_are_recognized": GAME_FILES,
    "test_cache_file_formats.py::test_real_maps_resource_maps_are_valid": GAME_FILES,
    "test_disc_text_redirect_table.py::test_the_disc_maps_hold_no_other_console_text": GAME_FILES,
    "test_guest_signatures.py::test_the_configured_guest_declares_every_function_as_it_is_defined":
        "the iOS workflow runs the same check on its guest build (guest_signatures.py --check)",
    "test_linux_port.py::test_custom_edition_loader_and_validator_survive_damaged_maps": GAME_FILES,
    "test_linux_port.py::test_custom_edition_maps_are_loaded_and_checked": GAME_FILES,
    "test_linux_port.py::test_p2p_signatures_and_listings": "needs a configured Linux build, which no job makes",
    "test_linux_port.py::test_retail_maps_need_no_corrections": GAME_FILES,
    "test_linux_port.py::test_tag_validator_survives_damaged_maps": GAME_FILES,
    "test_map_share_send.py::test_real_maps_none_is_sent_under_any_name": GAME_FILES,
    "test_no_private_paths.py::test_tree_has_no_private_terms": "the list of private terms is itself private",
    "test_path_open_edges.py::test_the_stock_maps_have_no_open_edge": GAME_FILES,
    "test_perf_compare_sheet.py::test_rendered_mermaid_svgs_preserve_wrapped_axis_labels":
        "needs a browser (playwright); build_site.py --check covers the committed pictures",
    "test_profile.py::test_normal_build_preprocesses_as_before": "compares with a revision named in HALO_PROFILE_BASE",
    "test_profile.py::test_written_parts_import_in_perfetto": "needs Perfetto's trace processor",
    "test_text_filter_terms.py::test_maps_hide_nothing_by_default": GAME_FILES,
    "test_text_filter_terms.py::test_table_made_again": "needs the word list the table was made from (HALO_SURGE_CSV)",
    "test_touch_menu_rows.py::test_dropdown_art_can_be_regenerated": "needs rsvg-convert; the art it makes is committed",
    "test_ui_map_tags.py::test_real_ui_map_when_available": GAME_FILES,
}


def apple_files() -> list[str]:
    return [f"tools/{name}" for name in APPLE_FILES]


def skipped_tests(report: Path) -> dict[str, str]:
    """`test_file.py::test` and the reason for each skipped test in a JUnit report; an expected failure is not a skip."""
    found = {}
    for case in ElementTree.parse(report).iter("testcase"):
        for skip in case.findall("skipped"):
            if skip.get("type") != "pytest.xfail":
                # (a skipped module has an empty classname, its own name in `name`, and its reason only in the text)
                names = [*filter(None, (case.get("classname") or "").split(".")), case.get("name", "")]
                if len(names) == 1:
                    names = names[0].split(".")
                place = next((at for at, name in enumerate(names) if name.startswith("test_")), 0)
                found["::".join([f"{names[place]}.py", *names[place + 1:]])] = (skip.text or skip.get("message", "")).strip()
    return found


# What a skip for want of a Mac says. A file on the Apple lists can also skip for something the Linux job should have.
NEEDS_A_MAC = re.compile(r"\b(Apple|Mac|macOS|xcrun|Xcode|(Core)?Foundation|Metal|SDL3|homebrew)\b")


def unexpected_skips(skipped: dict[str, str]) -> dict[str, str]:
    """The skips of a Linux run that leave a test no job runs and that ALLOWED_SKIPS does not explain."""
    elsewhere = {*APPLE_FILES, *OTHER_APPLE_RUNS}
    named = {*ALLOWED_SKIPS, *GUEST_BUILD_TESTS}
    return {test: reason for test, reason in skipped.items()
            if test.split("[")[0] not in named
            and not (test.split("::")[0] in elsewhere and NEEDS_A_MAC.search(reason))}


def run_pytest(arguments: list[str], junit: Path | None, env: dict[str, str] | None = None) -> dict[str, str]:
    """Run pytest, which must pass, and return the tests it skipped."""
    with tempfile.TemporaryDirectory() as folder:
        report = junit or Path(folder) / "report.xml"
        run(sys.executable, "-m", "pytest", *arguments, f"--junitxml={report}", env=env)
        return skipped_tests(report)


def run_apple(options: list[str], junit: Path | None) -> int:
    later = [f"--deselect=tools/{test}" for test in GUEST_BUILD_TESTS]
    skipped = run_pytest([*options, *later, *apple_files()], junit)
    for name in sorted(STANDALONE - LINUX_ONLY):
        run(sys.executable, f"tools/{name}")
    for test, reason in skipped.items():
        print(f"{test} was skipped on a Mac, so no job runs it: {reason}", file=sys.stderr)
    return 1 if skipped else 0


def guest_build_environment() -> dict[str, str]:
    """Names the Apple guest's objects, and puts LLVM's tools first on PATH: the guest is ELF, which Xcode's nm cannot read."""
    sys.path.insert(0, str(ROOT))
    from tools.probekit import cc
    return {**os.environ, "HALO_PROFILE_OBJECTS": GUEST_OBJECTS,
            "PATH": os.pathsep.join([str(Path(cc.llvm_compiler()[0]).parent), os.environ.get("PATH", "")])}


def run_guest_build(options: list[str], junit: Path | None) -> int:
    skipped = run_pytest([*options, *(f"tools/{test}" for test in GUEST_BUILD_TESTS)], junit, guest_build_environment())
    for test, reason in skipped.items():
        print(f"{test} was skipped beside a guest build, so no job runs it: {reason}", file=sys.stderr)
    return 1 if skipped else 0


def split(tests: list[str], count: int, weights: dict[str, float]) -> list[list[str]]:
    """Split `tests` into `count` parts of about equal weight: heaviest first, each into the lightest part so far."""
    parts: list[list[str]] = [[] for _ in range(count)]
    totals = [0.0] * count
    for test in sorted(tests, key=lambda name: (-weights.get(name, DEFAULT_WEIGHT), name)):
        lightest = totals.index(min(totals))
        parts[lightest].append(test)
        totals[lightest] += weights.get(test, DEFAULT_WEIGHT)
    return [sorted(part) for part in parts]


def shard(value: str) -> tuple[int, int]:
    number, _, count = value.partition("/")
    if number.isdigit() and count.isdigit() and 1 <= int(number) <= int(count):
        return int(number), int(count)
    raise argparse.ArgumentTypeError(f"expected N/M with 1 <= N <= M, not {value!r}")


def run(*arguments: str, env: dict[str, str] | None = None) -> None:
    print("+ " + " ".join(arguments), flush=True)
    subprocess.run(arguments, cwd=ROOT, check=True, env=env)


def strict_environment() -> dict[str, str] | None:
    """On macOS, put the Linux-strict `cc` and `clang` wrappers first on PATH (tools/probekit/strict)."""
    if sys.platform != "darwin":
        return None
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(STRICT), env.get("PATH", "")])
    env["HALO_STRICT_PYTHON"] = sys.executable
    return env


def not_run(*, apple: bool = False, guest: bool = False, linux: bool = False, part: tuple[int, int] = (1, 1)) -> list[str]:
    """One line for each group of test files these options leave out, naming the command that runs it."""
    lines = []

    def left_out(names: set[str], where: str) -> None:
        if names:
            lines.append(f"ci_test.py did not run {len(names)} test file{'' if len(names) == 1 else 's'} ({where}): {', '.join(sorted(names))}")

    everything = {Path(name).name for name in test_files()}
    if guest:
        lines.append(f"ci_test.py --guest-build ran {len(GUEST_BUILD_TESTS)} tests by name. It did not run {len(everything)} test "
                     "files (run by tools/ci_test.py without --guest-build)")
        left_out(STANDALONE - LINUX_ONLY, "run by tools/ci_test.py --apple on a Mac")
        left_out(set(LINUX_ONLY), "run by tools/ci_test.py --linux on Linux")
    elif apple:
        lines.append(f"ci_test.py --apple did not run {len(everything - set(APPLE_FILES))} test files "
                     "(run by tools/ci_test.py without --apple)")
        left_out(set(LINUX_ONLY), "run by tools/ci_test.py --linux on Linux")
    else:
        number, count = part
        if count > 1:
            lines.append(f"ci_test.py ran part {number} of {count}; the other parts run in their own jobs")
        standalone = STANDALONE - MAC_ONLY if linux and number == 1 else set()
        left_out(STANDALONE - LINUX_ONLY - standalone, "run by tools/ci_test.py --apple on a Mac")
        left_out(LINUX_ONLY - standalone, "run by tools/ci_test.py --linux on Linux")
    left_out(APPLE_PROBES, "run by tools/ios_test.py and tools/macos_test.py on a Mac")
    if not guest:
        lines.append(f"ci_test.py did not run {len(GUEST_BUILD_TESTS)} tests that need a guest build "
                     f"(run by tools/ci_test.py --guest-build in the iOS workflow): {', '.join(GUEST_BUILD_TESTS)}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, help="write pytest's JUnit report")
    parser.add_argument("--linux", action="store_true",
                        help="also run standalone Linux linker/death probes, and fail when a test no other job runs is skipped")
    parser.add_argument("--apple", action="store_true",
                        help="run only the files that need Apple's tools and the standalone programs that work on a Mac")
    parser.add_argument("--guest-build", action="store_true",
                        help="run only the tests that read a guest build, which must be configured (iOS workflow)")
    parser.add_argument("--shard", type=shard, default=(1, 1), metavar="N/M",
                        help="run part N of M of the test files; the checks that are not pytest run in part 1")
    args = parser.parse_args()
    status = run_checks(parser, args)
    # Last, so a passing run on its own does not read as a run of every test.
    print("\n".join(not_run(apple=args.apple, guest=args.guest_build, linux=args.linux, part=args.shard)), flush=True)
    return status


def run_checks(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.linux and sys.platform != "linux":
        parser.error("--linux requires Linux to execute the ELF linker probe")
    if args.apple and (sys.platform != "darwin" or args.linux or args.shard != (1, 1)):
        parser.error("--apple requires macOS and runs one fixed list of files")
    if args.guest_build and (sys.platform != "darwin" or args.linux or args.apple or args.shard != (1, 1)):
        parser.error("--guest-build requires macOS and runs one fixed list of tests")
    number, count = args.shard
    tests = split(test_files(), count, json.loads(WEIGHTS.read_text()))[number - 1]
    options = ["--quiet", "--strict-config", "--strict-markers", "--import-mode=prepend"]
    if args.junit:
        args.junit.parent.mkdir(parents=True, exist_ok=True)
    if args.apple:
        return run_apple(options, args.junit)
    if args.guest_build:
        return run_guest_build(options, args.junit)
    # Undefined names fail only when the line runs, and a test does not reach every line.
    if number == 1:
        run(sys.executable, "-m", "ruff", "check", "--quiet", "--select", "F821", "tools/")
    skipped = run_pytest([*options, *tests], args.junit, strict_environment())
    unexpected = unexpected_skips(skipped) if args.linux else {}
    for test, reason in unexpected.items():
        print(f"{test} was skipped, so no job runs it: {reason}\nMake it run, or give the reason in ALLOWED_SKIPS "
              "(tools/ci_test.py).", file=sys.stderr)
    status = 1 if unexpected else 0
    if number != 1:
        return status
    run(sys.executable, "tools/build_site.py", "--check")
    run(sys.executable, "tools/settings_schema.py", "--check")
    run(sys.executable, "tools/profile_check.py")
    run(sys.executable, "tools/profile_catalog_check.py")
    run(sys.executable, "tools/perf_compare/refresh.py", "render", "--check")
    if args.linux:
        for name in sorted(STANDALONE - MAC_ONLY):
            run(sys.executable, f"tools/{name}")
    return status


if __name__ == "__main__":
    sys.exit(main())
