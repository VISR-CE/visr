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
    halo_draw_role(SHADER_RECORD_ROLE_OBJECT_SHADOW, 1);
    assert(draw_roles == (SHADER_RECORD_ROLE_DYNAMIC_LIGHT | SHADER_RECORD_ROLE_OBJECT_SHADOW));
    /* the draws batched before a change are sent in the roles they were made in; a call that changes nothing sends none */
    assert(flushes == 2);
    halo_draw_role(SHADER_RECORD_ROLE_OBJECT_SHADOW, 1);
    assert(flushes == 2);
    halo_draw_role(SHADER_RECORD_ROLE_DYNAMIC_LIGHT, 0);
    assert(draw_roles == SHADER_RECORD_ROLE_OBJECT_SHADOW);
    /* the target's kind is the bound target's to say, and a bit past the table is no role */
    halo_draw_role(SHADER_RECORD_ROLE_TARGET | (SHADER_RECORD_ROLES_MAX + 1), 1);
    assert(draw_roles == SHADER_RECORD_ROLE_OBJECT_SHADOW);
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


def test_a_targets_kind_is_its_surface_alone_in_every_layer_eye_and_setting():
    """the class: a kind that follows a setting, a layer or an eye, so one draw is listed as the scene's in mono and
    as plain on a stereo eye, and lists change meaning when more layers take the scene's format. The kind is asked
    of the surface alone (scene_kind_surface), and every target made in the scene's format is of the scene's kind."""
    build_and_run(r"""
#include <assert.h>
#include <stdarg.h>
#include "shader_record.h"
#include "halo_stereo.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
typedef struct { unsigned long Data; } D3DSurface;
static struct { D3DSurface back_buffer, depth_buffer; } device = { { 0x1000 }, { 0x3000 } };
static BOOL scene_precision_known, scene_precision_current, wanted;
static BOOL scene_precision_wanted(void) { return wanted; }
void platform_log(const char *format, ...);
""" + "".join(probe_source.function(FRONT, name) for name in ("scene_kind_surface", "scene_color_target", "scene_color_role", "target_roles_of")) + r"""
static unsigned kind(const D3DSurface *surface, int back, int span)
{
    return target_roles_of(scene_kind_surface(surface), back, span) & SHADER_RECORD_ROLE_TARGET;
}

int main(void) {
    D3DSurface other = { 0x2000 };
    for (wanted = 0; wanted <= 1; wanted++) {
        scene_precision_known = FALSE;
        for (int layer = HALO_STEREO_LAYER_MONO - 2; layer <= HALO_STEREO_LAYER_NATIVE + 8; layer++)
            for (int foveated = 0; foveated <= 2; foveated++)
                for (int span = 0; span <= 1; span++) {
                    /* the back buffer and the scene's copy, whatever the layer, eye, span or setting */
                    assert(kind(&device.back_buffer, 1, span) == SHADER_RECORD_TARGET_SCENE);
                    assert(kind(&device.depth_buffer, 0, span) == SHADER_RECORD_TARGET_SCENE);
                    assert(kind(&other, 0, span) == SHADER_RECORD_TARGET_BGRA8);
                    /* a target made in the scene's format is always of the scene's kind */
                    assert(!scene_color_role(&device.back_buffer, layer, (unsigned char)foveated) || scene_kind_surface(&device.back_buffer));
                    assert(!scene_color_role(&other, layer, (unsigned char)foveated));
                }
    }
    return 0;
}
""", "kinds")
    probe_source.assert_reaches(FRONT, "draw_targets", "scene_target", depth=1)
    probe_source.assert_reaches(FRONT, "render_target_get_layer", "scene_kind_surface", depth=1)
    probe_source.assert_reaches(METAL, "warm_keys", "scene_kind_formats", depth=1)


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
    # the class: a role in the contract that nothing marks, so lists recorded now lack it for good. Every row of
    # shader_record_roles but the target's kind is marked: by a span in the game, by the bound target
    # (target_roles_of) or by a draw's place in a pass (hdr_draw_roles)
    rows = re.findall(r"X\((\w+),", probe_source.macro("port/runtime/shader_record.h", "SHADER_RECORD_ROLES"))
    assert len(rows) >= 9 and rows[0] == "TARGET", rows
    for name in rows[1:]:
        role = "SHADER_RECORD_ROLE_" + name
        assert role in marked or any(probe_source.reach_contains(FRONT, function, role, depth=1)
                                     for function in ("target_roles_of", "hdr_draw_roles", "halo_hdr_screen_effect_pass")), f"nothing marks {role}"


