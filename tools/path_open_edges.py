#!/usr/bin/env python3
"""Count the open edges of a map's structure BSPs: collision edges with a surface on one side only.

The AI path code asks what lies past an edge in three places (`build_path_edges_for_surface` in ai/path.c, the
line tests in ai/path_structure_bsp.c and `surface_is_walkable` in ai/path_smoothing.c). For a side of NONE the
original game read the byte before `pathfinding_surfaces`; this one answers that nothing walkable is there. The
two can differ only on a map with an open edge that the path code reaches, so two builds that disagree about NONE
play every other map alike.

For each structure BSP this reports:

  edges      collision edges
  open       edges with either side NONE
  reachable  open edges the path code can reach: those joined, through any number of edge links, to the ring of
             edges around some surface. An upper bound, since the smoothing walk turns around vertices and so can
             leave the rings of the walkable surfaces. An open edge left out of it is in no ring and linked from
             none, and nothing asks about it.
  walkable   reachable open edges in the ring of a walkable surface, which every path across that surface asks about
  before     the byte before `pathfinding_surfaces`; the original game's answer for NONE differs from this one's
             only when it has the walkable (0x40) or breakable (0x80) bit

Usage: python3 tools/path_open_edges.py MAP.map...

It reads Xbox cache files (version 5), compressed or not, and writes nothing. Exit status: 0 if no open edge is
reachable, 1 if one is, 2 if a map could not be read.
"""
import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import ui_map_tags

NONE = -1

# offsets in the 32-bit tag structures; tools/test_path_open_edges.py checks them against the headers
SCENARIO_STRUCTURE_BSP_REFERENCES = 0x5A4
STRUCTURE_BSP_REFERENCE_SIZE = 0x20
STRUCTURE_BSP_COLLISION_BSP = 0xB0
STRUCTURE_BSP_PATHFINDING_SURFACES = 0x1E4
COLLISION_BSP_SURFACES = 0x3C
COLLISION_BSP_EDGES = 0x48
COLLISION_SURFACE_SIZE = 0xC
COLLISION_EDGE_SIZE = 0x18

WALKABLE = 0x40
BREAKABLE = 0x80


class MapError(ValueError):
    """a map that cannot be read, or one whose collision edges do not join up"""


@dataclass
class Counts:
    name: str
    surfaces: int
    edges: int
    open: int
    reachable: int
    walkable: int
    byte_before: int

    @property
    def old_answer_differs(self) -> bool:
        """whether the byte the original game read for NONE says anything but "not walkable" """
        return bool(self.byte_before & (WALKABLE | BREAKABLE))


class Memory:
    """bytes loaded at a guest address"""

    def __init__(self, data, base: int):
        self.data, self.base = data, base

    def read(self, address: int, size: int):
        start = address - self.base
        if start < 0 or start + size > len(self.data):
            raise MapError(f"address {address:#x} (+{size:#x}) is outside its data")
        return self.data[start:start + size]

    def unpack(self, layout: str, address: int) -> tuple:
        return struct.unpack(layout, self.read(address, struct.calcsize(layout)))

    def block(self, address: int, element_size: int) -> tuple[int, bytes]:
        """a tag_block's count and its elements' bytes"""
        count, elements = self.unpack("<iI", address)
        if count < 0:
            raise MapError(f"the block at {address:#x} has {count} elements")
        return count, self.read(elements, count * element_size) if count else b""


def _ring(surface: int, first_edge: int, edges: list[tuple]) -> list[int]:
    """the edges around a surface, in the order build_path_edges_for_surface visits them"""
    ring, edge = [], first_edge
    while True:
        if not 0 <= edge < len(edges) or len(ring) == len(edges):
            raise MapError(f"surface {surface}'s ring of edges does not close")
        ring.append(edge)
        sides = edges[edge][4:6]
        if surface not in sides:
            raise MapError(f"edge {edge} is in surface {surface}'s ring but is not its edge")
        edge = edges[edge][2 + (surface == sides[1])]
        if edge == first_edge:
            return ring


