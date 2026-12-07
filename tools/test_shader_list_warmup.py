"""Run the real captured-list parser with native GPU boundary stubs."""
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402
SOURCE = ROOT / "port/linux/src/d3d8_device.c"


# the probe's stereo flags: Apple Vision Pro, where the player enters and leaves VR in play; VR entered now. With
# 8 (a frame begun in head), 1024 (two eyes) and 8192 (display.stereo names head, no frame begun) they are every
# way a case says something about stereo
VISION = 1 << 18
ENTERED = 1 << 19
STEREO_FLAGS = 8 | 1024 | 8192 | VISION | ENTERED

# What each case that says something about stereo expects of the stereo side, written out: (the soft forms' host
# program is prepared, the stereo list is asked for). A case with a stereo flag and no row here fails.
STEREO_SIDE = {
    "launch-shared-hud-stereo": (0, 1),
    "shared-stereo-eyes": (0, 1),
    "shared-stereo-mode": (0, 1),
    "shared-stereo-before-any-frame": (0, 1),
    "soft-stereo-before-any-frame": (0, 1),
    "soft-stereo-eyes": (0, 1),
    "head-stereo": (0, 1),
    "role-hud-stereo": (0, 1),
    "role-hud-stereo-before-its-first-frame": (0, 1),
    "role-hud-stereo-before-any-frame": (0, 1),
    "role-none-listed": (0, 1),
    # Apple Vision Pro with display.stereo off: both sides, whichever the map is warmed on
    "vision-window-builds-the-hud-layer": (0, 1),
    "vision-window-reads-the-stereo-list": (0, 1),
    "vision-window-builds-the-soft-forms": (1, 1),
    "vision-vr-builds-the-hud-layer": (0, 1),
    "vision-vr-builds-the-soft-forms": (1, 1),
    "vision-vr-eyes-build-the-soft-forms": (1, 1),
    # display.stereo names head: the window is never without stereo
    "vision-head-configured-builds-no-soft-forms": (0, 1),
    "vision-head-configured-entered-builds-no-soft-forms": (0, 1),
    "one-mode-entered-builds-no-soft-forms": (0, 1),
    "role-every-form": (0, 1),
    "role-traced-shadow-vision-vr": (0, 1),
    "role-traced-shadow-eyes": (0, 1),
    "role-traced-shadow-stereo-before-any-frame": (0, 1),
    "role-traced-shadow-vision-head-configured": (0, 1),
}


def pipeline(vertex_hash, variant=0, blend="0 1 2 3 15 0 0"):
    return (f"pipeline {vertex_hash}.{variant}.0 2222222222222222 "
            f"{blend} 00000000000000000000000000000000 1 2")


def entries(vertex_hash, pixel_byte):
    return (f"vs {vertex_hash} 0 0\n"
            f"ps 2222222222222222 {pixel_byte + '00' * 15}\n"
            f"{pipeline(vertex_hash)}")


def test_captured_pipelines_warm_from_bundled_and_local_records():
    source = SOURCE.read_text()
    actual = probe_source.enumeration_in(source, "HUD_LAYER_FORM_EXACT") + "\n" + "\n".join(probe_source.macro_in(source, name) for name in ("SHADER_LIST_SHARED", "SHADER_LIST_SHARED_STEREO", "SHADER_LIST_SHARED_COUNT",
                                                                    "SHADER_LIST_LAUNCH_WAIT_MILLISECONDS")) + "\n" + "\n".join(probe_source.function_in(source, name) for name in (
        "hex_digit",
        "hex_bytes",
        "shader_list_program",
        "lighting_key_fill",
        "shader_list_soft_mode",
        "shader_list_pixel_key",
        "shader_list_warm_remember",
        "hud_layer_blend_form",
        "soft_particles_possible", "traced_shadows_possible", "stereo_reachable_any", "stereo_mode_has_hud_layer", "stereo_hud_layer_expected", "soft_particles_expected", "traced_shadows_expected", "shader_list_shared_sizes", "shader_list_shared_read", "shader_list_warm_role_forms",
        "hdr_role_flags",
        "shader_list_warm_hdr_form",
        "shader_list_pipeline_read",
        "per_pixel_lighting",
        "halo_shader_list_warm",
        "shader_list_warm_lists",
        "shader_list_warm_launch",
        "halo_shader_list_warm_launch",
    ))
    host_prepare = probe_source.function_in(source, "shader_list_host_prepare")
    hdr_flags = "".join(probe_source.macro("port/linux/src/xgpu.h", name) + "\n" for name in (
        "XGPU_HDR_GAIN", "XGPU_HDR_RANGE_IN", "XGPU_HDR_RANGE_OUT", "XGPU_HDR_LAMP", "XGPU_HDR_STAGE_SCENE"))
    actual = hdr_flags + host_prepare + "\n" + actual
    # the stereo side of the warm-up is the real one: the mode in effect and the modes a map can be played in come
    # from stereo.c's own functions, over a faked display.stereo, a faked entered state and a faked platform
    stereo_source = ROOT / "port/linux/game/stereo.c"
    stereo_modes = "\n".join(
        probe_source.function(stereo_source, name) for name in ("stereo_can_enter", "halo_stereo_mode_expected", "halo_stereo_modes_reachable"))
    probe = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <time.h>
