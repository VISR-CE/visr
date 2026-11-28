"""The graphics modes' table (port/linux/src/port_graphics_modes.h) against the settings it replaces."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_check
import settings_schema
from probekit import source

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / 'port/linux/src/port_graphics_modes.h'
VALUE = r'(?:"([^"]*)"|NULL)'


def rows():
    body = source.region(HEADER, 'graphics-mode-settings')
    found = re.findall(rf'X\("([a-z_.0-9]+)", {VALUE}, {VALUE}\)', body)
    assert len(found) == body.count('X('), 'a row the test cannot read'
    return [(name, hardcore or None, classic or None) for name, hardcore, classic in found]


def valid(kind, text):
    if kind == 'boolean':
        return text in ('true', 'false')
    if kind == 'integer':
        return re.fullmatch(r'-?[0-9]+', text) is not None
    if kind == 'number':
        return re.fullmatch(r'-?[0-9]+\.[0-9]+', text) is not None
    return kind == 'string' and '"' not in text


def test_modes_are_ordered_and_enhanced_is_the_default():
    text = HEADER.read_text()
    assert re.search(r'graphics_mode_names\[NUMBER_OF_GRAPHICS_MODES\] = \{ "hardcore", "classic", "enhanced" \}', text)
    setting = settings_schema.config_settings()['display.graphics']
    assert setting['type'] == 'string' and setting['default'] == 'enhanced'
    assert setting['x-environment'] == 'HALO_GRAPHICS'


def test_every_row_names_a_setting_with_a_value_of_its_type():
    settings = settings_schema.config_settings()
    names = [name for name, _, _ in rows()]
    assert len(names) == len(set(names))
    for name, hardcore, classic in rows():
        assert name in settings, f'{name} is in the mode table but is no setting'
        kind = settings[name]['type']
        # Hardcore is the original Xbox: it replaces every setting in the table
        assert hardcore is not None and valid(kind, hardcore), (name, hardcore)
        if classic is not None:
            assert valid(kind, classic), (name, classic)
            # Classic only removes additions, which Hardcore removes too
            assert classic == hardcore, name


def test_the_xbox_picture_size_and_rate():
    table = {name: hardcore for name, hardcore, _ in rows()}
    assert table['display.screen_width'] == '640' and table['display.render_height'] == '480'
    assert table['display.render_scale'] == '1.0' and table['display.resolution_scaling'] == 'original'
    assert table['display.frame_rate'] == '30' and table['display.interpolation'] == 'off'
    assert table['display.dynamic_resolution'] == 'false' and table['display.anti_aliasing'] == 'off'


def test_profiles_may_not_set_the_mode(tmp_path):
    assert 'display.graphics' not in profile_check.profile_keys()
    path = tmp_path / 'mode.toml'
    path.write_text('schema=1\nname="Mode"\nkind="model"\n[match]\nplatform="ios"\nmodels=["iPhone18,1"]\n'
                    '[display]\ngraphics="classic"\n')
    errors = profile_check.check_profile(path, profile_check.profile_keys())[0]
    assert any('display.graphics' in error for error in errors)


def test_crt_effect_is_off_by_default_and_not_a_profile_key():
    setting = settings_schema.config_settings()['display.crt_effect']
    assert setting['type'] == 'boolean' and setting['default'] is False
    assert 'display.crt_effect' not in profile_check.profile_keys()
    # Hardcore's own sub-setting: the mode table leaves it alone
    assert 'display.crt_effect' not in [name for name, _, _ in rows()]


def test_live_consumers(tmp_path):
    """Execute the production caches with the real resolver, without the Xbox SDK or a renderer."""
    import platform
    import shlex
    import subprocess
    import pytest
    from probekit import cc

    if platform.system() != 'Darwin':
        pytest.skip('Apple config probe uses xcrun and SDL3')
    import shutil
    if shutil.which('pkg-config') is None or subprocess.run(['pkg-config', '--exists', 'sdl3']).returncode != 0:
        pytest.skip('Apple config probe needs SDL3 from pkg-config')

    consumers = [
        ('port/linux/src/d3d8_device.c', 'frame_rate_flags'),
        ('port/linux/src/d3d8_device.c', 'graphics_settings_read'),
        ('port/linux/src/d3d8_device.c', 'render_scale_now'),
        ('port/linux/src/d3d8_device.c', 'screen_mode_choose'),
        ('port/linux/src/d3d8_device.c', 'native_hud_commit'),
        ('port/linux/src/d3d8_device.c', 'halo_screen_commit'),
        ('port/linux/src/xbox_textures.c', 'texture_upscale_settings_read'),
        ('port/linux/src/xbox_textures.c', 'xgpu_texture_cache_settings_read'),
        ('source/interface/hud_draw.c', 'hud_split_screen_layout'),
        ('source/models/models.c', 'model_lod_is_max'),
        ('port/linux/src/sdl_platform.c', 'halo_interpolation_enabled'),
        ('port/linux/src/text_hires.c', 'text_hires_enabled'),
        ('port/linux/src/ui_redraw.c', 'ui_redraw_enabled'),
    ]
    (tmp_path / 'graphics_live_consumers.h').write_text('\n'.join(source.function(*entry) for entry in consumers))
    sdl_cflags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', 'sdl3'], text=True))
    sdl_libs = shlex.split(subprocess.check_output(['pkg-config', '--libs', 'sdl3'], text=True))
    probe = tmp_path / 'graphics-live-probe'
    cc.build(['port/ios/tests/graphics_live_probe.c'], output=probe, apple=True, std='gnu17', defines=['HALO_ILP32=1'],
             includes=['port/linux/src', 'port/third_party/tomlc17', tmp_path,
                       *(flag[2:] for flag in sdl_cflags if flag.startswith('-I'))],
             libs=[flag[2:] for flag in sdl_libs if flag.startswith('-l')],
             options=['-O1', '-fsanitize=address', *(f for f in sdl_libs if f.startswith('-L'))],
             host_stubs=True, cwd=ROOT)
    result = subprocess.run([str(probe)], cwd=ROOT, check=True, capture_output=True, text=True)
    assert 'graphics_boolean_modes: ok' in result.stdout
    assert 'graphics_live_probe: ok' in result.stdout


# Additions the Xbox never drew that Enhanced deliberately leaves default-off, each with its reason.
ENHANCED_DEFAULT_OFF = {
    'display.first_person_legs': 'file-only choice, not part of the Enhanced feature list',
    'display.traced_shadows': 'needs hardware ray tracing; chosen per device profile, not a global default',
}


def test_enhanced_features_default_on():
    """Bug class: an Enhanced-only addition sat default-off, so the mode that is meant to draw it never did.

    Enhanced is the mode the table leaves alone, so a boolean the table forces off in Classic is an addition
    Enhanced draws exactly when its shipped default is true."""
    settings = settings_schema.config_settings()
    additions = [name for name, _, classic in rows()
                 if classic == 'false' and settings[name]['type'] == 'boolean']
    assert 'display.ambient_occlusion' in additions, 'the table no longer forces SSAO off in Classic'
    off = [name for name in additions if settings[name]['default'] is not True and name not in ENHANCED_DEFAULT_OFF]
    assert not off, f'Enhanced additions that ship default-off (fix the default or name an exception): {off}'
