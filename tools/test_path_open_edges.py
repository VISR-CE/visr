"""tools/path_open_edges.py counts the collision edges with a surface on one side only, which the AI path code answers
differently from the original game. The synthetic maps need no game data; the stock maps are read from HALO_MAPS (a
folder of the game's maps) or assets/maps."""
import os
from pathlib import Path
import struct
import zlib

import pytest

import path_open_edges
from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]
NONE = -1
WALKABLE = path_open_edges.WALKABLE
BSP_BASE, TAG_BASE = 0x80061000, 0x803A6000
SCENARIO_ID = 0xE1740000

# four triangles that share six edges, so that every edge has a surface on both sides
TETRAHEDRON = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))


def closed_mesh():
    """a tetrahedron's (first edges, edges); an edge is [vertex, vertex, next, next, surface, surface]"""
    edges, index, rings = [], {}, []
    for surface, corners in enumerate(TETRAHEDRON):
        ring = []
        for start, end in zip(corners, corners[1:] + corners[:1]):
            key = frozenset((start, end))
            if key not in index:
                index[key] = len(edges)
                edges.append([start, end, NONE, NONE, surface, NONE])
            else:
                edges[index[key]][5] = surface
            ring.append(index[key])
        rings.append(ring)
    for surface, ring in enumerate(rings):
        for edge, following in zip(ring, ring[1:] + ring[:1]):
            edges[edge][2 + (edges[edge][5] == surface)] = following
    return [ring[0] for ring in rings], edges


def open_mesh():
    """the same with one edge taken from surface 3, which leaves it open; the edge still borders surface 0"""
    first_edges, edges = closed_mesh()
    index = next(i for i, edge in enumerate(edges) if edge[4:6] == [0, 3])
    following = edges[index][3]
    before = next(edge for edge in edges if any(edge[2 + side] == index and edge[4 + side] == 3 for side in (0, 1)))
    before[2 + (before[5] == 3)] = following
    edges[index][3], edges[index][5] = NONE, NONE
    first_edges[3] = following
    return first_edges, edges, index


def bsp_bytes(first_edges, edges, flags, byte_before=0):
    """a structure BSP as it lies in a map: its header, the structure_bsp, its collision BSP and their elements"""
    structure, collision, elements = 0x18, 0x18 + 0x300, 0x18 + 0x300 + 0x60
    surfaces = b"".join(struct.pack("<iiI", 0, first, 0) for first in first_edges)
    edge_bytes = b"".join(struct.pack("<6i", *edge) for edge in edges)
    data = bytearray(elements)
    struct.pack_into("<I16x4s", data, 0, BSP_BASE + structure, b"psbs")

    def block(at, count, contents):
        struct.pack_into("<iI", data, at, count, BSP_BASE + len(data))
        data.extend(contents)
    struct.pack_into("<iI", data, structure + 0xB0, 1, BSP_BASE + collision)
    block(collision + 0x3C, len(first_edges), surfaces)
    block(collision + 0x48, len(edges), edge_bytes)
    data.append(byte_before)
    block(structure + 0x1E4, len(flags), bytes(flags))
    return bytes(data)


def count(first_edges, edges, flags=(WALKABLE,) * 4, byte_before=0):
    memory = path_open_edges.Memory(bsp_bytes(first_edges, edges, flags, byte_before), BSP_BASE)
    return path_open_edges.count_open_edges(memory, BSP_BASE + 0x18, "synthetic")


