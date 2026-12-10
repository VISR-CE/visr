"""With `display.turn_warp` off, the SDL input path is the same as on main: no event watch, no warp calls, no warp lock.

The mouse watch and the drain count both take the warp's lock, so they must sit behind `host_turn_warp_active()`
(host_sdl.c). This fails when a warp call in the input path loses that gate.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SDL = ROOT / 'port/ios/host/host_sdl.c'


def _text():
    return SDL.read_text()


def test_the_mouse_watch_is_installed_only_with_the_warp_on():
    text = _text()
    installs = [m.start() for m in re.finditer(r'SDL_AddEventWatch\(\s*mouse_watch\b', text)]
    assert len(installs) == 1, installs
    guard = text[text.rindex('if (', 0, installs[0]):installs[0]]
    assert re.search(r'\bhost_turn_warp_active\(\)', guard), f'the mouse watch install is not gated on the warp: {guard!r}'


def test_every_warp_call_in_the_input_path_is_gated():
    text = _text()
    for m in re.finditer(r'\bhost_turn_warp_(\w+)\(', text):
        name = m.group(1)
        if name == 'active':
            continue
        line_start = text.rindex('\n', 0, m.start())
        before = text[text.rindex('\n', 0, line_start - 1):m.start()]
        body_start = text.rindex('\n{', 0, m.start())
        function = text[text.rindex('\n', 0, body_start - 1):body_start]
        gated = 'mouse_watched' in before or 'host_turn_warp_active()' in before or 'mouse_watch(' in function
        assert gated, f'host_turn_warp_{name} is called in host_sdl.c outside the warp gate'