#include <stdlib.h>
#include <string.h>
#include "gpu.h"
#include "../../runtime/shader_record.h"
#include "compile_drain.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define SHADER_LIST_RECORD_MAXIMUM (4L * 1024 * 1024)
struct vertex_shader_object {
    struct vertex_shader_object *next_object;
    uint64_t program_hash;
    void *instructions;
    gpu_shader shader[4];
    unsigned long shader_packed_mask[4];
    unsigned long packed_mask;
    BOOL lit;
};
#define NV2A_HIGHLIGHT_PRESETS 4
#define GRAPHICS_MODE_CLASSIC 1
#define GRAPHICS_MODE_ENHANCED 2
struct nv2a_pixel_shader_key {
    unsigned char byte, alpha_test_samples, soft_depth, lighting_highlight;
    unsigned char lighting_point_lights, pad[3];
    unsigned int lighting_program[2];
    unsigned int traced_shadow;
    unsigned int light_visibility;
    unsigned int hdr;
};
#define NV2A_PIXEL_SHADER_KEY_BASE_SIZE offsetof(struct nv2a_pixel_shader_key, alpha_test_samples)
#define NV2A_PIXEL_SHADER_KEY_SAMPLES_SIZE offsetof(struct nv2a_pixel_shader_key, lighting_program)
#define NV2A_PIXEL_SHADER_KEY_LIT_SIZE offsetof(struct nv2a_pixel_shader_key, traced_shadow)
struct fragment_entry {
    struct fragment_entry *next;
    struct nv2a_pixel_shader_key key;
    gpu_shader shader;
};
#define FRAGMENT_BUCKETS 2
static struct fragment_entry *fragment_buckets[FRAGMENT_BUCKETS];
struct shader_list_warm_record {
    struct gpu_pipeline_description description;
    struct vertex_shader_object *program;
    struct nv2a_pixel_shader_key key;
    int variant;
};
static struct vertex_shader_object programs[2];
static struct vertex_shader_object *vertex_shader_objects = programs;
static struct {
    char map[256];
    struct { uint64_t hash; gpu_shader shader; } *aliases;
    unsigned long alias_count, alias_capacity;
    BOOL roles_listed;
    BOOL shared_current, warmed_once;
} shader_list;
static unsigned long shader_list_warm_lists(void);
/* (the backend's count of compiles still running: the probe sets how many looks it stays above zero) */
static unsigned long compiles_running, compile_looks;
uint32_t gpu_compiles_outstanding(void) { compile_looks++; if (compiles_running) return (uint32_t)compiles_running--; return 0; }
static struct { int gl_ready; unsigned long frame; } device;
static struct { int msl; } shader_dialect;
static struct { int vertex_bgra; int ambient_occlusion; int soft_particles; } device_capabilities;
static int shader_list_warming;
static void nv2a_pixel_shader_key_canonicalize(struct nv2a_pixel_shader_key *key) { (void)key; }
''' + probe_source.function('port/linux/src/xgpu.h', 'nv2a_pixel_shader_key_size') + r'''
static uint64_t hash64(const void *bytes, unsigned long size) { (void)bytes; (void)size; return 0x2222222222222222ULL; }
static int warm_enabled = 1, mode_flags;
static long point_light_highlight, point_light_limit;
static long requested_highlight = 2, requested_limit = 5, alternate;
/* fake: returns the highlight and limit requests the probe sets */
static long config_integer(const char *key) {
    if (!strcmp(key, "display.point_light_highlight")) return requested_highlight;
    if (!strcmp(key, "display.point_light_limit")) return requested_limit;
    return alternate;
}
static int config_boolean_in_graphics_mode(const char *key, int mode) {
    if (!strcmp(key, "display.per_pixel_lighting")) return mode == GRAPHICS_MODE_ENHANCED && (mode_flags & 1);
    if (!strcmp(key, "display.soft_particles")) return (mode_flags & 2) != 0;
    return !strcmp(key, "display.ambient_occlusion") && mode == GRAPHICS_MODE_ENHANCED && (mode_flags & 4);
}
static struct halo_stereo_frame stereo;
const struct halo_stereo_frame *halo_stereo_frame(void) { return &stereo; }
/* fake: display.stereo is "head" when the case says so (8192: with no frame begun, so the last frame's mode still
reads off; 8: with a frame begun in it), "off" otherwise */
static int stereo_mode_configured(void) { return (mode_flags & (8 | 8192)) ? HALO_STEREO_HEAD : HALO_STEREO_OFF; }
/* fake: the player has entered VR when the case says so (524288) */
static int stereo_entered_now(void) { return (mode_flags & 524288) != 0; }
/* fake: the probe is an Apple Vision Pro when the case says so (262144): the player can enter and leave VR in play */
static int halo_host_visionos(void) { return (mode_flags & 262144) != 0; }
''' + stereo_modes + r'''
#define LIGHT_VISIBILITY_TRACED 1
#define CONFIG_SCENE_GAMEPLAY 0
/* fake: display.traced_shadows is on when the case says so (256) */
static int config_scene_boolean(const char *key, int scene) {
    (void)scene;
    return !strcmp(key, "display.traced_shadows") && (mode_flags & 256);
}
/* fake: every host can trace */
static BOOL traced_shadows_host_ready(void) { return TRUE; }
/* fake: answers the traced lights cap the case sets (512) */
static long config_scene_integer(const char *key, int scene) {
    (void)scene;
    return !strcmp(key, "display.traced_lights") && (mode_flags & 512) ? 2 : 0;
}
static unsigned int role_forms;
/* fake: HDR light sources are in force for the level when the case says so (4096) */
enum scene_role { SCENE_ROLE_8, SCENE_ROLE_16, SCENE_ROLE_HDR };
static int scene_role_of_settings(int latch) { (void)latch; return mode_flags & 4096 ? SCENE_ROLE_HDR : SCENE_ROLE_16; }
static int hdr_lamps;
#define D3DTSS_MAXSTAGES 4
static void hdr_settings_read(void) {}
static unsigned int ssao_prepared, soft_prepared;
#ifdef HALO_ILP32
static int observation_capture, observation_developer_record;
static unsigned long observation_generation;
static void shader_list_take_pipelines(void) {}
static int host_shader_observation_recording(void) { return !!(mode_flags & 32); }
static int config_explicit(const char *key) { (void)key; return 0; }
static const char *cache_files_map_directory(void) { return "maps"; }
static const char *custom_edition_cache_loaded_path(void) { return ""; }
static int shader_observation_map_path(const char *map, const char *directory, const char *custom,
    char *path, size_t size) {
    (void)map; (void)directory; (void)custom; snprintf(path, size, "maps/test.map"); return 1;
}
static void platform_translate_path(const char *path, char *output, size_t size) { snprintf(output, size, "%s", path); }
static void host_perf_reports_identity(const char *path) { (void)path; }
static unsigned long host_shader_observation_activate(const char *path, int suppressed, char *key, size_t size) {
    (void)path; (void)suppressed; snprintf(key, size, "testmap"); return 1;
}
static int platform_fixed_timestep(void) { return 0; }
double config_real(const char *key);
#endif
void host_ssao_apply(gpu_texture color, gpu_texture depth, const float *values, uint32_t count) {
    assert(!color && !depth && !values && !count); ssao_prepared++;
}
uint32_t host_soft_depth_prepare(gpu_texture depth, const float *values, uint32_t count) {
    assert(!depth && !values && !count); soft_prepared++; return 1;
}
static const char *record_directory;
static unsigned char *bundled_text;
static uint32_t bundled_size;
static unsigned int vertex_count, pixel_count, pipeline_count;
static const uint64_t pixel_hash = 0x2222222222222222ULL;

