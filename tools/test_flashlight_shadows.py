"""Flashlight shadow maps (light_visibility.h, the MAP path): the setting is a profile choice that only Enhanced keeps."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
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
    source = _read("source/objects/object_lights.c")
    start = source.index("static void light_visibility_choose_maps(\n")
    body = source[start:source.index("\n}\n", start)]
    assert 'config_scene_integer("%s"' % KEY in body
    assert "game_engine_running()" in body


def test_no_reader_of_the_retired_debug_key():
    pattern = re.compile(r'config_[a-z_]+\("debug\.flashlight_shadows"')
    for folder in ("source", "port"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in (".c", ".h", ".m", ".mm", ".cpp", ".swift"):
                assert not pattern.search(path.read_text(errors="ignore")), path
