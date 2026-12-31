"""The in-game graphics report separates applied overrides from observed rendering."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys

import pytest
from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]


def emitted_snapshots(tmp_path):
    """The first and last snapshot lines the real `benchmark_graphics_snapshot_json` writes."""
    actual = source.function("port/linux/src/benchmark_suite.c", "benchmark_graphics_snapshot_json")
    probe_file = tmp_path / "graphics_state.c"
    probe_file.write_text(r'''
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define CONFIG_GRAPHICS_MAXIMUM_BYTES (32 * 1024)
static long render_lines = 540, shadow_override = 512, aniso_override = 8;
static long shadow_target, sampler_max;
static unsigned long long texture_replacement_selections;
static int model_lod_override = 1, model_lod = 0;
static int config_graphics_settings_json(int scene, char *text, size_t size) {
    (void)scene;
    return snprintf(text,size,"{\"schema\":1,\"scene\":\"gameplay\",\"configuration_revision\":0,\"external_output\":false,\"values\":{\"display.upscaled_textures\":true,\"display.shadow_map_size\":256}}") < (int)size;
}
static void halo_benchmark_override_state(long *lines, long *shadow, long *anisotropy) {
    *lines=render_lines; *shadow=shadow_override; *anisotropy=aniso_override;
}
static void halo_benchmark_renderer_observations(long *shadow, long *anisotropy) {
    *shadow=shadow_target; *anisotropy=sampler_max;
}
static int halo_model_lod_override_state(void) { return model_lod_override; }
static int halo_model_lod_effective(void) { return model_lod; }
static int ambient_occlusion = 0;
static int halo_ambient_occlusion_effective(void) { return ambient_occlusion; }
static int soft_particles = 1;
static int halo_soft_particles_effective(void) { return soft_particles; }
static int traced_shadows = 0;
static int halo_traced_shadows_effective(void) { return traced_shadows; }
static const char *anti_aliasing = "off";
static const char *halo_anti_aliasing_effective(void) { return anti_aliasing; }
''' + actual + r'''
int main(void) {
    char json[CONFIG_GRAPHICS_MAXIMUM_BYTES];
    assert(benchmark_graphics_snapshot_json(0,json,sizeof(json)));
    puts(json);
    shadow_target=512; sampler_max=8; texture_replacement_selections=3; ambient_occlusion=1; soft_particles=0; traced_shadows=1; anti_aliasing="smaa";
    assert(benchmark_graphics_snapshot_json(0,json,sizeof(json)));
    puts(json);
    char tiny[32]="unsafe";
    assert(!benchmark_graphics_snapshot_json(0,tiny,sizeof(tiny)) && !tiny[0]);
}
''')
    binary = tmp_path / "graphics_state"
    cc.build([probe_file], output=binary, extra_warnings=True, port_stubs=True)
    return subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout.splitlines()


def test_renderer_observations_do_not_infer_assets_or_shadow_targets(tmp_path):
    first, last = map(json.loads, emitted_snapshots(tmp_path))
    assert first["schema"] == last["schema"] == 2
    assert first["values"]["display.shadow_map_size"] == 256
    assert first["applied_overrides"] == {"render_lines": 540, "shadow_map_size": 512,
        "anisotropic_filtering": 8, "model_lod": "max"}
    assert first["renderer_state"]["model_lod"] == "auto"
    assert first["renderer_state"]["shadow_target_size"] is None
    assert first["renderer_state"]["anisotropic_sampler_max"] is None
    assert first["renderer_state"]["texture_replacement_selections"] == 0
    assert first["renderer_state"]["texture_replacement_source"] == "unavailable"
    assert first["renderer_state"]["upscaled_texture_assets"] == "unavailable"
    assert last["renderer_state"]["shadow_target_size"] == 512
    assert last["renderer_state"]["anisotropic_sampler_max"] == 8
    assert last["renderer_state"]["texture_replacement_selections"] == 3
    assert last["renderer_state"]["texture_replacement_source"] == "debug_directory"
    # ambient occlusion as drawn, not as configured: off where the GPU cannot run it
    assert first["renderer_state"]["ambient_occlusion"] is False
    assert last["renderer_state"]["ambient_occlusion"] is True
    # soft particle edges as drawn: off where the GPU cannot run the pass (gpu_capabilities.soft_particles)
    assert first["renderer_state"]["soft_particles"] is True
    assert last["renderer_state"]["soft_particles"] is False
    # object shadows as drawn: traced only where the frame decided to (halo_traced_shadows_effective)
    assert first["renderer_state"]["traced_shadows"] is False
    assert last["renderer_state"]["traced_shadows"] is True
    # antialiasing as drawn: what stands in for a method the GPU cannot run (halo_anti_aliasing_effective)
    assert first["renderer_state"]["anti_aliasing"] == "off"
    assert last["renderer_state"]["anti_aliasing"] == "smaa"


def test_reports_record_ambient_occlusion_as_drawn():
    # A GPU without SIMD-group permutes (gpu_capabilities.ambient_occlusion 0) draws no ambient occlusion, so the
    # front end's answer is off whatever the setting says, and the performance report takes that answer in place of
    # the configured value.
    device = (ROOT / "port/linux/src/d3d8_device.c").read_text()
    mode = source.function("port/linux/src/d3d8_device.c", "ssao_mode")
    assert mode.index("!device_capabilities.ambient_occlusion") < mode.index("config_integer(\"debug.ssao\")"), mode
    snapshot = device[device.index("config_graphics_settings_snapshot(scene, &perf_graphics)"):]
    snapshot = snapshot[:snapshot.index("host_perf_reports_graphics_snapshot(&perf_graphics)")]
    assert "GRAPHICS_CAPTURE_DRAWN_FLAGS(GRAPHICS_DRAWN_FLAG)" in snapshot
    reports = (ROOT / "port/ios/host/host_perf_reports.m").read_text()
    assert '@"display.ambient_occlusion"' in reports
    metal = source.text("port/ios/host/gpu_metal.m")
    assert "capabilities->ambient_occlusion = ssao_supported() ? 1 : 0;" in metal


def test_report_validator_accepts_exactly_what_the_suite_emits(tmp_path):
    # Bug class: the suite (C) and the report validator (host_benchmark.m) each spelled out the renderer_state key
    # set. Once the suite gained ambient_occlusion, soft_particles and traced_shadows the validator rejected every
    # snapshot, so device reports carried no drawn state at all. The key list now lives once in graphics_capture.h;
    # this runs the validator on the real emitter output and fails when the two disagree again.
    header = (ROOT / "port/runtime/graphics_capture.h").read_text()
    def listed(*names):
        # A list ends at its first line without a continuation.
        return {key for name in names
                for key in re.findall(r'X\("(\w+)"', re.search(rf"define {name}\(X\)((?:.*\\\n)+.*)", header)[1])}
    keys = listed("GRAPHICS_CAPTURE_RENDERER_STATE_KEYS", "GRAPHICS_CAPTURE_DRAWN_FLAGS",
                  "GRAPHICS_CAPTURE_DRAWN_CHOICES")
    overrides = listed("GRAPHICS_CAPTURE_OVERRIDE_NUMBERS", "GRAPHICS_CAPTURE_OVERRIDE_DETAILS")
    assert keys and overrides
    emitted = emitted_snapshots(tmp_path)
    for line in emitted:
        snapshot = json.loads(line)
        assert set(snapshot) == listed("GRAPHICS_CAPTURE_SNAPSHOT_KEYS")
        assert set(snapshot["renderer_state"]) == keys
        assert set(snapshot["applied_overrides"]) == overrides
    if sys.platform != "darwin" or not shutil.which("xcrun"):
        pytest.skip("The report validator requires Foundation")
    validator = source.region("port/ios/host/host_benchmark.m", "graphics-validator")
    probe_file = tmp_path / "validate.m"
    probe_file.write_text(r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <math.h>
#include "../../runtime/graphics_capture.h"
''' + validator + r'''
int main(int argc, char **argv) { @autoreleasepool {
    for (int i = 1; i < argc; i++) {
        NSData *data = [NSData dataWithBytes:argv[i] length:strlen(argv[i])];
        NSDictionary *snapshot = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
        assert(graphics_snapshot_valid(snapshot));
        NSMutableDictionary *broken = [snapshot mutableCopy];
        NSMutableDictionary *renderer = [snapshot[@"renderer_state"] mutableCopy];
        renderer[@"ambient_occlusion"] = @"yes";
        broken[@"renderer_state"] = renderer;
        assert(!graphics_snapshot_valid(broken));
        [renderer removeObjectForKey:@"traced_shadows"]; renderer[@"ambient_occlusion"] = @NO;
        broken[@"renderer_state"] = renderer;
        assert(!graphics_snapshot_valid(broken));
        /* no key of any object may be missing, or hold a value of another type */
        for (NSString *object in @[@"", @"applied_overrides", @"renderer_state"]) {
            NSDictionary *whole = object.length ? snapshot[object] : snapshot;
            for (NSString *key in whole) for (int missing = 0; missing < 2; missing++) {
                NSMutableDictionary *part = [whole mutableCopy];
                if (missing) [part removeObjectForKey:key]; else part[key] = @[];
                broken = [snapshot mutableCopy];
                if (object.length) broken[object] = part; else broken = part;
                assert(!graphics_snapshot_valid(broken));
            }
        }
        /* schema 1 had neither object; nothing writes it */
        broken = [snapshot mutableCopy];
        broken[@"schema"] = @1;
        assert(!graphics_snapshot_valid(broken));
        [broken removeObjectForKey:@"applied_overrides"]; [broken removeObjectForKey:@"renderer_state"];
        assert(!graphics_snapshot_valid(broken));
    }
} return 0; }
''')
    binary = tmp_path / "validate"
    cc.build([probe_file], output=binary, apple=True, extra_warnings=True, includes=[ROOT / "port/ios/host"],
             options=["-O1", "-fobjc-arc", "-framework", "Foundation"], host_stubs=True)
    subprocess.run([str(binary), *emitted], check=True)


def test_performance_reports_record_every_drawn_flag_as_drawn():
    # Same class as above, other path: a report must carry what was drawn for each flag in the header list, never
    # the configured setting. The substitution is generated from the list, and each flag's display.* setting must
    # reach the performance report (its allowed keys).
    header = (ROOT / "port/runtime/graphics_capture.h").read_text()
    flags = re.findall(r'X\("(\w+)", (\w+)\)', header[header.index("GRAPHICS_CAPTURE_DRAWN_FLAGS(X)"):])
    assert [name for name, _ in flags] == ["ambient_occlusion", "soft_particles", "traced_shadows"]
    device = (ROOT / "port/linux/src/d3d8_device.c").read_text()
    snapshot = device[device.index("config_graphics_settings_snapshot(scene, &perf_graphics)"):]
    snapshot = snapshot[:snapshot.index("host_perf_reports_graphics_snapshot(&perf_graphics)")]
    assert "GRAPHICS_CAPTURE_DRAWN_FLAGS(GRAPHICS_DRAWN_FLAG)" in snapshot and '"display." key' in snapshot
    reports = (ROOT / "port/ios/host/host_perf_reports.m").read_text()
    suite = (ROOT / "port/linux/src/benchmark_suite.c").read_text()
    for name, getter in flags:
        assert f'@"display.{name}"' in reports, name
        assert f"int {getter}(void);" in suite, getter
        assert f'{getter}() ? "true" : "false"' in suite.replace("\n\t\t", " "), getter
        assert source.defined("port/linux/src/d3d8_device.c", getter), getter
    choices = header[header.index("GRAPHICS_CAPTURE_DRAWN_CHOICES(X)"):header.index("GRAPHICS_CAPTURE_DRAWN_FLAGS(X)")]
    choices = re.findall(r'X\("(\w+)", (\w+)\)', choices)
    assert [name for name, _ in choices] == ["anti_aliasing"]
    assert "GRAPHICS_CAPTURE_DRAWN_CHOICES(GRAPHICS_DRAWN_CHOICE)" in snapshot
    for name, getter in choices:
        assert f'@"display.{name}"' in reports, name
        assert f"const char *{getter}(void);" in suite, getter
        assert source.defined("port/linux/src/d3d8_device.c", getter), getter
