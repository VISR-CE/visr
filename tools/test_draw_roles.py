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
enum scene_role { SCENE_ROLE_8, SCENE_ROLE_16, SCENE_ROLE_HDR };
static const char *const scene_role_names[] = { "8-bit", "16-bit", "float" };
static int scene_precision_current, wanted;
static BOOL scene_precision_known;
static int scene_role_wanted(void) { return wanted; }
void platform_log(const char *format, ...);
""" + "".join(probe_source.function(FRONT, name) for name in ("scene_kind_surface", "scene_color_target", "scene_color_role", "target_roles_of")) + r"""
static unsigned kind(const D3DSurface *surface, int back, int span)
{
    return target_roles_of(scene_kind_surface(surface), back, span) & SHADER_RECORD_ROLE_TARGET;
}

int main(void) {
    D3DSurface other = { 0x2000 };
    for (wanted = SCENE_ROLE_8; wanted <= SCENE_ROLE_HDR; wanted++) {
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
    /* the format's rule: the mono and the native back buffer at 16 bits and with HDR, and the scene's copy (over the
    depth buffer's memory, an 8-bit copy would cut an HDR scene at white) with HDR only, so a picture without HDR is as
    before; not foveated, and nothing else: no stereo layer, no other surface */
    for (wanted = SCENE_ROLE_8; wanted <= SCENE_ROLE_HDR; wanted++) {
        scene_precision_known = FALSE;
        for (int layer = HALO_STEREO_LAYER_MONO; layer <= HALO_STEREO_LAYER_NATIVE + 4; layer++)
            for (int foveated = 0; foveated <= 1; foveated++) {
                BOOL takes = !foveated && (layer == HALO_STEREO_LAYER_MONO || layer == HALO_STEREO_LAYER_NATIVE);
                assert(scene_color_role(&device.back_buffer, layer, (unsigned char)foveated) == (wanted != SCENE_ROLE_8 && takes));
                assert(scene_color_role(&device.depth_buffer, layer, (unsigned char)foveated) == (wanted == SCENE_ROLE_HDR && takes));
                assert(!scene_color_target(other.Data, layer, (unsigned char)foveated, wanted));
            }
    }
    return 0;
}
""", "kinds")
    probe_source.assert_reaches(FRONT, "draw_targets", "scene_target", depth=1)
    probe_source.assert_reaches(FRONT, "render_target_get_layer", "scene_kind_surface", depth=1)
    probe_source.assert_reaches(METAL, "warm_keys", "scene_kind_formats", depth=1)
    # the precision switch frees the targets the format's rule picked
    probe_source.assert_reaches(FRONT, "scene_precision_frame", "scene_color_target", depth=1)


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


def test_a_form_that_compiles_in_play_says_the_games_draw_and_never_itself():
    """the class: a pipeline a setting made of the game's draw (a traced shadow's, a traced light's, soft edges', a
    multisampled alpha test's, stereo's HUD layer's) recorded or sent as if the game drew it, or dropped whole. The
    warm-up makes each form from the game's line, so a form listed as a line of its own is warmed as the game's and
    has forms made of it again; and a form dropped whole leaves a device that always draws the form (a Vision Pro's
    HUD layer, soft particle edges) unable to say the line its list lacks. So a form's note is the game's draw: the
    game's pixel shader key and the game's blend. The compile is still counted, which is what the gate fails on."""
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
/* (the fields a form's pixel shader is told by, and one of the game's own: xgpu.h's are the guest's alone) */
struct nv2a_pixel_shader_key { uint32_t combiner; unsigned char alpha_test_samples, soft_depth; uint32_t traced_shadow, light_visibility, hdr;
    /* (past the base size, as the lit program's hash is: a key with it is an extended one) */
    uint32_t lighting_program[2]; };
#define NV2A_PIXEL_SHADER_KEY_BASE_SIZE offsetof(struct nv2a_pixel_shader_key, lighting_program)
static unsigned canonical;
static void nv2a_pixel_shader_key_canonicalize(struct nv2a_pixel_shader_key *key) { (void)key; canonical++; }
static unsigned long nv2a_pixel_shader_key_size(const struct nv2a_pixel_shader_key *key)
{ return key->lighting_program[0] ? sizeof(*key) : NV2A_PIXEL_SHADER_KEY_BASE_SIZE; }
static uint64_t hash64(const void *bytes, unsigned long size) {
    uint64_t hash = 1469598103934665603ull; const unsigned char *byte = bytes;
    while (size--) hash = (hash ^ *byte++) * 1099511628211ull;
    return hash;
}
struct shader_list_name { unsigned char kind, variant; unsigned long packed_mask; uint64_t hash; const struct nv2a_pixel_shader_key *pixel_key; };
static struct { BOOL roles_listed; } shader_list = { TRUE };
static struct nv2a_pixel_shader_key game_key = { 7 }, form_key = { 7, 4, 1, 1, 1 };
static struct shader_list_name names[4] = { { 0 }, { 1, 0, 0x2b, 0x1111 }, { 2, 0, 0, 0x2222, &game_key }, { 3, 0, 0, 0, &form_key } };
static struct shader_list_name *shader_list_name(gpu_shader shader) { return shader < 4 ? &names[shader] : NULL; }
static unsigned sent, noted, replaces, pixels;
static int last_made;
static char last_line[SHADER_RECORD_LINE_MAX];
static struct nv2a_pixel_shader_key said;
static struct shader_observation last_event;
static void shader_observation_submit(const struct shader_observation *event) { last_event = *event; sent++; }
static BOOL shader_observation_replaces_record(void) { return (BOOL)replaces; }
static void shader_list_note(const char *line, BOOL made) { snprintf(last_line, sizeof(last_line), "%s", line); last_made = made; noted++; }
static void shader_list_pixel_note(const struct nv2a_pixel_shader_key *key, uint64_t hash, BOOL made)
{ assert(hash == hash64(key, nv2a_pixel_shader_key_size(key)) && !made); said = *key; pixels++; }
/* (a pixel shader's line in the record alone: which key, and how many pipeline lines the record had by then) */
static unsigned pixel_lines, pixel_line_before;
static struct nv2a_pixel_shader_key pixel_line_key;
static void shader_list_pixel_line(const struct nv2a_pixel_shader_key *key, uint64_t hash, BOOL made)
{ assert(hash == 0x2222 && !made); pixel_line_key = *key; pixel_line_before = noted; pixel_lines++; }
static uint32_t shader_list_pipelines_built;
static unsigned made_asked, made_for;
static BOOL words_equal(const void *a, const void *b, unsigned long size) { return !memcmp(a, b, size); }
static gpu_shader fragment_shader_made(const struct nv2a_pixel_shader_key *key)
{ made_asked++; assert(!key->soft_depth && !key->alpha_test_samples && !key->traced_shadow && !key->light_visibility); return key->combiner == made_for ? 77 : 0; }
""" + probe_source.span(METAL, "BUILT_PIPELINE_CAPACITY", "built_note")
        + probe_source.function(METAL, "gpu_metal_pipeline_built_take") + r"""
#define gpu_pipeline_built_take gpu_metal_pipeline_built_take
""" + probe_source.structure(FRONT, "fragment_entry") + "\n" + probe_source.enumeration(FRONT, "HUD_LAYER_FORM_EXACT")
        + "\n" + probe_source.macro(FRONT, "DRAW_FORM_KEY_FIELDS") + "\n" + "".join(probe_source.function(FRONT, name) for name in (
        "draw_form_derived", "draw_form_game_key", "draw_game_pixel_shader", "shader_list_observed", "shader_list_pipeline_line",
        "shader_list_take_pipelines", "hud_layer_blend_form")) + r"""
int main(void) {
    struct gpu_pipeline_description built;
    struct nv2a_pixel_shader_key key, game;
    struct fragment_entry form;
    struct gpu_blend_state blend;
    unsigned flags, mode, field, shader;
    char hex[32];

    memset(&built, 0, sizeof(built));
    built.vertex_shader = 1; built.write_mask = 15;
    built.roles = SHADER_RECORD_TARGET_SCENE | SHADER_RECORD_ROLE_HUD;
    /* the backend's notes reach the recorder as they were made: compiled or a new role, the game's draw or a form's,
    news or not, of a game's pixel shader (2) or a form's (3); with the feed taking the record's place and without */
    for (shader = 2; shader <= 3; shader++)
        for (mode = 0; mode < 2; mode++)
            for (flags = 0; flags < 16; flags++) {
                BOOL form = (flags & GPU_PIPELINE_DERIVED_FORM) != 0, compiled = !(flags & GPU_PIPELINE_ROLE_ONLY);
                /* a form's pixel shader is a line only as the game's under it, which only a form's note says */
                BOOL line = !(flags & GPU_PIPELINE_NO_LINE) && (shader == 2 || form);
                uint32_t before = shader_list_pipelines_built;

                if (flags & GPU_PIPELINE_PLAIN_TARGET)
                    continue;
                sent = noted = pixels = pixel_lines = 0; replaces = mode; last_made = -1;
                built.pixel_shader = shader;
                built_note(&built, (uint8_t)flags);
                shader_list_take_pipelines();
                /* a compile is counted whatever drew it, and whether or not its line is news */
                assert(shader_list_pipelines_built - before == (uint32_t)compiled);
                assert(sent == (line ? 1u : 0u) && noted == (line && !replaces ? 1u : 0u));
                assert(pixels == (line && shader == 3 ? 1u : 0u));
                /* a base key's shader is in the lists or was said when it was made: its line is not said again */
                assert(!pixel_lines);
                if (!line)
                    continue;
                /* nothing was compiled as a form's line, nor as one in a new role */
                if (!replaces)
                    assert(last_made == (compiled && !form));
                /* a form's shader is said by the game's key and never by its own */
                if (shader == 3) {
                    assert(!draw_form_derived(&said, HUD_LAYER_FORM_NONE) && said.combiner == form_key.combiner);
                    assert(last_event.pixel_hash == hash64(&said, nv2a_pixel_shader_key_size(&said)) &&
                        last_event.pixel_hash != hash64(&form_key, nv2a_pixel_shader_key_size(&form_key)));
                    assert(!memcmp(last_event.pixel, &said, nv2a_pixel_shader_key_size(&said)));
                    snprintf(hex, sizeof(hex), "%016llx", (unsigned long long)last_event.pixel_hash);
                    if (!replaces)
                        assert(strstr(last_line, hex));
                } else
                    assert(last_event.pixel_hash == 0x2222);
            }
    /* A record's pipeline line names a pixel shader the record can name. The lists hold a lit key's base, and the
    lit twin a list's warm-up made was never said, so a line that names one, compiled or in a new role, says the
    shader's line first; where the feed takes the record's place its event carries the key and nothing is written */
    game_key.lighting_program[0] = 5;
    for (mode = 0; mode < 2; mode++)
        for (flags = 0; flags < 2; flags++) {
            sent = noted = pixels = pixel_lines = 0; replaces = mode; last_made = -1;
            built.pixel_shader = 2;
            built_note(&built, (uint8_t)(flags ? GPU_PIPELINE_ROLE_ONLY : 0));
            shader_list_take_pipelines();
            assert(sent == 1 && last_event.pixel_size == sizeof(game_key) && !memcmp(last_event.pixel, &game_key, sizeof(game_key)));
            assert(pixel_lines == (replaces ? 0u : 1u) && noted == (replaces ? 0u : 1u));
            if (!replaces)
                assert(pixel_line_before == 0 && pixel_line_key.lighting_program[0] == 5 && last_made == !flags);
        }
    game_key.lighting_program[0] = 0;
    /* what makes a draw a form: each setting's pixel shader, and the HUD layer's blend where it changes the game's;
    and the game's key under a form is no form, whichever fields made it one */
    memset(&key, 0, sizeof(key));
    assert(!draw_form_derived(&key, HUD_LAYER_FORM_NONE) && !draw_form_derived(&key, HUD_LAYER_FORM_INEXACT) &&
        !draw_form_derived(&key, HUD_LAYER_FORM_INEXACT_BY_DESIGN));
    assert(draw_form_derived(&key, HUD_LAYER_FORM_EXACT));
    for (field = 1; field < 32; field++) {
        memset(&key, 0, sizeof(key));
        key.combiner = 9;
        if (field & 1) key.alpha_test_samples = 4;
        if (field & 2) key.soft_depth = 1;
        if (field & 4) key.traced_shadow = 1;
        if (field & 8) key.light_visibility = 1;
        if (field & 16) key.hdr = 1; /* HDR light sources' flags: the warm-up derives them from the roles */
        assert(draw_form_derived(&key, HUD_LAYER_FORM_NONE));
        canonical = 0;
        draw_form_game_key(&key, &game);
        assert(!draw_form_derived(&game, HUD_LAYER_FORM_NONE) && game.combiner == 9 && canonical == 1);
    }
    /* the game's own pixel shader under a form's, which the backend claims the game's draw by: the form's itself when
    only the blend or the target differs (the lists claimed it by that one), the one made for the game's key when a
    setting changed the shader, and none when the game's was never made; nothing is made to find out */
    memset(&form, 0, sizeof(form));
    form.key.combiner = 9;
    form.shader = 31;
    made_for = 0;
    assert(draw_game_pixel_shader(&form) == 31 && !made_asked);
    memset(&form, 0, sizeof(form));
    form.key.combiner = 9;
    form.key.soft_depth = 1;
    form.shader = 32;
    assert(draw_game_pixel_shader(&form) == 0 && made_asked == 1);
    /* (a form's draws ask every time: looked up again only while there is none, then kept on the form's entry) */
    assert(draw_game_pixel_shader(&form) == 0 && made_asked == 2);
    made_for = 9;
    assert(draw_game_pixel_shader(&form) == 77 && made_asked == 3 && form.game_shader == 77);
    made_for = 0;
    assert(draw_game_pixel_shader(&form) == 77 && draw_game_pixel_shader(&form) == 77 && made_asked == 3);
    /* (every field that makes a form is one the game's key has taken away: one table, DRAW_FORM_KEY_FIELDS) */
#define FORM_FIELD_CHECK(field) memset(&key, 0, sizeof(key)); key.field = 1; assert(draw_form_derived(&key, HUD_LAYER_FORM_NONE)); \
    draw_form_game_key(&key, &game); assert(!game.field && !draw_form_derived(&game, HUD_LAYER_FORM_NONE));
    DRAW_FORM_KEY_FIELDS(FORM_FIELD_CHECK)
    memset(&key, 0, sizeof(key));
    key.combiner = 9;
    /* the layer's form is exact exactly when it leaves the draw another blend than the game set */
    for (flags = 0; flags < 2; flags++)
        for (mode = 0; mode < 16; mode++) {
            struct gpu_blend_state game_blend;
            memset(&blend, 0, sizeof(blend));
            blend.enable = (uint8_t)flags; blend.source = GPU_BLEND_ONE; blend.destination = (uint8_t)mode;
            blend.operation = GPU_BLEND_OP_ADD; blend.color_write_mask = 7;
            game_blend = blend;
            if (hud_layer_blend_form(&blend) != HUD_LAYER_FORM_EXACT)
                assert(!memcmp(&game_blend, &blend, sizeof(blend)));
            else
                assert(memcmp(&game_blend, &blend, sizeof(blend)));
        }
    return 0;
}
""", "forms")
    # every draw says whether it is a form, from the one predicate the shader recorder uses too, and carries the
    # game's blend; the backend describes the game's draw on a form's note, and the recorder says that
    probe_source.assert_reaches(FRONT, "prepare_draw", "draw_form_derived", depth=1)
    probe_source.assert_reaches(FRONT, "prepare_draw", "game_blend", depth=1)
    probe_source.assert_reaches(FRONT, "raster_state_fill", "game_blend", depth=1)
    probe_source.assert_reaches(FRONT, "shader_list_pixel_made", "draw_form_derived", depth=1)
    probe_source.assert_reaches(FRONT, "shader_list_take_pipelines", "draw_form_game_key", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "GPU_PIPELINE_DERIVED_FORM", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "game_blend", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "pipeline_key_blend", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "GPU_PIPELINE_NO_LINE", depth=1)
    # and by the game's own pixel shader where it exists, so the claim is the one a list's line made
    probe_source.assert_reaches(FRONT, "prepare_draw", "draw_game_pixel_shader", depth=1)
    probe_source.assert_reaches(FRONT, "draw_game_pixel_shader", "fragment_shader_made", depth=1)
    probe_source.assert_reaches(METAL, "draw_pipeline", "game_pixel_shader", depth=1)
    assert "gpu_shader_create" not in probe_source.function(FRONT, "fragment_shader_made")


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


