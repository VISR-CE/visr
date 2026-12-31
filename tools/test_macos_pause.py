#!/usr/bin/env python3
"""The Mac's pause observers pause a local game by what they do, not by what they are called.

The class: a test that reads the observers' source passes whatever they do when the news arrives. Here the file is
built as the app builds it, each notification is posted on the center AppKit uses, and the game either reads a Start
or does not (`port/ios/tests/macos_pause_probe.m`)."""
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc, source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICES = "port/macos/host_macos_services.m"

needs_appkit = pytest.mark.skipif(sys.platform != "darwin" or not cc.available(apple=True),
                                  reason="the AppKit probe requires macOS")


@needs_appkit
def test_each_piece_of_news_pauses_once_and_its_opposite_takes_it_back(tmp_path):
    binary = tmp_path / "macos_pause_probe"
    cc.build([str(ROOT / "port/ios/tests/macos_pause_probe.m"), str(ROOT / "port/macos/host_macos_pause.m"),
              str(ROOT / "port/ios/host/host_auto_pause.c")], output=binary, apple=True,
             includes=[str(ROOT / "port/ios/host"), str(ROOT / "port/macos")],
             options=["-fobjc-arc", "-fblocks", "-framework", "AppKit"])
    subprocess.run([str(binary)], check=True, timeout=PROBE_RUN_SECONDS)


def test_the_app_installs_the_observers_with_its_own_state():
    """That the file is compiled in is proved only by a build; that the app starts the observers and what it tells
    them is read here."""
    probe_source.assert_reaches(SERVICES, "host_macos_window_ready", "host_macos_pause_watch")
    # the Mac's absence goes through the observers: nothing else here tells the gate
    called = probe_source.called_names(probe_source.mask((ROOT / SERVICES).read_text()))
    assert not set(called) & {"host_lifecycle_pause_request", "host_lifecycle_pause_away", "host_lifecycle_pause_back"}
    # controller input must not arrive in the background unless the policy is told so
    for told in ("window", "active", "hidden", "miniaturized", "occlusion", "pads", "background_input",
                 "SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS"):
        probe_source.assert_reaches(SERVICES, "pause_state_read", told)
