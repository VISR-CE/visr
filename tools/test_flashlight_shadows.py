"""Flashlight shadow maps (light_visibility.h, the MAP path): the setting is a profile choice that only Enhanced keeps."""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

KEY = "display.flashlight_shadows"


def _read(path):
    return probe_source.text(ROOT / path)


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
    for name in ("GPU_SHADER_READS_LIGHT_MAP", "GPU_SHADER_TRACES_SHADOW", "GPU_SHADER_TRACES_LIGHT",
                 "GPU_SHADER_READS_CONSTANTS", "GPU_SHADER_STAGE_MASK"):
        assert probe_source.reach_contains(metal, "gpu_metal_shader_create", name, depth=1)
    assert not probe_source.reach_contains(metal, "gpu_metal_shader_create", "strstr(", depth=0)
    device = ROOT / "port/linux/src/d3d8_device.c"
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


PIXEL_SHADERS = ROOT / "port/linux/src/nv2a_psh.c"

STAGE_PROBE = r'''
#include "gpu.h"
#include "../game/light_visibility.h"
#include <string.h>

/* (the fields the stage is told by; xgpu.h's whole key needs the guest's headers) */
struct nv2a_pixel_shader_key { uint32_t light_visibility, traced_shadow, lighting_program[2]; };
struct nv2a_dialect { int msl; };
struct nv2a_lighting_slice { int cut; };
typedef uint32_t DWORD;

/* the registered programs: one told by each half of its hash */
static int nv2a_lighting_find(uint64_t program_hash, const DWORD **instructions, unsigned long *instruction_count,
	struct nv2a_lighting_slice *slice)
{
	(void)instructions, (void)instruction_count, (void)slice;
	return program_hash == 1 || program_hash == (uint64_t)1 << 32;
}

LIGHTING

FUNCTION

static struct nv2a_dialect dialect = { 1 };

static uint32_t flags(void (*fill)(struct nv2a_pixel_shader_key *))
{
	struct nv2a_pixel_shader_key key;
	uint32_t stage;

	memset(&key, 0, sizeof(key));
	fill(&key);
	stage = pixel_shader_stage(&dialect, &key);
	return (stage & GPU_SHADER_STAGE_MASK) == GPU_SHADER_PIXEL ? stage & ~(uint32_t)GPU_SHADER_STAGE_MASK : ~0u;
}

static void plain(struct nv2a_pixel_shader_key *key) { (void)key; }
static void map(struct nv2a_pixel_shader_key *key) { key->light_visibility = LIGHT_VISIBILITY_MAP; }
static void light(struct nv2a_pixel_shader_key *key) { key->light_visibility = LIGHT_VISIBILITY_TRACED; }
static void shadow(struct nv2a_pixel_shader_key *key) { key->traced_shadow = 1; }
static void lit(struct nv2a_pixel_shader_key *key) { key->lighting_program[0] = 1; }
static void lit_second(struct nv2a_pixel_shader_key *key) { key->lighting_program[1] = 1; }
static void lit_unknown(struct nv2a_pixel_shader_key *key) { key->lighting_program[0] = 2; }
static void lit_and_traced(struct nv2a_pixel_shader_key *key) { lit(key); light(key); shadow(key); }

int main(void)
{
	if (flags(plain) != 0) return 1;
	if (flags(map) != GPU_SHADER_READS_LIGHT_MAP) return 2;
	if (flags(light) != GPU_SHADER_TRACES_LIGHT) return 3;
	if (flags(shadow) != GPU_SHADER_TRACES_SHADOW) return 4;
	if (flags(lit) != GPU_SHADER_READS_CONSTANTS) return 5;
	if (flags(lit_second) != GPU_SHADER_READS_CONSTANTS) return 6;
	if (flags(lit_and_traced) != (GPU_SHADER_READS_CONSTANTS | GPU_SHADER_TRACES_LIGHT | GPU_SHADER_TRACES_SHADOW))
		return 7;
	/* a program nobody registered is translated unlit, and so is every key for GLSL: no constants to bind */
	if (flags(lit_unknown) != 0) return 8;
	dialect.msl = 0;
	if (flags(lit) != 0) return 9;
	return 0;
}
'''


def _run_stage_probe(tmp_path):
    if not cc.available():
        import pytest
        pytest.skip("A C compiler is required")
    device = ROOT / "port/linux/src/d3d8_device.c"
    probe = tmp_path / "pixel-stage.c"
    probe.write_text(STAGE_PROBE
                     .replace("LIGHTING", probe_source.function(PIXEL_SHADERS, "nv2a_pixel_shader_lighting"))
                     .replace("FUNCTION", probe_source.function(device, "pixel_shader_stage")))
    executable = tmp_path / "pixel-stage"
    cc.build([probe], output=executable, std="c11", includes=[ROOT / "port/linux/src"])
    return subprocess.run([str(executable)]).returncode


