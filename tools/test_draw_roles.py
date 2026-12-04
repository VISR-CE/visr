"""A pipeline's roles reach its list line whatever the settings are.

The class: a role that is marked, recorded or read only while its feature is on. A map's list is recorded once, and
the warm-up builds a role's other forms (a traced shadow's apply draw, a blocked light's draw, stereo's HUD layer)
from the line's ROLES, so a role missing from a list recorded with the feature off is a pipeline compiled in play
with it on.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402

FRONT = ROOT / "port/linux/src/d3d8_device.c"
METAL = ROOT / "port/ios/host/gpu_metal.m"
GAME = [path for folder in ("source", "port/linux/game") for path in sorted((ROOT / folder).rglob("*.c"))]


def build_and_run(probe, name):
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / (name + ".c"), Path(directory) / name
        c_file.write_text(probe)
        cc.build([c_file, ROOT / "port/runtime/shader_record.c"], output=binary, apple=True, relaxed=["unused-function"],
                 sanitize=True, options=["-O1"], includes=[ROOT / "port/runtime", ROOT / "port/linux/src"], port_stubs=True)
        subprocess.run([str(binary)], check=True)


def test_the_hook_marks_and_clears_role_bits_and_never_the_target_kind():
    hook = probe_source.function_in(FRONT.read_text(), "halo_draw_role")
    build_and_run(r'''
#include <assert.h>
#include "shader_record.h"
static unsigned draw_roles, target_roles, flushes;
#define IMMEDIATE_FLUSH() (flushes++)
''' + hook + r'''
int main(void) {
    halo_draw_role(SHADER_RECORD_ROLE_DYNAMIC_LIGHT, 1);
    halo_draw_role(SHADER_RECORD_ROLE_TRACED_SHADOW, 1);
    assert(draw_roles == (SHADER_RECORD_ROLE_DYNAMIC_LIGHT | SHADER_RECORD_ROLE_TRACED_SHADOW));
    /* the draws batched before a change are sent in the roles they were made in; a call that changes nothing sends none */
    assert(flushes == 2);
    halo_draw_role(SHADER_RECORD_ROLE_TRACED_SHADOW, 1);
    assert(flushes == 2);
    halo_draw_role(SHADER_RECORD_ROLE_DYNAMIC_LIGHT, 0);
    assert(draw_roles == SHADER_RECORD_ROLE_TRACED_SHADOW);
    /* the target's kind is the bound target's to say, and a bit past the table is no role */
    halo_draw_role(SHADER_RECORD_ROLE_TARGET | (SHADER_RECORD_ROLES_MAX + 1), 1);
    assert(draw_roles == SHADER_RECORD_ROLE_TRACED_SHADOW);
    halo_draw_role(~0u, 0);
    assert(!draw_roles && !target_roles);
    return 0;
}
''', "hook")


def test_a_target_gives_its_kind_and_the_hud_role_from_the_target_alone():
    """compiled with nothing but the record's header: a setting read here would not compile"""
    build_and_run(r'''
#include <assert.h>
#include "shader_record.h"
typedef int BOOL;
''' + probe_source.function(FRONT, "target_roles_of") + r'''
int main(void) {
    /* the scene's target inside a view's scene span, and outside it (the HUD, the menus) */
    assert(target_roles_of(1, 1, 1) == SHADER_RECORD_TARGET_SCENE);
    assert(target_roles_of(1, 1, 0) == (SHADER_RECORD_TARGET_SCENE | SHADER_RECORD_ROLE_HUD));
    /* a back buffer layer that keeps BGRA8 (a stereo eye's, stereo's HUD layer): plain, and the HUD's outside a span */
    assert(target_roles_of(0, 1, 1) == SHADER_RECORD_TARGET_BGRA8);
    assert(target_roles_of(0, 1, 0) == (SHADER_RECORD_TARGET_BGRA8 | SHADER_RECORD_ROLE_HUD));
    /* another target, or none, in or out of a span: never the HUD's */
    assert(target_roles_of(0, 0, 1) == SHADER_RECORD_TARGET_BGRA8 && target_roles_of(0, 0, 0) == SHADER_RECORD_TARGET_BGRA8);
    return 0;
}
''', "target")
    probe_source.assert_reaches(FRONT, "prepare_draw", "draw_roles", depth=1)
    probe_source.assert_reaches(FRONT, "draw_targets", "target_roles_of", depth=1)


