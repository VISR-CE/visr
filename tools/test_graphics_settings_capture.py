"""Graphics reports use the guest's resolved typed display settings, never a raw config dump."""
from pathlib import Path
import json
import os
import re
import sys
import subprocess

import pytest

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_resolved_graphics_obeys_actual_profile_chosen_environment_and_context(tmp_path):
    # Substitute only SDL file I/O with real stdio, preserving the resolver and its on-disk origins.
    headers = tmp_path / "SDL3"; headers.mkdir()
    (headers / "SDL.h").write_text(r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static const char *SDL_GetBasePath(void) { return ""; }
static void *SDL_LoadFile(const char *path, size_t *size) {
    FILE *f = fopen(path,"rb"); if (!f) return NULL;
    if (fseek(f,0,SEEK_END)) { fclose(f); return NULL; }
    long n = ftell(f); rewind(f); if (n < 0) { fclose(f); return NULL; }
    char *p = malloc((size_t)n+1); if (!p) { fclose(f); return NULL; }
    *size = fread(p,1,(size_t)n,f); fclose(f); p[*size] = 0; return p;
}
static int SDL_SaveFile(const char *path, const void *data, size_t size) {
    FILE *f = fopen(path,"wb"); if (!f) return 0;
    int valid = fwrite(data,1,size,f) == size; fclose(f); return valid;
}
#define SDL_free free
''')
    source = tmp_path / "capture.c"
    source.write_text(r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include "../../runtime/game_perf_graphics.h"
static int capture_calls, capturing;
static int capture_mutex_lock(pthread_mutex_t *mutex) { if (capturing) capture_calls++; return pthread_mutex_lock(mutex); }
static void *capture_malloc(size_t size) { if (capturing) capture_calls++; return malloc(size); }
static void *capture_calloc(size_t n, size_t size) { if (capturing) capture_calls++; return calloc(n,size); }
static void *capture_realloc(void *p, size_t size) { if (capturing) capture_calls++; return realloc(p,size); }
static char *capture_strdup(const char *text) { if (capturing) capture_calls++; return strdup(text); }
static int capture_snprintf(char *out, size_t size, const char *format, ...) {
    if (capturing) capture_calls++; va_list args; va_start(args,format); int n=vsnprintf(out,size,format,args); va_end(args); return n;
}
#define pthread_mutex_lock capture_mutex_lock
#define malloc capture_malloc
#define calloc capture_calloc
#define realloc capture_realloc
#define strdup capture_strdup
#undef snprintf
#define snprintf capture_snprintf
#define __HALO_LINUX_PLATFORM_H
void platform_log(const char *format, ...);
static int external;
int host_external_active(void) { return external; }
int host_device_profile_pending(char *values, unsigned long capacity, char *version, unsigned long size) {
    (void)values; (void)capacity; (void)version; (void)size; return 0;
}
void host_device_profile_applied(int point, int networked, int changed, int metalfx, int frame_rate) {
    (void)point; (void)networked; (void)changed; (void)metalfx; (void)frame_rate;
}
/* fake: the host's replacement of a file (the config's save), a temporary file renamed over the target */
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size) {
    static char temporary[1200];
    FILE *file;
    size_t length = strlen(target_path);
    (void)session_path;
    if (length + 5 >= sizeof(temporary)) return 0;
    memcpy(temporary, target_path, length);
    memcpy(temporary + length, ".new", 5);
    file = fopen(temporary, "wb");
    if (!file) return 0;
    if (fwrite(data, 1, size, file) != size) { fclose(file); remove(temporary); return 0; }
    if (fclose(file) || rename(temporary, target_path)) { remove(temporary); return 0; }
    return 1;
}
/* fake: no other process writes the probe's config.toml, so no lock is taken */
int host_config_file_lock(const char *path) { (void)path; return -1; }
/* fake: nothing was locked */
void host_config_file_unlock(int descriptor) { (void)descriptor; }
#include "port_config.c"
#include "tomlc17.c"
int main(int argc, char **argv) {
    assert(argc == 3); setenv("HALO_DATA_ROOT",argv[1],1);
    setenv("HALO_DEVICE_PROFILE_VALUES","display.render_scale\t0.75\tclass Test\n"
        "display.render_scale\t0.5\tclass Test\tmenu\n"
        "display.render_scale\t0.625\tclass Test\t\texternal\n"
        "display.render_scale\t0.4\tclass Test\tmenu\texternal\n",1);
    if (!strcmp(argv[2],"locale")) { (void)config_boolean("debug.settings_dump"); assert(setlocale(LC_NUMERIC,"fr_FR.UTF-8")); }
    external = !strcmp(argv[2],"external");
    if (!strcmp(argv[2],"environment")) setenv("HALO_RENDER_SCALE","0.9",1);
    if (!strcmp(argv[2],"hires-environment")) {
        setenv("HALO_HIGH_RES_HUD","true",1);
        setenv("HALO_HIGH_RES_TEXT","true",1);
    }
    struct game_perf_graphics_snapshot snapshot;
    if (!config_loaded) {
        capturing=1; assert(!config_graphics_settings_snapshot(CONFIG_SCENE_MENU,&snapshot)); capturing=0;
        assert(!snapshot.valid && !snapshot.count && !capture_calls);
    }
    char text[CONFIG_GRAPHICS_MAXIMUM_BYTES];
    assert(config_graphics_settings_json(CONFIG_SCENE_MENU,text,sizeof(text)));
    puts(text);
    capturing=1; assert(config_graphics_settings_snapshot(CONFIG_SCENE_MENU,&snapshot)); capturing=0;
    assert(!capture_calls && snapshot.valid && snapshot.count && snapshot.count<=GAME_PERF_GRAPHICS_MAX_KEYS);
    assert(sizeof(snapshot)<32*1024 && snapshot.scene==CONFIG_SCENE_MENU);
    assert(snapshot.external_output==(unsigned)external);
    unsigned kinds=0;
    for (unsigned i=0;i<snapshot.count;i++) {
        const struct game_perf_graphics_value *v=&snapshot.entries[i];
        assert(graphics_setting(v->name));
        assert(v->type>=GAME_PERF_GRAPHICS_BOOLEAN && v->type<=GAME_PERF_GRAPHICS_STRING);
        kinds |= 1u << v->type;
        if (!strcmp(v->name,"display.render_scale")) {
            assert(v->type==GAME_PERF_GRAPHICS_REAL);
            printf("snapshot_scale=%.17g\n",v->value.real);
        }
    }
    assert(kinds==30);
    capturing=1; assert(!config_graphics_settings_snapshot(-1,&snapshot)); capturing=0;
    assert(!snapshot.valid && !snapshot.count && !capture_calls);
    if (!strncmp(argv[2],"hires-",6)) return 0;
    char escaped[64]; struct graphics_json encoded = {escaped,sizeof(escaped),0,1};
    graphics_string(&encoded,"quote\"slash\\\n");
    assert(encoded.valid && !strcmp(escaped,"\"quote\\\"slash\\\\\\u000a\""));
    long scale = config_setting_index("display.render_scale");
    config_states[scale].source = _source_file; config_values[scale].real = NAN;
    assert(!config_graphics_settings_json(CONFIG_SCENE_MENU,text,sizeof(text)) && !text[0]);
    capturing=1; assert(!config_graphics_settings_snapshot(CONFIG_SCENE_MENU,&snapshot)); capturing=0;
    assert(!snapshot.valid && !snapshot.count && !capture_calls);
    config_values[scale].real = 0.5;
    long menus = config_setting_index("display.effect_limits");
    char oversized[CONFIG_GRAPHICS_MAXIMUM_STRING_BYTES+2]; memset(oversized,'x',sizeof(oversized)-1); oversized[sizeof(oversized)-1] = 0;
    free(config_values[menus].string); config_values[menus].string = strdup(oversized); config_states[menus].source = _source_file;
    assert(!config_graphics_settings_json(CONFIG_SCENE_MENU,text,sizeof(text)) && !text[0]);
    capturing=1; assert(!config_graphics_settings_snapshot(CONFIG_SCENE_MENU,&snapshot)); capturing=0;
    assert(!snapshot.valid && !snapshot.count && !capture_calls);
    free(config_values[menus].string); config_values[menus].string = strdup("raised");
    char small[8] = "unsafe";
    assert(!config_graphics_settings_json(CONFIG_SCENE_MENU,small,sizeof(small)) && !small[0]);
    return 0;
}
''')
    binary = tmp_path / "capture"
    cc.build([source], output=binary, defines=["HALO_ILP32=1", "HALO_IOS=1"],
             includes=[ROOT / "port/linux/src", ROOT / "port/third_party/tomlc17", tmp_path], options=["-O1"],
             relaxed=["unused-function"], port_stubs=True)
    cases = [("profile", None, 0.5), ("external", None, 0.4),
             ("chosen", '[display]\nrender_scale=0.8\n', 0.8),
             ("environment", '[display]\nrender_scale=0.8\n', 0.9)]
    for graphics in ("hardcore", "classic", "enhanced"):
        cases.append((f"hires-{graphics}", f'[display]\ngraphics="{graphics}"\n',
                      1.0 if graphics == "hardcore" else 0.5))
    for graphics in ("classic", "enhanced"):
        cases.append((f"hires-override-{graphics}",
                      f'[display]\ngraphics="{graphics}"\nhigh_res_hud=false\nhigh_res_text=false\n', 0.5))
    cases.append(("hires-environment", '[display]\ngraphics="hardcore"\n', 1.0))
    if sys.platform == "darwin":
        cases.append(("locale", None, 0.5))
    for mode, config, expected in cases:
        folder = tmp_path / mode; folder.mkdir()
        if config:
            (folder / "config.toml").write_text(config)
        env = os.environ.copy()
        for name in ("HALO_RENDER_SCALE", "HALO_GRAPHICS", "HALO_HIGH_RES_HUD", "HALO_HIGH_RES_TEXT"):
            env.pop(name, None)
        result = subprocess.run([str(binary),str(folder),mode],env=env,capture_output=True,text=True,check=True)
        json_line, scale_line = result.stdout.splitlines()
        assert float(scale_line.split("=",1)[1].replace(",", ".")) == expected
        snapshot = json.loads(json_line)
        values = snapshot["values"]
        assert values["display.render_scale"] == expected
        assert type(values["display.native_hud"]) is bool
        assert type(values["display.shadow_map_size"]) is int
        assert type(values["display.render_quality"]) is float
        assert values["display.upscaler"] in ("bilinear","metalfx")
        required = {"display.anti_aliasing", "display.lod_scale", "display.interpolation", "display.frame_pacing",
                    "display.vsync", "display.frame_rate", "display.frame_repeat", "display.effect_resolution", "display.effect_limits",
                    "display.shadow_batching", "display.decal_batching", "display.decal_dense_upload",
                    "display.compressed_textures",
                    "display.upscaled_textures", "display.native_hud", "display.high_res_hud", "display.high_res_text",
                    "display.stereo", "display.foveation", "display.render_quality"}
        assert required <= values.keys()
        if mode.startswith("hires-"):
            # Menu removal leaves the mode defaults and manual overrides available to reports and play.
            expected_hires = mode not in ("hires-hardcore", "hires-override-classic", "hires-override-enhanced")
            assert values["display.high_res_hud"] is expected_hires
            assert values["display.high_res_text"] is expected_hires
        assert snapshot["scene"] == "menu"
        safe = set(re.findall(r'X\("([^"]+)"\)', (ROOT / "port/runtime/graphics_capture.h").read_text()))
        assert all(key.startswith("display.") or key in safe for key in values)
        assert "network.online" not in values and "input.look_invert_pitch" not in values
        assert len(result.stdout.encode()) < 32768


