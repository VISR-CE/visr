"""Every workflow step that installs packages stops a stalled download and tries once more.

A package mirror that stopped answering held `apt-get` until the job's own limit, which reported the job's tests as
failed. A step that installs packages therefore has a time limit of its own, and two bounded attempts fit inside it.
"""
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import ci_install
import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
INSTALLS = re.compile(r"\bapt(?:-get)? install\b|\bpacman\b.*--sync\b|\bbrew install\b|\bci_install\.py\b")


def install_steps(text):
    """(job, its limit, the step) of every step that installs packages"""
    for name, job in yaml.safe_load(text)["jobs"].items():
        for step in job.get("steps", ()):
            if INSTALLS.search(step.get("run", "")):
                yield name, job.get("timeout-minutes"), step


def mistakes(text):
    """what is wrong with the package installs of one workflow"""
    found = []
    for job, job_limit, step in install_steps(text):
        script, limit = step["run"], step.get("timeout-minutes")
        where = f"{job}: {step.get('name')}"
        if limit is None:
            found.append(f"{where}: the step has no timeout-minutes")
        elif job_limit is None or limit >= job_limit:
            found.append(f"{where}: the step's limit is not below the job's")
        calls = re.findall(r"\bci_install\.py (\w+)", script)
        for manager in calls:
            if limit is not None and limit != ci_install.STEP_MINUTES[manager]:
                found.append(f"{where}: ci_install.py {manager} needs timeout-minutes: {ci_install.STEP_MINUTES[manager]}")
        for line in script.splitlines():
            if INSTALLS.search(line) and not re.search(r"\bci_install\.py|\btimeout --kill-after=\d+ \d+ |\bbounded \d+ ", line):
                found.append(f"{where}: no time limit on `{line.strip()}`")
        if not calls and "||" not in script:
            found.append(f"{where}: no second attempt")
    return found


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda path: path.name)
def test_every_package_install_is_bounded_and_tried_twice(path):
    assert not mistakes(path.read_text())


def test_the_check_finds_an_unbounded_install():
    def job(step, limit=15):
        return yaml.safe_dump({"jobs": {"a": {"timeout-minutes": limit, "steps": [step]}}})

    assert len(mistakes(job({"run": "sudo apt-get update\nsudo apt-get install --yes clang"}))) == 3
    assert len(mistakes(job({"run": "brew install ninja", "timeout-minutes": 5}))) == 2
    assert len(mistakes(job({"run": "python3 tools/ci_install.py apt clang", "timeout-minutes": 20}))) == 2
    assert not mistakes(job({"run": "python3 tools/ci_install.py apt clang", "timeout-minutes": 9}))
    assert sum(1 for path in WORKFLOWS.glob("*.yml") for _ in install_steps(path.read_text())) >= 9


class Script:
    """stands in for the commands: `answers` gives each one's (status, seconds) in order, then success"""

    def __init__(self, *answers):
        self.answers, self.now, self.commands = list(answers), 0.0, []

    def run(self, command, seconds):
        self.commands.append(command)
        status, took = self.answers.pop(0) if self.answers else (0, 1)
        self.now += min(took, max(seconds, 0))
        return None if took > seconds else status

    def clock(self):
        return self.now


@pytest.mark.parametrize("manager", sorted(ci_install.ATTEMPT_SECONDS))
def test_the_worst_case_fits_the_step(manager):
    commands = Script(*[(0, 10**6)] * 20)
    assert not ci_install.install(manager, ["cmake"], commands.run, commands.clock)
    # each attempt ends at its first stopped command, and a stopped command may take STOP_SECONDS more to go away
    stops = ci_install.STOP_SECONDS * len(commands.commands)
    # Popen's own path waits once after each of the two signals
    if manager != "apt":
        stops *= 2
    assert commands.now + stops <= ci_install.STEP_MINUTES[manager] * 60


