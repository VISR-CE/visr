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
    probe.write_text(PROBE.replace("@CAPACITY@", str(CAPACITY)).replace("@LIMITS@", limits))
    cc.build([probe], output=folder / "capacity")
    printed = subprocess.run([str(folder / "capacity")], check=True, capture_output=True, text=True).stdout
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


def test_a_system_particle_sets_aside_the_sprites_it_builds() -> None:
    text = source.mask(source.read(SYSTEMS))
    blocks = [rest.split("build_sprites_end")[0] for rest in text.split("build_sprites_begin")[1:]]
    assert len(blocks) == 2
    for block in blocks:
        reserved = re.match(r"\(\s*&sprite_data,\s*(\d+),", block)
        assert reserved is not None
        # the two calls are the arms of one if and else
        assert len(re.findall(r"\bbuild_sprite(?:_rotational)?\b", block)) == 2
        assert re.search(r"\belse\W+build_sprite\b", block)
        assert int(reserved[1]) == 1


def test_every_system_particle_can_have_its_vertices(values) -> None:
    sprites = 2 * values["HALO_PORT_MAXIMUM_SYSTEM_PARTICLES"]  # a state and the next one
    assert (
        values["RASTERIZER_MAXIMUM_DYNAMIC_UNLIT_VERTICES"] >= sprites * VERTICES_PER_SPRITE
    )