def test_performance_graphics_context_has_identical_guest_and_host_layout(tmp_path):
    if not cc.available():
        pytest.skip("Clang is required for the guest ABI cross-check")
    source = tmp_path / "graphics_abi.c"
    source.write_text('#include "game_perf_graphics.h"\n')
    for target in (None, "i386-unknown-none"):
        cc.build([source], std="c11", product="syntax", includes=[ROOT / "port/runtime"], options=["-ffreestanding"],
                 target=target)


def test_graphics_key_limits_agree_and_leave_headroom():
    """The class: a new display.* key silently pushing the capture past its fixed key limit, which shows up only as an
    assert in a probe. Count the schema's capture keys here and fail with the numbers instead."""
    graphics = (ROOT / "port/runtime/graphics_capture.h").read_text()
    perf = (ROOT / "port/runtime/game_perf_graphics.h").read_text()
    limit = int(re.search(r"CONFIG_GRAPHICS_MAXIMUM_KEYS (\d+)", graphics).group(1))
    assert limit == int(re.search(r"GAME_PERF_GRAPHICS_MAX_KEYS (\d+)", perf).group(1)), "key limits differ"
    names = set(re.findall(r'\{\s*"(display\.[a-z0-9_]+)"', (ROOT / "port/linux/src/port_config.c").read_text()))
    names |= set(re.findall(r'X\("([^"]+)"\)', graphics))
    assert len(names) + 16 <= limit, (
        f"{len(names)} graphics capture keys against a limit of {limit}: raise CONFIG_GRAPHICS_MAXIMUM_KEYS and "
        "GAME_PERF_GRAPHICS_MAX_KEYS together, keeping 16 keys of headroom")


def test_reports_carry_every_display_setting_a_profile_can_set():
    """The class: a setting a device profile can change that a performance report does not record, so two reports
    with different settings look the same and share a profile hash. The host keeps its own list of the names a
    report carries (host_perf_reports.m); every display.* key in the profile key table must be on it."""
    sys.path.insert(0, str(ROOT / "tools"))
    import profile_check

    source = (ROOT / "port/ios/host/host_perf_reports.m").read_text()
    start = source.index('NSArray *keys=@[@"display.renderer"')
    carried = set(re.findall(r'@"([a-z_]+\.[a-z0-9_]+)"', source[start:source.index("];", start)]))
    assert len(carried) > 40, "the report key list was not found where this test reads it"
    settable = {name for name in profile_check.profile_keys() if name.startswith("display.")}
    assert len(settable) > 20
    missing = sorted(settable - carried)
    assert not missing, f"host_perf_reports.m: add these profile settings to the report's graphics keys: {missing}"
