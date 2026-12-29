"""Controller prompt policy at the input/renderer boundary."""
from pathlib import Path
import subprocess
import tempfile
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source as probe_source  # noqa: E402


def block(source, signature):
    """The text from `signature` through its closing brace. Kept only for the tests that import it
    (rule 3a's legacy list); new code uses probekit.source."""
    start = source.index(signature)
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def blend_enums():
    source = (ROOT / 'source/rasterizer/xbox/rasterizer_xbox.c').read_text()
    return next(item.group() for item in re.finditer(r'enum\s*\{[^}]*\};', source)
                if 'NUMBER_OF_SHADER_FRAMEBUFFER_BLEND_FUNCTIONS' in item.group())


def glyph_blends():
    source = (ROOT / 'source/interface/controller_glyphs.h').read_text()
    return re.search(r'enum\s*\{[^}]*\};', source).group()


def test_keyboard_backdrop_stretch_uses_the_picture_size_not_the_texture_size():
    source = (ROOT / 'source/interface/virtual_keyboard.c').read_text()
    body = probe_source.body_in(source, 'virtual_keyboard_side_strips')
    assert 'left_source = {0, 0, 480, 1}' in body
    assert 'right_source = {0, 639, 480, 640}' in body


def test_initial_keyboard_owner(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    keyboard = (ROOT / 'source/interface/virtual_keyboard.c').read_text()
    cases = {
        'owner': ('controller_glyph_owner_probe.c', {
            '/* OWNER */': probe_source.function_in(keyboard, 'virtual_keyboard_set_controller_context'),
            '/* LAUNCH */': probe_source.function_in(keyboard, 'virtual_keyboard_launch')}),
    }
    for name, (fixture, replacements) in cases.items():
        program = (ROOT / 'port/ios/tests' / fixture).read_text()
        for marker, production in replacements.items():
            program = program.replace(marker, production)
        source, binary = tmp_path / f'{name}.c', tmp_path / name
        source.write_text(program)
        cc.build([source], output=binary, apple=True, sanitize=True, host_stubs=True)
        subprocess.run([str(binary)], check=True)


def test_virtual_keyboard_fallback_and_legend_patches(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = (ROOT / 'source/interface/virtual_keyboard.c').read_text()
    function = probe_source.function_in(source, 'virtual_keyboard_draw_background')
    program = (ROOT / 'port/ios/tests/controller_glyph_keyboard_probe.c').read_text().replace('/* BACKGROUND */', function).replace('/* GLYPH BLENDS */', glyph_blends())
    probe, binary = tmp_path / 'keyboard.c', tmp_path / 'keyboard'
    probe.write_text(program)
    cc.build([probe], output=binary, apple=True, sanitize=True, host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_native_controller_bridge_mapping(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = (ROOT / 'port/ios/host/host_sdl.c').read_text()
    function = probe_source.function_in(source, 'host_sdl_gamepad_glyph')
    program = (ROOT / 'port/ios/tests/controller_glyph_bridge_probe.c').read_text().replace('/* BRIDGE */', function)
    probe, binary = tmp_path / 'bridge.c', tmp_path / 'bridge'
    probe.write_text(program)
    sdl = cc.package('sdl3', link=False)
    includes, defines = sdl['includes'], sdl['defines']
    for tv in (0, 1):
        cc.build([probe], output=binary, apple=True, sanitize=True, includes=includes,
                 defines=[*defines, f'GLYPH_TEST_TV={tv}'],
                 options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'source')],
                 host_stubs=True)
        subprocess.run([str(binary)], check=True)


def test_hud_glyph_layout_color_and_fallback(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = (ROOT / 'source/interface/hud_messaging.c').read_text()
    function = probe_source.function_in(source, 'render_state_bitmap')
    program = (ROOT / 'port/ios/tests/controller_glyph_hud_probe.c').read_text().replace('/* HUD */', function).replace('/* GLYPH BLENDS */', glyph_blends()).replace('/* RENDERER BLENDS */', blend_enums())
    probe, binary = tmp_path / 'hud.c', tmp_path / 'hud'
    probe.write_text(program)
    cc.build([probe], output=binary, apple=True, sanitize=True, host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_legend_glyph_raise_keeps_box_inside_clip(tmp_path):
    """Bug class: legend glyph clipped by its box or clip, or off its caption's cap height."""
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    binary = tmp_path / 'fit'
    cc.build([ROOT / 'port/ios/tests/controller_glyph_fit_probe.c'], output=binary, apple=True, sanitize=True,
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'source')], host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_controller_glyph_draw_cache_and_clipping(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = (ROOT / 'source/interface/ui_widget.c').read_text()
    start = source.index('#ifdef HALO_IOS\n#define CONTROLLER_GLYPH_CACHE_SIZE')
    end = source.index('/* port: three reusable widgets bind a nonwrapping strip.', start)
    program = (ROOT / 'port/ios/tests/controller_glyph_draw_probe.c').read_text().replace('/* DRAW */', source[start:end])
    hud = (ROOT / 'source/interface/hud_draw.c').read_text()
    stock = probe_source.function_in(hud, 'hud_draw_bitmap_internal')
    expression = re.search(r'parameters\.framebuffer_blend_function\s*=\s*(\w+);', stock).group(1)
    program = program.replace('/* RENDERER BLENDS */', blend_enums()).replace('/* STOCK BLEND */',
        f'static int stock_hud_blend(void) {{ return {expression}; }}')
    renderer = (ROOT / 'source/rasterizer/xbox/rasterizer_xbox.c').read_text()
    tables = '\n'.join(re.search(r'static const unsigned long ' + name + r'\[[^]]*\]\s*=\s*\{.*?\};',
        renderer, re.S).group() for name in ('srcblend_table', 'destblend_table'))
    factors = 'enum { D3DBLEND_ZERO, D3DBLEND_ONE, D3DBLEND_SRCALPHA, D3DBLEND_INVSRCALPHA, D3DBLEND_DESTCOLOR, D3DBLEND_SRCCOLOR };'
    shader = (ROOT / 'source/rasterizer/xbox/rasterizer_xbox_dynavobgeom.c').read_text()
    final = next(item for item in re.findall(r'pixel_shader\.final_combiner_inputs_abcd\s*=\s*([^;]+);', shader)
                 if 'parameters->alpha_weighted' in item)
    alpha = re.findall(r'pixel_shader\.final_combiner_inputs_efg\s*=\s*([^;]+);', shader)[-1]
    program = program.replace('/* BLEND TABLES */', factors + tables).replace('/* FINAL COMBINER */',
        'static unsigned long glyph_final_combiner(struct rasterizer_dynamic_screen_geometry_parameters *parameters) '
        f'{{ return {final}; }}\n#define GLYPH_FINAL_ALPHA ({alpha})')
    probe, binary = tmp_path / 'draw.c', tmp_path / 'draw'
    probe.write_text(program)
    cc.build([probe], output=binary, apple=True, sanitize=True,
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'source')], host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_controller_glyph_requests(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    source = (ROOT / 'port/linux/src/xinput_sdl.c').read_text()
    function = probe_source.function_in(source, 'glyph_input_shown') + '\n' + \
        probe_source.function_in(source, 'glyph_keyboard_shown') + '\n' + \
        probe_source.function_in(source, 'halo_controller_glyph_request')
    program = (ROOT / 'port/ios/tests/controller_glyph_request_probe.c').read_text().replace('/* REQUEST */', function)
    settings = probe_source.region('port/linux/src/xinput_sdl.c', 'binding-environment')
    program = program.replace('/* BINDING SETTINGS */', settings).replace('/* BINDINGS READ */', probe_source.function_in(source, 'bindings_read'))
    activity = '\n'.join(probe_source.function_in(source, name) for name in ('glyph_input_note', 'halo_controller_glyph_pointer_activity', 'glyph_gamepad_controls', 'glyph_pad_activity', 'glyph_axis_event_started', 'halo_controller_glyph_input_event'))
    program = program.replace('/* ACTIVITY */', activity)
    probe_source.assert_extraction_closed(source, program, ('glyph_input_shown', 'glyph_keyboard_shown', 'halo_controller_glyph_request',
        'bindings_read', 'glyph_input_note', 'halo_controller_glyph_pointer_activity', 'glyph_gamepad_controls', 'glyph_pad_activity',
        'glyph_axis_event_started', 'halo_controller_glyph_input_event'), 'xinput_sdl.c')
    probe, binary = tmp_path / 'request.c', tmp_path / 'request'
    probe.write_text(program)
    sdl = cc.package('sdl3', link=False)
    includes, defines = sdl['includes'], sdl['defines']
    cc.build([probe], output=binary, apple=True, sanitize=True, relaxed=['unused-variable'],
             includes=includes, defines=defines,
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'port/runtime/include'),
                      '-iquote', str(ROOT / 'port/linux/src'), '-iquote', str(ROOT / 'port/ios/host')],
             host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_controller_glyph_policy(tmp_path):
    # Wrong semantic bindings, shared-player state, or losing shoulder/axis
    # identity must change the request the renderer receives.
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    program = r'''
#include <assert.h>
#include <string.h>
#include "halo_controller_glyphs.h"
int main(void) {
 assert(halo_glyph_keyboard_action(18) == 13); /* action, independent of X/reload */
 assert(halo_glyph_keyboard_action(19) == 7);
 assert(halo_glyph_keyboard_action(20) == 6);
 assert(halo_glyph_keyboard_action(22) == 4);
 assert(halo_glyph_keyboard_action(26) == 5);
 assert(halo_glyph_keyboard_action(27) == 10);
 assert(halo_glyph_keyboard_action(100) == -1);
 assert(halo_glyph_element(4) == 10); /* Black -> right shoulder */
 assert(halo_glyph_element(5) == 9); /* White -> left shoulder */
 assert(halo_glyph_element(6) == 4); /* trigger axis */
 assert(halo_glyph_element(7) == 5);
 assert(halo_glyph_is_axis(6) && halo_glyph_is_axis(7));
 assert(halo_glyph_is_axis(16) && halo_glyph_is_axis(17));
 assert(!halo_glyph_is_axis(4));
 assert(halo_glyph_element(-1) == -1 && halo_glyph_element(18) == -1);
 return 0;
}
'''
    probe = tmp_path / 'glyphs.c'
    probe.write_text(program)
    binary = tmp_path / 'glyphs'
    cc.build([probe], output=binary, apple=True, sanitize=True,
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'source')], host_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_keyboard_symbol_and_original_legend_policy(tmp_path):
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    binary = tmp_path / 'keyboard-symbol-policy'
    cc.build([ROOT / 'port/ios/tests/keyboard_symbol_policy_probe.c'], output=binary, apple=True, sanitize=True,
             options=['-iquote', str(ROOT / 'port/linux/include')], host_stubs=True)
    subprocess.run([str(binary)], check=True)


def run_keyboard_menu_keys_probe(tmp_path, mutate=None):
    """Runs the real keyboard_gamepad (and the legend's key table) in keyboard_menu_keys_probe.c; mutate edits
    xinput_sdl.c first, for a negative control. Returns the probe's exit status."""
    source = (ROOT / 'port/linux/src/xinput_sdl.c').read_text()
    if mutate:
        mutated = mutate(source)
        assert mutated != source, 'the mutation changed nothing'
        source = mutated
    program = (ROOT / 'port/ios/tests/keyboard_menu_keys_probe.c').read_text()
    for marker, name in (('/* ANALOG */', 'analog'), ('/* TYPING */', 'typing_gamepad'),
                         ('/* KEYBOARD */', 'keyboard_gamepad')):
        program = program.replace(marker, probe_source.function_in(source, name))
    probe, binary = tmp_path / 'keys.c', tmp_path / 'keys'
    probe.write_text(program)
    sdl = cc.package('sdl3', link=False)
    includes, defines = sdl['includes'], sdl['defines']
    cc.build([probe], output=binary, apple=True, sanitize=True, relaxed=['unused-variable', 'unused-function'],
             includes=includes, defines=defines,
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'port/linux/src')],
             host_stubs=True)
    return subprocess.run([str(binary)], check=False).returncode


