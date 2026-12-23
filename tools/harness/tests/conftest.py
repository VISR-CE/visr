"""CI runs `pytest tools/harness/tests` (ci.yml, "Game-code probes"), so a new test_*.py here runs without being named.

EXCLUDED is the only way to leave one out: path under this folder -> why, naming the workflow that does run it. Rule H
in tools/test_probe_conventions.py fails when a harness test is neither run nor listed here.
"""

EXCLUDED = {
    "test_cinematic_titles.py": "runs on its own in cinematic-harness.yml",
}

collect_ignore = list(EXCLUDED)