def count_open_edges(memory: Memory, structure_bsp: int, name: str = "") -> Counts:
    """count the open edges of the structure_bsp at that address"""
    collision_count, collision = memory.unpack("<iI", structure_bsp + STRUCTURE_BSP_COLLISION_BSP)
    if collision_count != 1:
        raise MapError(f"{name}: {collision_count} collision BSPs, not 1")
    _, surface_bytes = memory.block(collision + COLLISION_BSP_SURFACES, COLLISION_SURFACE_SIZE)
    _, edge_bytes = memory.block(collision + COLLISION_BSP_EDGES, COLLISION_EDGE_SIZE)
    # (vertex, vertex, next edge around side 0, next edge around side 1, side 0's surface, side 1's surface)
    edges = list(struct.iter_unpack("<6i", edge_bytes))
    first_edges = [first for _, first, _ in struct.iter_unpack("<iiI", surface_bytes)]
    path_block = structure_bsp + STRUCTURE_BSP_PATHFINDING_SURFACES
    path_count, path_flags = memory.block(path_block, 1)
    byte_before = memory.read(memory.unpack("<iI", path_block)[1] - 1, 1)[0] if path_count else 0

    open_edges = {index for index, edge in enumerate(edges) if NONE in edge[4:6]}
    in_walkable_ring, reached = set(), set()
    for surface, first_edge in enumerate(first_edges):
        ring = _ring(surface, first_edge, edges)
        reached.update(ring)
        if surface < path_count and path_flags[surface] & WALKABLE:
            in_walkable_ring.update(ring)
    pending = list(reached)
    while pending:
        for linked in edges[pending.pop()][2:4]:
            if 0 <= linked < len(edges) and linked not in reached:
                reached.add(linked)
                pending.append(linked)
    return Counts(name, len(first_edges), len(edges), len(open_edges), len(open_edges & reached),
                  len(open_edges & in_walkable_ring), byte_before)


def count_map(path: Path) -> list[Counts]:
    """the counts of each of a map's structure BSPs"""
    try:
        reader = ui_map_tags.MapReader(Path(path).read_bytes())
        scenario_index, = reader.unpack("<I", reader.start + 4)
        scenario = reader.tags.get(scenario_index)
        if scenario is None or scenario["group"] != "scnr":
            raise MapError("its scenario tag is not a scenario")
        block = reader.offset(scenario["base"] + SCENARIO_STRUCTURE_BSP_REFERENCES, 8)
        count, address = reader.unpack("<II", block)
        references = [reader.unpack("<III", reader.offset(address + index * STRUCTURE_BSP_REFERENCE_SIZE, 12))
                      for index in range(count)]
    except MapError:
        raise
    except ValueError as error:
        raise MapError(str(error)) from error
    data, results = memoryview(reader.data), []
    for index, (offset, size, base) in enumerate(references):
        if offset + size > len(data):
            raise MapError(f"BSP {index} runs past the end of the file")
        memory = Memory(data[offset:offset + size], base)
        structure_bsp, signature = memory.unpack("<I16x4s", base)
        if signature != b"psbs":
            raise MapError(f"BSP {index} has no structure BSP header")
        results.append(count_open_edges(memory, structure_bsp, f"{Path(path).stem}[{index}]"))
    return results


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description="Count the open collision edges of maps' structure BSPs.")
    parser.add_argument("maps", nargs="+", type=Path, metavar="MAP.map")
    maps = parser.parse_args(arguments).maps
    failed, results, read = False, [], 0
    print(f"{'bsp':<20}{'surfaces':>9}{'edges':>9}{'open':>7}{'reachable':>10}{'walkable':>9}  before")
    for path in maps:
        try:
            counted = count_map(path)
        except (MapError, OSError, struct.error) as error:
            print(f"{path}: {error}", file=sys.stderr)
            failed = True
            continue
        read += 1
        results += counted
        for row in counted:
            print(f"{row.name:<20}{row.surfaces:>9}{row.edges:>9}{row.open:>7}{row.reachable:>10}{row.walkable:>9}"
                  f"  {row.byte_before:#04x}{' (would differ)' if row.old_answer_differs else ''}")
    print(f"{read} maps, {len(results)} BSPs: {sum(row.edges for row in results)} edges, "
          f"{sum(row.open for row in results)} open, {sum(row.reachable for row in results)} reachable, "
          f"{sum(row.walkable for row in results)} in a walkable surface's ring")
    return 2 if failed else int(any(row.reachable for row in results))


if __name__ == "__main__":
    sys.exit(main())
