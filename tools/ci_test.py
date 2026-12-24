#!/usr/bin/env python3
"""Run the asset-free Python/tooling checks used by GitHub Actions.

Native Apple probes run separately through ios_test.py. The extracted-source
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
STANDALONE = {"test_death_timing.py", "test_light_storage.py"}


STRICT = ROOT / "tools/probekit/strict"
# Measured seconds per test file (Python 3.11 on the CI runner), used only to balance `--shard`. A file that is not listed,
# including every new one, still runs: it counts as DEFAULT_WEIGHT. Refresh from the `tooling-python-*` JUnit reports when
# the parts drift apart.
WEIGHTS = ROOT / "tools/ci_test_weights.json"
DEFAULT_WEIGHT = 0.3


def test_files() -> list[str]:
    return sorted(str(path.relative_to(ROOT)) for path in (ROOT / "tools").glob("test_*.py")
                  if path.name not in APPLE_PROBES | STANDALONE)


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, help="write pytest's JUnit report")
    parser.add_argument("--linux", action="store_true", help="also run standalone Linux linker/death probes")
    parser.add_argument("--shard", type=shard, default=(1, 1), metavar="N/M",
                        help="run part N of M of the test files; the checks that are not pytest run in part 1")
    args = parser.parse_args()
    if args.linux and sys.platform != "linux":
        parser.error("--linux requires Linux to execute the ELF linker probe")
    number, count = args.shard
    tests = split(test_files(), count, json.loads(WEIGHTS.read_text()))[number - 1]
    options = ["--quiet", "--strict-config", "--strict-markers", "--import-mode=prepend"]
    if args.junit:
        args.junit.parent.mkdir(parents=True, exist_ok=True)
        options.append(f"--junitxml={args.junit}")
    # Undefined names fail only when the line runs, and a test does not reach every line.
    if number == 1:
        run(sys.executable, "-m", "ruff", "check", "--quiet", "--select", "F821", "tools/")
    run(sys.executable, "-m", "pytest", *options, *tests, env=strict_environment())
    if number != 1:
        return
    run(sys.executable, "tools/build_site.py", "--check")
    run(sys.executable, "tools/settings_schema.py", "--check")
    run(sys.executable, "tools/profile_check.py")
    run(sys.executable, "tools/profile_catalog_check.py")
    run(sys.executable, "tools/perf_compare/refresh.py", "render", "--check")
    if args.linux:
        for name in sorted(STANDALONE):
            run(sys.executable, f"tools/{name}")

if __name__ == "__main__":
    main()