def test_a_line_says_scene_exactly_for_the_targets_that_take_the_scenes_format():
    """the class: a second copy of the rule for which targets take the scene's format. The list's target kind and the
    format a target is made with come from one function, checked here over every layer with the setting on and off."""
    build_and_run(r'''
#include <assert.h>
#include <stdarg.h>
#include "shader_record.h"
#include "halo_stereo.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
typedef struct { unsigned long Data; } D3DSurface;
static struct { D3DSurface back_buffer; } device = { { 0x1000 } };
static BOOL scene_precision_known, scene_precision_current, wanted;
static BOOL scene_precision_wanted(void) { return wanted; }
void platform_log(const char *format, ...);
''' + "".join(probe_source.function(FRONT, name) for name in ("scene_color_target", "scene_color_role", "target_roles_of")) + r'''
int main(void) {
    D3DSurface other = { 0x2000 };
    int scenes = 0;
    for (wanted = 0; wanted <= 1; wanted++) {
        scene_precision_known = FALSE;
        for (int layer = HALO_STEREO_LAYER_MONO; layer <= HALO_STEREO_LAYER_NATIVE + 4; layer++)
            for (int foveated = 0; foveated <= 1; foveated++)
                for (int back = 0; back <= 1; back++) {
                    const D3DSurface *surface = back ? &device.back_buffer : &other;
                    BOOL target = scene_color_target(surface, layer, (unsigned char)foveated);
                    BOOL listed = (target_roles_of(target, back, 1) & SHADER_RECORD_ROLE_TARGET) == SHADER_RECORD_TARGET_SCENE;
                    /* listed as the scene's whatever the setting is, and made in the scene's format exactly then */
                    assert(scene_color_role(surface, layer, (unsigned char)foveated) == (wanted && listed));
                    scenes += listed;
                }
    }
    /* the mono and the native back buffer, not foveated, and nothing else: no stereo layer, no other surface */
    assert(scenes == 2 * 2);
    assert(scene_color_target(&device.back_buffer, HALO_STEREO_LAYER_MONO, 0) && scene_color_target(&device.back_buffer, HALO_STEREO_LAYER_NATIVE, 0));
    assert(!scene_color_target(&device.back_buffer, 0, 0) && !scene_color_target(&device.back_buffer, HALO_STEREO_LAYER_HUD, 0));
    assert(!scene_color_target(&device.back_buffer, HALO_STEREO_LAYER_MONO, 1));
    return 0;
}
''', "kinds")
    probe_source.assert_reaches(FRONT, "draw_targets", "scene_target", depth=1)


def role_calls(text):
    return re.findall(r"\bhalo_draw_role\s*\(\s*([A-Z_ |]+?)\s*,\s*([01])\s*\)", text)


def test_every_marked_span_is_closed_in_its_file_and_is_not_under_a_feature_check():
    marked = set()
    for path in GAME:
        text = path.read_text(errors="replace")
        calls = role_calls(text)
        if not calls:
            continue
        assert len(calls) == len(re.findall(r"\bhalo_draw_role\s*\(", text)), f"{path.name}: a call the test cannot read"
        for role in {role for role, _ in calls}:
            states = [on for name, on in calls if name == role]
            assert states.count("0") == states.count("1"), f"{path.name}: {role} is marked and not cleared"
            marked.add(role)
        # the line that marks a role is not the body of an if (the statement before it does not end in a condition)
        for found in re.finditer(r"\n([^\n]*)\n(?:[ \t]*/\*[^\n]*\*/\n)*[ \t]*halo_draw_role\s*\(", text):
            before = found.group(1).strip()
            assert not re.match(r"(?:if|else|while|for)\b", before) and not before.endswith(")") or before.endswith(");"), \
                f"{path.name}: halo_draw_role under a condition: {before}"
    assert marked == {"SHADER_RECORD_ROLE_DYNAMIC_LIGHT", "SHADER_RECORD_ROLE_TRACED_SHADOW", "SHADER_RECORD_ROLE_HDR"}, \
        marked


