#!/usr/bin/env python3
"""Run the asset-free Python/tooling checks used by GitHub Actions.

Native Apple probes run separately through ios_test.py. ``--apple`` runs the
files whose tests skip themselves without Apple's tools, on a Mac, and fails when
one of them is skipped there too. The extracted-source
harness (tools/harness) needs a 32-bit C runtime and runs as its own job in
ci.yml. ``--shard N/M`` runs one of M parts of the suite, balanced by
ci_test_weights.json; with no argument everything runs. See docs/ci.md.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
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


# Files with a test that skips itself anywhere but on a Mac, which no other step of the Apple job runs.
# test_every_test_runs.py fails when a file with such a skip is missing here.
APPLE_FILES = (
    "test_app_version.py",
    "test_benchmark_graphics_state.py",
    "test_benchmark_host_mp_scenes.py",
    "test_benchmark_offscreen.py",
    "test_benchmark_report_fields.py",
    "test_benchmark_report_metadata.py",
    "test_benchmark_upscaler.py",
    "test_c_locale.py",
    "test_cloud_saves_preferences.py",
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
    "test_menu_build_number.py",
    "test_menu_delete.py",
    "test_menu_line_text.py",
    "test_menu_row_bands.py",
    "test_menu_row_conditions.py",
    "test_menu_text_prompt_wait.py",
    "test_present_stall.py",
    "test_release_unsigned.py",
    "test_report_text.py",
    "test_secondary_drawables.py",
    "test_settings_profile_prompt.py",
    "test_sim_experiments.py",
    "test_test_input_exit.py",
    "test_theater_frame_finished.py",
    "test_traced_shadows.py",
    "test_tv_upload.py",
)


def apple_files() -> list[str]:
    return [f"tools/{name}" for name in APPLE_FILES]


def skipped_tests(report: Path) -> dict[str, str]:
    """`file::test` and the reason for each skipped test in a JUnit report; an expected failure is not a skip."""
    found = {}
    for case in ElementTree.parse(report).iter("testcase"):
        for skip in case.findall("skipped"):
            if skip.get("type") != "pytest.xfail":
                found[f"{case.get('classname')}::{case.get('name')}"] = skip.get("message", "")
    return found


def run_apple(options: list[str], junit: Path | None) -> int:
    with tempfile.TemporaryDirectory() as folder:
        report = junit or Path(folder) / "report.xml"
        run(sys.executable, "-m", "pytest", *options, f"--junitxml={report}", *apple_files())
        skipped = skipped_tests(report)
    for name in sorted(STANDALONE - LINUX_ONLY):
        run(sys.executable, f"tools/{name}")
    for test, reason in skipped.items():
        print(f"{test} was skipped on a Mac, so no job runs it: {reason}", file=sys.stderr)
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


def not_run(*, apple: bool = False, linux: bool = False, part: tuple[int, int] = (1, 1)) -> list[str]:
    """One line for each group of test files these options leave out, naming the command that runs it."""
    lines = []

    def left_out(names: set[str], where: str) -> None:
        if names:
            lines.append(f"ci_test.py did not run {len(names)} test file{'' if len(names) == 1 else 's'} ({where}): {', '.join(sorted(names))}")

    if apple:
        everything = {Path(name).name for name in test_files()}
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
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, help="write pytest's JUnit report")
    parser.add_argument("--linux", action="store_true", help="also run standalone Linux linker/death probes")
    parser.add_argument("--apple", action="store_true",
                        help="run only the files that need Apple's tools and the standalone programs that work on a Mac")
    parser.add_argument("--shard", type=shard, default=(1, 1), metavar="N/M",
                        help="run part N of M of the test files; the checks that are not pytest run in part 1")
    args = parser.parse_args()
    status = run_checks(parser, args)
    # Last, so a passing run on its own does not read as a run of every test.
    print("\n".join(not_run(apple=args.apple, linux=args.linux, part=args.shard)), flush=True)
    return status


def run_checks(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.linux and sys.platform != "linux":
        parser.error("--linux requires Linux to execute the ELF linker probe")
    if args.apple and (sys.platform != "darwin" or args.linux or args.shard != (1, 1)):
        parser.error("--apple requires macOS and runs one fixed list of files")
    number, count = args.shard
    tests = split(test_files(), count, json.loads(WEIGHTS.read_text()))[number - 1]
    options = ["--quiet", "--strict-config", "--strict-markers", "--import-mode=prepend"]
    if args.junit:
        args.junit.parent.mkdir(parents=True, exist_ok=True)
    if args.apple:
        return run_apple(options, args.junit)
    if args.junit:
        options.append(f"--junitxml={args.junit}")
    # Undefined names fail only when the line runs, and a test does not reach every line.
    if number == 1:
        run(sys.executable, "-m", "ruff", "check", "--quiet", "--select", "F821", "tools/")
    run(sys.executable, "-m", "pytest", *options, *tests, env=strict_environment())
    if number != 1:
        return 0
    run(sys.executable, "tools/build_site.py", "--check")
    run(sys.executable, "tools/settings_schema.py", "--check")
    run(sys.executable, "tools/profile_check.py")
    run(sys.executable, "tools/profile_catalog_check.py")
    run(sys.executable, "tools/perf_compare/refresh.py", "render", "--check")
    if args.linux:
        for name in sorted(STANDALONE - MAC_ONLY):
            run(sys.executable, f"tools/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