def write_map(path, bsps, compressed=False):
    """a version 5 cache file that holds only a scenario and its structure BSPs"""
    body, references = bytearray(), []
    for bsp in bsps:
        references.append(struct.pack("<III20x", 0x800 + len(body), len(bsp), BSP_BASE))
        body += bsp
    tag_offset = 0x800 + len(body)
    table, scenario = 0x24, 0x24 + 0x20 + 8
    bsp_block = scenario + 0x600
    tags = bytearray(bsp_block)
    struct.pack_into("<IIII", tags, 0, TAG_BASE + table, SCENARIO_ID, 0, 1)
    struct.pack_into("<4s8xIII8x", tags, table, b"rncs", SCENARIO_ID, TAG_BASE + table + 0x20, TAG_BASE + scenario)
    tags[table + 0x20:table + 0x25] = b"test\0"
    struct.pack_into("<II", tags, scenario + 0x5A4, len(references), TAG_BASE + bsp_block)
    tags += b"".join(references)
    body += tags
    header = bytearray(0x800)
    struct.pack_into("<4sII4xII", header, 0, b"daeh", 5, 0x800 + len(body), tag_offset, len(tags))
    header[0x7FC:] = b"toof"
    path.write_bytes(bytes(header) + (zlib.compress(bytes(body)) if compressed else bytes(body)))
    return path


def test_a_closed_bsp_has_no_open_edge():
    result = count(*closed_mesh())
    assert (result.surfaces, result.edges, result.open, result.reachable, result.walkable) == (4, 6, 0, 0, 0)


@pytest.mark.parametrize("side", (0, 1))
def test_one_open_edge_is_counted_once_whichever_side_is_open(side):
    first_edges, edges, index = open_mesh()
    if side == 0:
        a, b, next_0, next_1, surface_0, surface_1 = edges[index]
        edges[index] = [b, a, next_1, next_0, surface_1, surface_0]
    result = count(first_edges, edges)
    assert (result.edges, result.open, result.reachable, result.walkable) == (6, 1, 1, 1)


def test_an_open_edge_beside_an_unwalkable_surface_is_reachable_only():
    first_edges, edges, _ = open_mesh()
    result = count(first_edges, edges, flags=(0, WALKABLE, WALKABLE, WALKABLE))
    assert (result.open, result.reachable, result.walkable) == (1, 1, 0)


def test_an_open_edge_in_no_ring_is_reachable_only_through_a_link():
    first_edges, edges, index = open_mesh()
    edges.append([0, 1, NONE, NONE, 0, NONE])
    result = count(first_edges, edges)
    assert (result.open, result.reachable, result.walkable) == (2, 1, 1)
    edges[index][3] = len(edges) - 1
    result = count(first_edges, edges)
    assert (result.open, result.reachable, result.walkable) == (2, 2, 1)


@pytest.mark.parametrize("byte, differs", ((0x00, False), (0x3F, False), (0x40, True), (0x80, True)))
def test_the_byte_before_the_surfaces_decides_whether_the_original_answer_differs(byte, differs):
    first_edges, edges, _ = open_mesh()
    result = count(first_edges, edges, byte_before=byte)
    assert (result.byte_before, result.old_answer_differs) == (byte, differs)


def test_a_ring_that_does_not_close_is_an_error_and_not_a_count():
    first_edges, edges = closed_mesh()
    edges[first_edges[0]][2] = NONE
    with pytest.raises(path_open_edges.MapError):
        count(first_edges, edges)


@pytest.mark.parametrize("compressed", (False, True))
def test_whole_maps_and_the_exit_status(tmp_path, capsys, compressed):
    closed = bsp_bytes(*closed_mesh(), (WALKABLE,) * 4)
    first_edges, edges, _ = open_mesh()
    opened = bsp_bytes(first_edges, edges, (WALKABLE,) * 4)
    good = write_map(tmp_path / "good.map", [closed, closed], compressed)
    bad = write_map(tmp_path / "bad.map", [closed, opened], compressed)
    assert [(row.name, row.open) for row in path_open_edges.count_map(bad)] == [("bad[0]", 0), ("bad[1]", 1)]
    assert path_open_edges.main([str(good)]) == 0
    assert "1 maps, 2 BSPs: 12 edges, 0 open, 0 reachable" in capsys.readouterr().out
    assert path_open_edges.main([str(good), str(bad)]) == 1
    assert "2 maps, 4 BSPs: 24 edges, 1 open, 1 reachable" in capsys.readouterr().out
    bad.write_bytes(bad.read_bytes()[:0x840])
    assert path_open_edges.main([str(good), str(bad)]) == 2


