#!/usr/bin/env python3
"""Static contract for the end of SMOOTH VIEW after silent presents:
one per-frame answer decides how the game draws, and the latch, which only falls, can fall on the Mac alone."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

from probekit import source as probe_source  # noqa: E402


def read(path):
    return probe_source.mask(probe_source.text(ROOT / path), strings=False)


HOST = read('port/ios/host/host_turn_warp.m')
PACING = read('port/linux/src/turn_warp_pacing.h')
METAL = read('port/ios/host/gpu_metal.m')

# input sampling and debug chords, which keep asking for the setting itself
ACTIVE_SITES = {
    'port/ios/host/host_sdl.c': 1,
    'port/linux/src/xinput_sdl.c': 1,
    'port/linux/src/sdl_platform.c': 1,
    'port/linux/src/d3d8_device.c': 1,
}
# sites that draw, aim the camera or pace frames
PRESENTING_SITES = (
    'port/linux/src/d3d8_device.c',
    'port/linux/game/render_interpolation.c',
    'source/game/player_control.c',
    'source/main/main.c',
    'port/ios/host/gpu_metal.m',
)


def path_of(name):
    matches = [p for p in ROOT.glob(f'**/{Path(name).name}') if p.as_posix().endswith(name)]
    if len(matches) != 1:
        raise AssertionError(f'{name}: {len(matches)} files')
    return matches[0]


def calls(text, name):
    """calls of name, not counting its declarations and definition"""
    return [line for line in text.splitlines()
            if re.search(rf'\b{name}\s*\(', line)
            and line.split()[0] not in ('extern', 'static', 'int', 'bool', 'BOOL')]


class TurnWarpFallbackContract(unittest.TestCase):
    def test_warp_frame_follows_presenting(self):
        assignments = re.findall(r'\bwarp_frame\s*=\s*([^;]+);', METAL)
        self.assertEqual(sorted(a.split('&&')[0].strip() for a in assignments),
                         ['NO', 'host_turn_warp_presenting()'])

    def test_split_screen_is_never_re_aimed(self):
        # the gun-hole search reads the whole frame, so it may only run when one player owns the frame
        call = re.search(r'render_interpolation_turn_warp_frame\(([^;]+?)\)\)\s*\{', read('source/main/main.c'), re.S)
        self.assertIsNotNone(call)
        self.assertIn('player_window_count == 1 &&', call.group(1))

    def test_drawing_sites_ask_presenting(self):
        for name in PRESENTING_SITES:
            with self.subTest(name=name):
                self.assertTrue(calls(read(path_of(name)), 'host_turn_warp_presenting'))

    def test_only_input_and_debug_sites_ask_active(self):
        found = {}
        for folder in ('port', 'source'):
            for path in (ROOT / folder).rglob('*'):
                if path.suffix not in ('.c', '.m') or path.name == 'host_turn_warp.m' or 'tests' in path.relative_to(ROOT).parts:
                    continue
                count = len(calls(probe_source.mask(path.read_text(errors='replace'), strings=False),
                                  'host_turn_warp_active'))
                if count:
                    found[path.relative_to(ROOT).as_posix()] = count
        self.assertEqual(found, ACTIVE_SITES)

    def test_latch_only_falls_and_in_one_place(self):
        assignments = re.findall(r'(?:->|\.)fallen\s*=(?!=)\s*([^;,}]+)', PACING)
        self.assertEqual([a.strip() for a in assignments], ['1'])
        self.assertIn('p->fallen = 1', probe_source.body_in(PACING, 'turn_warp_pacing_fall'))
        for caller in ('turn_warp_pacing_back_off', 'turn_warp_pacing_game_frame'):
            self.assertIn('turn_warp_pacing_fall(p, ', probe_source.body_in(PACING, caller))
        self.assertIn('turn_warp_pacing_game_frame(&pacing, ', probe_source.body_in(HOST, 'host_turn_warp_wait'))
        # (only a shown present feeds the watchdog: one that is scheduled and never shown leaves the picture frozen)
        self.assertEqual(HOST.count('turn_warp_pacing_shown('), 1)
        self.assertIsNotNone(re.search(r'if \(done\.presentedTime > 0\.0\)\s*turn_warp_pacing_shown\(&pacing, ', HOST))
        self.assertEqual(re.findall(r'atomic_store\(&fallen,\s*([^)]+)\)', HOST), ['1'])
        self.assertIn('atomic_store(&fallen, 1)', probe_source.body_in(HOST, 'fell_locked'))
        self.assertIsNone(re.search(r'(?<![\w.>])fallen\s*=(?!=)\s*0', HOST.replace(
            'static _Atomic int fallen', '')))

    def test_presents_out_are_never_written_off_where_it_can_fall(self):
        self.assertEqual(len(re.findall(r'in_flight\s*=(?!=)\s*0\b', PACING)), 1)
        # the one write-off sits in the branch a build that can fall never takes
        self.assertRegex(PACING, r'if \(p->falls\)[\s\S]*?\} else if \(p->in_flight > 0 &&'
                                 r'[\s\S]*?p->in_flight = 0;')

    def test_presenting_is_the_setting_and_the_latch(self):
        # where nothing falls (TURN_WARP_PACING_FALLS 0), presenting is the setting read once a frame
        body = probe_source.body_in(HOST, 'host_turn_warp_frame_end')
        self.assertIn('host_turn_warp_active() && !atomic_load(&fallen)', body)

    def test_drawable_is_asked_for_only_after_the_model_agrees(self):
        self.assertEqual(HOST.count('[window_layer nextDrawable]'), 1)
        before = HOST[:HOST.index('[window_layer nextDrawable]')]
        decide = before.rindex('turn_warp_pacing_decide(')
        self.assertRegex(before[decide:], r'if \(choice == TURN_WARP_SKIP\)\s*\{[^}]*return;')

    def test_only_the_mac_build_falls(self):
        match = re.search(r'#ifdef HALO_NATIVE_MAC\n(#define TURN_WARP_PACING_FALLS.*?)\n#else\n(.*?)\n#endif', PACING, re.S)
        self.assertIsNotNone(match)
        mac, other = match.groups()
        self.assertIn('#define TURN_WARP_PACING_FALLS 1', mac)
        self.assertIn('#define TURN_WARP_PACING_FALLS 0', other)
        defines = [line for line in PACING.splitlines() if line.split()[:2] == ['#define', 'TURN_WARP_PACING_FALLS']]
        self.assertEqual(len(defines), 2)
        self.assertRegex(PACING, r'\.falls\s*=\s*TURN_WARP_PACING_FALLS\b')
        # where it cannot fall, presenting is the setting: the latch is the only difference
        body = probe_source.body_in(HOST, 'host_turn_warp_frame_end')
        self.assertIn('host_turn_warp_active() && !atomic_load(&fallen)', body)


    def test_a_drawable_taken_across_the_fall_is_dropped(self):
        after = HOST[HOST.index('[window_layer nextDrawable]'):]
        guard = after[:after.index('prepare_ready(')]
        self.assertRegex(guard, r'if \(atomic_load\(&fallen\)\)\s*\{[\s\S]*?slots\[index\]\.users--;[\s\S]*?return;')

    def test_the_system_link_starts_once_the_presents_have_drained(self):
        body = probe_source.body_in(HOST, 'host_turn_warp_frame_end')
        self.assertIn('turn_warp_pacing_drained(', body)
        self.assertRegex(PACING, r'#define TURN_WARP_PACING_DRAIN_WAIT 0\.25\b')

    def test_the_fall_ends_the_display_link_on_its_own_thread(self):
        fell = probe_source.body_in(HOST, 'fell_locked')
        self.assertRegex(fell, r'atomic_store\(&fallen, 1\);\s*stop_clock\(\);')
        stop = probe_source.body_in(HOST, 'stop_clock')
        self.assertRegex(stop, r'CFRunLoopPerformBlock\([\s\S]*?\[clock_link invalidate\];[\s\S]*?CFRunLoopStop')
        self.assertIn('CFRunLoopWakeUp(loop)', stop)
        # the published run loop outlives its thread: retained, stored once and never cleared
        self.assertEqual(HOST.count('atomic_store(&clock_run_loop, '), 1)
        self.assertIn('atomic_store(&clock_run_loop, (CFRunLoopRef)CFRetain(CFRunLoopGetCurrent()))', HOST)
    def test_the_presenter_uses_the_layer_only_inside_its_section(self):
        # one door into present, and the gate is held around it
        self.assertEqual(HOST.count('present(link, '), 1)
        self.assertRegex(HOST, r'os_unfair_lock_lock\(&layer_gate\);\s*present\(link, now\);\s*'
                               r'os_unfair_lock_unlock\(&layer_gate\);')
        self.assertEqual(HOST.count('os_unfair_lock_lock(&layer_gate)'), 1)
        self.assertEqual(HOST.count('os_unfair_lock_trylock(&layer_gate)'), 1)
        self.assertIn('os_unfair_lock_trylock(&layer_gate)', probe_source.body_in(HOST, 'layer_gate_wait'))
        # every call on the layer or its drawables is in present, so inside the section
        for call in ('[window_layer nextDrawable]', '[drawable present]', 'presentDrawable:'):
            with self.subTest(call=call):
                self.assertEqual(HOST.count(call), 1)
                self.assertIn(call, probe_source.body_in(HOST, 'present'))

    def test_a_layer_change_waits_for_the_presenter_to_leave_its_section(self):
        body = probe_source.body_in(HOST, 'host_turn_warp_pause', which='turn_warp_pacing_pause(')
        paused = body.index('turn_warp_pacing_pause(')
        waited = body.index('layer_gate_wait()')
        self.assertLess(paused, waited)
        # nothing returns before the wait, a fallen presenter included: its last refresh may still be in the section
        self.assertNotIn('return', body[:waited])
        # a wait that runs out ends the presenter by the one door
        self.assertRegex(body[waited:], r'turn_warp_pacing_gate_lost\(&pacing, [^;]*\);\s*fell_locked\(event\);')
        self.assertIn('turn_warp_pacing_fall(p, TURN_WARP_PACING_GATE', probe_source.body_in(PACING, 'turn_warp_pacing_gate_lost'))
        # the wait is longer than the longest call in the section, nextDrawable's own second
        self.assertGreater(float(probe_source.macro_in(HOST, 'TURN_WARP_GATE_WAIT').split()[-1]), 1.0)

    def test_next_drawable_always_gives_up(self):
        # the section's bound rests on nextDrawable's own timeout: nothing in the hosts turns it off
        writes = []
        for folder in ('port/ios', 'port/macos'):
            for path in (ROOT / folder).rglob('*'):
                if path.suffix not in ('.m', '.mm', '.c', '.h', '.swift') or 'tests' in path.relative_to(ROOT).parts:
                    continue
                text = probe_source.mask(path.read_text(errors='replace'), strings=False)
                writes += re.findall(r'allowsNextDrawableTimeout\s*=(?!=)\s*(\w+)', text)
                writes += re.findall(r'setAllowsNextDrawableTimeout:\s*(\w+)', text)
        # the window's layer and the second display's: every layer that sets it leaves it on
        self.assertTrue(writes)
        self.assertEqual(set(writes), {'YES'})

    def test_the_mac_present_is_made_in_the_section_and_never_after_the_fall(self):
        self.assertRegex(HOST, r'#if TURN_WARP_PACING_FALLS\b[^#]*?\[commands commit\];\s*'
                               r'\[commands waitUntilScheduled\];[^#]*?goes = !atomic_load\(&fallen\);[^#]*?'
                               r'if \(goes\)\s*\[drawable present\];\s*\}\s*#else\s*'
                               r'\[commands presentDrawable:drawable\];')

    def test_no_window_state_excuses_unshown_presents_without_end(self):
        resolved = probe_source.body_in(PACING, 'turn_warp_pacing_resolved')
        # the count nothing excuses is taken before the hidden and disturbed excuses are looked at
        self.assertLess(resolved.index('unshown_hard'), resolved.index('p->hidden'))
        self.assertLess(resolved.index('unshown_hard'), resolved.index('disarm_until'))
        self.assertIn('turn_warp_pacing_fall(p, TURN_WARP_PACING_UNCONFIRMED', resolved)
        self.assertEqual(len(re.findall(r'unshown_hard\s*=(?!=)\s*0', PACING)), 1)
        # disturbances are excused for a bounded time
        disturbed = probe_source.body_in(PACING, 'turn_warp_pacing_disturbed')
        self.assertIn('TURN_WARP_PACING_DISTURBED_MOST', disturbed)
        self.assertEqual(len(re.findall(r'disarm_until\s*=(?!=)', PACING)), 1)

    def test_the_launch_marker_is_written_first_and_cleared_only_by_a_clean_stop(self):
        # written where the presenter starts, before its display link and thread exist
        start = probe_source.body_in(HOST, 'start')
        self.assertLess(start.index('marker_set(YES)'), start.index('display_link('))
        self.assertLess(start.index('marker_set(YES)'), start.index('[thread start]'))
        self.assertEqual(HOST.count('marker_set(YES)'), 1)
        # taken away in two places only: by the launch that found it, and by a clean stop as the app is left
        self.assertEqual(HOST.count('marker_set(NO)'), 2)
        self.assertIn('marker_set(NO)', probe_source.body_in(HOST, 'marker_found'))
        leaving = probe_source.body_in(HOST, 'host_turn_warp_leaving', which='turn_warp_pacing_clean_stop')
        self.assertRegex(leaving, r'clean = turn_warp_pacing_clean_stop\(&pacing\);[\s\S]*?if \(clean\)\s*marker_set\(NO\);')
        # the presenter is stopped and outside its layer section before the run is judged
        self.assertTrue(probe_source.calls_in_order(leaving, 'turn_warp_pacing_pause', 'layer_gate_wait', 'stop_clock',
                                                    'turn_warp_pacing_clean_stop'))
        # never from an exit handler: the quit signal's path ends in exit() too, with the window server gone
        self.assertNotIn('atexit', HOST)
        # the app's one exit path asks, before anything that can take seconds
        leave = probe_source.body_in(probe_source.mask(
            (ROOT / 'port/ios/host/host_main.m').read_text(), strings=False), 'host_exit')
        self.assertLess(leave.index('host_turn_warp_leaving()'), leave.index('host_save_writer_wait('))

    def test_a_launch_that_finds_the_marker_keeps_the_setting_and_stays_off(self):
        active = probe_source.body_in(HOST, 'host_turn_warp_active', which='display.turn_warp')
        self.assertRegex(active, r'on = host_config_boolean\("display\.turn_warp", 0\);\s*'
                                 r'#if TURN_WARP_PACING_FALLS\s*if \(on && marker_found\(\)\)\s*on = 0;')
        # nothing writes the setting
        self.assertNotIn('host_config_set', HOST)
        clean = probe_source.body_in(PACING, 'turn_warp_pacing_clean_stop')
        self.assertRegex(clean, r'if \(p->in_flight > 0\)\s*return 0;')

    def test_the_debug_fall_takes_the_real_fall_path(self):
        wait = probe_source.body_in(HOST, 'host_turn_warp_wait')
        self.assertRegex(wait, r'word = turn_warp_pacing_force\(&pacing, now\);\s*\}\s*fell_locked\(word\);')
        self.assertIn('debug.turn_warp_force_fall', HOST)


if __name__ == '__main__':
    unittest.main()
