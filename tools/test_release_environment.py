"""Which environment variables a release build of the Apple hosts reads.

A shipped app's environment is outside its control, so a debugging or measurement switch must not work there. Every
such switch is read through host_development_getenv (port/ios/host/host_development_env.h), which answers NULL in a
release build, or stands inside "#ifdef HALO_DEVELOPMENT_HOOKS". Every other HALO_* or VISR_* name the hosts mention is
a setting's own variable (port/settings/setting_environment.h) or is listed here with the reason it may stay."""

import re
import subprocess
from pathlib import Path

import pytest

from probekit import cc
from test_ios_build import hooks_guarded_lines

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("port/ios/host", "port/macos")
SUFFIXES = {".c", ".h", ".m", ".mm", ".swift"}

LAUNCHER = "says how the app was started; the launcher and the app itself set it"
TO_GUEST = "the host writes it for the game to read"
HINT = "an SDL hint, not an environment variable"
CAPTURE = "render capture and replay; release validation refuses a build that has them"
ALLOWED = {
    "HALO_APP_": TO_GUEST,
    "HALO_APP_BUILD": TO_GUEST,
    "HALO_DEVICE_PROFILE_VALUES": TO_GUEST,
    "HALO_DISPLAY_MAX_FPS": TO_GUEST,
    "HALO_DISPLAY_PIXEL_HEIGHT": TO_GUEST,
    "HALO_DISPLAY_PIXEL_WIDTH": TO_GUEST,
    "HALO_DISPLAY_WIDTH": TO_GUEST,
    "HALO_HOST_": TO_GUEST,
    "HALO_BENCHMARK_PAGE": LAUNCHER,
    "HALO_BENCHMARK_SEND": LAUNCHER,
    "HALO_CLOUD_SAVES": LAUNCHER,
    "HALO_HOST_DISPLAY": LAUNCHER,
    "HALO_PROBE": LAUNCHER,
    "HALO_RUNNER": LAUNCHER,
    "HALO_MEMORY_LOG": "only logs memory use, as the data folder's memory-log file does in any build",
    "HALO_RENDER_CAPTURE_LABEL": CAPTURE,
    "HALO_RENDER_CAPTURE_TIMES": CAPTURE,
    "HALO_RENDER_REPLAY": CAPTURE,
    "HALO_RENDER_REPLAY_FORCE": CAPTURE,
    "HALO_RENDER_REPLAY_FRAME_RATE": CAPTURE,
    "HALO_RENDER_REPLAY_FUZZ": CAPTURE,
    "HALO_RENDER_REPLAY_MODE": CAPTURE,
    "HALO_RENDER_REPLAY_OUT": CAPTURE,
    "HALO_RENDER_REPLAY_PASSES": CAPTURE,
    "HALO_RENDER_REPLAY_RATE": CAPTURE,
    "HALO_RENDER_REPLAY_SHOTS": CAPTURE,
    "VISR_AUDIO_MIX_ONLY": HINT,
    "VISR_LOCAL_PLAYERS": HINT,
    "VISR_MENU_ACTIVE": HINT,
    "VISR_PAUSE_MENU": HINT,
    "VISR_PRESENT_STEADY": HINT,
    "VISR_TOUCH_GAMEPLAY": HINT,
}


def release_names(text):
    """The quoted HALO_* and VISR_* names of a source text that a release build keeps"""
    guarded = hooks_guarded_lines(text)
    names = set()
    for number, line in enumerate(text.splitlines(), 1):
        if number not in guarded:
            line = re.sub(r'host_development_getenv\("\w+"\)', "", line)
            names.update(re.findall(r'"((?:HALO|VISR)_[A-Z0-9_]+)=?"', line))
    return names


def host_names():
    found = {}
    for folder in HOSTS:
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix in SUFFIXES:
                for name in release_names(path.read_text(errors="replace")):
                    found.setdefault(name, []).append(path.name)
    return found


def test_a_release_build_reads_no_unlisted_environment_variable():
    settings = set(re.findall(r'"((?:HALO|VISR)_\w+)"', (ROOT / "port/settings/setting_environment.h").read_text()))
    found = host_names()
    unlisted = {name: files for name, files in found.items() if name not in settings and name not in ALLOWED}
    assert not unlisted, f"read these with host_development_getenv, or list why a release build may: {unlisted}"
    assert not sorted(set(ALLOWED) - set(found)), "listed names no host source mentions"


def test_the_scan_reports_a_plain_read_only():
    text = ('a = getenv("HALO_PLAIN");\n'
            'b = host_development_getenv("HALO_WRAPPED");\n'
            '#ifdef HALO_DEVELOPMENT_HOOKS\n'
            'c = getenv("HALO_GUARDED");\n'
            '#else\n'
            'd = getenv("VISR_RELEASE_HALF");\n'
            '#endif\n')
    assert release_names(text) == {"HALO_PLAIN", "VISR_RELEASE_HALF"}


@pytest.mark.parametrize("development", [False, True])
def test_a_development_switch_is_absent_from_a_release_build(tmp_path, development):
    source = tmp_path / "switch.c"
    source.write_text('#include <stdio.h>\n#include "host_development_env.h"\n'
                      'int main(void) { const char *value = host_development_getenv("HALO_EXAMPLE_SWITCH");'
                      ' puts(value ? value : "absent"); return 0; }\n')
    binary = tmp_path / "switch"
    cc.build([source], output=binary, extra_warnings=True, includes=[ROOT / "port/ios/host"],
             defines=["HALO_DEVELOPMENT_HOOKS=1"] if development else [])
    result = subprocess.run([str(binary)], env={"HALO_EXAMPLE_SWITCH": "on"}, check=True, capture_output=True, text=True)
    assert result.stdout.strip() == ("on" if development else "absent")
