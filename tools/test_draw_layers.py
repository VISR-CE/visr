"""A frame that is not tagged with draw layers draws exactly as main does.

The class: a first-person layer tag that leaks into a frame with the layers off (a flush the untagged renderer never
made, a draw packet with a layer other than the scene's, a literal layer number that drifts from the header). The tags
sit at the call sites in the game's own draw code, so every one of them must go through the one hook and its named
layers, and the hook must be a no-op while the frame is off.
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
HEADER = ROOT / "port/linux/game/draw_layers.h"
GPU = ROOT / "port/linux/src/gpu.h"
GAME = [path for folder in ("source", "port/linux/game", "port/linux/src") for path in sorted((ROOT / folder).rglob("*.c"))]
HOOKS = ("halo_draw_layers_frame", "halo_draw_layers_camouflage", "halo_draw_layer_now", "halo_draw_layer")


def build_and_run(probe, name):
    with tempfile.TemporaryDirectory() as directory:
        c_file, binary = Path(directory) / (name + ".c"), Path(directory) / name
        c_file.write_text(probe)
        cc.build([c_file], output=binary, apple=True, relaxed=["unused-function"], sanitize=True, options=["-O1"],
                 includes=[ROOT / "port/linux/game"])
        subprocess.run([str(binary)], check=True)


def test_an_untagged_frame_never_flushes_or_changes_the_draw_packet():
    hooks = "\n".join(probe_source.function(FRONT, name) for name in HOOKS)
    build_and_run(r'''
#include <assert.h>
#include "draw_layers.h"
static struct { unsigned int layer, serial; } draw_uniforms;
static unsigned int flushes;
int lights_fp_flashlight_drawn;
#define IMMEDIATE_FLUSH() (flushes++)
''' + hooks + r'''
int main(void) {
    unsigned int layers[] = {HALO_DRAW_LAYER_SCENE, HALO_DRAW_LAYER_GUN, HALO_DRAW_LAYER_FLASHLIGHT,
        HALO_DRAW_LAYER_ALBEDO, HALO_DRAW_LAYER_OVERLAY, HALO_DRAW_LAYER_CAMOUFLAGE, HALO_DRAW_LAYER_SCOPE, 1234u};
    for (unsigned int i = 0; i < sizeof(layers) / sizeof(*layers); i++) {
        halo_draw_layer(layers[i]);
        assert(draw_uniforms.layer == HALO_DRAW_LAYER_SCENE && halo_draw_layer_now() == HALO_DRAW_LAYER_SCENE);
    }
    assert(flushes == 0 && draw_uniforms.serial == 0);
    /* every call site's choice is the scene's in an untagged frame */
    for (int camouflaged = 0; camouflaged < 2; camouflaged++) {
        assert(halo_draw_layer_gun(camouflaged) == HALO_DRAW_LAYER_SCENE);
        assert(halo_draw_layer_lens_flare(camouflaged) == HALO_DRAW_LAYER_SCENE);
    }
    /* in a tagged frame the choices are the named layers, and a camouflaged weapon without its layer stays in the scene */
    assert(halo_draw_layer_gun_for(1, 0, 0) == HALO_DRAW_LAYER_GUN);
    assert(halo_draw_layer_gun_for(1, 1, 0) == HALO_DRAW_LAYER_SCENE);
    assert(halo_draw_layer_gun_for(1, 1, 1) == HALO_DRAW_LAYER_CAMOUFLAGE);
    return 0;
}
''', "off")


def test_the_frame_and_camouflage_predicates_are_off():
    # off equals main until a presenter lands: the predicates are the one switch, and neither reads a setting yet
    for name in ("halo_draw_layers_frame", "halo_draw_layers_camouflage"):
        body = probe_source.body(FRONT, name)
        statements = probe_source.mask(body).strip().removeprefix("{").removesuffix("}").split()
        assert statements == ["return", "0;"], f"{name} must return 0 until the presenter lands"


def test_only_the_hook_sets_the_layer_and_every_tag_is_named():
    assigned = []
    literal = []
    for path in GAME:
        text = probe_source.mask(path.read_text(errors="replace"))
        if re.search(r"\.layer\s*=[^=]", text) and path == FRONT:
            hook = probe_source.mask(probe_source.function(FRONT, "halo_draw_layer"))
            if len(re.findall(r"\.layer\s*=[^=]", text)) != len(re.findall(r"\.layer\s*=[^=]", hook)):
                assigned.append(str(path.relative_to(ROOT)))
        literal += [f"{path.relative_to(ROOT)}: {match.group(0)}"
                    for match in re.finditer(r"\bhalo_draw_layer\s*\(\s*\d", text)]
        if any("halo_draw_layer" in statement.split() and "extern" in statement.split()
               for statement in text.replace("(", " ").split(";")):
            literal.append(f"{path.relative_to(ROOT)}: a local declaration of halo_draw_layer (include draw_layers.h)")
    assert not assigned, f"the draw packet's layer is set outside halo_draw_layer: {assigned}"
    assert not literal, "layer tags must use draw_layers.h's names: " + "; ".join(literal)


def test_the_header_is_the_one_definition_of_the_layers():
    # the untagged-frame probe compiles every named layer from the header, so a missing name fails there
    header = probe_source.read(HEADER)
    assert "HALO_ILP32" not in header
    assert re.search(r"_Static_assert\(sizeof\(struct gpu_uniforms\) % 16 == 0", GPU.read_text())
    for path in GAME:
        if path.name != "d3d8_device.c" and "halo_draw_layer" in path.read_text(errors="replace"):
            assert '#include "draw_layers.h"' in path.read_text(errors="replace"), path


def test_the_transparent_geometry_reads_a_named_effect_type():
    text = probe_source.read(ROOT / "source/rasterizer/rasterizer_transparent_geometry.c")
    assert "effect_type_offset_assert" in text and re.search(r"->\s*effect_type\b", text)
    assert not re.search(r"\(\s*(short|unsigned short|int16_t)\s*\*\s*\)[^;]*opaque10", text), "read effect_type, not opaque10"


def test_the_flashlight_draws_once_whether_or_not_it_is_tagged():
    body = probe_source.mask(probe_source.function(ROOT / "source/objects/object_lights.c", "lights_render_diffuse"))
    assert len(re.findall(r"\bstructure_render_diffuse_light\s*\(", body)) == 1
