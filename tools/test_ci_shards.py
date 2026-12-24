"""The Linux Tooling parts together run every test file once, and one job fails when any part does not succeed."""
import json
import os
import subprocess
import sys

import pytest
import yaml

import ci_test

WORKFLOW = ci_test.ROOT / ".github/workflows/ci.yml"


def jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


@pytest.mark.parametrize("count", [1, 2, 3, 4, 7, 1000])
def test_the_parts_are_the_full_list_with_no_overlap(count):
    tests = ci_test.test_files()
    parts = ci_test.split(tests, count, json.loads(ci_test.WEIGHTS.read_text()))
    assert len(parts) == count
    assert sorted(test for part in parts for test in part) == tests


def test_a_new_file_lands_in_a_part_without_a_weight():
    parts = ci_test.split(["tools/test_a.py", "tools/test_new.py"], 2, {"tools/test_a.py": 60})
    assert parts == [["tools/test_a.py"], ["tools/test_new.py"]]


@pytest.mark.parametrize("value", ["0/4", "5/4", "4", "1/0", "a/b", "-1/4"])
def test_a_shard_outside_the_parts_is_refused(value):
    with pytest.raises(ci_test.argparse.ArgumentTypeError):
        ci_test.shard(value)


def test_the_workflow_runs_every_part_on_every_python():
    portable = jobs()["portable"]
    matrix = portable["strategy"]["matrix"]
    assert set(matrix) == {"python", "shard"}  # no `exclude`, which would drop a part
    assert matrix["python"] == ["3.11", "3.14"]
    count = len(matrix["shard"])
    assert matrix["shard"] == list(range(1, count + 1))
    commands = [step.get("run", "") for step in portable["steps"]]
    assert sum(f"tools/ci_test.py --linux --shard ${{{{ matrix.shard }}}}/{count} " in command for command in commands) == 1
    assert "if" not in portable and "continue-on-error" not in portable


def test_the_gate_needs_every_other_job():
    workflow = jobs()
    gate = workflow["tooling"]
    assert gate["if"] == "always()"
    assert sorted(gate["needs"]) == sorted(set(workflow) - {"tooling"})


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_the_gate_passes_only_when_every_job_succeeded(result):
    (step,) = jobs()["tooling"]["steps"]
    assert step["env"] == {"NEEDS": "${{ toJSON(needs) }}"}
    needs = {"portable": {"result": result}, "harness": {"result": "success"}}
    command = step["run"].replace("python3", sys.executable, 1)
    done = subprocess.run(command, shell=True, env={**os.environ, "NEEDS": json.dumps(needs)}, capture_output=True)
    assert (done.returncode == 0) == (result == "success")