def test_backspace_is_the_secondary_menu_key_and_still_edits_text(tmp_path):
    """Backspace (the key Mac keyboards label "delete") triggers a list screen's secondary action, forward
    delete is an alias, and on a text-entry screen neither reaches the menu. Every key the legend names (Enter,
    Escape, E, Tab) presses the button it names. Runs the real keyboard_gamepad."""
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    assert run_keyboard_menu_keys_probe(tmp_path) == 0


def test_a_legend_key_the_keyboard_does_not_press_fails_the_probe(tmp_path):
    """Negative control: with the table's keys no longer pressing their buttons (the legend would still draw Tab
    for CREATE), the probe fails."""
    if not cc.available(apple=True):
        import pytest
        pytest.skip('Apple compiler and frameworks are required')
    unwired = lambda text: text.replace(
        'pad->bAnalogButtons[menu_scancodes[button].button] |= analog(k[menu_scancodes[button].scancode]);', ';')
    assert run_keyboard_menu_keys_probe(tmp_path, unwired) != 0
    # and so must dropping the digital buttons' own table
    unwired = lambda text: text.replace('HALO_GLYPH_MENU_DIGITAL_BINDINGS(MENU_DIGITAL)', ';')
    assert run_keyboard_menu_keys_probe(tmp_path, unwired) != 0


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory:
        test_keyboard_symbol_and_original_legend_policy(Path(directory))
        test_controller_glyph_policy(Path(directory))
        test_controller_glyph_requests(Path(directory))
        test_controller_glyph_draw_cache_and_clipping(Path(directory))
        test_hud_glyph_layout_color_and_fallback(Path(directory))
        test_native_controller_bridge_mapping(Path(directory))
        test_virtual_keyboard_fallback_and_legend_patches(Path(directory))
        test_initial_keyboard_owner(Path(directory))
        test_backspace_is_the_secondary_menu_key_and_still_edits_text(Path(directory))