static unsigned int read_file(const char *path, unsigned char **bytes) {
    FILE *file = fopen(path, "rb");
    long length;
    if (!file) return 0;
    assert(!fseek(file, 0, SEEK_END));
    length = ftell(file);
    assert(length >= 0);
    rewind(file);
    *bytes = malloc((size_t)length + 1);
    assert(*bytes);
    assert(fread(*bytes, 1, (size_t)length, file) == (size_t)length);
    fclose(file);
    return (unsigned int)length;
}
/* (the shared lists are their own files beside the map's, as in the bundle: none unless the case wrote one) */
static unsigned char *stub_shared_text[2];
static uint32_t stub_shared_size[2];
static unsigned shared_stereo_asked, map_asked;
uint32_t gpu_warm_list_read(const char *map, char *destination, uint32_t size) {
    int shared = !strcmp(map, "shared") ? 0 : !strcmp(map, "shared-stereo") ? 1 : -1;
    map_asked += shared < 0;
    uint32_t length = shared >= 0 ? stub_shared_size[shared] : bundled_size;
    shared_stereo_asked += shared == 1;
    if (!destination) return length;
    assert(size == length);
    memcpy(destination, shared >= 0 ? stub_shared_text[shared] : bundled_text, size);
    return size;
}
/* fake: returns the record directory the probe sets */
static const char *config_string(const char *key) {
    if (!strcmp(key, "debug.shader_list_record")) return record_directory;
    return "";
}
/* fake: returns the warm and per-pixel settings the probe sets */
static int config_boolean(const char *key) {
    if (!strcmp(key, "display.per_pixel_lighting")) return mode_flags & 1;
    return !strcmp(key, "debug.shader_list_warm") && warm_enabled;
}
/* (the probe's clock: a sleep moves it by sleep_milliseconds, 1 as asked or more on a loaded device) */
static double clock_milliseconds;
static unsigned long sleep_milliseconds = 1, sleeps;
static double halo_frame_trace_milliseconds(void) { return clock_milliseconds; }
static int probe_nanosleep(const struct timespec *asked, struct timespec *left) {
    (void)left; assert(asked->tv_sec == 0 && asked->tv_nsec == 1000000);
    clock_milliseconds += (double)sleep_milliseconds; sleeps++; return 0;
}
#define nanosleep probe_nanosleep
void platform_log(const char *format, ...);
void gpu_warm_begin(void) {}
void gpu_warm_end(void) {}
static gpu_shader vertex_shader_compile(struct vertex_shader_object *program, int variant, unsigned long mask) {
    if (program->shader[variant]) return program->shader[variant];
    program->shader[variant] = (gpu_shader)(10 + vertex_count);
    program->shader_packed_mask[variant] = mask;
    vertex_count++;
    return program->shader[variant];
}
static gpu_shader fragment_shader_get(const struct nv2a_pixel_shader_key *key) {
    struct fragment_entry *entry;
    for (entry = fragment_buckets[0]; entry; entry = entry->next)
        if (!memcmp(&entry->key, key, sizeof(*key))) return entry->shader;
    pixel_count++;
    entry = calloc(1, sizeof(*entry));
    entry->key = *key;
    entry->shader = 7 + pixel_count;
    entry->next = fragment_buckets[0];
    fragment_buckets[0] = entry;
    return entry->shader;
}
static gpu_shader shader_list_pixel(uint64_t hash) {
    return hash == pixel_hash && fragment_buckets[0] ? fragment_buckets[0]->shader : 0;
}
static unsigned line_roles;
void gpu_pipeline_warm(const struct gpu_pipeline_description *description) {
    assert(description->vertex_shader != 0);
    const struct fragment_entry *entry = fragment_buckets[0];
    while (entry && entry->shader != description->pixel_shader) entry = entry->next;
    assert(entry);
    int lit_vertex = 0, found_vertex = 0;
    for (int program = 0; program < 2; program++)
        for (int variant = 0; variant < 4; variant++)
            if (programs[program].shader[variant] == description->vertex_shader) {
                found_vertex = 1; lit_vertex = variant >= 2;
            }
    assert(found_vertex && lit_vertex == !!entry->key.lighting_program[0]);
    if (entry->key.lighting_program[0]) {
        assert(!entry->key.soft_depth);
        assert(entry->key.lighting_highlight == 2 && entry->key.lighting_point_lights == 3);
        assert(nv2a_pixel_shader_key_size(&entry->key) == NV2A_PIXEL_SHADER_KEY_LIT_SIZE);
    }
    if (entry->key.soft_depth) assert(nv2a_pixel_shader_key_size(&entry->key) == 8);
    /* The class: a derived form claimed in other roles than its draw carries, so the draw is one in a new role,
    recorded and sent as a line of its own. Every form of a line carries the line's roles whole, kind included (a
    case here has one line with roles, in the scene's kind), and says beside them when it is drawn to a plain
    target; a listed line never says that. */
    if (description->roles && (description->roles & SHADER_RECORD_ROLE_TARGET) == SHADER_RECORD_TARGET_SCENE) {
        if (!line_roles) line_roles = description->roles;
        assert(description->roles == line_roles);
    }
    if (entry->key.traced_shadow) {
        assert(!entry->key.soft_depth && (description->roles & SHADER_RECORD_ROLE_OBJECT_SHADOW));
        assert(description->flags == GPU_PIPELINE_PLAIN_TARGET && description->roles == line_roles);
        role_forms++;
    }
    if (entry->key.light_visibility) {
        assert(entry->key.light_visibility == LIGHT_VISIBILITY_TRACED && (description->roles & SHADER_RECORD_ROLE_DYNAMIC_LIGHT));
        assert(!description->flags && description->roles == line_roles);
        role_forms++;
    }
    if (entry->key.hdr) {
        /* HDR light sources' form: the gain of an additive draw in the view's phase, in the line's own roles */
        assert(entry->key.hdr == 0x01 && (description->roles & SHADER_RECORD_ROLE_HDR) && description->blend);
        assert(!description->flags && description->roles == line_roles);
        role_forms++;
    }
    if ((description->roles & SHADER_RECORD_ROLE_HUD) && (description->flags & GPU_PIPELINE_PLAIN_TARGET)
        && !entry->key.traced_shadow) {
        assert(description->roles == line_roles);
        /* stereo's HUD layer: the listed draw did not blend, so color replaces and alpha keeps the transmittance */
        assert(description->blend && description->source == GPU_BLEND_ONE && description->destination == GPU_BLEND_ZERO);
        assert(description->alpha_source == GPU_BLEND_ZERO && description->alpha_destination == GPU_BLEND_ZERO);
        assert(description->write_mask & 8);
        role_forms++;
    }
    pipeline_count++;
}

