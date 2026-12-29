"""Catch the camera left on, or left for the system to turn on by itself, when no one wants it, or tried without end."""
from pathlib import Path
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "port/ios/host/host_duo_dual_policy.c"


def run(tmp_path, policy):
    binary = tmp_path / "capture"
    cc.build([ROOT / "port/ios/tests/duo_capture_probe.c", policy], output=binary, includes=[ROOT / "port/ios/host"],
             sanitize=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_the_camera_follows_what_is_wanted(tmp_path):
    result = run(tmp_path, POLICY)
    assert result.returncode == 0, result.stderr


def test_the_model_catches_a_stop_of_running_sessions_only(tmp_path):
    """The defect this probe is for: an interrupted session does not run, so it was left to resume."""
    text = POLICY.read_text()
    kept = text.replace("return exists ? HOST_DUO_CAPTURE_GIVE_UP", "return exists && running ? HOST_DUO_CAPTURE_GIVE_UP")
    assert kept != text
    mutant = tmp_path / "policy.c"
    mutant.write_text(kept)
    assert run(tmp_path, mutant).returncode != 0
