"""The passes inside a view's HDR phase (review F6).

An additive draw between `render.c`'s `SHADER_RECORD_ROLE_HDR` marks takes the HDR gain: the spike's `all`
behavior was chosen (every additive draw after the fog boundary may go above white), so the gain is the phase role and an
additive blend, derived the same way at draw time and at warm-up. The class this guards is a pass that lands in the
phase by accident: a new call between the marks changes which draws can go above white. The list below is that
decision; adding a pass inside the phase means adding it here.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

RENDER = ROOT / "source/render/render.c"

# what draws in the phase, in order (the soft particle calls only bracket the transparent geometry's depth)
PHASE = [
    "game_engine_post_rasterize_objects",
    "weather_particle_systems_render",
    "render_particles",
    "particle_systems_render",
    "render_contrails_normal",
    "rasterizer_transparent_geometry_draw",
    "rasterizer_decals_begin",
    "rasterizer_decals_draw",
    "rendered_cluster_get",
    "rasterizer_decals_end",
    "structure_render_detail_objects",
    "halo_soft_particles_prepare",
    "halo_soft_particles_finish",
    "rasterizer_transparent_geometry_stop",
    "structure_render_fog_screen",
    "rasterizer_lens_flares_draw",
]


def test_the_phase_holds_exactly_the_passes_chosen_for_the_gain():
    body = probe_source.body(RENDER, "render_window")
    marks = list(re.finditer(r"halo_draw_role\(SHADER_RECORD_ROLE_HDR, ([01])\)", body))
    assert [mark.group(1) for mark in marks] == ["1", "0"]
    inside = body[marks[0].end():marks[1].start()]
    assert probe_source.called_names(inside) == PHASE