def test_each_pixel_key_names_everything_its_shader_binds(tmp_path):
    """The class: a shader whose extra buffers are never bound because nothing told the backend about them. Each key
    field that adds a binding sets its own flag, alone and together, and a plain key sets none."""
    assert _run_stage_probe(tmp_path) == 0


def test_a_key_that_loses_its_flag_is_caught(tmp_path):
    with probe_source.mutating(ROOT / "port/linux/src/d3d8_device.c", "stage |= GPU_SHADER_TRACES_LIGHT;", ";"):
        assert _run_stage_probe(tmp_path) == 3


def test_an_unlit_translation_that_claims_constants_is_caught(tmp_path):
    with probe_source.mutating(PIXEL_SHADERS, "return dialect->msl && program_hash &&", "return program_hash &&"):
        assert _run_stage_probe(tmp_path) == 9


def test_the_constants_flag_and_their_declaration_share_one_condition():
    """The translator declares buffer 4 and the device flags it: both ask `nv2a_pixel_shader_lighting`, and neither
    looks the program up itself, so the two cannot disagree."""
    for path, function in ((PIXEL_SHADERS, "nv2a_pixel_shader_translate"),
                           (ROOT / "port/linux/src/d3d8_device.c", "pixel_shader_stage")):
        assert probe_source.reach_contains(path, function, "nv2a_pixel_shader_lighting", depth=0)
        assert not probe_source.reach_contains(path, function, "nv2a_lighting_find", depth=0)


LIGHTS = ROOT / "source/objects/object_lights.c"
COUNT_PROBE = r'''
typedef int boolean;
#define FALSE 0
#define TRUE 1
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define LIGHT_VISIBILITY_MAPS MAPS

FUNCTION

int main(void)
{
	/* positive control: Enhanced's value outside versus play draws maps, capped at the window's slots */
	if (light_map_count_wanted(1, FALSE, TRUE, FALSE) != 1) return 1;
	if (light_map_count_wanted(LIGHT_VISIBILITY_MAPS + 3, FALSE, TRUE, FALSE) != LIGHT_VISIBILITY_MAPS) return 2;
	/* a profile value of 0 (Vision Pro), and the value Classic and Hardcore force */
	if (light_map_count_wanted(0, FALSE, TRUE, FALSE) != 0) return 3;
	if (light_map_count_wanted(CLASSIC, FALSE, TRUE, FALSE) != 0) return 4;
	if (light_map_count_wanted(HARDCORE, FALSE, TRUE, FALSE) != 0) return 5;
	/* player-versus-player draws none whatever the value */
	if (light_map_count_wanted(1, TRUE, TRUE, FALSE) != 0) return 6;
	if (light_map_count_wanted(4, TRUE, TRUE, FALSE) != 0) return 7;
	return 0;
}
'''


def _run_count_probe(tmp_path):
    if not cc.available():
        import pytest
        pytest.skip("A C compiler is required")
    modes = _read("port/linux/src/port_graphics_modes.h")
    classic, hardcore = re.search(r'X\("%s", "([^"]*)", "([^"]*)"\)' % re.escape(KEY), modes).groups()
    maps = re.search(r"LIGHT_VISIBILITY_MAPS = (\d+)", _read("port/linux/game/light_visibility.h")).group(1)
    probe = tmp_path / "flashlight-map-count.c"
    probe.write_text(COUNT_PROBE.replace("FUNCTION", probe_source.function(LIGHTS, "light_map_count_wanted")))
    executable = tmp_path / "flashlight-map-count"
    cc.build([probe], output=executable, std="c99", defines=[f"MAPS={maps}", f"CLASSIC={classic}",
                                                               f"HARDCORE={hardcore}"])
    return subprocess.run([str(executable)]).returncode


def test_no_map_at_zero_in_classic_or_in_versus_play(tmp_path):
    """The class: a path that runs while its setting says off. The window's map count is the one decision every map
    draw follows (light_visibility_choose_maps), so with the profile at 0, the value Classic and Hardcore force, or a
    player-versus-player game it is 0."""
    assert probe_source.reach_contains(LIGHTS, "light_visibility_choose_maps", "light_map_count_wanted(", depth=1)
    assert _run_count_probe(tmp_path) == 0


def test_count_probe_fails_without_the_versus_check(tmp_path):
    # negative control: without the player-versus-player check, a versus game would draw maps
    with probe_source.mutating(LIGHTS, "|| player_versus_player ", ""):
        assert _run_count_probe(tmp_path) != 0

