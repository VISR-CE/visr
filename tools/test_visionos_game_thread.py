"""The Apple Vision Pro's game thread stays off unless asked for, and the theater's UIKit work is never waited for.

Bug class 1: a platform gate that is meant to be off by default reads a setting every device's config.toml holds at
true. `debug.game_thread` is written into config.toml at its default (true), and the host reads the file, not the
fallback it passes: a headset that read it would start the thread without anyone asking. The setting the visionOS
branch of host_game_thread.c reads must be one whose written default is false.

Bug class 2: host_theater.m waits on the main thread (host_main_sync). With the game thread the caller can hold a
Compositor frame open, and a wait there puts UIKit's time into the frame's latency. Main-only work there is queued
(host_main_async, which runs at once when the caller is the main thread). The one wait left is the debug-only
reopen test's read of the ornament.

Bug class 3: with the game on main, a changed path does something it did not do before. The attach must take the
renderer up at once there, and a dropped frame's submission is ended only with the game thread.
"""
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / 'port/ios/host'


def vision_setting(text):
    """The setting and fallback host_game_thread.c reads under TARGET_OS_VISION."""
    branch = text[text.index('#if TARGET_OS_VISION'):]
    branch = branch[:branch.index('#else')]
    name = re.search(r'#define HOST_GAME_THREAD_SETTING "([^"]+)"', branch).group(1)
    fallback = int(re.search(r'#define HOST_GAME_THREAD_DEFAULT (\d+)', branch).group(1))
    return name, fallback


def written_default(name):
    section, key = name.split('.')
    schema = json.loads((ROOT / 'port/settings/config.schema.json').read_text())
    return schema['properties'][section]['properties'][key]['default']


def test_headset_setting_is_off_where_the_file_holds_it():
    name, fallback = vision_setting((HOST / 'host_game_thread.c').read_text())
    assert fallback == 0
    assert written_default(name) is False, f'{name} is written into config.toml at true: a headset would start the thread'


def test_the_shared_setting_would_fail_this_check():
    # the check above has teeth: the other platforms' setting is exactly the case it refuses
    assert written_default('debug.game_thread') is True


def test_theater_never_waits_on_main():
    text = (HOST / 'host_theater.m').read_text()
    waits = [match.start() for match in re.finditer(r'\bhost_main_sync(_f)?\s*\(', text)]
    toggle = source.function_in(text, 'host_theater_test_toggle', 'host_theater.m')
    inside = len(re.findall(r'\bhost_main_sync(_f)?\s*\(', toggle))
    assert inside == 1 and len(waits) == inside, 'host_theater.m waits on the main thread outside the debug reopen test'
    assert 'dispatch_sync(' not in text


def test_game_on_main_keeps_its_paths():
    text = (HOST / 'host_theater.m').read_text()
    attach = source.function_in(text, 'host_theater_attach', 'host_theater.m')
    # the game on main: the renderer is taken up inside the attach, before anything is left in the latch
    direct = attach.index('host_theater_adopt(renderer)')
    assert '!host_game_thread_enabled()' in attach[:direct] and direct < attach.index('host_renderer_latch_publish')
    drop = source.function_in(text, 'frame_drop', 'host_theater.m')
    assert 'frame_forget(host_game_thread_enabled())' in drop and 'cp_frame_end_submission' not in drop