def test_the_recorder_and_the_warm_up_are_the_contracts_own_format_parse_and_admit():
    """the class: a second copy of the line's syntax or ranges in the game. The recorder's line is
    shader_record_format's and the warm-up takes exactly what shader_record_admit takes, plus a vertex variant of
    2 or 3, the one thing the game records that a published list does not hold."""
    build_and_run(r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "shader_record.h"
#include "gpu.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
""" + probe_source.function(FRONT, "shader_list_pipeline_line") + probe_source.function(FRONT, "shader_list_pipeline_read") + r"""
int main(void) {
    struct gpu_pipeline_description built;
    struct shader_record record, ruled;
    char line[SHADER_RECORD_LINE_MAX], again[SHADER_RECORD_LINE_MAX];
    unsigned roles, variant;

    memset(&built, 0, sizeof(built));
    built.blend = 1; built.source = 4; built.destination = 5; built.write_mask = 15; built.depth = 1;
    built.alpha_source = 1; built.alpha_destination = 0; built.attribute_kinds[0] = 3;
    /* every roles value and variant: what the recorder writes reads back whole, and is taken exactly when the
    contract admits it (a variant of 2 or 3 as the contract admits its variant 0) */
    for (variant = 0; variant <= 5; variant++)
        for (roles = 0; roles <= 2 * SHADER_RECORD_ROLES_MAX + 1; roles++) {
            struct shader_record_problem problem;
            built.roles = (uint16_t)roles;
            shader_list_pipeline_line(line, 0x1111222233334444ull, variant, 0, 0xaaaabbbbccccddddull, &built);
            assert(shader_record_parse(line, &record, &problem));
            assert(record.roles == roles && record.variant == variant && record.alpha_source == 1 && record.attribute_kinds[0] == 3);
            shader_record_format(&record, again);
            assert(!strcmp(line, again));
            ruled = record;
            if (variant == 2 || variant == 3)
                ruled.variant = 0;
            assert(shader_list_pipeline_read(line, &record) == (shader_record_admit(&ruled, &problem) != 0));
        }
    /* a line of another kind, a broken one and one from before the alpha factors were listed */
    assert(!shader_list_pipeline_read("vs 1111222233334444 0 2b", &record));
    assert(!shader_list_pipeline_read("pipeline 1111222233334444.0.2b", &record));
    assert(shader_list_pipeline_read("pipeline 1111222233334444.0.2b aaaabbbbccccdddd 1 4 5 0 15 0 1 03000000000000000000000000000000", &record));
    assert(record.alpha_source == 4 && record.alpha_destination == 5 && record.roles == 0);
    return 0;
}
""", "recorder")
    probe_source.assert_reaches(FRONT, "shader_list_take_pipelines", "shader_list_pipeline_line", depth=1)
    probe_source.assert_reaches(FRONT, "halo_shader_list_warm", "shader_list_pipeline_read", depth=1)


def test_a_list_without_roles_sends_no_role_only_observations():
    """the class: a device sending thousands of lines a map that say only what a re-recorded list will say. A
    pipeline that compiled is always sent; one drawn in a role its line lacks only against a list that has roles"""
    build_and_run(r"""
#include <assert.h>
typedef int BOOL;
#define TRUE 1
#define FALSE 0
""" + probe_source.function(FRONT, "shader_list_observed") + r"""
int main(void) {
    assert(shader_list_observed(FALSE, FALSE) && shader_list_observed(FALSE, TRUE));
    assert(shader_list_observed(TRUE, TRUE) && !shader_list_observed(TRUE, FALSE));
    return 0;
}
""", "observed")
    probe_source.assert_reaches(FRONT, "shader_list_take_pipelines", "shader_list_observed", depth=1)
    probe_source.assert_reaches(FRONT, "halo_shader_list_warm", "roles_listed", depth=1)


def test_a_form_of_the_games_draw_that_compiles_in_play_is_never_listed_or_sent():
    """the class: a pipeline a setting made of the game's draw (a traced shadow's, a traced light's, soft edges', a
    multisampled alpha test's, stereo's HUD layer's) recorded or sent as if the game drew it. The warm-up makes
    each form from the game's line; a form listed as a line of its own is warmed as the game's and has forms made
    of it again. One that misses the warm-up is still counted as a compile, which is what the gate fails on."""
    build_and_run(r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "shader_record.h"
#include "shader_observations.h"
#include "gpu.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define HALO_ILP32 1
/* (the fields a form's pixel shader is told by: xgpu.h's are the guest's alone) */
struct nv2a_pixel_shader_key { unsigned char alpha_test_samples, soft_depth; uint32_t traced_shadow, light_visibility; };
struct shader_list_name { unsigned char kind, variant; unsigned long packed_mask; uint64_t hash; const struct nv2a_pixel_shader_key *pixel_key; };
static struct { BOOL roles_listed; } shader_list = { TRUE };
static struct nv2a_pixel_shader_key game_key;
static struct shader_list_name names[3] = { { 0 }, { 1, 0, 0x2b, 0x1111 }, { 2, 0, 0, 0x2222, &game_key } };
static struct shader_list_name *shader_list_name(gpu_shader shader) { return shader < 3 ? &names[shader] : NULL; }
static unsigned long nv2a_pixel_shader_key_size(const struct nv2a_pixel_shader_key *key) { (void)key; return sizeof(*key); }
static unsigned sent, noted, replaces;
static void shader_observation_submit(const struct shader_observation *event) { (void)event; sent++; }
static BOOL shader_observation_replaces_record(void) { return (BOOL)replaces; }
static void shader_list_note(const char *line, BOOL made) { (void)line; (void)made; noted++; }
static uint32_t shader_list_pipelines_built;
""" + probe_source.span(METAL, "BUILT_PIPELINE_CAPACITY", "built_note")
        + probe_source.function(METAL, "gpu_metal_pipeline_built_take") + r"""
#define gpu_pipeline_built_take gpu_metal_pipeline_built_take
""" + probe_source.enumeration(FRONT, "HUD_LAYER_FORM_EXACT") + "".join(probe_source.function(FRONT, name) for name in (
        "draw_form_derived", "shader_list_pipeline_kept", "shader_list_observed", "shader_list_pipeline_line",
        "shader_list_take_pipelines", "hud_layer_blend_form")) + r"""
int main(void) {
    struct gpu_pipeline_description built;
    struct nv2a_pixel_shader_key key;
    struct gpu_blend_state blend;
    unsigned flags, mode, field;

    memset(&built, 0, sizeof(built));
    built.vertex_shader = 1; built.pixel_shader = 2; built.write_mask = 15;
    built.roles = SHADER_RECORD_TARGET_SCENE | SHADER_RECORD_ROLE_HUD;
    /* the backend's notes reach the recorder as they were made: compiled or a new role, the game's draw or a form;
    with the feed taking the record's place and without */
    for (mode = 0; mode < 2; mode++)
        for (flags = 0; flags < 8; flags++) {
            BOOL form = (flags & GPU_PIPELINE_DERIVED_FORM) != 0, compiled = !(flags & GPU_PIPELINE_ROLE_ONLY);
            uint32_t before = shader_list_pipelines_built;

            sent = noted = 0; replaces = mode;
            built_note(&built, (uint8_t)flags);
            shader_list_take_pipelines();
            /* a compile is counted whatever drew it */
            assert(shader_list_pipelines_built - before == (uint32_t)compiled);
            assert(sent == (form ? 0u : 1u) && noted == (form || replaces ? 0u : 1u));
        }
    /* what makes a draw a form: each setting's pixel shader, and the HUD layer's blend where it changes the game's */
    memset(&key, 0, sizeof(key));
    assert(!draw_form_derived(&key, HUD_LAYER_FORM_NONE) && !draw_form_derived(&key, HUD_LAYER_FORM_INEXACT) &&
        !draw_form_derived(&key, HUD_LAYER_FORM_INEXACT_BY_DESIGN));
    assert(draw_form_derived(&key, HUD_LAYER_FORM_EXACT));
    for (field = 0; field < 4; field++) {
        memset(&key, 0, sizeof(key));
        if (field == 0) key.alpha_test_samples = 4;
        if (field == 1) key.soft_depth = 1;
        if (field == 2) key.traced_shadow = 1;
        if (field == 3) key.light_visibility = 1;
        assert(draw_form_derived(&key, HUD_LAYER_FORM_NONE));
    }
    /* the layer's form is 1 exactly when it leaves the draw another blend than the game set */
    for (flags = 0; flags < 2; flags++)
        for (mode = 0; mode < 16; mode++) {
            struct gpu_blend_state game;
            memset(&blend, 0, sizeof(blend));
            blend.enable = (uint8_t)flags; blend.source = GPU_BLEND_ONE; blend.destination = (uint8_t)mode;
            blend.operation = GPU_BLEND_OP_ADD; blend.color_write_mask = 7;
            game = blend;
            if (hud_layer_blend_form(&blend) != HUD_LAYER_FORM_EXACT)
                assert(!memcmp(&game, &blend, sizeof(blend)));
            else
                assert(memcmp(&game, &blend, sizeof(blend)));
        }
    return 0;
}
""", "forms")
    # every draw says whether it is a form, from the one predicate the shader recorder uses too; the backend passes
    # it on with whatever the draw built or claimed, and the recorder asks before it lists or sends
    probe_source.assert_reaches(FRONT, "prepare_draw", "draw_form_derived", depth=1)
    probe_source.assert_reaches(FRONT, "shader_list_pixel_made", "draw_form_derived", depth=1)
    probe_source.assert_reaches(FRONT, "shader_list_take_pipelines", "shader_list_pipeline_kept", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "GPU_PIPELINE_DERIVED_FORM", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "built_note", depth=1)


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
    pipeline.flags = GPU_PIPELINE_ROLE_ONLY;
    assert(pipeline_roles_claim(&pipeline) == 0);
    /* a derived form warmed with its line's roles (shader_list_warm_role_forms): where it is built to draw is
    not part of what it is either, so the draw it was made for, which carries those roles, is never one in a new
    role (tools/test_shader_list_warmup.py holds every form to its line's roles) */
    other = pipeline; other.pixel_shader = 9; other.flags = GPU_PIPELINE_PLAIN_TARGET;
    other.roles = SHADER_RECORD_TARGET_SCENE | SHADER_RECORD_ROLE_OBJECT_SHADOW;
    assert(pipeline_roles_claim(&other) == 1);
    other.flags = 0;
    assert(pipeline_roles_claim(&other) == 0);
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
