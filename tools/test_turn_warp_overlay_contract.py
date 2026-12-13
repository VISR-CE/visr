"""SMOOTH VIEW's debug status line is drawn after the re-aim, and its A/B switch reaches only development builds.

The class of bug this guards: a debug overlay drawn into the part of the frame the turn-warp presenter replaces. The
presenter re-aims the picture taken before the HUD (gpu_metal.m: `host_turn_warp_before_hud`) and the HUD is drawn
over the result, so text queued with the game's debug strings shows on the re-aimed picture; text drawn any other way
can be re-aimed away or never shown, as the prototype's status line was. The line is queued in
`halo_render_scale_overlay`, which `render_interpolation_frame_begin` calls every frame, with `render_debug_string`.

The A/B switch (Back+Y on a controller, F7 on a keyboard) never changes `host_turn_warp_active`: it makes
`turn_warp_frame_decide` say no, so the presenter shows frames as drawn and the layer keeps one owner.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

RENDERER = ROOT / 'port/ios/host/gpu_metal.m'
DEVICE = ROOT / 'port/linux/src/d3d8_device.c'
INTERPOLATION = ROOT / 'port/linux/game/render_interpolation.c'
GAMEPAD = ROOT / 'port/linux/src/xinput_sdl.c'
PLATFORM = ROOT / 'port/linux/src/sdl_platform.c'
PRESENTER = ROOT / 'port/ios/host/host_turn_warp.m'
IMPORTS = ROOT / 'port/runtime/host_imports.list'


def _code(text):
    return probe_source.mask(text)


def _index(text, pattern, where):
    found = re.search(pattern, text)
    assert found, '%s: %s not found' % (where, pattern)
    return found.start()


def test_the_re_aim_comes_before_the_hud():
    text = _code(probe_source.read(RENDERER))
    reaim = _index(text, r'\bhost_turn_warp_before_hud\s*\(', 'gpu_metal.m')
    hud = text.find('perf_group = HOST_PERF_HUD', reaim)
    assert hud > reaim, 'gpu_metal.m: the HUD group must start after host_turn_warp_before_hud'
    between = text[reaim:hud]
    assert not re.search(r'\brender_debug|\bdebug_string', between), 'nothing draws text between the re-aim and the HUD'


def test_the_status_line_is_queued_with_the_debug_strings():
    overlay = _code(probe_source.function(DEVICE, 'halo_render_scale_overlay'))
    line = _index(overlay, r'\bturn_warp_status_line\s*\(', 'halo_render_scale_overlay')
    draw = _index(overlay, r'\brender_debug_string\s*\(', 'halo_render_scale_overlay')
    assert line < draw, 'the status line is added before the debug string is queued'
    begin = _code(probe_source.function(INTERPOLATION, 'render_interpolation_frame_begin'))
    assert re.search(r'\bhalo_render_scale_overlay\s*\(', begin), 'the overlay is queued every frame'


def test_the_status_line_is_development_only_and_names_the_presenter_state():
    body = _code(probe_source.function(DEVICE, 'turn_warp_status_line'))
    assert re.search(r'!\s*host_development_hooks\s*\(\s*\)', body), 'gated by host_development_hooks'
    assert re.search(r'!\s*host_turn_warp_active\s*\(\s*\)', body), 'shown only with SMOOTH VIEW available'
    assert re.search(r'\bhost_turn_warp_label\s*\(', body), "the presenter's half comes from host_turn_warp_label"
    assert re.search(r'\brender_interpolation_turn_warp_switched_on\s*\(', body), 'it shows the A/B state'
    assert re.search(r'^\s*host_turn_warp_label\b', probe_source.read(IMPORTS), re.MULTILINE), 'host_turn_warp_label is imported'
    label = probe_source.function(PRESENTER, 'host_turn_warp_label', which='RE-AIMING')
    for word in ('RE-AIMING', 'AS DRAWN', 'HZ', 'FPS'):
        assert re.search(re.escape(word), label), 'host_turn_warp_label shows %s' % word


def test_the_switch_turns_the_presenter_off_without_touching_the_layer():
    decide = _code(probe_source.function(INTERPOLATION, 'turn_warp_frame_decide'))
    assert re.search(r'\bturn_warp_switched_off\b', decide), 'turn_warp_frame_decide honors the A/B switch'
    switch = _code(probe_source.function(INTERPOLATION, 'render_interpolation_turn_warp_switch'))
    assert 'host_turn_warp_' not in switch, 'the switch changes no presenter or layer state'


def test_the_switch_inputs_are_development_only():
    chord = _code(probe_source.function(GAMEPAD, 'turn_warp_switch_chord'))
    assert re.search(r'!\s*host_development_hooks\s*\(\s*\)', chord)
    assert re.search(r'\brender_interpolation_turn_warp_switch\s*\(', chord)
    platform = _code(probe_source.read(PLATFORM))
    key = _index(platform, r'SDL_SCANCODE_F7\b', 'sdl_platform.c')
    statement = platform[key:platform.find(';', key)]
    assert re.search(r'\bhost_development_hooks\s*\(\s*\)', statement), 'F7 is gated by host_development_hooks'
    assert re.search(r'\brender_interpolation_turn_warp_switch\s*\(', statement)