''' + actual + r'''
static void check_helpers(void) {
    const int sources[] = { GPU_BLEND_SOURCE_ALPHA, GPU_BLEND_DESTINATION_COLOR, GPU_BLEND_DESTINATION_COLOR,
        GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE };
    const int destinations[] = { GPU_BLEND_ONE_MINUS_SOURCE_ALPHA, GPU_BLEND_ZERO, GPU_BLEND_SOURCE_COLOR,
        GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE, GPU_BLEND_ONE_MINUS_SOURCE_ALPHA };
    const int operations[] = { GPU_BLEND_OP_ADD, GPU_BLEND_OP_ADD, GPU_BLEND_OP_ADD, GPU_BLEND_OP_ADD,
        GPU_BLEND_OP_REVERSE_SUBTRACT, GPU_BLEND_OP_MIN, GPU_BLEND_OP_MAX, GPU_BLEND_OP_ADD };
    const int modes[] = { 1, 2, 3, 4, 4, 2, 4, 5 };
    struct gpu_pipeline_description d = {0};
    struct nv2a_pixel_shader_key key = {0};
    int src, dst, op, row;
    d.blend = 1;
    for (src = GPU_BLEND_ZERO; src <= GPU_BLEND_ONE_MINUS_CONSTANT_ALPHA; src++)
        for (dst = GPU_BLEND_ZERO; dst <= GPU_BLEND_ONE_MINUS_CONSTANT_ALPHA; dst++)
            for (op = GPU_BLEND_OP_ADD; op <= GPU_BLEND_OP_MAX; op++) {
                int expected = 0;
                for (row = 0; row < 8; row++)
                    if (src == sources[row] && dst == destinations[row] && op == operations[row]) expected = modes[row];
                d.source = src; d.destination = dst; d.operation = op;
                assert(shader_list_soft_mode(&d) == expected);
            }
    d.source = sources[0]; d.destination = destinations[0]; d.operation = operations[0]; d.blend = 0;
    assert(!shader_list_soft_mode(&d));
    lighting_key_fill(&key, &programs[0], -1, 1);
    assert(!key.lighting_highlight && !key.lighting_point_lights);
    assert(key.lighting_program[0] == 0x11111111 && key.lighting_program[1] == 0x11111111);
    lighting_key_fill(&key, &programs[0], 99, 99);
    assert(key.lighting_highlight == NV2A_HIGHLIGHT_PRESETS && key.lighting_point_lights == 6);
    lighting_key_fill(&key, &programs[0], 2, 5);
    assert(key.lighting_highlight == 2 && key.lighting_point_lights == 3);
}
static void check_live_lighting(void) {
    struct nv2a_pixel_shader_key key = {0};
    int saved_flags = mode_flags;
    mode_flags = 1; device.frame = 10;
    assert(per_pixel_lighting());
    requested_highlight = requested_limit = 99;
    assert(per_pixel_lighting());
    lighting_key_fill(&key, &programs[0], point_light_highlight, point_light_limit);
    assert(key.lighting_highlight == 2 && key.lighting_point_lights == 3);
    device.frame++;
    assert(per_pixel_lighting());
    lighting_key_fill(&key, &programs[0], point_light_highlight, point_light_limit);
    assert(key.lighting_highlight == 4 && key.lighting_point_lights == 6);
    requested_highlight = 2; requested_limit = 5;
    alternate = 1; device.frame++;
    assert(!per_pixel_lighting());
    device.frame++;
    assert(per_pixel_lighting());
    alternate = 2; device.frame++;
    assert(per_pixel_lighting());
    lighting_key_fill(&key, &programs[0], point_light_highlight, point_light_limit);
    assert(!key.lighting_highlight && !key.lighting_point_lights);
    device.frame++;
    assert(per_pixel_lighting());
    lighting_key_fill(&key, &programs[0], point_light_highlight, point_light_limit);
    assert(key.lighting_highlight == 2 && key.lighting_point_lights == 3);
    mode_flags = 0; device.frame++;
    assert(!per_pixel_lighting());
    mode_flags = saved_flags; alternate = 0;
}
int main(int argc, char **argv) {
    unsigned int expected_vertices, expected_pixels, expected_pipelines;
    unsigned int expected_soft, expected_stereo_list;
    assert(argc == 9);
    mode_flags = atoi(argv[6]);
    /* what the case expects of the stereo side, written beside the case, not worked out again here: whether the
    soft forms' host program is prepared, and whether the stereo list is asked for */
    expected_soft = (unsigned int)strtoul(argv[7], NULL, 10);
    expected_stereo_list = (unsigned int)strtoul(argv[8], NULL, 10);
    bundled_size = read_file(argv[1], &bundled_text);
    {
        static const char *const suffixes[2] = { "shared", "shared-stereo" };
        char shared_path[1024];
        FILE *shared_file;
        int shared;
        for (shared = 0; shared < 2; shared++) {
            snprintf(shared_path, sizeof(shared_path), "%s.%s", argv[1], suffixes[shared]);
            if ((shared_file = fopen(shared_path, "rb")) != NULL) {
                fclose(shared_file);
                stub_shared_size[shared] = read_file(shared_path, &stub_shared_text[shared]);
            }
        }
    }
    record_directory = argv[2];
    expected_vertices = (unsigned int)strtoul(argv[3], NULL, 10);
    expected_pixels = (unsigned int)strtoul(argv[4], NULL, 10);
    expected_pipelines = (unsigned int)strtoul(argv[5], NULL, 10);
    programs[0].next_object = &programs[1];
    programs[0].program_hash = 0x1111111111111111ULL;
    programs[0].instructions = &programs[0];
    programs[1].program_hash = 0x3333333333333333ULL;
    programs[1].instructions = &programs[1];
    programs[0].lit = TRUE;
    check_helpers();
    check_live_lighting();
    device.gl_ready = 1;
    shader_dialect.msl = !(mode_flags & 16);
    /* 64: a GPU that cannot draw ambient occlusion (gpu_capabilities.ambient_occlusion 0) */
    device_capabilities.ambient_occlusion = !(mode_flags & 64);
    /* 128: a GPU that cannot run the soft particle pass (gpu_capabilities.soft_particles 0) */
    device_capabilities.soft_particles = !(mode_flags & 128);
    stereo.mode = mode_flags & 8 ? HALO_STEREO_HEAD : 0;
    /* 1024: two eyes, so the HUD and the UI draw into stereo's HUD layer */
    stereo.eye_count = mode_flags & 1024 ? 2 : 0;
    /* 131072: the launch's warm-up, with no map loaded: the list warm alone, for the shared lists alone. No map's
    own part runs (no observation generation), no map's list is asked for, and the shared list is the current one,
    by its flag, so a draw before any map is recorded under its name */
    if (mode_flags & 131072) {
        /* (16384: three of its compiles are still running when the list is read; 32768: they never finish. The
        launch waits for them, and for no longer than its budget) */
        compiles_running = mode_flags & 32768 ? 1000000 : mode_flags & 16384 ? 3 : 0;
        /* (65536: each one-millisecond sleep takes five, a loaded device. The budget is time on the clock, so the
        wait ends after a fifth as many sleeps, not after the same count) */
        sleep_milliseconds = mode_flags & 65536 ? 5 : 1;
        halo_shader_list_warm_launch();
        if (mode_flags & 32768)
            assert(compiles_running && clock_milliseconds >= SHADER_LIST_LAUNCH_WAIT_MILLISECONDS &&
                clock_milliseconds < SHADER_LIST_LAUNCH_WAIT_MILLISECONDS + sleep_milliseconds &&
                sleeps == (SHADER_LIST_LAUNCH_WAIT_MILLISECONDS + sleep_milliseconds - 1) / sleep_milliseconds);
        else
            assert(!compiles_running && compile_looks == (mode_flags & 16384 ? 4u : 1u));
        /* (once: a second ask warms nothing and waits for nothing) */
        compile_looks = 0;
        halo_shader_list_warm_launch();
        assert(!compile_looks);
        assert(!map_asked && shader_list.shared_current && shader_list.warmed_once);
#ifdef HALO_ILP32
        assert(!observation_generation);
#endif
        assert(!strcmp(shader_list.map, "shared"));
    } else {
        halo_shader_list_warm("levels/test/testmap");
        assert(!shader_list.shared_current && shader_list.warmed_once && !strcmp(shader_list.map, "testmap"));
    }
    /* each role form is a pipeline beyond the listed one, and only a line with roles has any */
    assert(role_forms == ((mode_flags & 2048) ? expected_pipelines - 1 : 0));
    assert(vertex_count == expected_vertices);
    assert(pixel_count == expected_pixels);
    assert(pipeline_count == expected_pipelines);
    assert(!shared_stereo_asked == !expected_stereo_list);
    printf("PASS: %u vertex, %u pixel, %u pipeline warmups\n", vertex_count, pixel_count, pipeline_count);
#ifdef HALO_ILP32
    assert(ssao_prepared == (shader_dialect.msl && (mode_flags & 4) && !(mode_flags & 64) ? 1u : 0u));
#else
    assert(!ssao_prepared);
#endif
    assert(soft_prepared == expected_soft);
    while (fragment_buckets[0]) {
        struct fragment_entry *entry = fragment_buckets[0];
        fragment_buckets[0] = entry->next;
        free(entry);
    }
    free(shader_list.aliases);
    free(bundled_text);
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        c_file, binary = temp / "probe.c", temp / "probe"
        c_file.write_text(probe)

        cases = (
            ("bundled-and-local", f"# bundled\n\n{entries('1111111111111111', '00')}",
             f"# local\n\n{entries('3333333333333333', '01')}", (2, 2, 2)),
            ("bundled-and-local-trailing-newlines",
             f"# bundled\n\n{entries('1111111111111111', '00')}\n",
             f"# local\n\n{entries('3333333333333333', '01')}\n", (2, 2, 2)),
            ("local-only", "", f"# local only\n\n{entries('3333333333333333', '01')}", (1, 1, 1)),
            ("bundled-only", f"# bundled only\n\n{entries('1111111111111111', '00')}", "", (1, 1, 1)),
            # the class: a draw that does not depend on the map, which the map's own list lacks. The shared list's
            # lines are warmed with every map's: alone, beside the map's own, and, when both hold a line, sent twice
            # like a line in the bundle and in the device's record (the backend builds a pipeline once)
            ("shared-only", "# the map lists nothing\n", "", (1, 1, 1), 0, entries('1111111111111111', '00')),
            ("shared-and-map", entries('1111111111111111', '00'), "", (2, 2, 2), 0, entries('3333333333333333', '01')),
            ("shared-and-map-same-line", entries('1111111111111111', '00'), "", (1, 1, 2), 0,
             entries('1111111111111111', '00')),
            # the draws only stereo makes: their list is read while a stereo mode is in effect (with eyes, or before
            # its first stereo frame), and not even asked for without one, so a device that cannot enter stereo
            # builds none of them
            # the launch: the shared list alone, its own lines and the device's record under its name; a map's list
            # is not read, even one that exists
            ("launch-shared", entries('3333333333333333', '01'), "", (1, 1, 1), 131072, entries('1111111111111111', '00')),
            ("launch-nothing-shared", entries('3333333333333333', '01'), "", (0, 0, 0), 131072),
            ("launch-waits-for-its-compiles", "", "", (1, 1, 1), 131072 | 16384, entries('1111111111111111', '00')),
            ("launch-waits-no-longer-than-its-budget", "", "", (1, 1, 1), 131072 | 32768, entries('1111111111111111', '00')),
            ("launch-budget-is-time-not-sleeps", "", "", (1, 1, 1), 131072 | 32768 | 65536, entries('1111111111111111', '00')),
            # a launch into stereo records the game's own HUD draw with its role, never the layer's form, so the
            # shared line makes its form once: one listed pipeline and one form of it
            ("launch-shared-hud-stereo", "", "", (1, 1, 2), 131072 | 2048 | 1024, entries('1111111111111111', '00') + " 6"),
            ("shared-stereo-off", entries('1111111111111111', '00'), "", (1, 1, 1), 0, "",
             entries('3333333333333333', '01')),
            ("shared-stereo-eyes", entries('1111111111111111', '00'), "", (2, 2, 2), 1024, "",
             entries('3333333333333333', '01')),
            ("shared-stereo-mode", entries('1111111111111111', '00'), "", (2, 2, 2), 8, "",
             entries('3333333333333333', '01')),
            ("empty", "", "", (0, 0, 0)),
            ("empty-host-programs", "", "", (0, 0, 0), 7),
            ("empty-host-programs-no-ssao-gpu", "", "", (0, 0, 0), 71),
            ("lit-derived", entries('1111111111111111', '00'), "", (2, 2, 2), 1),
            ("unlit-program", entries('3333333333333333', '00'), "", (1, 1, 1), 1),
            ("soft-derived", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 2, 2), 2),
            ("both-derived", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (2, 3, 3), 7),
            # (a stereo mode the next frame will be in, before any frame has begun: no soft forms, as with a stereo
            # frame's mode or eyes. The class: a form derived from the last frame's state instead of the mode in effect)
            ("soft-stereo-before-any-frame", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 2 | 8192),
            # the class: a form built for the mode at the warm-up alone, where the mode can change in play. On Apple
            # Vision Pro (VISION) the player enters VR from the window (ENTERED) and leaves it at any time, so with
            # display.stereo off a map is built for both sides whichever it is warmed on: the HUD layer's forms, the
            # stereo list, and the soft forms the window draws
            ("vision-window-builds-the-hud-layer", entries('1111111111111111', '00') + " 6", "", (1, 1, 2), 2048 | VISION),
            ("vision-window-reads-the-stereo-list", entries('1111111111111111', '00'), "", (2, 2, 2), VISION, "",
             entries('3333333333333333', '01')),
            ("vision-window-builds-the-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 2, 2), 2 | VISION),
            ("vision-vr-builds-the-hud-layer", entries('1111111111111111', '00') + " 6", "", (1, 1, 2), 2048 | VISION | ENTERED),
            ("vision-vr-builds-the-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 2, 2), 2 | VISION | ENTERED),
            ("vision-vr-eyes-build-the-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 2, 2), 2 | 1024 | VISION | ENTERED),
            # (and not for a side the player cannot reach: display.stereo names head, so leaving VR returns to head
            # and the window is never without stereo. No soft forms, entered or not)
            ("vision-head-configured-builds-no-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 2 | 8192 | VISION),
            ("vision-head-configured-entered-builds-no-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 2 | 8192 | VISION | ENTERED),
            # (where the player cannot enter or leave in play there is one mode, the next frame's: entered over
            # "off" is head alone, with the stereo list and no soft forms)
            ("one-mode-entered-builds-no-soft-forms", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 2 | ENTERED),
            ("soft-stereo-eyes", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 2 | 1024),
            ("soft-no-soft-gpu", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (1, 1, 1), 130),
            ("observation-capture", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (2, 3, 3), 39),
            ("head-stereo", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 1"), "", (2, 2, 2), 15),
            ("gl", entries('1111111111111111', '00'), "", (1, 1, 1), 23),
            ("soft-no-depth", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 4 5 0 15 0 0"), "", (1, 1, 1), 2),
            ("soft-unknown-blend", entries('1111111111111111', '00').replace(
                "0 1 2 3 15 0 0", "1 1 0 0 15 0 1"), "", (1, 1, 1), 2),
            ("lit-record", "vs 1111111111111111 2 0\n"
             "ps 2222222222222222 00000002030000001111111111111111\n" + pipeline('1111111111111111', 2),
             "", (2, 2, 2), 1),
            ("lit-immediate-derived", entries('1111111111111111', '00').replace(
                '1111111111111111 0 0', '1111111111111111 1 0').replace(
                '1111111111111111.0.0', '1111111111111111.1.0'), "", (2, 2, 2), 1),
            ("lit-immediate-record", "vs 1111111111111111 3 0\n"
             "ps 2222222222222222 00000002030000001111111111111111\n" + pipeline('1111111111111111', 3),
             "", (2, 2, 2), 1),
            ("lit-record-disabled", "vs 1111111111111111 2 0\n"
             "ps 2222222222222222 00000002030000001111111111111111\n" + pipeline('1111111111111111', 2),
             "", (2, 2, 2), 0),
            ("lit-record-gl", "vs 1111111111111111 2 0\n"
             "ps 2222222222222222 00000002030000001111111111111111\n" + pipeline('1111111111111111', 2),
             "", (0, 1, 0), 16),
            ("lit-record-soft", "vs 1111111111111111 2 0\n"
             "ps 2222222222222222 00000002030000001111111111111111\n" +
             pipeline('1111111111111111', 2, '1 4 5 0 15 0 1'), "", (2, 3, 3), 3),
            ("duplicate-derived", entries('1111111111111111', '00'),
             entries('1111111111111111', '00'), (2, 2, 3), 1),
            # a line's roles under the settings in force (2048 marks a case whose only derived pipelines are role forms):
            # ROLES 18 an object shadow's apply draw, 10 a dynamic light's, 6 the HUD's, all into the scene's color
            ("role-traced-shadow", entries('1111111111111111', '00') + " 18", "", (1, 2, 2), 2048 | 256),
            ("role-traced-shadow-off", entries('1111111111111111', '00') + " 18", "", (1, 1, 1), 2048),
            ("role-traced-light", entries('1111111111111111', '00') + " 10", "", (1, 2, 2), 2048 | 256 | 512),
            ("role-traced-light-shadows-only", entries('1111111111111111', '00') + " 10", "", (1, 1, 1), 2048 | 256),
            ("role-hud-stereo", entries('1111111111111111', '00') + " 6", "", (1, 1, 2), 2048 | 1024),
            # (a stereo mode in effect and no eyes yet: the warm-up of a launch into the space, before its first
            # stereo frame. The class: a form derived from the last frame's state instead of the mode in effect)
            ("role-hud-stereo-before-its-first-frame", entries('1111111111111111', '00') + " 6", "", (1, 1, 2), 2048 | 8),
            # (and before any frame at all: the configured mode alone, the last frame's still off. A launch into the
            # space warmed its first map this way and built none of the layer's forms)
            ("role-hud-stereo-before-any-frame", entries('1111111111111111', '00') + " 6", "", (1, 1, 2), 2048 | 8192),
            ("shared-stereo-before-any-frame", entries('1111111111111111', '00'), "", (2, 2, 2), 8192, "",
             entries('3333333333333333', '01')),
            ("role-hud-mono", entries('1111111111111111', '00') + " 6", "", (1, 1, 1), 2048),
            # (traced shadows are the window's, like soft particles: with eyes and one mode there are none; on Apple
            # Vision Pro in VR over "off" the window is the other side, so its traced forms are built beside the layer's)
            ("role-every-form", entries('1111111111111111', '00') + " 30", "", (1, 3, 4),
             2048 | 256 | 512 | 1024 | VISION | ENTERED),
            ("role-traced-shadow-vision-vr", entries('1111111111111111', '00') + " 18", "", (1, 2, 2),
             2048 | 256 | VISION | ENTERED),
            ("role-traced-shadow-eyes", entries('1111111111111111', '00') + " 18", "", (1, 1, 1), 2048 | 256 | 1024),
            # (the class: a form derived from the last frame's state instead of the mode in effect. A launch into
            # head-tracked stereo warms before any frame, when the last frame's mode reads off: no traced forms)
            ("role-traced-shadow-stereo-before-any-frame", entries('1111111111111111', '00') + " 18", "", (1, 1, 1),
             2048 | 256 | 8192),
            ("role-traced-shadow-vision-head-configured", entries('1111111111111111', '00') + " 18", "", (1, 1, 1),
             2048 | 256 | 8192 | VISION),
            ("role-none-listed", entries('1111111111111111', '00'), "", (1, 1, 1), 2048 | 256 | 512 | 1024),
            # ROLES 34 an additive draw in the view's HDR phase, into the scene's color (4096: HDR in force)
            ("role-hdr-gain", entries('1111111111111111', '00').replace("0 1 2 3 15 0 0", "1 1 1 0 15 0 0") + " 34", "",
             (1, 2, 2), 2048 | 4096),
            ("role-hdr-off", entries('1111111111111111', '00').replace("0 1 2 3 15 0 0", "1 1 1 0 15 0 0") + " 34", "",
             (1, 1, 1), 2048),
            ("role-hdr-not-additive", entries('1111111111111111', '00') + " 34", "", (1, 1, 1), 2048 | 4096),
            ("role-refused", entries('1111111111111111', '00') + " 3", "", (1, 1, 0), 0),
        )
        for defines in ([], ["HALO_ILP32=1"]):
            cc.build([c_file, ROOT / "port/runtime/shader_record.c"], output=binary, apple=True, sanitize=True, defines=defines,
                     includes=["port/linux/src"], options=["-O1"], host_stubs=True)
            for name, bundled, local, expected, *flags in cases:
                case = temp / name
                records = case / "records"
                records.mkdir(parents=True, exist_ok=True)
                bundle_file = case / "bundled.txt"
                bundle_file.write_text(bundled)
                for suffix, text in zip(("shared", "shared-stereo"), flags[1:]):
                    if text:
                        (case / f"bundled.txt.{suffix}").write_text(text)
                del flags[1:]
                if local:
                    (records / "testmap.txt").write_text(local)
                mode = flags[0] if flags else 0
                if mode & STEREO_FLAGS:
                    soft, stereo_list = STEREO_SIDE[name]
                else:
                    # no stereo anywhere in the case: the soft forms follow the setting (2), Metal (not 16) and the
                    # GPU (not 128), and the stereo list is not asked for
                    soft, stereo_list = int(bool(mode & 2) and not mode & (16 | 128)), 0
                if not defines:
                    soft = 0  # (the desktop build prepares no host program)
                subprocess.run([str(binary), str(bundle_file), str(records),
                                *(str(value) for value in expected), str(mode), str(soft), str(stereo_list)], check=True)
        assert not set(STEREO_SIDE) - {case[0] for case in cases}, "STEREO_SIDE names a case that does not exist"


if __name__ == "__main__":
    test_captured_pipelines_warm_from_bundled_and_local_records()