def test_a_draw_and_the_warm_up_take_hdr_flags_from_one_rule_over_the_roles():
    """the class: the warm-up deriving an HDR form by another rule than the draw asks by, so the draw's form is built
    at first use in play. Both ask hdr_role_flags of the roles the line lists and its blend; checked here over every
    role bit, blend and target, and the warm-up takes the form of every pipeline it built (lit and soft forms too)."""
    build_and_run(r'''
#include <assert.h>
#include <stdint.h>
#include "shader_record.h"
#include "gpu.h"
typedef int BOOL;
#define D3DTSS_MAXSTAGES 4
''' + "".join(probe_source.macro(ROOT / "port/linux/src/xgpu.h", name) + "\n" for name in (
        "XGPU_HDR_GAIN", "XGPU_HDR_RANGE_IN", "XGPU_HDR_RANGE_OUT", "XGPU_HDR_LAMP", "XGPU_HDR_STAGE_SCENE"))
        + probe_source.function(FRONT, "hdr_role_flags") + r'''
int main(void) {
    struct gpu_blend_state additive = { 0 }, alpha = { 0 }, none = { 0 };
    const unsigned scene_stage = SHADER_RECORD_ROLE_SAMPLES_SCENE_STAGE(2);
    additive.enable = 1; additive.source = GPU_BLEND_SOURCE_ALPHA; additive.destination = GPU_BLEND_ONE;
    additive.operation = GPU_BLEND_OP_ADD;
    alpha = additive; alpha.destination = GPU_BLEND_ONE_MINUS_SOURCE_ALPHA;
    for (int scene = 0; scene < 2; scene++)
        for (int lamps = 0; lamps < 2; lamps++) {
            /* the gain: the view's phase, an additive blend, the scene's format */
            assert(hdr_role_flags(SHADER_RECORD_ROLE_HDR, &additive, scene, lamps) == (scene ? XGPU_HDR_GAIN : 0u));
            assert(hdr_role_flags(SHADER_RECORD_ROLE_HDR, &alpha, scene, lamps) == 0);
            assert(hdr_role_flags(SHADER_RECORD_ROLE_HDR, &none, scene, lamps) == 0);
            assert(hdr_role_flags(0, &additive, scene, lamps) == 0);
            /* the lamps: the self-illuminated lightmap pass, with debug.hdr_lamps, in the scene's format */
            assert(hdr_role_flags(SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION, &none, scene, lamps) ==
                (scene && lamps ? XGPU_HDR_LAMP : 0u));
            /* the screen effect's range and a stage that samples the scene: any target */
            assert(hdr_role_flags(SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST | SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST, &none,
                scene, lamps) == (XGPU_HDR_RANGE_IN | XGPU_HDR_RANGE_OUT));
            assert(hdr_role_flags(scene_stage, &none, scene, lamps) == XGPU_HDR_STAGE_SCENE(2));
            /* the target's kind and the HUD give no flag of their own */
            assert(hdr_role_flags(SHADER_RECORD_ROLE_TARGET | SHADER_RECORD_ROLE_HUD, &additive, scene, lamps) == 0);
        }
    return 0;
}
''', "hdr_flags")
    probe_source.assert_reaches(FRONT, "prepare_draw", "hdr_draw_flags", depth=1)
    probe_source.assert_reaches(FRONT, "hdr_draw_flags", "hdr_role_flags", depth=1)
    probe_source.assert_reaches(FRONT, "shader_list_warm_hdr_form", "hdr_role_flags", depth=1)
    probe_source.assert_reaches(FRONT, "halo_shader_list_warm", "shader_list_warm_hdr_form", depth=1)


