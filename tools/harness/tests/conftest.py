"""CI runs `pytest tools/harness/tests` (ci.yml, "Game-code probes"), so a new test_*.py here runs without being named.

EXCLUDED is the only way to leave one out: path under this folder -> why, naming the workflow that does run it. Rule H
in tools/test_probe_conventions.py fails when a harness test is neither run nor listed here.

On GitHub a skipped test fails the run unless ALLOWED_SKIPS lists it: a missing tool must not pass for a passing test.
"""
import os

EXCLUDED = {
    "test_cinematic_titles.py": "runs on its own in cinematic-harness.yml",
}

collect_ignore = list(EXCLUDED)

# test id under this folder, without parameters -> why CI may skip it
ALLOWED_SKIPS = {
    "test_zsprite_depth.py::test_dot_zw_depth_generation_for_gl_and_metal":
        "needs glslang and a Linux release build, and the probe job has neither",
}

skipped = []


def pytest_runtest_logreport(report):
    if report.skipped and not hasattr(report, "wasxfail"):
        skipped.append(report.nodeid)


pytest_collectreport = pytest_runtest_logreport


def pytest_sessionfinish(session):
    unlisted = sorted({nodeid for nodeid in skipped
                       if nodeid.split("tools/harness/tests/")[-1].split("[")[0] not in ALLOWED_SKIPS})
    if unlisted and os.environ.get("GITHUB_ACTIONS"):
        print("\nskipped without an entry in ALLOWED_SKIPS (tools/harness/tests/conftest.py):", *unlisted, sep="\n  ")
        session.exitstatus = 1
