"""The Apple Vision Pro's game thread stays off unless asked for, and the theater's UIKit work is never waited for.

Bug class 1: a platform gate that is meant to be off by default reads a setting every device's config.toml holds at
true. `debug.game_thread` is written into config.toml at its default (true), and the host reads the file, not the
fallback it passes: a headset that read it would start the thread without anyone asking. The setting the headset's
branch of host_game_thread.c reads (game-thread-flag-probe-visionos in tools/ios_test.py builds that branch and
refuses any other name or fallback) must be one whose written default is false.

Bug class 2: host_theater.m waits on the main thread (host_main_sync). With the game thread the caller can hold a
Compositor frame open, and a wait there puts UIKit's time into the frame's latency. Main-only work there is queued
(host_main_async, which runs at once when the caller is the main thread). The one wait left is the debug-only
reopen test's read of the ornament. At run time the open frame is a no-wait zone of host_main_thread.h, which
counts any wait made inside one (game_thread_visionos_probe.c).

The game's event poll (host_sdl_poll_event) runs inside that open frame too, so what it reaches in host_sdl.c hops
with host_main_poll_hop, which waits everywhere but on the headset: a text field's keyboard going up or down held
the head-tracked picture still once per field.

Bug class 3: with the game on main, a changed path does something it did not do before. The attach must take the
renderer up at once there, and the frame a background hold finds open is ended early only with the game thread.
"""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
THEATER = 'port/ios/host/host_theater.m'
# what the headset's branch reads: game_thread_flag_probe.c (EXPECT_VISION_SETTING) fails on any other name
HEADSET_SETTING = 'debug.visionos_game_thread'
WAITS = {'host_main_sync', 'host_main_sync_f', 'dispatch_sync', 'dispatch_sync_f'}
# the debug reopen test reads the ornament's state from main, with no renderer and so no frame open
WAITS_ALLOWED = {'host_theater_test_toggle': {'host_main_sync'}}

SDL = 'port/ios/host/host_sdl.c'
POLL = 'host_sdl_poll_event'


def poll_waits(text):
    reached = source.reach_in(text, POLL, depth=6, where=SDL)
    return {name: sorted(found) for name, body in sorted(reached.items())
            if (found := set(source.called_names(body)) & WAITS)}


def written_default(name):
    section, key = name.split('.')
    schema = json.loads((ROOT / 'port/settings/config.schema.json').read_text())
    return schema['properties'][section]['properties'][key]['default']


def calls(name):
    return set(source.called_names(source.body(THEATER, name)))


def test_headset_setting_is_off_where_the_file_holds_it():
    assert written_default(HEADSET_SETTING) is False, \
        f'{HEADSET_SETTING} is written into config.toml at true: a headset would start the thread'


def test_the_shared_setting_would_fail_this_check():
    # the check above has teeth: the other platforms' setting is exactly the case it refuses
    assert written_default('debug.game_thread') is True


def test_theater_never_waits_on_main():
    text = source.read(THEATER)
    names = {definition[0] for definition in source.definitions(text, THEATER)}
    assert 'host_theater_attach' in names and len(names) > 40, 'host_theater.m\'s functions were not found'
    waiting = {name: sorted(found) for name in sorted(names)
               if (found := (set(source.called_names(source.body_in(text, name, THEATER))) & WAITS)
                   - WAITS_ALLOWED.get(name, set()))}
    assert not waiting, f'host_theater.m waits on the main thread outside the debug reopen test: {waiting}'
    assert calls('host_theater_test_toggle') & WAITS == WAITS_ALLOWED['host_theater_test_toggle']


def test_event_poll_never_waits_on_main():
    text = source.read(SDL)
    assert 'text_input_update' in source.reach_in(text, POLL, depth=6, where=SDL), 'the poll\'s callees were not found'
    assert not poll_waits(text), f'the event poll waits on the main thread inside the open frame: {poll_waits(text)}'
    # the check has teeth: the wait this replaced is found again
    waited = source.mutated(text, 'host_main_poll_hop_f(window, text_input_stop_main)',
                            'host_main_sync_f(window, text_input_stop_main)')
    assert poll_waits(waited) == {'text_input_update': ['host_main_sync_f']}


def test_game_on_main_keeps_its_paths():
    # the game on main: the renderer is taken up inside the attach, before anything is left in the latch
    assert source.calls_in_order(source.body(THEATER, 'host_theater_attach'), 'host_game_thread_enabled',
                                 'host_theater_adopt', 'host_renderer_latch_publish')
    # a frame given up early is ended the same way with and without the game thread, and in one place
    # (test_theater_frame_finished.py runs every way out against the Compositor's rules)
    assert 'host_game_thread_enabled' not in calls('frame_finish')
    assert 'frame_finish' in calls('host_theater_active')
    # a background hold ends the open frame only with the game thread
    hold = source.body(THEATER, 'host_theater_frame_end_for_hold')
    assert source.calls_in_order(hold, 'host_game_thread_enabled', 'host_theater_frame_end_if_owner')
