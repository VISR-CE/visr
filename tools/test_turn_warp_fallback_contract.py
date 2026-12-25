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
                if path.suffix not in ('.c', '.m') or path.name == 'host_turn_warp.m' or 'tests' in path.parts:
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
    def test_the_debug_fall_takes_the_real_fall_path(self):
        wait = probe_source.body_in(HOST, 'host_turn_warp_wait')
        self.assertRegex(wait, r'word = turn_warp_pacing_force\(&pacing, now\);\s*\}\s*fell_locked\(word\);')
        self.assertIn('debug.turn_warp_force_fall', HOST)


if __name__ == '__main__':
    unittest.main()