def layout_probe(offsets):
    """the headers' own structures, with an assertion for each (structure, member or None for the size, value)"""
    group, bsp = "source/tag_files/tag_groups.h", "source/physics/collision_bsp_definitions.h"
    scenario = "source/scenario/scenario_definitions.h"
    structures = ((group, "tag_block"), (group, "tag_reference"), (group, "tag_data"),
                  ("source/render/render.h", "render_distant_light"), ("source/render/render.h", "render_lighting"),
                  ("source/physics/bsp3d.h", "bsp3d"), ("source/physics/bsp2d.h", "bsp2d"),
                  ("source/structures/leaf_map.h", "leaf_map"), (bsp, "collision_surface"), (bsp, "collision_edge"),
                  (bsp, "collision_bsp"), ("source/structures/structure_bsp_definitions.h", "structure_bsp"),
                  (scenario, "scenario_structure_bsp_reference"), (scenario, "scenario"))
    lines = ["#include <stddef.h>", "typedef unsigned char byte; typedef unsigned short word; typedef float real;",
             "typedef struct { real n[3]; } real_rgb_color, real_vector3d, real_point3d;",
             "typedef struct { real n[4]; } real_argb_color; typedef struct { real n[6]; } real_rectangle3d;",
             "#define HALO_PORT_MAXIMUM_LIGHTS_PER_MAP 1",
             source.enumeration("source/render/render.h", "MAXIMUM_RENDERED_DISTANT_LIGHTS")]
    lines += [source.structure(path, name) for path, name in structures]
    lines += [f'_Static_assert({f"offsetof(struct {name}, {member})" if member else f"sizeof(struct {name})"} == '
              f'{value:#x}, "{name}.{member}");' for name, member, value in offsets]
    return "\n".join(lines) + "\n"


OFFSETS = (
    ("scenario", "structure_bsp_references", path_open_edges.SCENARIO_STRUCTURE_BSP_REFERENCES),
    ("scenario_structure_bsp_reference", None, path_open_edges.STRUCTURE_BSP_REFERENCE_SIZE),
    ("structure_bsp", "collision_bsp", path_open_edges.STRUCTURE_BSP_COLLISION_BSP),
    ("structure_bsp", "pathfinding_surfaces", path_open_edges.STRUCTURE_BSP_PATHFINDING_SURFACES),
    ("collision_bsp", "surfaces", path_open_edges.COLLISION_BSP_SURFACES),
    ("collision_bsp", "edges", path_open_edges.COLLISION_BSP_EDGES),
    ("collision_surface", "first_edge_index", 4), ("collision_surface", None, path_open_edges.COLLISION_SURFACE_SIZE),
    ("collision_edge", "edge_indices", 8), ("collision_edge", "surface_indices", 16),
    ("collision_edge", None, path_open_edges.COLLISION_EDGE_SIZE),
)


def test_the_offsets_are_the_headers_own(tmp_path):
    if not cc.available():
        pytest.skip("Clang is required for the guest layout check")
    probe = tmp_path / "layout.c"

    def compiles(offsets):
        probe.write_text(layout_probe(offsets))
        cc.build([probe], std="c11", product="syntax", target="i386-unknown-none", options=["-ffreestanding"])
    compiles(OFFSETS)
    with pytest.raises(cc.BuildError, match="structure_bsp.collision_bsp"):
        compiles([(name, member, value + 4) for name, member, value in OFFSETS])


def test_the_stock_maps_have_no_open_edge():
    folder = Path(os.environ.get("HALO_MAPS") or ROOT / "assets/maps")
    maps = sorted(folder.glob("*.map"))
    if not maps:
        pytest.skip("needs the retail maps: set HALO_MAPS to their folder or put them in assets/maps")
    rows = [row for path in maps for row in path_open_edges.count_map(path)]
    assert len(rows) >= len(maps) - 1 and all(row.edges for row in rows)  # each map has a BSP; ui.map may not
    assert {row.name: row.open for row in rows if row.open} == {}