def test_a_good_install_runs_once_and_a_failed_one_starts_over_clean():
    good = Script()
    assert ci_install.install("apt", ["cmake", "ninja"], good.run, good.clock)
    assert good.commands == ci_install.install_commands("apt", ["cmake", "ninja"])
    stalled = Script((0, 5), (0, 10**6))
    assert ci_install.install("apt", ["cmake"], stalled.run, stalled.clock)
    attempt = ci_install.install_commands("apt", ["cmake"])
    assert stalled.commands == attempt + ci_install.clean_commands("apt") + attempt
    failed = Script((100, 1), *[(0, 1)] * 3, (100, 1))
    assert not ci_install.install("apt", ["cmake"], failed.run, failed.clock)


# A command that starts a child which ignores the polite signal, writes the child's process id, and waits.
STALL = """
import signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c",
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(600)"],
    stdout=subprocess.PIPE)
child.stdout.readline()
open(sys.argv[1], "w").write(str(child.pid))
time.sleep(600)
"""


def is_running(pid):
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout.strip()
    return bool(state) and not state.startswith("Z")


def wait_until_gone(pid):
    end = time.monotonic() + 60
    while is_running(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not is_running(pid)


def test_a_stalled_command_is_stopped_with_everything_it_started(tmp_path, monkeypatch):
    monkeypatch.setattr(ci_install, "STOP_SECONDS", 1)
    # the limit counts from the start, so a slow machine gets a longer one until the child is up
    for seconds in (3, 15, 60):
        note = tmp_path / f"pid{seconds}"
        assert ci_install.run_bounded([sys.executable, "-c", STALL, str(note)], seconds) is None
        if note.exists() and note.read_text():
            assert wait_until_gone(int(note.read_text()))
            break
    else:
        pytest.fail("the stalled command never started")
    assert ci_install.run_bounded([sys.executable, "-c", "raise SystemExit(7)"], 60) == 7


def release_bounded():
    return yaml.safe_load((WORKFLOWS / "release.yml").read_text())["env"]["RELEASE_BOUNDED"]


def test_the_release_workflow_stops_a_stalled_command(tmp_path):
    def bounded(seconds, *command):
        return subprocess.run([sys.executable, "-c", release_bounded(), str(seconds), *command], check=False).returncode

    assert bounded(60, sys.executable, "-c", "pass") == 0
    assert bounded(60, sys.executable, "-c", "raise SystemExit(7)") == 1
    for seconds in (3, 15, 60):
        note = tmp_path / f"pid{seconds}"
        assert bounded(seconds, sys.executable, "-c", STALL, str(note)) == 124
        if note.exists() and note.read_text():
            assert wait_until_gone(int(note.read_text()))
            return
    pytest.fail("the stalled command never started")


def fake_commands(folder, failures):
    """a folder of stand-ins that note their arguments; `failures` is how many package installs fail first"""
    script = textwrap.dedent(f"""\
        #!{sys.executable}
        import os, subprocess, sys
        name, arguments, log = os.path.basename(sys.argv[0]), sys.argv[1:], {str(folder / "log")!r}
        open(log, "a").write(" ".join([name, *arguments]) + "\\n")
        if name == "timeout":
            sys.exit(subprocess.run(arguments[2:]).returncode)
        if name == "pacman":
            sys.exit(1 if open(log).read().count("\\npacman ") <= {failures} else 0)
        """)
    for name in ("timeout", "pacman", "rm", "mkdir"):
        (folder / name).write_text(script)
        (folder / name).chmod(0o755)


@pytest.mark.parametrize("workflow", ["build.yml", "linux-compile.yml"])
@pytest.mark.parametrize("failures", [0, 1, 2])
def test_the_container_install_is_tried_twice(workflow, failures, tmp_path):
    (step,) = [step for _, _, step in install_steps((WORKFLOWS / workflow).read_text())]
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    fake_commands(bin_folder, failures)
    script = step["run"].replace("/etc/pacman.conf", str(tmp_path / "pacman.conf"))
    result = subprocess.run(["sh", "-e", "-c", script], env={**os.environ, "PATH": f"{bin_folder}:{os.environ['PATH']}"}, check=False)
    calls = [line.split()[0] for line in (bin_folder / "log").read_text().splitlines()]
    assert result.returncode == (1 if failures == 2 else 0)
    assert calls == ["timeout", "pacman"] + (["rm", "mkdir", "timeout", "pacman"] if failures else [])
    assert (tmp_path / "pacman.conf").read_text().count("[multilib]") == 1
