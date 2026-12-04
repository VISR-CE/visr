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
SETTING = re.compile(r"\bconfig_\w+\s*\(|\bdebug_settings\b|_frame_on\s*\(|\btraced_shadows\.(?:key|window|light)\b")


def build_and_run(probe, name):
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / (name + ".c"), Path(directory) / name
        c_file.write_text(probe)
        cc.build([c_file, ROOT / "port/runtime/shader_record.c"], output=binary, apple=True, relaxed=["unused-function"],
                 sanitize=True, options=["-O1"], includes=[ROOT / "port/runtime", ROOT / "port/linux/src"])
        subprocess.run([str(binary)], check=True)


def test_the_hook_marks_and_clears_role_bits_and_never_the_target_kind():
    hook = probe_source.function_in(FRONT.read_text(), "halo_draw_role")
    build_and_run(r'''
#include <assert.h>
#include "shader_record.h"
static unsigned draw_roles, target_roles;
''' + hook + r'''
int main(void) {
    halo_draw_role(SHADER_RECORD_ROLE_DYNAMIC_LIGHT, 1);
    halo_draw_role(SHADER_RECORD_ROLE_TRACED_SHADOW, 1);
    assert(draw_roles == (SHADER_RECORD_ROLE_DYNAMIC_LIGHT | SHADER_RECORD_ROLE_TRACED_SHADOW));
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


def test_no_role_is_marked_or_read_under_a_setting():
    front = FRONT.read_text()
    hook = probe_source.function_in(front, "halo_draw_role")
    assert not SETTING.search(hook), "halo_draw_role reads a setting"
    targets = probe_source.function_in(front, "draw_targets")
    block = targets[targets.index("BOOL screen ="):]
    block = block[:block.index("}")]
    assert "target_roles =" in block
    assert "native_scene" in block and "device.back_buffer" in block and not SETTING.search(block), block
    prepare = probe_source.function_in(front, "prepare_draw")
    # a draw takes its roles before any setting moves it to another target
    assert prepare.index("draw->roles = target_roles | draw_roles;") < prepare.index("traced_shadows.key")
    assert prepare.count("draw->roles") == 1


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
    assert marked == {"SHADER_RECORD_ROLE_DYNAMIC_LIGHT", "SHADER_RECORD_ROLE_TRACED_SHADOW"}, marked


def test_the_recorder_writes_roles_and_the_warm_up_reads_them_by_the_contract():
    front = FRONT.read_text()
    take = probe_source.function_in(front, "shader_list_take_pipelines")
    assert "built.roles ?" in take and "(unsigned)built.roles)" in take and "event.roles = built.roles;" in take
    assert not re.search(r"[.>]color_role\b", front + METAL.read_text())
    warm = probe_source.function_in(front, "halo_shader_list_warm")
    assert "values[9] > SHADER_RECORD_ROLES_MAX" in warm and "SHADER_RECORD_TARGET_SCENE" in warm
    assert "description.roles = (uint16_t)values[9];" in warm


def test_a_pipeline_is_recorded_once_for_each_role_it_is_drawn_in():
    metal = METAL.read_text()
    table = metal[metal.index("#define PIPELINE_ROLES_CAPACITY"):metal.index("/* a pipeline built on this thread")]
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
    draw = probe_source.function_in(metal, "draw_pipeline")
    assert draw.index("front_cache_get(&pipeline_cache, &drawn, sizeof(drawn))") < draw.index("pipeline_roles_claim(&built)")
    assert "state != METAL_CLAIM_NEW && role_new" in draw and "role_only = 1" in draw
    warm = probe_source.function_in(metal, "gpu_metal_pipeline_warm")
    assert "pipeline_roles_claim(&named)" in warm
    assert "pipeline_roles_forget();" in probe_source.function_in(metal, "gpu_metal_warm_begin")
