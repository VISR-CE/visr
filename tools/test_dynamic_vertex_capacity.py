"""A capacity raised for the native builds takes the tables it fills with it.

The particle pools and the transparent geometry groups grew, and the table of
dynamic vertex buffers behind them stayed at the Xbox's 1024 entries. Each
system particle takes an entry of its own, so a crowded fight ran out and the
rest of the frame's sprites were not drawn.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from probekit import cc, source

ROOT = Path(__file__).resolve().parent.parent
CAPACITY = ROOT / "port/linux/include/halo_port_capacity.h"
RASTERIZER = ROOT / "source/rasterizer/rasterizer.h"
SYSTEMS = ROOT / "source/effects/particle_systems.c"
SPRITES = ROOT / "source/render/render_sprite.c"
RESERVATION = "particle_system_type_sprites_per_state"
VERTICES_PER_SPRITE = 4
WINDOWS = 4


PROBE = """
#include <stdio.h>
#include "@CAPACITY@"
@LIMITS@
#define SHOW(name) printf("%s %ld\\n", #name, (long)(name))
int main(void)
{
	SHOW(HALO_PORT_MAXIMUM_SYSTEM_PARTICLES);
	SHOW(RASTERIZER_MAXIMUM_TRANSPARENT_GEOMETRY_GROUPS);
	SHOW(RASTERIZER_MAXIMUM_DYNAMIC_VERTEX_BUFFERS);
	SHOW(RASTERIZER_MAXIMUM_DYNAMIC_UNLIT_VERTICES);
	return 0;
}
"""


@pytest.fixture(name="values", scope="module")
def capacities(tmp_path_factory) -> dict[str, int]:
    """The limits as the compiler sees them in a native build."""
    folder = tmp_path_factory.mktemp("capacity")
    limits = source.enumeration(RASTERIZER, "RASTERIZER_MAXIMUM_DYNAMIC_VERTEX_BUFFERS")
    probe = folder / "capacity.c"
    probe.write_text(
        PROBE.replace("@CAPACITY@", str(CAPACITY)).replace("@LIMITS@", limits)
    )
    cc.build([probe], output=folder / "capacity")
    printed = subprocess.run(
        [str(folder / "capacity")], check=True, capture_output=True, text=True
    ).stdout
    return {name: int(value) for name, value in map(str.split, printed.splitlines())}


def test_every_transparent_group_can_have_a_vertex_buffer(values) -> None:
    # _rasterizer_dynamic_vertices_new never hands out the last entry
    assert (
        values["RASTERIZER_MAXIMUM_DYNAMIC_VERTEX_BUFFERS"] - 1
        >= values["RASTERIZER_MAXIMUM_TRANSPARENT_GEOMETRY_GROUPS"]
    )
    assert (
        values["RASTERIZER_MAXIMUM_DYNAMIC_VERTEX_BUFFERS"]
        >= WINDOWS * values["RASTERIZER_MAXIMUM_TRANSPARENT_GEOMETRY_GROUPS"]
    )


def sprites_built(builder: str) -> int:
    """The most sprites one call of a sprite builder can make."""
    if builder == "build_sprite":
        return 1
    calls = re.findall(
        r"\bbuild_sprite\s*\(", source.mask(source.body(SPRITES, builder))
    )
    assert calls, f"{builder} builds no sprites"
    return len(calls)


def test_a_system_particle_sets_aside_the_sprites_it_builds() -> None:
    # build_sprite drops a sprite past the count build_sprites_begin was
    # given, so the count has to cover the builder with the most sprites: the
    # rotational one cross-fades a face sprite and an edge sprite
    text = source.mask(source.read(SYSTEMS))
    blocks = [
        rest.split("build_sprites_end")[0]
        for rest in text.split("build_sprites_begin")[1:]
    ]
    assert len(blocks) == 2
    count = re.search(
        r"return\s+type_definition->complex_sprite_render_mode\s*==\s*(\w+)\s*\?\s*(\d+)\s*:\s*(\d+)\s*;",
        source.mask(source.body(SYSTEMS, RESERVATION)),
    )
    assert count is not None
    mode, with_mode, without = count[1], int(count[2]), int(count[3])
    for block in blocks:
        assert re.match(
            rf"\(\s*&sprite_data,\s*{RESERVATION}\(type_definition\),", block
        )
        # the two builders are the arms of one if and else on the same mode
        arms = re.search(
            rf"if\s*\(\s*type_definition->complex_sprite_render_mode\s*==\s*{mode}\s*\)"
            r".*?\b(build_sprite\w*)\s*\(.*?\belse\W+(build_sprite\w*)\s*\(",
            block,
            re.DOTALL,
        )
        assert arms is not None
        assert len(re.findall(r"\bbuild_sprite\w*\s*\(", block)) == 2
        assert with_mode >= sprites_built(arms[1])
        assert without >= sprites_built(arms[2])
    assert sprites_built("build_sprite_rotational") == 2


def test_every_system_particle_can_have_its_vertices(values) -> None:
    # a state and the next one; rotational particles near an edge-on view
    # build two sprites for each, and those share the pool as they did on the Xbox
    sprites = 2 * values["HALO_PORT_MAXIMUM_SYSTEM_PARTICLES"]
    assert (
        values["RASTERIZER_MAXIMUM_DYNAMIC_UNLIT_VERTICES"]
        >= sprites * VERTICES_PER_SPRITE
    )
