"""Flashlight shadow maps (light_visibility.h, the MAP path): the setting is a profile choice that only Enhanced keeps."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

KEY = "display.flashlight_shadows"


def _read(path):
    return (ROOT / path).read_text()


def test_setting_follows_the_graphics_mode_and_profile():
    """The class: a graphics-mode setting missing from one of its tables. The shadow map setting is on by default (the
    traced path keeps any light it already shadows), a profile may set it for each workload, and Classic and Hardcore
    turn it off whatever the profile says."""
    config = _read("port/linux/src/port_config.c")
    entry = re.search(r'\{ "%s", _config_integer, "([^"]*)"' % re.escape(KEY), config)
    assert entry and entry.group(1) == "1"
    assert '"debug.flashlight_shadows"' not in config
    keys = _read("port/linux/src/port_profile_keys.h")
    assert 'PROFILE_INTEGER("%s", 0, 4)' % KEY in keys
    assert 'PROFILE_VARIABLE("%s")' % KEY in keys
    modes = _read("port/linux/src/port_graphics_modes.h")
    row = re.search(r'X\("%s", "([^"]*)", "([^"]*)"\)' % re.escape(KEY), modes)
    assert row and row.groups() == ("0", "0")
    assert '{"%s", PORT_PROFILE_HOT}' % KEY in _read("port/linux/src/port_profile_apply.h")
    assert '@"%s"' % KEY in _read("port/ios/host/host_perf_reports.m")
    assert '"%s": "0"' % KEY in _read("tools/mac_run.py")


def test_game_reads_the_profile_value_and_skips_versus_play():
    """The guest reads the setting through the profile (gameplay scene) and turns it off in player-versus-player."""
    lights = ROOT / "source/objects/object_lights.c"
    assert KEY in probe_source.body(lights, "light_visibility_choose_maps")
    assert probe_source.reach_contains(lights, "light_visibility_choose_maps", "config_scene_integer(")
    assert probe_source.reach_contains(lights, "light_visibility_choose_maps", "game_engine_running(")


def test_no_reader_of_the_retired_debug_key():
    pattern = re.compile(r'config_[a-z_]+\("debug\.flashlight_shadows"')
    for folder in ("source", "port"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in (".c", ".h", ".m", ".mm", ".cpp", ".swift"):
                assert not pattern.search(path.read_text(errors="ignore")), path


def test_light_map_shaders_are_flagged_by_their_key_not_their_text():
    """The class: a backend deciding what a shader binds by searching its translated source. The pixel key's
    light_visibility rides into gpu_shader_create as a stage flag; every layer that checks or stores the stage masks
    the flag off, and capture keeps it so a replay creates the same shader."""
    metal = ROOT / "port/ios/host/gpu_metal.m"
    assert "#define LIGHT_MAP 1" not in _read("port/ios/host/gpu_metal.m")
    for name in ("GPU_SHADER_READS_LIGHT_MAP", "GPU_SHADER_STAGE_MASK"):
        assert probe_source.reach_contains(metal, "gpu_metal_shader_create", name, depth=1)
    device = ROOT / "port/linux/src/d3d8_device.c"
    for name in ("LIGHT_VISIBILITY_MAP", "GPU_SHADER_READS_LIGHT_MAP"):
        assert probe_source.reach_contains(device, "pixel_shader_stage", name, depth=1)
    for creator in ("fragment_entry_get", "shader_replay"):
        assert probe_source.reach_contains(device, creator, "pixel_shader_stage(", depth=1)
    assert not re.search(r"gpu_shader_create\(\s*GPU_SHADER_PIXEL\b", device.read_text())
    validate = ROOT / "port/ios/host/gpu_validate.c"
    assert probe_source.reach_contains(validate, "validate_shader_create", "GPU_SHADER_STAGE_MASK", depth=1)
    assert re.search(r"\.shader_create\(\s*flags\s*,", probe_source.body(validate, "validate_shader_create"))
    assert probe_source.reach_contains(ROOT / "port/linux/src/gpu_gl.c", "gpu_gl_shader_create", "GPU_SHADER_STAGE_MASK",
                                       depth=1)
    capture = probe_source.body(ROOT / "port/ios/host/gpu_capture.c", "capture_shader_create")
    assert re.search(r"entry->stage\s*=\s*stage\s*;", capture)
    assert not re.search(r"\(\s*uint8_t\s*\)\s*stage\b", capture)
