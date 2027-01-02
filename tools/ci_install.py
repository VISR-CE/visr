#!/usr/bin/env python3
"""install a workflow's packages with a time limit, and once more from a clean start when that fails

    python3 tools/ci_install.py MANAGER PACKAGE...   # MANAGER: apt on Ubuntu runners, brew on macOS runners

A package mirror that stops answering leaves apt-get waiting until the job's own limit, and the job is then
reported as failed tests. Each attempt here has a limit of its own, which two attempts and the cleanup between
them keep inside STEP_MINUTES, the `timeout-minutes` of the step that calls this.
"""
import argparse
import os
import signal
import subprocess
import sys
import time

# How long one attempt may take, in seconds: apt's index and packages take well under a minute from a mirror that
# answers, and have taken over four from a slow one; Homebrew's are several hundred megabytes.
ATTEMPT_SECONDS = {"apt": 300, "brew": 900}
CLEAN_SECONDS = 30
# How long a stopped command has to finish before it is killed.
STOP_SECONDS = 15
# The step's own limit, in minutes, for each manager.
STEP_MINUTES = {"apt": 13, "brew": 35}

APT_OPTIONS = [
    "--option", "Acquire::Retries=3",
    "--option", "Acquire::http::Timeout=20",
    "--option", "Acquire::https::Timeout=20",
    "--option", "DPkg::Lock::Timeout=60",
]


def install_commands(manager, packages):
    """the commands of one attempt"""
    if manager == "apt":
        return [["apt-get", *APT_OPTIONS, "update"],
                ["apt-get", *APT_OPTIONS, "install", "--yes", "--no-install-recommends", *packages]]
    return [["brew", "install", *packages]]


def clean_commands(manager, packages):
    """what puts the package manager back to a state a second attempt can start from. A stopped Homebrew
    install can leave a formula half installed, which the next one takes for installed; with `--force`, a formula that
    is not there is no error. The packages apt has downloaded stay: it checks each one's hash before it uses it, and a slow
    mirror then has only the rest to send."""
    if manager == "apt":
        return [["dpkg", "--configure", "--pending"], ["find", "/var/lib/apt/lists", "-type", "f", "-delete"]]
    return [["brew", "uninstall", "--force", "--ignore-dependencies", *packages], ["brew", "cleanup", "--prune=all"]]


def run_bounded(command, seconds, root=False):
    """a command's exit status, or None when it passed its limit and was stopped with everything it started. A
    command run as root is stopped by `timeout`, also run as root, because this process may not signal it."""
    if seconds <= 0:
        return None
    if root:
        limited = ["sudo", "timeout", f"--kill-after={STOP_SECONDS}", str(int(seconds) or 1), *command]
        status = subprocess.run(limited, check=False).returncode
        return None if status in (124, 137) else status
    process = subprocess.Popen(command, start_new_session=True)
    try:
        return process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        for stop in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, stop)
                process.wait(timeout=STOP_SECONDS)
            except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):  # macOS refuses for a group of zombies
                continue
        return None


def attempt(commands, seconds, run, clock):
    """whether every command ended well inside the limit they share"""
    end = clock() + seconds
    for command in commands:
        status = run(command, end - clock())
        if status != 0:
            what = "did not finish in time" if status is None else f"failed with status {status}"
            print(f"ci_install: `{' '.join(command[:1] + command[-1:])}` {what}", file=sys.stderr, flush=True)
            return False
    return True


def install(manager, packages, run, clock):
    """install the packages in at most two attempts; whether they are installed"""
    if attempt(install_commands(manager, packages), ATTEMPT_SECONDS[manager], run, clock):
        return True
    print("ci_install: cleaning up and trying once more", file=sys.stderr, flush=True)
    for command in clean_commands(manager, packages):
        run(command, CLEAN_SECONDS)  # a cleanup that fails leaves the second attempt to say what is wrong
    return attempt(install_commands(manager, packages), ATTEMPT_SECONDS[manager], run, clock)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manager", choices=sorted(ATTEMPT_SECONDS))
    parser.add_argument("packages", nargs="+")
    options = parser.parse_args()
    root = options.manager == "apt"
    run = lambda command, seconds: run_bounded(command, seconds, root=root)  # noqa: E731
    return 0 if install(options.manager, options.packages, run, time.monotonic) else 1


if __name__ == "__main__":
    raise SystemExit(main())
