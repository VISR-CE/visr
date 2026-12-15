"""Run the iOS workflow's `dedupe` step against a fake `gh` and check when it skips the Apple builds.

The step may skip only when an earlier run of the same SHA had its `apple` job succeed. A run that
concluded success with `apple` skipped (a draft pull request) must not count, and any API error
must mean "build".
"""

import os
import stat
import subprocess
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ios.yml"

# The fake ignores --jq and prints what the real query would have returned, keyed by endpoint.
FAKE_GH = """#!/bin/bash
args="$*"
case "$args" in
  *"actions/runs/$RUN_ID "*|*"actions/runs/$RUN_ID") [ -n "$FAIL_WORKFLOW" ] && exit 1; echo 7 ;;
  *"/jobs"*)
    [ -n "$FAIL_JOBS" ] && exit 1
    id=$(printf '%s\\n' "$args" | sed -E 's|.*actions/runs/([0-9]+)/jobs.*|\\1|')
    cat "$FAKE_DIR/apple-$id" 2>/dev/null ;;
  *"actions/runs"*) [ -n "$FAIL_LIST" ] && exit 1; cat "$FAKE_DIR/prior" ;;
  *) echo "unexpected gh call: $args" >&2; exit 3 ;;
esac
"""


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def dedupe_script() -> str:
    steps = workflow()["jobs"]["dedupe"]["steps"]
    (step,) = [step for step in steps if step.get("id") == "check"]
    return step["run"]


def run_dedupe(tmp_path: Path, prior: dict, apple: dict, event="push", ref="refs/heads/main", **failures) -> dict:
    """`prior` maps earlier run ids to URLs; `apple` maps run ids to their `apple` job conclusion."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "prior").write_text("".join(f"{run_id} {url}\n" for run_id, url in prior.items()))
    for run_id, conclusion in apple.items():
        (tmp_path / f"apple-{run_id}").write_text(conclusion + "\n")
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_DIR": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
        "REPO": "owner/repo",
        "RUN_ID": "100",
        "SHA": "abc123",
        "EVENT": event,
        "REF": ref,
        **{name: "1" for name, on in failures.items() if on},
    }
    script = tmp_path / "step.sh"
    script.write_text(dedupe_script())
    # GitHub runs an unconfigured `run:` step as `bash -e {0}`.
    subprocess.run(["bash", "-e", str(script)], env=env, check=True, capture_output=True, text=True)
    values = {}
    for line in output.read_text().splitlines():
        key, _, value = line.partition("=")
        values[key] = value  # The last write wins, as on GitHub.
    return values


def test_skips_when_an_earlier_apple_job_succeeded(tmp_path):
    out = run_dedupe(tmp_path, {41: "https://example/41"}, {41: "success"})
    assert out["skip"] == "true"
    assert "https://example/41" in (tmp_path / "summary").read_text()


def test_a_run_with_apple_skipped_does_not_count(tmp_path):
    # A draft pull request's run concludes success with `apple` skipped.
    assert run_dedupe(tmp_path, {41: "https://example/41"}, {41: "skipped"})["skip"] == "false"


def test_a_run_without_an_apple_job_does_not_count(tmp_path):
    assert run_dedupe(tmp_path, {41: "https://example/41"}, {})["skip"] == "false"


def test_any_earlier_run_with_a_successful_apple_job_is_enough(tmp_path):
    out = run_dedupe(tmp_path, {41: "https://example/41", 42: "https://example/42"},
                     {41: "skipped", 42: "success"})
    assert out["skip"] == "true"
    assert "https://example/42" in (tmp_path / "summary").read_text()


def test_no_earlier_run_builds(tmp_path):
    assert run_dedupe(tmp_path, {}, {})["skip"] == "false"


@pytest.mark.parametrize("failure", ["FAIL_WORKFLOW", "FAIL_LIST", "FAIL_JOBS"])
def test_api_errors_build(tmp_path, failure):
    out = run_dedupe(tmp_path, {41: "https://example/41"}, {41: "success"}, **{failure: True})
    assert out["skip"] == "false"


@pytest.mark.parametrize("event,ref", [("pull_request", "refs/pull/1/merge"), ("push", "refs/heads/feature"),
                                       ("workflow_dispatch", "refs/heads/main")])
def test_only_pushes_to_main_or_release_dedupe(tmp_path, event, ref):
    out = run_dedupe(tmp_path, {41: "https://example/41"}, {41: "success"}, event=event, ref=ref)
    assert out["skip"] == "false"


def test_release_branch_pushes_dedupe(tmp_path):
    out = run_dedupe(tmp_path, {41: "https://example/41"}, {41: "success"}, ref="refs/heads/release/0.6")
    assert out["skip"] == "true"


def test_apple_builds_when_dedupe_fails():
    """Without `!cancelled()` (or `always()`), a failed `dedupe` would skip `apple`, which reports as passing."""
    condition = " ".join(workflow()["jobs"]["apple"]["if"].split())
    assert condition.startswith(("!cancelled() &&", "always() &&"))
    assert "needs.dedupe.outputs.skip != 'true'" in condition