def test_a_precision_switch_makes_again_exactly_the_targets_whose_format_changes():
    """the class: a target left in the old format after a switch (the scene's copy kept float after HDR goes off, or
    kept 8-bit when it comes on). Every switch between the three roles, over the back buffer, the copy and another
    target in mono and in an eye: a target is freed exactly when the one rule gives it another format."""
    build_and_run(r"""
#include <assert.h>
#include <stdarg.h>
#include <stdlib.h>
#include "halo_stereo.h"
typedef int BOOL;
#define TRUE 1
#define FALSE 0
static struct { unsigned long data; } back = { 0x1000 }, copy = { 0x3000 };
static struct { struct { unsigned long Data; } back_buffer, depth_buffer; } device = { { 0x1000 }, { 0x3000 } };
enum scene_role { SCENE_ROLE_8, SCENE_ROLE_16, SCENE_ROLE_HDR };
static const char *const scene_role_names[] = { "8-bit", "16-bit", "float" };
static int scene_precision_current, wanted;
static BOOL scene_precision_known = TRUE;
static int scene_role_wanted(void) { return wanted; }
struct render_target_entry { struct { BOOL depth; unsigned long data; unsigned char foveated_eye; } target; int layer;
    int scene_color; struct render_target_entry *next; };
static struct render_target_entry *render_targets;
static int freed_count;
static void recent_render_targets_forget(void) {}
static void render_target_entry_free(struct render_target_entry *entry) { freed_count++; free(entry); }
void platform_log(const char *format, ...);
""" + "".join(probe_source.function(FRONT, name) for name in ("scene_color_target", "scene_precision_frame")) + r"""
static int format_of(unsigned long data, int layer, int role)
{
    return scene_color_target(data, layer, 0, role) ? role : SCENE_ROLE_8;
}
int main(void) {
    const unsigned long surfaces[] = { 0x1000, 0x3000, 0x2000 };
    const int layers[] = { HALO_STEREO_LAYER_MONO, HALO_STEREO_LAYER_NATIVE + 1 };
    (void)back; (void)copy;
    for (int from = SCENE_ROLE_8; from <= SCENE_ROLE_HDR; from++)
        for (int to = SCENE_ROLE_8; to <= SCENE_ROLE_HDR; to++) {
            int expected = 0;
            render_targets = NULL;
            for (int s = 0; s < 3; s++)
                for (int l = 0; l < 2; l++) {
                    struct render_target_entry *entry = calloc(1, sizeof(*entry));
                    entry->target.data = surfaces[s]; entry->layer = layers[l];
                    entry->scene_color = format_of(surfaces[s], layers[l], from);
                    entry->next = render_targets; render_targets = entry;
                    expected += from != to && entry->scene_color != format_of(surfaces[s], layers[l], to);
                }
            scene_precision_current = from; wanted = to; freed_count = 0;
            scene_precision_frame();
            assert(freed_count == expected);
            /* what is left is in the new role's format */
            for (struct render_target_entry *entry = render_targets; entry; entry = entry->next)
                assert(entry->scene_color == format_of(entry->target.data, entry->layer, to));
            while (render_targets) { struct render_target_entry *next = render_targets->next; free(render_targets); render_targets = next; }
        }
    return 0;
}
""", "precision_switch")