def test_the_recorder_writes_roles_and_the_warm_up_reads_them_by_the_contract():
    build_and_run(r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "shader_record.h"
#include "gpu.h"
typedef int BOOL;
''' + probe_source.function(FRONT, "shader_list_pipeline_line") + probe_source.function(FRONT, "shader_list_roles_listed") + r'''
int main(void) {
    struct gpu_pipeline_description built;
    struct shader_record record;
    char line[192], again[SHADER_RECORD_LINE_MAX];
    unsigned roles;

    memset(&built, 0, sizeof(built));
    built.blend = 1; built.source = 4; built.destination = 5; built.write_mask = 15; built.depth = 1;
    built.alpha_source = 1; built.alpha_destination = 0; built.attribute_kinds[0] = 3;
    /* every roles value: the recorder's line is the contract's own line, and the warm-up reads what the contract admits */
    for (roles = 0; roles <= 2 * SHADER_RECORD_ROLES_MAX + 1; roles++) {
        struct shader_record_problem problem;
        int admitted;
        built.roles = (uint16_t)roles;
        shader_list_pipeline_line(line, sizeof(line), 0x1111222233334444ull, 0, 0x2bul, 0xaaaabbbbccccddddull, &built);
        assert(shader_record_parse(line, &record, &problem));
        assert(record.roles == roles && record.variant == 0 && record.mask == 0x2b && record.alpha_source == 1);
        admitted = shader_record_admit(&record, &problem);
        assert(admitted == (shader_list_roles_listed(roles) != 0));
        if (admitted) {
            shader_record_format(&record, again);
            assert(!strcmp(line, again));
        }
    }
    return 0;
}
''', "recorder")
    probe_source.assert_reaches(FRONT, "shader_list_take_pipelines", "shader_list_pipeline_line", depth=1)
    probe_source.assert_reaches(FRONT, "halo_shader_list_warm", "shader_list_roles_listed", depth=1)


def test_a_pipeline_is_recorded_once_for_each_role_it_is_drawn_in():
    table = probe_source.span(METAL, "PIPELINE_ROLES_CAPACITY", "pipeline_roles_forget")
    build_and_run(r'''
#include <assert.h>
#include <string.h>
#include <os/lock.h>
#include "shader_record.h"
#include "gpu.h"
''' + table + r'''
int main(void) {
    struct gpu_pipeline_description pipeline, other;
    memset(&pipeline, 0, sizeof(pipeline));
    pipeline.vertex_shader = 3; pipeline.pixel_shader = 4; pipeline.write_mask = 15;
    pipeline.roles = SHADER_RECORD_TARGET_SCENE;
    assert(pipeline_roles_claim(&pipeline) == 1);
    assert(pipeline_roles_claim(&pipeline) == 0);
    /* whether it was compiled for the draw is not part of what it is */
    pipeline.role_only = 1;
    assert(pipeline_roles_claim(&pipeline) == 0);
    /* the same pipeline in another role is another line, once */
    pipeline.roles |= SHADER_RECORD_ROLE_HUD;
    assert(pipeline_roles_claim(&pipeline) == 1 && pipeline_roles_claim(&pipeline) == 0);
    other = pipeline; other.pixel_shader = 5;
    assert(pipeline_roles_claim(&other) == 1);
    /* each map's list is its own */
    pipeline_roles_forget();
    assert(pipeline_roles_claim(&pipeline) == 1 && pipeline_roles_claim(&other) == 1);
    /* a full table records nothing more, and never loops */
    for (unsigned index = 0; index < PIPELINE_ROLES_CAPACITY; index++) { other.vertex_shader = 100 + index; (void)pipeline_roles_claim(&other); }
    other.vertex_shader = 7;
    assert(pipeline_roles_claim(&other) == 0);
    return 0;
}
''', "roles")
    probe_source.assert_reaches(METAL, "draw_pipeline", "pipeline_roles_claim", depth=1)
    probe_source.assert_reaches(METAL, "gpu_metal_pipeline_warm", "pipeline_roles_claim", depth=1)
    probe_source.assert_reaches(METAL, "gpu_metal_warm_begin", "pipeline_roles_forget", depth=1)


def test_the_roles_of_a_place_in_a_pass_come_from_that_place_alone():
    """the roles that are not spans (the screen effect's passes, the lamp pass, the stages that sample the scene),
    compiled with only the record's header and the state they read: a setting read here would not compile"""
    build_and_run(r'''
#include <assert.h>
#include "shader_record.h"
#define D3DTSS_MAXSTAGES 4
#define IMMEDIATE_FLUSH() ((void)0)
static int hdr_sampled_scene, hdr_hud_effect, hdr_effect_roles, hdr_lightmap_self_illumination;
''' + "".join(probe_source.function(FRONT, name) for name in (
        "halo_hdr_lightmap_self_illumination", "halo_hdr_hud_screen_effect", "halo_hdr_screen_effect_pass",
        "hdr_draw_roles")) + r'''
int main(void) {
    const unsigned first = SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST, last = SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST;
    assert(hdr_draw_roles() == 0);
    /* an effect that keeps the range: its first and last pass of two or three; one pass is neither */
    halo_hdr_hud_screen_effect(1);
    halo_hdr_screen_effect_pass(0, 3);
    assert(hdr_draw_roles() == first);
    halo_hdr_screen_effect_pass(1, 3);
    assert(hdr_draw_roles() == 0);
    halo_hdr_screen_effect_pass(2, 3);
    assert(hdr_draw_roles() == last);
    halo_hdr_screen_effect_pass(0, 1);
    assert(hdr_draw_roles() == 0);
    /* the passes after the effect, and an effect with light enhancement, are not marked */
    halo_hdr_screen_effect_pass(0, 0);
    assert(hdr_draw_roles() == 0);
    halo_hdr_hud_screen_effect(0);
    halo_hdr_screen_effect_pass(0, 2);
    assert(hdr_draw_roles() == 0);
    halo_hdr_lightmap_self_illumination(1);
    assert(hdr_draw_roles() == SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION);
    halo_hdr_lightmap_self_illumination(0);
    hdr_sampled_scene = 1 | 8;
    assert(hdr_draw_roles() == (SHADER_RECORD_ROLE_SAMPLES_SCENE_STAGE(0) | SHADER_RECORD_ROLE_SAMPLES_SCENE_STAGE(3)));
    return 0;
}
''', "pass_roles")
    # taken after stages_fill, which finds the stages that sample the scene
    probe_source.assert_reaches(FRONT, "prepare_draw", "hdr_draw_roles", depth=1)
    probe_source.assert_reaches(FRONT, "stages_fill", "hdr_sampled_scene", depth=1)
