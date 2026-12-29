"""Tests for loading Custom Edition caches, and refusing those that need
OpenSauce (port/linux/game/cache_file_formats.c).

The tests build complete but tiny Custom Edition caches and resource maps in
memory, so no game data is needed or stored, and run the report tool
port/tools/cache_file_report.c on them. The tool is compiled with clang,
warnings as errors and undefined behaviour trapping, so a crash or an
undefined operation on malformed input fails the test that caused it. The
module is also compiled as the game compiles it (gnu89).

When real maps are present (HALO_CUSTOM_EDITION_MAPS, or the gitignored
assets/custom_edition), test_real_maps_* also check the results recorded in
docs/custom_edition_caches.md.
"""
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "port/linux/game/cache_file_formats.c"
TOOL = ROOT / "port/tools/cache_file_report.c"

BASE = 0x40440000
# a handle of the map a resource map was built with, which names nothing here
STALE_HANDLE = 0xE1AB0037
TAG_CACHE_BYTES = 0x01700000
HEADER_BYTES = 0x800
NONE = 0xFFFFFFFF

STRICT_FLAGS = ["-Wall", "-Wextra", "-Wpedantic", "-Werror"]   # (the Windows build's own command)
UB_TRAP_FLAGS = ["-fsanitize=undefined", "-fsanitize-trap=undefined"]


def code(text):
    """A four-character code as the files store it (MSVC multi-character value, little-endian)."""
    return struct.unpack(">I", text.encode("latin-1"))[0]


# ---------- the report tool


def find_clang():
    for candidate in (shutil.which("clang"), r"C:\Program Files\LLVM\bin\clang.exe"):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def target_flag_sets():
    if sys.platform == "win32":
        return [["--target=i686-pc-windows-msvc", "-fuse-ld=lld", "-D_CRT_SECURE_NO_WARNINGS"]]
    # the game is 32-bit; the module is written for any width
    return [["-m32"], []]


def compile_with(clang, target, std, output, sources, link, relaxed=(), options=()):
    """Builds `sources` for one target flag set; returns the compiler's output when it fails, else None. On Windows it
    runs its own command: clang from the LLVM install folder (find_clang), which cc.build does not search, and an
    MSVC link without libm for build's -lm; no workflow runs that branch."""
    if sys.platform == "win32":
        command = [clang, *target, f"-std={std}", *STRICT_FLAGS, *[f"-Wno-{name}" for name in relaxed], *options,
                   f"-I{MODULE.parent}", *map(str, sources), *([] if link else ["-c"]), "-o", str(output)]
        result = subprocess.run(command, capture_output=True, text=True)
        return None if result.returncode == 0 else result.stdout + result.stderr
    try:
        cc.build(sources, output=output, std=std, includes=[MODULE.parent], extra_warnings=True, warnings=["pedantic"],
                 relaxed=relaxed, bits=32 if target else 64, options=options, product="program" if link else "object")
    except cc.BuildError as error:
        return str(error)
    return None


@pytest.fixture(scope="session")
def report_tool(tmp_path_factory):
    clang = find_clang() if sys.platform == "win32" else cc.available() or None
    if clang is None:
        pytest.skip("clang is needed to build the report tool")
    folder = tmp_path_factory.mktemp("cache-file-report")
    output = folder / ("cache_file_report.exe" if sys.platform == "win32" else "cache_file_report")
    errors = []
    for target in target_flag_sets():
        error = compile_with(clang, target, "c99", output, [MODULE, TOOL], True, options=[*UB_TRAP_FLAGS, "-O1", "-g"])
        if error is None:
            return output
        errors.append(error)
    # a compile error is a failure, not a missing tool: report it
    pytest.fail("could not build the report tool:\n" + "\n".join(errors))


def test_module_compiles_as_game_code_without_warnings(tmp_path):
    """The game compiles port/linux/game with -std=gnu89 -w; check the
    warnings it hides."""
    clang = find_clang() if sys.platform == "win32" else cc.available() or None
    if clang is None:
        pytest.skip("clang is needed")
    for target in target_flag_sets():
        error = compile_with(clang, target, "gnu89", tmp_path / "cache_file_formats.o", [MODULE], False,
                             relaxed=["long-long"])
        if error is None:
            return
    pytest.fail(error)


def run_report(tool, *arguments):
    # (no map takes seconds: one still loading at the limit is a walk without end)
    result = subprocess.run([str(tool), *map(str, arguments)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    # 0: everything loaded, 1: something did not; anything else is a crash
    # or an undefined-behaviour trap
    assert result.returncode in (0, 1), (result.returncode, result.stdout, result.stderr)
    blocks = []
    for chunk in result.stdout.split("\n\n"):
        fields = {}
        for line in chunk.splitlines():
            key, _, value = line.partition(": ")
            fields[key] = value
        if fields.get("file"):
            blocks.append(fields)
    return result.returncode, blocks


def report_one(tool, path, *options):
    returncode, blocks = run_report(tool, *options, path)
    assert len(blocks) == 1
    return returncode, blocks[0]


# ---------- synthetic files


class Blob:
    """Bytes that will sit at `base`, addressed by that base."""

    def __init__(self, base=0):
        self.base = base
        self.bytes = bytearray()

    def reserve(self, size, align=4):
        while len(self.bytes) % align:
            self.bytes.append(0)
        address = self.base + len(self.bytes)
        self.bytes.extend(bytes(size))
        return address

    def add(self, data, align=4):
        address = self.reserve(len(data), align)
        self.put(address, data)
        return address

    def put(self, address, data):
        offset = address - self.base
        self.bytes[offset:offset + len(data)] = data

    def u16(self, address, value):
        struct.pack_into("<H", self.bytes, address - self.base, value & 0xFFFF)

    def u32(self, address, value):
        struct.pack_into("<I", self.bytes, address - self.base, value & 0xFFFFFFFF)

    def block(self, address, count, element_address):
        self.u32(address, count)
        self.u32(address + 4, element_address)
        self.u32(address + 8, 0)

    def data(self, address, size, flags=0, file_offset=0, data_address=0):
        for index, value in enumerate((size, flags, file_offset, data_address, 0)):
            self.u32(address + index * 4, value)


def resource_map_file(map_type, items):
    """A resource map: header, item data, names, index (OpenSauce s_data_file_header)."""
    data = bytearray(16)
    placed = []
    for name, payload in items:
        while len(data) % 4:
            data.append(0)
        placed.append((name, len(data), len(payload)))
        data.extend(payload)
    names_offset = len(data)
    name_offsets = []
    for name, _, _ in placed:
        name_offsets.append(len(data) - names_offset)
        data.extend(name.encode("latin-1") + b"\0")
    index_offset = len(data)
    for (name, offset, size), name_offset in zip(placed, name_offsets):
        data.extend(struct.pack("<iii", name_offset, size, offset))
    struct.pack_into("<iiii", data, 0, map_type, names_offset, index_offset, len(items))
    return data, {name: offset for name, offset, _ in placed}


def bitmap_item(pixels_offset, pixels_size):
    """A bitmap tag as bitmaps.map holds it: addresses count from the item."""
    item = Blob()
    group = item.reserve(0x6C)
    item.data(group + 0x1C, 0x40)  # a compressed color plate the cache build left out
    sequence = item.reserve(0x40)
    sprite = item.reserve(0x20)
    bitmap = item.reserve(0x30)
    item.block(group + 0x54, 1, sequence)
    item.block(sequence + 0x34, 1, sprite)
    item.block(group + 0x60, 1, bitmap)
    item.u32(bitmap, code("bitm"))
    item.u16(bitmap + 0x0E, 1 << 8)  # the pixels are in bitmaps.map
    item.u32(bitmap + 0x18, pixels_offset)
    item.u32(bitmap + 0x1C, pixels_size)
    item.u32(bitmap + 0x20, STALE_HANDLE)  # the tag in the map bitmaps.map was built with
    item.u32(bitmap + 0x24, NONE)
    return bytes(item.bytes)


SOUND_ENTRY_FIELDS = {"sample_rate": 1, "encoding": 1, "longest_permutation_length": 1234}


def sound_item(samples_offset, samples_size, pitch_ranges=1, compression=1):
    """A sound as sounds.map holds it: the header again, then pitch ranges and
    permutations whose addresses count from the first pitch range. The
    entry's header has the fields the map's copy leaves zero, and the
    permutations the runtime fields of the map sounds.map was built with."""
    header = bytearray(0xA4)
    struct.pack_into("<H", header, 0x06, SOUND_ENTRY_FIELDS["sample_rate"])
    struct.pack_into("<hh", header, 0x6C, SOUND_ENTRY_FIELDS["encoding"], compression)
    struct.pack_into("<i", header, 0x84, SOUND_ENTRY_FIELDS["longest_permutation_length"])
    struct.pack_into("<iII", header, 0x98, pitch_ranges, 0x5A1D818, 0xD39A3C)  # stale editing-kit pointers
    body = Blob()
    ranges = [body.reserve(0x48) for _ in range(pitch_ranges)]
    for pitch_range in ranges:
        permutation = body.reserve(0x7C)
        mouth = body.add(b"MOUTHDAT")
        body.block(pitch_range + 0x3C, 1, permutation)
        body.u16(permutation + 0x28, compression)
        body.u32(permutation + 0x2C, 0x0BADF00D)
        body.u32(permutation + 0x30, 0x0BADF00D)
        body.u32(permutation + 0x34, STALE_HANDLE)
        body.u32(permutation + 0x3C, STALE_HANDLE)
        body.data(permutation + 0x40, samples_size, flags=1, file_offset=samples_offset)
        body.data(permutation + 0x54, 8, data_address=mouth)
    return bytes(header + body.bytes)


def string_list_item(strings=("hello", "world!")):
    item = Blob()
    group = item.reserve(0x0C)
    references = item.reserve(len(strings) * 20)
    item.block(group, len(strings), references)
    for index, text in enumerate(strings):
        encoded = text.encode("utf-16-le") + b"\0\0"
        item.data(references + index * 20, len(encoded), data_address=item.add(encoded))
    return bytes(item.bytes)


def font_item(style_reference=NONE):
    item = Blob()
    font = item.reserve(0x9C)
    table = item.reserve(12)
    entries = item.reserve(3 * 2)
    characters = item.reserve(2 * 20)
    pixels = item.add(bytes(range(8)))
    item.block(font + 0x30, 1, table)
    item.block(table, 3, entries)
    item.block(font + 0x7C, 2, characters)
    item.data(font + 0x88, 8, data_address=pixels)
    for reference in range(4):
        item.u32(font + 0x3C + reference * 16, code("font"))
        item.u32(font + 0x3C + reference * 16 + 12, style_reference)
    return bytes(item.bytes)


def hud_message_text_item():
    item = Blob()
    group = item.reserve(0x80)
    text = item.add("text".encode("utf-16-le"))
    elements = item.reserve(2 * 2)
    messages = item.reserve(0x40)
    item.data(group, 8, data_address=text)
    item.block(group + 0x14, 2, elements)
    item.block(group + 0x20, 1, messages)
    return bytes(item.bytes)


GBXMODEL_PART = {"vertex_count": 3, "vertex_offset": 0, "strip_triangle_count": 1, "strip_offset": 0,
                 "triangle_type": 1, "vertex_type": 4, "local_node_count": 0}


def add_gbxmodel(blob, part_options):
    """A gbxmodel of one node and one geometry of one part, whose geometry
    lies in the synthetic model data (vertices below 0x200, strips after)."""
    options = dict(GBXMODEL_PART, **part_options)
    model = blob.reserve(0xE8)
    node = blob.reserve(0x9C)
    geometry = blob.reserve(0x30)
    part = blob.reserve(0x84)
    shader = blob.reserve(0x20)
    blob.block(model + 0xB8, 1, node)
    blob.block(model + 0xD0, 1, geometry)
    blob.block(model + 0xDC, 1, shader)
    blob.block(geometry + 0x24, 1, part)
    blob.u16(part + 0x44, options["triangle_type"])
    blob.u32(part + 0x48, options["strip_triangle_count"])
    blob.u32(part + 0x4C, options["strip_offset"])
    blob.u16(part + 0x54, options["vertex_type"])
    blob.u32(part + 0x58, options["vertex_count"])
    blob.u32(part + 0x64, options["vertex_offset"])
    blob.bytes[part - blob.base + 0x6B] = options["local_node_count"]
    return model


# the type Custom Edition gives each shader group, and the one this build does
SHADER_TYPES = {"senv": (3, 3), "soso": (4, 4), "sotr": (5, 5), "schi": (6, 6), "scex": (7, 6),
                "swat": (8, 7), "sgla": (9, 8), "smet": (10, 9), "spla": (11, 10)}


def add_shader(blob, group, options):
    """A shader of `group` with the type Custom Edition gives it; a chicago
    extended shader with four-stage and two-stage maps and extra flags."""
    size = {"scex": 0x78, "schi": 0x6C}.get(group, 0x28)
    shader = blob.reserve(size)
    blob.u16(shader + 0x24, options.get("type", SHADER_TYPES[group][0]))
    if group == "scex":
        four_stage = options.get("four_stage", 2)
        two_stage = options.get("two_stage", 1)
        blob.block(shader + 0x54, four_stage, blob.reserve(0xDC * four_stage) if four_stage else 0)
        blob.block(shader + 0x60, two_stage, blob.reserve(0xDC * two_stage) if two_stage else 0)
        blob.u32(shader + 0x6C, options.get("extra_flags", 0x5))
    return shader


def add_hud_placement(blob, placement, scale, flags):
    struct.pack_into("<ff", blob.bytes, placement + 4 - blob.base, *scale)
    blob.u16(placement + 0x0C, flags)


def add_weapon_hud(blob, placements, bitmap_index=None):
    """A weapon HUD interface with a static element for each of the first two
    placements and a crosshair of one item for the third, each (scale, flags);
    the first static and the crosshair draw the bitmap of tag bitmap_index."""
    hud = blob.reserve(0x17C)
    statics = blob.reserve(2 * 0xB4)
    crosshairs = blob.reserve(0x68)
    items = blob.reserve(0x6C)
    blob.block(hud + 0x60, 2, statics)
    blob.block(hud + 0x84, 1, crosshairs)
    blob.block(crosshairs + 0x34, 1, items)
    add_hud_placement(blob, statics + 0x24, *placements[0])
    add_hud_placement(blob, statics + 0xB4 + 0x24, *placements[1])
    add_hud_placement(blob, items, *placements[2])
    if bitmap_index is not None:
        blob.u32(statics + 0x48 + 0x0C, bitmap_index)
        blob.u32(crosshairs + 0x24 + 0x0C, bitmap_index)
    return hud


def add_animation_graph(blob, overlay_animation_index):
    """An animation graph of one animation and one object overlay."""
    graph = blob.reserve(0x80)
    overlay = blob.reserve(0x14)
    animation = blob.reserve(0xB4)
    blob.block(graph + 0x00, 1, overlay)
    blob.block(graph + 0x74, 1, animation)
    blob.u16(overlay, overlay_animation_index)
    return graph


BSP_MATERIAL = {"vertex_count": 3, "lightmap_vertex_count": 3, "bitmap_index": 0, "vertex_type": 0,
                "vertices_size": None, "vertices_offset": 0x3C0, "normal": (0.0, 0.0, 1.0)}
BSP_MATERIAL_OFFSET = 0x2C0


def structure_bsp_bytes(size, address, material=None):
    """A structure BSP: its header, and a structure with one lightmap of one
    material when `material` gives that material's options."""
    bsp = bytearray(size)
    struct.pack_into("<IiIiII", bsp, 0, address + 0x18, 0, 0, 0, 0, code("sbsp"))
    if material is not None:
        options = dict(BSP_MATERIAL, **material)
        structure, lightmap, element = 0x18, 0x2A0, BSP_MATERIAL_OFFSET
        vertex_count, lightmap_vertex_count = options["vertex_count"], options["lightmap_vertex_count"]
        vertices_size = options["vertices_size"]
        if vertices_size is None:
            vertices_size = vertex_count * 56 + lightmap_vertex_count * 20
        struct.pack_into("<iII", bsp, structure + 0x104, 1, address + lightmap, 0)
        struct.pack_into("<h", bsp, lightmap, options["bitmap_index"])
        struct.pack_into("<iII", bsp, lightmap + 0x14, 1, address + element, 0)
        struct.pack_into("<h", bsp, element + 0xB0, options["vertex_type"])
        struct.pack_into("<i", bsp, element + 0xB4, vertex_count)
        struct.pack_into("<i", bsp, element + 0xC8, lightmap_vertex_count)
        struct.pack_into("<iIIII", bsp, element + 0xD8, vertices_size, 0, 0, address + options["vertices_offset"], 0)
        if options["vertices_offset"] + vertices_size > size:
            return bsp  # the vertices say they lie beyond the BSP
        for vertex_index in range(vertex_count):
            vertex = options["vertices_offset"] + vertex_index * 56
            struct.pack_into("<9f", bsp, vertex + 12, *options["normal"], 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        for vertex_index in range(lightmap_vertex_count):
            vertex = options["vertices_offset"] + vertex_count * 56 + vertex_index * 20
            struct.pack_into("<3f", bsp, vertex, 0.0, 0.0, 1.0)
    return bsp


class Map:
    """A complete, minimal Custom Edition cache and its resource maps.

    Every option changes one thing from the valid default, and `where`
    records the file offsets of the fields tests corrupt afterwards."""

    def __init__(self, opensauce_flags=None, trailing=b"",
                 extra_tags=(), bsp_gap=None, bitmap_pixels_size=16, sound_samples_size=32,
                 font_style_reference=NONE, pitch_ranges=1, bsp_sizes=(0x1000,), sound_compression=1,
                 model=None, bsp_material=None, shaders=(), animation_overlay=None,
                 weapon_hud=None, hud_bitmap_flags=None, in_map_bitmap=None, strings_name="test\\strings",
                 strings=("hello", "world!"), name=b"test", tags_checksum=0, add_blocks=None):
        self.bsp_sizes = bsp_sizes
        # the header's name and the tag data's checksum, by which Chimera's
        # map list knows a map
        self.name = name
        self.tags_checksum = tags_checksum
        self.sound_compression = sound_compression
        # opt-in tags and content, so the defaults above keep their counts
        self.model = model
        self.bsp_material = bsp_material
        self.shaders = shaders
        self.animation_overlay = animation_overlay
        self.weapon_hud = weapon_hud
        self.hud_bitmap_flags = hud_bitmap_flags
        # (width, height, type, format, flags) of the bitmap kept in the map
        self.in_map_bitmap = in_map_bitmap
        self.strings_name = strings_name
        self.strings = strings
        # called with the tag data's Blob and the addresses of its tags by name, to give a tag further blocks
        self.add_blocks = add_blocks
        self.addresses = {}
        # OpenSauce's header (its signature, version 1 and these flags) where a
        # Custom Edition cache has padding, when not None
        self.opensauce_flags = opensauce_flags
        self.trailing = trailing
        self.extra_tags = extra_tags
        self.bsp_gap = bsp_gap
        self.bitmap_pixels_size = bitmap_pixels_size
        self.sound_samples_size = sound_samples_size
        self.font_style_reference = font_style_reference
        self.pitch_ranges = pitch_ranges
        self.where = {}

    def resource_maps(self):
        # each map's first item sits right after its 16-byte header
        pixels_offset = 16
        bitmaps, _ = resource_map_file(1, [
            ("test\\external bitmap__pixels", bytes(range(16))),
            ("test\\external bitmap", bitmap_item(pixels_offset, self.bitmap_pixels_size)),
        ])
        samples_offset = 16
        sounds, _ = resource_map_file(2, [
            ("test\\sound__permutations", bytes(32)),
            ("test\\sound", sound_item(samples_offset, self.sound_samples_size, self.pitch_ranges,
                                       self.sound_compression)),
        ])
        loc, _ = resource_map_file(3, [
            (self.strings_name, string_list_item(self.strings)),
            ("test\\font", font_item(self.font_style_reference)),
            ("test\\hud messages", hud_message_text_item()),
        ])
        return {"bitmaps": bitmaps, "sounds": sounds, "loc": loc}

    def build(self):
        tags = [
            ("scnr", "test\\scenario", False),
            ("sbsp", "test\\bsp", False),
            ("bitm", "test\\in map bitmap", False),
            ("bitm", "test\\external bitmap", True),
            ("snd!", "test\\sound", True),
            ("ustr", self.strings_name, True),
            ("font", "test\\font", True),
            ("hmt ", "test\\hud messages", True),
            ("weap", "test\\weapon", False),
        ] + list(self.extra_tags)
        if self.model is not None:
            tags.append(("mod2", "test\\model", False))
        tags += [(group, f"test\\shader {index}", False) for index, (group, _) in enumerate(self.shaders)]
        if self.animation_overlay is not None:
            tags.append(("antr", "test\\animations", False))
        if self.weapon_hud is not None:
            tags.append(("wphi", "test\\weapon hud", False))
        # further structure BSPs go last, so the indices above never move
        bsp_tag_indices = [1] + [len(tags) + extra for extra in range(len(self.bsp_sizes) - 1)]
        tags += [("sbsp", f"test\\bsp {extra + 2}", False) for extra in range(len(self.bsp_sizes) - 1)]
        resource_indices = {"test\\external bitmap": 1, self.strings_name: 0, "test\\font": 1,
                            "test\\hud messages": 2}
        salt = 0xE174

        # the file before the tag data: header, structure BSPs one after
        # another, model data, pixels
        model_data = bytes(range(256)) * 4
        in_map_pixels = bytes(range(32))
        bsp_offset = HEADER_BYTES
        model_offset = bsp_offset + sum(self.bsp_sizes)
        pixels_offset = model_offset + len(model_data)
        tag_data_offset = pixels_offset + len(in_map_pixels)
        if self.bsp_gap is None:
            bsp_addresses = [BASE + TAG_CACHE_BYTES - size for size in self.bsp_sizes]
        else:
            bsp_addresses = [BASE + self.bsp_gap for _ in self.bsp_sizes]

        tag_data = Blob(BASE)
        index = tag_data.reserve(0x28)
        instances = tag_data.reserve(len(tags) * 0x20)
        tag_data.u32(index + 0x00, instances)
        tag_data.u32(index + 0x04, salt << 16)
        tag_data.u32(index + 0x08, self.tags_checksum)
        tag_data.u32(index + 0x0C, len(tags))
        tag_data.u32(index + 0x10, 3)
        tag_data.u32(index + 0x14, model_offset)
        tag_data.u32(index + 0x18, 3)
        tag_data.u32(index + 0x1C, 0x200)
        tag_data.u32(index + 0x20, len(model_data))
        tag_data.u32(index + 0x24, code("tags"))
        for tag_index, (group, name, external) in enumerate(tags):
            instance = instances + tag_index * 0x20
            tag_data.u32(instance, code(group))
            tag_data.u32(instance + 0x04, NONE)
            tag_data.u32(instance + 0x08, NONE)
            tag_data.u32(instance + 0x0C, ((salt + tag_index) << 16) | tag_index)
            tag_data.u32(instance + 0x10, tag_data.add(name.encode("latin-1") + b"\0", align=1))
            tag_data.u32(instance + 0x18, 1 if external else 0)
            if external and group != "snd!":
                tag_data.u32(instance + 0x14, resource_indices[name])
        address_of = {}
        # the scenario and its structure BSP references
        scenario = tag_data.reserve(0x5B0)
        reference = tag_data.reserve(0x20 * len(self.bsp_sizes))
        tag_data.block(scenario + 0x5A4, len(self.bsp_sizes), reference)
        file_offset = bsp_offset
        for bsp_index, size in enumerate(self.bsp_sizes):
            element = reference + bsp_index * 0x20
            tag_index = bsp_tag_indices[bsp_index]
            tag_data.u32(element + 0x00, file_offset)
            tag_data.u32(element + 0x04, size)
            tag_data.u32(element + 0x08, bsp_addresses[bsp_index])
            tag_data.u32(element + 0x10, code("sbsp"))
            tag_data.u32(element + 0x1C, ((salt + tag_index) << 16) | tag_index)
            file_offset += size
        address_of["test\\scenario"] = scenario
        # a bitmap kept in the map, its pixels in the map too
        group = tag_data.reserve(0x6C)
        bitmap = tag_data.reserve(0x30)
        tag_data.block(group + 0x60, 1, bitmap)
        tag_data.u32(bitmap + 0x18, pixels_offset)
        tag_data.u32(bitmap + 0x1C, len(in_map_pixels))
        if self.in_map_bitmap is not None:
            width, height, kind, bitmap_format, flags = self.in_map_bitmap
            tag_data.u16(bitmap + 0x04, width)
            tag_data.u16(bitmap + 0x06, height)
            tag_data.u16(bitmap + 0x0A, kind)
            tag_data.u16(bitmap + 0x0C, bitmap_format)
            tag_data.u16(bitmap + 0x0E, flags)
        address_of["in map bitmap data"] = bitmap
        address_of["test\\in map bitmap"] = group
        # the header the map keeps of a sound held by sounds.map
        sound = tag_data.reserve(0xA4)
        tag_data.u32(sound + 0x98, self.pitch_ranges)
        address_of["test\\sound"] = sound
        address_of["test\\weapon"] = tag_data.add(bytes(0x100))
        for group_name, name, external in self.extra_tags:
            address_of[name] = tag_data.add(bytes(0x40))
        if self.model is not None:
            address_of["test\\model"] = add_gbxmodel(tag_data, self.model)
        for index, (group, options) in enumerate(self.shaders):
            address_of[f"test\\shader {index}"] = add_shader(tag_data, group, options)
        if self.animation_overlay is not None:
            address_of["test\\animations"] = add_animation_graph(tag_data, self.animation_overlay)
        if self.weapon_hud is not None:
            hud_bitmap_index = None
            if self.hud_bitmap_flags is not None:
                tag_data.u16(address_of["test\\in map bitmap"] + 6, self.hud_bitmap_flags)
                hud_bitmap_index = [name for _, name, _ in tags].index("test\\in map bitmap")
            address_of["test\\weapon hud"] = add_weapon_hud(tag_data, self.weapon_hud, hud_bitmap_index)
        if self.add_blocks is not None:
            self.add_blocks(tag_data, address_of)
        for tag_index, (group_name, name, external) in enumerate(tags):
            if name in address_of:
                tag_data.u32(instances + tag_index * 0x20 + 0x14, address_of[name])

        # the file
        data = bytearray(HEADER_BYTES)
        for bsp_index, (size, address) in enumerate(zip(self.bsp_sizes, bsp_addresses)):
            data += structure_bsp_bytes(size, address, self.bsp_material if bsp_index == 0 else None)
        data += model_data + in_map_pixels + tag_data.bytes
        file_length = len(data)
        data += self.trailing
        header = data
        struct.pack_into("<IiIIII", header, 0, code("head"), 609, file_length, 0,
                         tag_data_offset, len(tag_data.bytes))
        header[0x20:0x20 + len(self.name) + 1] = self.name + b"\0"
        header[0x40:0x40 + 14] = b"01.00.00.0609\0"
        struct.pack_into("<h", header, 0x60, 1)
        struct.pack_into("<I", header, 0x7FC, code("foot"))
        if self.opensauce_flags is not None:
            struct.pack_into("<IhH", header, 0x70, code("yelo"), 1, self.opensauce_flags)
        checksum = zlib.crc32(bytes(data[bsp_offset:bsp_offset + sum(self.bsp_sizes)]))
        checksum = zlib.crc32(model_data, checksum)
        checksum = zlib.crc32(bytes(tag_data.bytes), checksum)
        struct.pack_into("<I", header, 0x64, ~checksum & 0xFFFFFFFF)

        self.where = {
            "tag_data": tag_data_offset,
            "index": tag_data_offset,
            "instances": tag_data_offset + (instances - BASE),
            "scenario": tag_data_offset + (scenario - BASE),
            "reference": tag_data_offset + (reference - BASE),
            "bsp": bsp_offset,
            "in_map_bitmap": tag_data_offset + (bitmap - BASE),
            "sound_header": tag_data_offset + (sound - BASE),
            "tag_count": len(tags),
            "bsp_material": bsp_offset + BSP_MATERIAL_OFFSET,
        }
        if self.model is not None:
            self.where["model"] = tag_data_offset + (address_of["test\\model"] - BASE)
        self.addresses = dict(address_of, instances=instances)
        self.tag_indices = {name: index for index, (_, name, _) in enumerate(tags)}
        self.salt = salt
        return bytes(data)

    def write(self, folder, name="test.map", resource_maps=True):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(self.build())
        if resource_maps:
            for type_name, data in self.resource_maps().items():
                (folder / f"{type_name}.map").write_bytes(data)
        return path


def patched(path, offset, fmt, value):
    data = bytearray(path.read_bytes())
    struct.pack_into(fmt, data, offset, value)
    path.write_bytes(data)
    return path


# ---------- supported formats


def test_minimal_custom_edition_cache_loads_with_every_resource(report_tool, tmp_path):
    path = Map().write(tmp_path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["format"] == "Custom Edition cache"
    assert report["version"] == "609" and report["build"] == "01.00.00.0609" and report["name"] == "test"
    assert report["load"] == "ok"
    assert report["tag_cache_bytes"] == hex(TAG_CACHE_BYTES)
    assert report["tags"] == "9" and report["scenario_tag"] == "0"
    assert report["resource_tags"] == "bitmaps 1, sounds 1, loc 3"
    # the in-map bitmap and the resource bitmap; one permutation's samples
    assert report["bitmap_data_ranges_checked"] == "2"
    assert report["sound_sample_ranges_checked"] == "1"
    assert report["computed_checksum"] == report["checksum"]
    assert report["warnings"] == "none"
    assert report["structure_bsps"] == "1"
    assert report["lowest_structure_bsp_address"] == hex(BASE + TAG_CACHE_BYTES - 0x1000)
    assert report["milestone.recognize"] == "yes"
    assert report["milestone.load"] == "yes"
    # the tool loads and converts what it can from the bytes alone; running
    # takes the game (docs/custom_edition_caches.md)
    assert report["milestone.run"].startswith("not observed by this tool")
    assert report["convert"] == "ok"


def test_the_resource_maps_a_map_needs_come_from_its_tag_index(report_tool, tmp_path):
    """the tags whose index entry says a resource map holds them (word 0x18):
    a bitmap bitmaps.map, a sound sounds.map, strings, a font and HUD text
    loc.map (map sharing sends those with the map)"""
    _, report = report_one(report_tool, Map().write(tmp_path))
    assert report["resource_maps_needed"] == "bitmaps, sounds, loc"


def test_a_map_whose_tags_are_its_own_needs_none_of_their_resource_maps(report_tool, tmp_path):
    """the external bitmap and sound marked as held in the map: only
    loc.map is needed (the load then fails, as their addresses are not the
    map's; the scan reads the index alone)"""
    path = Map().write(tmp_path)
    _, report = report_one(report_tool, path)
    data = bytearray(path.read_bytes())
    tag_data_offset = int(report["tag_data"].split("+")[0], 16)
    index_instances = struct.unpack_from("<I", data, tag_data_offset)[0]
    instances = tag_data_offset + index_instances - BASE
    for index in range(struct.unpack_from("<i", data, tag_data_offset + 0x0C)[0]):
        entry = instances + index * 0x20
        if struct.unpack_from("<I", data, entry)[0] in (code("bitm"), code("snd!")):
            struct.pack_into("<I", data, entry + 0x18, 0)
    path.write_bytes(data)
    _, report = report_one(report_tool, path)
    assert report["resource_maps_needed"] == "loc"


def test_relocation_counts_every_resource_pointer(report_tool, tmp_path):
    """bitmap: sequences, sprites, bitmaps (3); sound: pitch ranges,
    permutations, mouth data (3); strings: block + 2 strings (3); font:
    tables, table entries, characters, pixels (4); HUD text: text, 2 blocks (3)"""
    _, report = report_one(report_tool, Map().write(tmp_path))
    assert report["relocated_pointers"] == "16"


def test_several_pitch_ranges_are_relocated(report_tool, tmp_path):
    _, report = report_one(report_tool, Map(pitch_ranges=3).write(tmp_path))
    assert report["load"] == "ok"
    assert report["sound_sample_ranges_checked"] == "3"


def test_a_protected_scenario_is_given_the_scenario_group(report_tool, tmp_path):
    """Map protection renames the scenario tag's group (to 'prot', say). Halo PC
    used the tag the header names regardless, so the loader gives it the
    scenario's group and loads the map."""
    cache = Map()
    path = cache.write(tmp_path)
    instance_case(0, 0x00, "<I", code("prot"))(cache, path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["load"] == "ok"
    assert report["scenario_regrouped"] == "1"


def test_a_structure_bsp_instance_with_its_load_address_loads(report_tool, tmp_path):
    """Invader writes the address a structure BSP loads at in its tag
    instance (cursed-damnation); it has none until it is loaded."""
    cache = Map()
    path = instance_case(1, 0x14, "<I", BASE + 0x1500000)(cache, cache.write(tmp_path))
    returncode, report = report_one(report_tool, path)
    assert returncode == 0 and report["load"] == "ok"


def test_several_structure_bsps_share_the_top_of_the_tag_cache(report_tool, tmp_path):
    """Each BSP is loaded alone at the top of the tag cache; the largest sets
    how much room is left for the tags, and the checksum covers them all,
    packed one after another (none of the sample maps has more than one)."""
    returncode, report = report_one(report_tool, Map(bsp_sizes=(0x1000, 0x3000, 0x2000)).write(tmp_path))
    assert returncode == 0
    assert report["structure_bsps"] == "3"
    assert report["largest_structure_bsp_bytes"] == "0x3000"
    assert report["lowest_structure_bsp_address"] == hex(BASE + TAG_CACHE_BYTES - 0x3000)
    assert report["computed_checksum"] == report["checksum"]
    assert report["warnings"] == "none"


def test_resource_maps_are_recognized_by_type(report_tool, tmp_path):
    Map().write(tmp_path)
    returncode, blocks = run_report(report_tool, tmp_path / "bitmaps.map", tmp_path / "sounds.map",
                                    tmp_path / "loc.map")
    assert returncode == 0
    assert [(b["format"], b["resource_map_type"], b["resource_map"]) for b in blocks] == [
        ("Custom Edition resource map", "bitmaps", "ok"),
        ("Custom Edition resource map", "sounds", "ok"),
        ("Custom Edition resource map", "loc", "ok"),
    ]
    assert [b["resource_items"] for b in blocks] == ["2", "2", "3"]


def test_trailing_data_is_reported_not_rejected(report_tool, tmp_path):
    path = Map(trailing=b"\xAA" * 100).write(tmp_path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["trailing_bytes"] == "0x64"
    assert report["warnings"] == "trailing data"


def test_checksum_mismatch_is_reported_not_rejected(report_tool, tmp_path):
    path = patched(Map().write(tmp_path), 0x64, "<I", 0x12345678)
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["load"] == "ok"
    assert report["warnings"] == "checksum mismatch"


OPENSAUCE_REFUSED = ("an OpenSauce map that needs OpenSauce (its header asks for memory upgrades, mod data files or "
                     "the like), which this build does not run")


@pytest.mark.parametrize("flags", [1, 2, 4, 1 << 15])
def test_caches_that_need_opensauce_are_refused(report_tool, tmp_path, flags):
    """A cache whose OpenSauce header asks for anything of OpenSauce's
    (memory upgrades, mod data files, any flag) is refused as it is
    identified."""
    path = Map(opensauce_flags=flags).write(tmp_path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report["identify"] == OPENSAUCE_REFUSED
    assert "load" not in report


def test_caches_that_only_carry_opensauce_data_load(report_tool, tmp_path):
    """A cache with OpenSauce's header asking for nothing, and its
    project_yellow and project_yellow_globals tags, runs as stock Custom
    Edition runs it: neither is read (SPV3's backwards-compatible a50.map)."""
    path = Map(opensauce_flags=0, extra_tags=[("yelo", "test\\project yellow", False),
                                              ("gelo", "test\\project yellow globals", False)]).write(tmp_path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["identify"] == "ok" and report["load"] == "ok"


def test_resource_maps_are_found_in_the_maps_directory_option(report_tool, tmp_path):
    Map().write(tmp_path / "maps")
    moved = tmp_path / "elsewhere" / "test.map"
    moved.parent.mkdir()
    (tmp_path / "maps" / "test.map").rename(moved)
    returncode, report = report_one(report_tool, moved, "--maps", tmp_path / "maps")
    assert returncode == 0 and report["load"] == "ok"


# ---------- geometry checked at load, and conversion for this build


def converted(report_tool, cache, folder):
    """Loads and converts `cache`, returning the report and the converted tags
    as they would sit at BASE (empty when nothing was converted)."""
    path = cache.write(folder)
    dump = folder / "converted_tags.bin"
    returncode, report = report_one(report_tool, path, "--dump-tags", dump)
    return returncode, report, dump.read_bytes() if dump.is_file() else b""


def u16_at(tags, address):
    return struct.unpack_from("<H", tags, address - BASE)[0]


def s16_at(tags, address):
    return struct.unpack_from("<h", tags, address - BASE)[0]


def u32_at(tags, address):
    return struct.unpack_from("<I", tags, address - BASE)[0]


def test_valid_geometry_loads_and_is_counted(report_tool, tmp_path):
    returncode, report, _ = converted(report_tool, Map(model={}, bsp_material={}), tmp_path)
    assert returncode == 0
    assert report["load"] == "ok" and report["convert"] == "ok"
    assert report["structure_bsp_materials_checked"] == "1"
    assert report["model_data"] == f"0x400 bytes at {hex(HEADER_BYTES + 0x1000)}, strips from 0x200"


def test_a_material_without_a_lightmap_has_no_lightmap_vertices(report_tool, tmp_path):
    material = {"bitmap_index": -1, "lightmap_vertex_count": 0}
    returncode, report, _ = converted(report_tool, Map(bsp_material=material), tmp_path)
    assert returncode == 0 and report["structure_bsp_materials_checked"] == "1"


BAD_MODEL_PART = "a model part's strip or vertices lie outside the model data or are not of the kind Custom Edition writes"
MALFORMED_MODEL_PARTS = {
    "vertices beyond the vertex data": {"vertex_offset": 0x1C0},
    "vertices unaligned": {"vertex_offset": 2},
    "no vertices": {"vertex_count": 0},
    "more vertices than strips can index": {"vertex_count": 0x10000},
    "strip beyond the index data": {"strip_offset": 0x1FE},
    "strip unaligned": {"strip_offset": 1},
    "empty strip": {"strip_triangle_count": 0},
    "huge strip": {"strip_triangle_count": 0x7FFFFFFF},
    "not a strip": {"triangle_type": 0},
    "compressed vertices": {"vertex_type": 5},
    "too many local nodes": {"local_node_count": 23},
}


@pytest.mark.parametrize("case", sorted(MALFORMED_MODEL_PARTS))
def test_malformed_model_parts_are_rejected(report_tool, tmp_path, case):
    returncode, report, _ = converted(report_tool, Map(model=MALFORMED_MODEL_PARTS[case]), tmp_path)
    assert returncode == 1
    assert report["load"] == BAD_MODEL_PART


def test_model_blocks_outside_the_tags_are_rejected(report_tool, tmp_path):
    cache = Map(model={})
    path = patched(cache.write(tmp_path), cache.where["model"] + 0xD4, "<I", BASE + 0x1000000)
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report["load"] == "a tag block or tag data field lies outside the loaded tags"


BAD_BSP_GEOMETRY = "a structure BSP's lightmaps or their materials do not have the documented layout"
MALFORMED_BSP_MATERIALS = {
    "compressed vertices": {"vertex_type": 1},
    "vertex data of the wrong size": {"vertices_size": 3 * 56},
    "lightmap vertices without a lightmap": {"bitmap_index": -1},
    "no lightmap vertices with a lightmap": {"lightmap_vertex_count": 0},
    "vertices beyond the BSP": {"vertices_offset": 0xF80},
    "vertices unaligned": {"vertices_offset": 0x3C2},
    "negative vertex count": {"vertex_count": -1, "lightmap_vertex_count": -1, "vertices_size": 0},
    "normal too long": {"normal": (0.0, 0.0, 1.5)},
    "normal not a number": {"normal": (0.0, float("nan"), 1.0)},
}


@pytest.mark.parametrize("case", sorted(MALFORMED_BSP_MATERIALS))
def test_malformed_structure_bsp_materials_are_rejected(report_tool, tmp_path, case):
    returncode, report, _ = converted(report_tool, Map(bsp_material=MALFORMED_BSP_MATERIALS[case]), tmp_path)
    assert returncode == 1
    assert report["load"] == BAD_BSP_GEOMETRY


@pytest.mark.parametrize("vertex_count, loads", [(64000, True), (64001, False)])
def test_structure_bsp_materials_hold_at_most_the_games_vertices(report_tool, tmp_path, vertex_count, loads):
    """the game's MAXIMUM_VERTICES_PER_STRUCTURE_MATERIAL, to which the
    validator cuts a material's counts (which would move its lightmap
    vertices): a material of more, all within the BSP, is refused"""
    material = {"vertex_count": vertex_count, "lightmap_vertex_count": vertex_count}
    returncode, report, _ = converted(report_tool, Map(bsp_sizes=(0x500000,), bsp_material=material), tmp_path)
    if loads:
        assert returncode == 0 and report["structure_bsp_materials_checked"] == "1"
    else:
        assert returncode == 1 and report["load"] == BAD_BSP_GEOMETRY


def test_structure_bsp_lightmaps_outside_the_bsp_are_rejected(report_tool, tmp_path):
    cache = Map(bsp_material={})
    path = patched(cache.write(tmp_path), cache.where["bsp"] + 0x18 + 0x108, "<I", BASE)
    _, report = report_one(report_tool, path)
    assert report["load"] == BAD_BSP_GEOMETRY


def test_shaders_are_renumbered_as_this_build_numbers_them(report_tool, tmp_path):
    groups = sorted(SHADER_TYPES)
    cache = Map(shaders=[(group, {}) for group in groups])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["convert"] == "ok"
    for index, group in enumerate(groups):
        shader = cache.addresses[f"test\\shader {index}"]
        assert s16_at(tags, shader + 0x24) == SHADER_TYPES[group][1], group
    assert report["shaders_renumbered"] == "5"  # scex, swat, sgla, smet, spla


def test_chicago_extended_shaders_become_chicago_shaders(report_tool, tmp_path):
    cache = Map(shaders=[("scex", {"four_stage": 2, "two_stage": 1, "extra_flags": 0x5}),
                         ("scex", {"four_stage": 0, "two_stage": 1, "extra_flags": 0x2})])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0
    assert report["chicago_extended_shaders_converted"] == "2"
    for index, (maps_count, extra_flags) in enumerate([(2, 0x5), (1, 0x2)]):
        shader = cache.addresses[f"test\\shader {index}"]
        instance = cache.addresses["instances"] + cache.tag_indices[f"test\\shader {index}"] * 0x20
        assert u32_at(tags, instance) == code("schi")
        assert u32_at(tags, instance + 0x04) == NONE  # the parent groups stay
        # the four-stage maps, or the two-stage ones when there are no others
        assert u32_at(tags, shader + 0x54) == maps_count
        assert u32_at(tags, shader + 0x60) == extra_flags
        assert tags[shader - BASE + 0x64:shader - BASE + 0x6C] == bytes(8)


def test_a_shader_with_another_groups_type_is_given_its_groups(report_tool, tmp_path):
    cache = Map(shaders=[("swat", {"type": 7})])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0
    assert report["shaders_mistyped"] == "1"
    shader = cache.addresses["test\\shader 0"]
    assert u16_at(tags, shader + 0x24) == SHADER_TYPES["swat"][1]


@pytest.mark.parametrize("bitmap, made_linear, flags", [
    ((3840, 64, 0, 11, 0x81), 1, 0x90),  # birdcage's needler plasma: linear, no longer "power of two"
    ((256, 64, 0, 11, 0x01), 0, 0x01),   # powers of two: swizzled as before
    ((96, 96, 0, 14, 0x03), 0, 0x03),    # DXT1: linear ones cannot be compressed, so it stays
    ((96, 96, 0, 17, 0x04), 0, 0x04),    # P8: nor palettized
    ((96, 96, 2, 11, 0x00), 0, 0x00),    # a cube map: only 2D bitmaps can be linear
    ((100, 50, 0, 11, 0x10), 0, 0x10),   # linear already
], ids=["npot", "power of two", "dxt1", "p8", "cube map", "linear"])
def test_bitmaps_of_sides_only_halo_pc_draws_are_made_linear(report_tool, tmp_path, bitmap, made_linear, flags):
    cache = Map(in_map_bitmap=bitmap)
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["bitmaps_made_linear"] == str(made_linear)
    assert u16_at(tags, cache.addresses["in map bitmap data"] + 0x0E) == flags


def test_bitmaps_name_their_own_tag(report_tool, tmp_path):
    cache = Map()
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["bitmaps_prepared"] == "2"
    for name in ("test\\in map bitmap", "test\\external bitmap"):
        index = cache.tag_indices[name]
        group = u32_at(tags, cache.addresses["instances"] + index * 0x20 + 0x14)
        bitmap = u32_at(tags, group + 0x64)
        assert u32_at(tags, bitmap + 0x20) == ((cache.salt + index) << 16 | index), name
        assert u32_at(tags, bitmap + 0x24) == NONE
        assert u32_at(tags, bitmap + 0x28) == 0 and u32_at(tags, bitmap + 0x2C) == 0


def sound_parts(tags, cache):
    """The sound's header, and its first permutation (after conversion)."""
    header = cache.addresses["test\\sound"]
    pitch_ranges = u32_at(tags, header + 0x9C)
    permutation = u32_at(tags, pitch_ranges + 0x40) if pitch_ranges else None
    return header, permutation


def test_sounds_take_what_the_maps_copy_lacks_from_sounds_map(report_tool, tmp_path):
    cache = Map()
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["sounds_undecodable"] == "0"
    header, permutation = sound_parts(tags, cache)
    assert u16_at(tags, header + 0x06) == SOUND_ENTRY_FIELDS["sample_rate"]
    assert s16_at(tags, header + 0x6C) == SOUND_ENTRY_FIELDS["encoding"]
    assert s16_at(tags, header + 0x6E) == 1
    assert u32_at(tags, header + 0x84) == SOUND_ENTRY_FIELDS["longest_permutation_length"]
    # its permutations name the sound itself, and have no cache block or samples
    index = cache.tag_indices["test\\sound"]
    handle = (cache.salt + index) << 16 | index
    assert [u32_at(tags, permutation + offset) for offset in (0x2C, 0x30, 0x34, 0x3C)] == [NONE, 0, handle, handle]


def test_sounds_this_build_cannot_decode_are_made_unplayable(report_tool, tmp_path):
    cache = Map(sound_compression=3)  # Ogg Vorbis
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0
    assert report["sounds_undecodable"] == "1"
    assert u32_at(tags, cache.addresses["test\\sound"] + 0x98) == 0


def test_animation_overlays_naming_missing_animations_are_disabled(report_tool, tmp_path):
    cache = Map(animation_overlay=1)  # the graph has one animation
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["animation_overlays_disabled"] == "1"
    overlay = u32_at(tags, cache.addresses["test\\animations"] + 0x04)
    assert s16_at(tags, overlay) == -1


def test_animation_overlays_naming_real_animations_are_kept(report_tool, tmp_path):
    cache = Map(animation_overlay=0)
    _, report, tags = converted(report_tool, cache, tmp_path)
    assert report["animation_overlays_disabled"] == "0"
    assert s16_at(tags, u32_at(tags, cache.addresses["test\\animations"] + 0x04)) == 0


def f32_at(tags, address):
    return struct.unpack_from("<f", tags, address - BASE)[0]


def test_hud_elements_with_the_high_resolution_scale_are_halved(report_tool, tmp_path):
    """Halo PC draws them from bitmaps at twice the Xbox's size; this build
    ignores the flag, so the scale takes it in and the flag goes. Halo PC
    reads it only on statics, meters and numbers: a crosshair's item keeps
    its scale and flag."""
    cache = Map(weapon_hud=[((1.0, 0.5), 4 | 1), ((1.0, 1.0), 1), ((2.0, 2.0), 4)])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["hud_placements_rescaled"] == "1"
    hud = cache.addresses["test\\weapon hud"]
    statics = u32_at(tags, hud + 0x64)
    items = u32_at(tags, u32_at(tags, hud + 0x88) + 0x38)
    assert (f32_at(tags, statics + 0x28), f32_at(tags, statics + 0x2C), u16_at(tags, statics + 0x30)) == (0.5, 0.25, 1)
    assert (f32_at(tags, items + 4), f32_at(tags, items + 8), u16_at(tags, items + 0x0C)) == (2.0, 2.0, 4)


def test_hud_elements_without_the_high_resolution_scale_keep_theirs(report_tool, tmp_path):
    cache = Map(weapon_hud=[((1.0, 1.0), 0), ((0.75, 0.75), 3), ((1.0, 1.0), 2)])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["hud_placements_rescaled"] == "0"
    statics = u32_at(tags, cache.addresses["test\\weapon hud"] + 0x64)
    assert (f32_at(tags, statics + 0xB4 + 0x28), u16_at(tags, statics + 0xB4 + 0x30)) == (0.75, 3)


@pytest.mark.parametrize("flag", [1 << 4, 1 << 7], ids=["half hud scale", "force hud use highres scale"])
def test_hud_elements_drawing_a_halo_pc_half_scale_bitmap_are_halved(report_tool, tmp_path, flag):
    """Halo PC's bitmap flags halve the scale of every HUD element drawing the
    bitmap, as the element's own high resolution scale does: the first static
    and the crosshair's item draw it, the second static does not."""
    cache = Map(weapon_hud=[((1.0, 0.5), 1), ((1.0, 1.0), 1), ((2.0, 2.0), 0)], hud_bitmap_flags=flag)
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["hud_placements_rescaled"] == "2"
    hud = cache.addresses["test\\weapon hud"]
    statics = u32_at(tags, hud + 0x64)
    items = u32_at(tags, u32_at(tags, hud + 0x88) + 0x38)
    assert (f32_at(tags, statics + 0x28), f32_at(tags, statics + 0x2C), u16_at(tags, statics + 0x30)) == (0.5, 0.25, 1)
    assert (f32_at(tags, statics + 0xB4 + 0x28), u16_at(tags, statics + 0xB4 + 0x30)) == (1.0, 1)
    assert (f32_at(tags, items + 4), f32_at(tags, items + 8)) == (1.0, 1.0)


@pytest.mark.parametrize("name, tags_checksum, listed", [
    (b"rev_snowcast_cavebeta", 1683840640, True),
    (b"Rev_Snowcast_CaveBeta", 1683840640, True),
    (b"rev_snowcast_cavebeta", 1683840641, False),
], ids=["listed", "name in another case", "another checksum"])
def test_maps_chimera_lists_get_halo_pc_behaviours(report_tool, tmp_path, name, tags_checksum, listed):
    """Chimera's map list knows a map by its name in lower case and its tag
    data checksum. This one relies on, among others, bitmaps' half HUD scale
    flags being ignored, so the static drawing a bitmap with one keeps its
    scale."""
    cache = Map(weapon_hud=[((1.0, 0.5), 1), ((1.0, 1.0), 1), ((2.0, 2.0), 0)], hud_bitmap_flags=1 << 4,
                name=name, tags_checksum=tags_checksum)
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0
    assert report["halo_pc_behaviours"] == (
        "gearbox_chicago_multiply gearbox_meters hud_number_scale disable_bitmap_hud_scale_flags" if listed else "none")
    assert report["hud_placements_rescaled"] == ("0" if listed else "2")


SCORE_HINT = 'Hold "%s" for score'


def test_the_score_hint_names_the_back_button(report_tool, tmp_path):
    """Halo PC formats the hint with its score key's name; this build copies
    it as it is, so the placeholder becomes the Xbox button."""
    cache = Map(strings_name="ui\\multiplayer_game_text", strings=[""] * 100 + [SCORE_HINT])
    returncode, report, tags = converted(report_tool, cache, tmp_path)
    assert returncode == 0 and report["score_hint_converted"] == "1"
    assert "Hold BACK for score".encode("utf-16-le") in tags
    assert SCORE_HINT.encode("utf-16-le") not in tags


def test_other_strings_keep_their_placeholders(report_tool, tmp_path):
    for strings_name, strings in (("test\\strings", [""] * 100 + [SCORE_HINT]),
                                  ("ui\\multiplayer_game_text", [SCORE_HINT] * 100)):
        cache = Map(strings_name=strings_name, strings=strings)
        returncode, report, tags = converted(report_tool, cache, tmp_path / str(len(strings_name)))
        assert returncode == 0 and report["score_hint_converted"] == "0"
        assert SCORE_HINT.encode("utf-16-le") in tags


# ---------- the original (Xbox) format


def xbox_header(build=b"01.01.14.2342", version=5, file_length=0x4000, name=b"b30"):
    header = bytearray(0x4000)
    struct.pack_into("<IiI", header, 0, code("head"), version, file_length)
    struct.pack_into("<II", header, 0x10, HEADER_BYTES, 0x100)
    header[0x20:0x20 + len(name)] = name
    header[0x40:0x40 + len(build)] = build
    struct.pack_into("<I", header, 0x7FC, code("foot"))
    return bytes(header)


@pytest.mark.parametrize("build", [b"01.01.14.2342", b"01.10.12.2276"])
def test_xbox_caches_are_recognized_and_left_to_the_original_loader(report_tool, tmp_path, build):
    """The module names the format and loads nothing: cache_file_header_verify
    (source/cache/cache_files.c) alone judges Xbox caches, unchanged."""
    path = tmp_path / "b30.map"
    path.write_bytes(xbox_header(build))
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["format"] == "Xbox cache"
    assert report["identify"] == "ok"
    assert report["build"] == build.decode()
    assert "load" not in report and "milestone.load" not in report


def test_compressed_xbox_caches_are_recognized(report_tool, tmp_path):
    """Retail Xbox maps declare their decompressed length, beyond the file."""
    path = tmp_path / "a10.map"
    path.write_bytes(xbox_header(file_length=0x10000000))
    _, report = report_one(report_tool, path)
    assert report["format"] == "Xbox cache" and report["identify"] == "ok"


def test_other_cache_versions_are_named_not_loaded(report_tool, tmp_path):
    path = tmp_path / "other.map"
    path.write_bytes(xbox_header(build=b"01.00.00.0000", version=8))
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report["format"] == "cache of an unknown version"
    assert report["identify"] == "the cache version is not one this build knows"


def test_unrelated_files_are_not_recognized(report_tool, tmp_path):
    path = tmp_path / "notes.map"
    path.write_bytes(b"not a map at all, just some text" * 4)
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report["format"] == "not a Halo map file"


# ---------- malformed input: every check, one at a time


def header_case(offset, fmt, value):
    return lambda cache, path: patched(path, offset, fmt, value)


def tag_data_case(where, delta, fmt, value):
    return lambda cache, path: patched(path, cache.where[where] + delta, fmt, value)


def instance_case(tag_index, delta, fmt, value):
    return lambda cache, path: patched(path, cache.where["instances"] + tag_index * 0x20 + delta, fmt, value)


MALFORMED_CACHES = {
    "bad footer": (header_case(0x7FC, "<I", 0), "identify", "the header or footer signature is wrong"),
    "unterminated name": (header_case(0x20, "32s", b"N" * 32), "identify",
                          "a name or build string in the header is not terminated"),
    "unterminated build": (header_case(0x40, "32s", b"9" * 32), "identify",
                           "a name or build string in the header is not terminated"),
    "file length beyond file": (header_case(0x08, "<I", 0x7FFFFFFF), "identify",
                                "the file length in the header does not fit the file or the size limit"),
    "file length inside header": (header_case(0x08, "<I", 0x10), "identify",
                                  "the file length in the header does not fit the file or the size limit"),
    "compressed": (header_case(0x0C, "<I", 0x1000), "identify",
                   "the cache is compressed, which Custom Edition caches never are"),
    "tag data in header": (header_case(0x10, "<I", 0x100), "identify",
                           "the tag data range in the header does not fit the file or the tag cache"),
    "tag data beyond file": (header_case(0x14, "<I", 0x7FFFFFF0), "identify",
                             "the tag data range in the header does not fit the file or the tag cache"),
    "tag data too small": (header_case(0x14, "<I", 0x10), "identify",
                           "the tag data range in the header does not fit the file or the tag cache"),
    "tag index signature": (tag_data_case("index", 0x24, "<I", code("sgat")), "load",
                            "the tag index signature is not 'tags'"),
    "no tags": (tag_data_case("index", 0x0C, "<i", 0), "load", "the tag instances do not fit in the tag data"),
    "negative tag count": (tag_data_case("index", 0x0C, "<i", -5), "load",
                           "the tag instances do not fit in the tag data"),
    "too many tags": (tag_data_case("index", 0x0C, "<i", 0x7FFFFFF), "load",
                      "the tag instances do not fit in the tag data"),
    "instances outside": (tag_data_case("index", 0x00, "<I", 0x10000000), "load",
                          "the tag instances do not fit in the tag data"),
    "instances over index": (tag_data_case("index", 0x00, "<I", BASE + 4), "load",
                             "the tag instances do not fit in the tag data"),
    "instances unaligned": (tag_data_case("index", 0x00, "<I", BASE + 0x29), "load",
                            "the tag instances do not fit in the tag data"),
    "model data beyond file": (tag_data_case("index", 0x20, "<I", 0x7FFFFFFF), "load",
                               "the model vertex and index data do not fit in the file"),
    "index data beyond model data": (tag_data_case("index", 0x1C, "<I", 0x10000), "load",
                                     "the model vertex and index data do not fit in the file"),
    "model data in header": (tag_data_case("index", 0x14, "<I", 0x10), "load",
                             "the model vertex and index data do not fit in the file"),
    "handle": (instance_case(3, 0x0C, "<I", 0xE1770009), "load",
               "a tag handle does not match its position in the index"),
    "name outside": (instance_case(2, 0x10, "<I", 0x3FFFFFFF), "load",
                     "a tag name lies outside the tag data or is not terminated"),
    "tag address outside": (instance_case(8, 0x14, "<I", BASE + 0x1000000), "load",
                            "a tag's address lies outside the tag data"),
    "null tag address": (instance_case(8, 0x14, "<I", 0), "load", "a tag's address lies outside the tag data"),
    "external weapon": (instance_case(8, 0x18, "<I", 1), "load",
                        "a tag of a group that resource maps never hold is marked as held by one"),
    "external sound header outside": (instance_case(4, 0x14, "<I", BASE - 0x100), "load",
                                      "a tag's address lies outside the tag data"),
    "scenario index": (tag_data_case("index", 0x04, "<I", 0xE17400FF), "load",
                       "the scenario tag is missing, misplaced or not a scenario"),
    "scenario salt": (tag_data_case("index", 0x04, "<I", 0x12340000), "load",
                      "the scenario tag is missing, misplaced or not a scenario"),
    "external scenario": (instance_case(0, 0x18, "<I", 1), "load",
                          "a tag of a group that resource maps never hold is marked as held by one"),
    "bsp count": (tag_data_case("scenario", 0x5A4, "<i", 33), "load",
                  "the scenario's structure BSP block is not valid"),
    "bsp block outside": (tag_data_case("scenario", 0x5A8, "<I", 0x10), "load",
                          "the scenario's structure BSP block is not valid"),
    "bsp reference to a weapon": (tag_data_case("reference", 0x1C, "<I", (0xE174 + 8) << 16 | 8), "load",
                                  "the scenario's structure BSP block is not valid"),
    "bsp beyond file": (tag_data_case("reference", 0x04, "<i", 0x7FFFFF00), "load",
                        "a structure BSP does not fit in the file or in the tag cache"),
    "bsp in header": (tag_data_case("reference", 0x00, "<i", 0x10), "load",
                      "a structure BSP does not fit in the file or in the tag cache"),
    "bsp over tag data": (tag_data_case("reference", 0x08, "<I", BASE + 0x100), "load",
                          "a structure BSP does not fit in the file or in the tag cache"),
    "bsp beyond tag cache": (tag_data_case("reference", 0x08, "<I", BASE + TAG_CACHE_BYTES - 0x800), "load",
                             "a structure BSP does not fit in the file or in the tag cache"),
    "bsp signature": (lambda cache, path: patched(path, cache.where["bsp"] + 0x14, "<I", code("psbs")), "load",
                      "a structure BSP header is not valid"),
    "bsp xbox vertex buffers": (lambda cache, path: patched(path, cache.where["bsp"] + 0x04, "<i", 12), "load",
                                "a structure BSP header is not valid"),
    "bsp pointer": (lambda cache, path: patched(path, cache.where["bsp"], "<I", BASE), "load",
                    "a structure BSP header is not valid"),
    "bitmap resource index": (instance_case(3, 0x14, "<I", 7), "load",
                              "a tag's entry is missing from its resource map"),
    "bitmap resource name": (instance_case(3, 0x14, "<I", 0), "load",
                             "a tag's entry is missing from its resource map"),
    "string resource index": (instance_case(5, 0x14, "<I", 0xFFFFFFFF), "load",
                              "a tag's entry is missing from its resource map"),
    "in-map pixels beyond file": (tag_data_case("in_map_bitmap", 0x1C, "<I", 0x7FFFFFFF), "load",
                                  "bitmap pixels or sound samples lie outside their file"),
    "in-map bitmaps block outside": (tag_data_case("in_map_bitmap", -0x6C + 0x64, "<I", 0x10), "load",
                                     "a tag block or tag data field lies outside the loaded tags"),
}


@pytest.mark.parametrize("case", sorted(MALFORMED_CACHES))
def test_malformed_caches_are_rejected_with_the_specific_reason(report_tool, tmp_path, case):
    corrupt, stage, message = MALFORMED_CACHES[case]
    cache = Map()
    path = cache.write(tmp_path)
    corrupt(cache, path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    if stage == "identify":
        assert report["identify"] == message
        assert "milestone.load" not in report
    else:
        assert report["identify"] == "ok"
        assert report["load"] == message
        assert report["milestone.load"] == "no"


def test_model_data_the_games_allocator_cannot_hold_is_refused_with_its_own_reason(report_tool, tmp_path):
    """The model data is read into one block of the game's allocator, one byte longer, and the allocator refuses a block
    of 0x10000000 bytes or more: model data of 0xFFFFFFF bytes or more is refused as too large (the file size limit is
    higher), and 0xFFFFFFE is the most that is not. custom_edition_cache.c's own check of the allocation is probed in
    tools/test_custom_edition_limits.py."""
    too_large = "the model data is too large (the most the game loads is 0xFFFFFFE bytes)"
    cache = Map()
    path = cache.write(tmp_path)
    length = HEADER_BYTES + 0x1000 + 0x10000000
    patched(path, 0x08, "<I", length)
    with open(path, "r+b") as handle:  # (sparse: the zeros are never written)
        handle.truncate(length)
    for size, refused in ((0x10000000, True), (0x0FFFFFFF, True), (0x0FFFFFFE, False)):
        patched(path, cache.where["index"] + 0x20, "<I", size)
        returncode, report = report_one(report_tool, path)
        assert report["identify"] == "ok"
        assert (report.get("load") == too_large) is refused, (hex(size), report.get("load"))
        if refused:
            assert returncode == 1


def test_a_file_length_of_zero_is_the_whole_file(report_tool, tmp_path):
    """Invader leaves the header's file length 0 (blood_covenantv3)."""
    path = Map().write(tmp_path, "test.map")
    returncode, report = report_one(report_tool, patched(path, 0x08, "<I", 0))
    assert returncode == 0 and report["identify"] == "ok" and report["load"] == "ok"
    assert report["file_length"] == hex(path.stat().st_size)


def test_too_small_files_are_rejected(report_tool, tmp_path):
    tiny = tmp_path / "tiny.map"
    tiny.write_bytes(b"12345678")
    _, report = report_one(report_tool, tiny)
    assert report["identify"] == "the file is too small to hold a header"
    headless = tmp_path / "headless.map"
    headless.write_bytes(struct.pack("<I", code("head")) + bytes(0x100))
    _, report = report_one(report_tool, headless)
    assert report["identify"] == "the file is too small to hold a header"


def test_missing_and_wrong_resource_maps_are_named(report_tool, tmp_path):
    path = Map().write(tmp_path)
    (tmp_path / "sounds.map").unlink()
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report["resource_map.sounds"].endswith("(not found)")
    assert report["load"] == "a map needs a resource map that was not supplied"

    (tmp_path / "sounds.map").write_bytes((tmp_path / "loc.map").read_bytes())
    _, report = report_one(report_tool, path)
    assert report["resource_map.sounds"].endswith("(a resource map is not of the type needed)")
    assert report["load"] == "a map needs a resource map that was not supplied"


def resource_map_case(name, mutate):
    def corrupt(folder):
        path = folder / f"{name}.map"
        data = bytearray(path.read_bytes())
        mutate(data)
        path.write_bytes(data)
    return corrupt


def index_entry(data, item_index):
    return struct.unpack_from("<iiii", data, 0)[2] + item_index * 12


MALFORMED_RESOURCE_MAPS = {
    "index beyond file": (resource_map_case("bitmaps", lambda d: struct.pack_into("<i", d, 8, len(d))),
                          "resource_map.bitmaps", "a resource map header is not valid"),
    "names after index": (resource_map_case("bitmaps", lambda d: struct.pack_into("<i", d, 4, len(d) - 4)),
                          "resource_map.bitmaps", "a resource map header is not valid"),
    "count beyond file": (resource_map_case("loc", lambda d: struct.pack_into("<i", d, 12, 0x10000000)),
                          "resource_map.loc", "a resource map header is not valid"),
    "item data beyond names": (resource_map_case("sounds", lambda d: struct.pack_into("<i", d, index_entry(d, 1) + 4, 0x100000)),
                               "resource_map.sounds", "a resource map entry lies outside the file or its name is not terminated"),
    "item name beyond names": (resource_map_case("loc", lambda d: struct.pack_into("<i", d, index_entry(d, 0), 0x100000)),
                               "resource_map.loc", "a resource map entry lies outside the file or its name is not terminated"),
    "item data in header": (resource_map_case("loc", lambda d: struct.pack_into("<i", d, index_entry(d, 2) + 8, 4)),
                            "resource_map.loc", "a resource map entry lies outside the file or its name is not terminated"),
}


@pytest.mark.parametrize("case", sorted(MALFORMED_RESOURCE_MAPS))
def test_malformed_resource_maps_are_rejected(report_tool, tmp_path, case):
    corrupt, key, message = MALFORMED_RESOURCE_MAPS[case]
    path = Map().write(tmp_path)
    corrupt(tmp_path)
    returncode, report = report_one(report_tool, path)
    assert returncode == 1
    assert report[key].endswith(f"({message})")
    assert report["load"] == "a map needs a resource map that was not supplied"


def test_resource_tags_outside_their_entries_are_rejected(report_tool, tmp_path):
    def corrupt_first_block(data):
        # the bitmap definition is entry 1; its sequence block's address
        entry = index_entry(data, 1)
        item_offset = struct.unpack_from("<i", data, entry + 8)[0]
        struct.pack_into("<I", data, item_offset + 0x54 + 4, 0x10000)

    path = Map().write(tmp_path)
    resource_map_case("bitmaps", corrupt_first_block)(tmp_path)
    _, report = report_one(report_tool, path)
    assert report["load"] == "a tag held by a resource map does not have the documented layout"


def test_font_style_references_must_be_empty(report_tool, tmp_path):
    _, report = report_one(report_tool, Map(font_style_reference=0xE1740003).write(tmp_path))
    assert report["load"] == "a tag held by a resource map does not have the documented layout"


def test_resource_pixels_and_samples_beyond_their_files_are_rejected(report_tool, tmp_path):
    _, report = report_one(report_tool, Map(bitmap_pixels_size=0x7FFFFFFF).write(tmp_path / "pixels"))
    assert report["load"] == "bitmap pixels or sound samples lie outside their file"
    _, report = report_one(report_tool, Map(sound_samples_size=0x100000).write(tmp_path / "samples"))
    assert report["load"] == "bitmap pixels or sound samples lie outside their file"


def test_resource_tags_must_fit_below_the_structure_bsp(report_tool, tmp_path):
    cache = Map()
    cache.build()
    tag_data_bytes = len(cache.build()) - cache.where["tag_data"]
    # the BSP starts right where the tag data ends: no room for resource tags
    _, report = report_one(report_tool, Map(bsp_gap=tag_data_bytes).write(tmp_path))
    assert report["load"] == "the tag data and the tags held by resource maps do not fit below the structure BSP"


def test_missing_sound_entry_is_named(report_tool, tmp_path):
    path = Map().write(tmp_path)
    data = bytearray((tmp_path / "sounds.map").read_bytes())
    names_offset = struct.unpack_from("<i", data, 4)[0]
    at = data.index(b"test\\sound\0", names_offset + 1)
    data[at:at + 10] = b"test\\sounx"
    (tmp_path / "sounds.map").write_bytes(data)
    _, report = report_one(report_tool, path)
    assert report["load"] == "a tag's entry is missing from its resource map"


TAG_NAMES_PROBE = r"""
#include "cache_file_formats.h"
#include <stdio.h>
#include <string.h>

static int file_read(void *context, uint32_t offset, uint32_t size, void *buffer)
{
	return !fseek(context, (long)offset, SEEK_SET) && fread(buffer, 1, size, context) == size;
}

static int name_count(void *context, uint32_t group, char const *name, int is_scenario)
{
	(void)group;
	(void)is_scenario;
	if (strlen(name) > 255)
		return 0;
	++*(int *)context;
	return 1;
}

int main(int argc, char **argv)
{
	struct cache_file_source source;
	FILE *file = argc > 1 ? fopen(argv[1], "rb") : NULL;
	int count = 0;

	if (!file || fseek(file, 0, SEEK_END))
		return 2;
	source.context = file;
	source.read = file_read;
	source.size = (uint32_t)ftell(file);
	printf("%s\n", cache_file_status_describe(cache_file_tag_names(&source, name_count, &count)));
	printf("%d\n", count);
	fclose(file);
	return 0;
}
"""


def test_tag_names_are_searched_no_further_than_a_name_may_reach(report_tool, tmp_path):
    """cache_file_tag_names reads a map that is still downloading, and any number of its tags may name one long run of
    characters: a name past the longest is refused, as loading the map refuses it, not looked for to the end."""
    source, probe = tmp_path / "tag_names.c", tmp_path / "tag_names"
    source.write_text(TAG_NAMES_PROBE)
    cc.build([source, MODULE], output=probe, includes=[MODULE.parent], std="c99", sanitize=True)
    bad_name = "a tag name lies outside the tag data or is not terminated"
    for length, names in ((255, "ok"), (256, bad_name), (0x100000, bad_name)):
        cache = Map(extra_tags=[("tagc", "a" * length, False)])
        path = cache.write(tmp_path)
        result = subprocess.run([str(probe), str(path)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
        assert result.returncode == 0, result.stderr
        # every name up to that tag's is still given
        count = cache.where["tag_count"] - (names != "ok")
        assert result.stdout.splitlines() == [names, str(count)], length
        assert report_one(report_tool, path)[1]["load"] == names, length


# ---------- Halo PC's caches (version 7): recognized, checked and listed, not loaded

PC_TAG_COUNT_BEFORE_EXTRAS = 9


def write_pc_cache(tmp_path, **options):
    """A Map in Halo PC's format: version 7, with every tag in the map."""
    cache = Map(**options)
    path = cache.write(tmp_path, name="pc.map")
    data = bytearray(path.read_bytes())
    struct.pack_into("<I", data, 4, 7)
    data[0x40:0x60] = b"01.00.00.0564".ljust(0x20, b"\0")
    for tag_index in range(cache.where["tag_count"]):
        instance = cache.where["instances"] + tag_index * 0x20
        if struct.unpack_from("<I", data, instance + 0x18)[0]:
            struct.pack_into("<II", data, instance + 0x14, cache.addresses["test\\weapon"], 0)
    path.write_bytes(data)
    return cache, path


def test_a_halo_pc_cache_is_listed_not_loaded(report_tool, tmp_path):
    cache, path = write_pc_cache(tmp_path, extra_tags=[("tagc", "test\\collection", False)])
    returncode, report = report_one(report_tool, path)
    assert returncode == 0
    assert report["format"] == "Halo PC cache"
    # the loader's own answer does not change
    assert report["identify"] == "the cache version is not one this build knows"
    assert "load" not in report
    assert report["inspect"] == "ok"
    assert report["tag_count"] == str(PC_TAG_COUNT_BEFORE_EXTRAS + 1) == str(cache.where["tag_count"])
    assert report["scenario_tag"] == "0 test\\scenario"
    assert report["model_data"] == f"0x400 bytes at {HEADER_BYTES + 0x1000:#x}"
    assert report["resource_maps_needed"] == "bitmaps, sounds"
    assert report["tag_groups"] == "scnr=1 sbsp=1 bitm=2 snd!=1 ustr=1 font=1 hmt_=1 weap=1 tagc=1"


def test_a_custom_edition_cache_is_not_inspected(report_tool, tmp_path):
    _, report = report_one(report_tool, Map().write(tmp_path))
    assert report["load"] == "ok" and "inspect" not in report


# each check alone: the damage, the answer, and the tag it names (None for a check of no single tag)
MALFORMED_PC_CACHES = {
    "compressed": (header_case(0x0C, "<I", 1),
        "the cache is compressed, which Custom Edition caches never are", None),
    "file length past the file": (header_case(0x08, "<I", 0x02000000),
        "the file length in the header does not fit the file or the size limit", None),
    "tag data past the file": (header_case(0x10, "<I", 0x02000000),
        "the tag data range in the header does not fit the file or the tag cache", None),
    "tag data smaller than its index": (header_case(0x14, "<I", 0x24),
        "the tag data range in the header does not fit the file or the tag cache", None),
    "tag data whose end wraps": (header_case(0x14, "<I", 0xFFFFFFFF),
        "the tag data range in the header does not fit the file or the tag cache", None),
    "scenario type below the first": (header_case(0x60, "<h", -1),
        "the scenario type in the header is not one the game has", None),
    "scenario type past the last": (header_case(0x60, "<h", 3),
        "the scenario type in the header is not one the game has", None),
    "index signature": (tag_data_case("index", 0x24, "<I", 0),
        "the tag index signature is not 'tags'", None),
    "no tags": (tag_data_case("index", 0x0C, "<I", 0),
        "the tag instances do not fit in the tag data", None),
    "tag count past the tag data": (tag_data_case("index", 0x0C, "<I", 0x10000),
        "the tag instances do not fit in the tag data", None),
    "tag count whose size wraps": (tag_data_case("index", 0x0C, "<I", 0x08000001),
        "the tag instances do not fit in the tag data", None),
    "instances below the tag data": (tag_data_case("index", 0x00, "<I", BASE - 0x20),
        "the tag instances do not fit in the tag data", None),
    "instances over the index": (tag_data_case("index", 0x00, "<I", BASE + 0x24),
        "the tag instances do not fit in the tag data", None),
    "instances not aligned": (tag_data_case("index", 0x00, "<I", BASE + 0x29),
        "the tag instances do not fit in the tag data", None),
    "model data in the header": (tag_data_case("index", 0x14, "<I", HEADER_BYTES - 4),
        "the model vertex and index data do not fit in the file", None),
    "model data past the file": (tag_data_case("index", 0x20, "<I", 0x02000000),
        "the model vertex and index data do not fit in the file", None),
    "model data whose end wraps": (tag_data_case("index", 0x20, "<I", 0xFFFFFFFF),
        "the model vertex and index data do not fit in the file", None),
    "indices past the model data": (tag_data_case("index", 0x1C, "<I", 0x401),
        "the model vertex and index data do not fit in the file", None),
    "handle of another tag": (instance_case(4, 0x0C, "<I", 0xE1790005),
        "a tag handle does not match its position in the index", 4),
    "name below the tag data": (instance_case(5, 0x10, "<I", 0),
        "a tag name lies outside the tag data or is not terminated", 5),
    "name past the tag data": (instance_case(5, 0x10, "<I", 0xFFFFFFFF),
        "a tag name lies outside the tag data or is not terminated", 5),
    "tag in a resource map": (instance_case(3, 0x18, "<I", 1),
        "a tag of a group that resource maps never hold is marked as held by one", 3),
    "tag below the tag data": (instance_case(6, 0x14, "<I", BASE - 4),
        "a tag's address lies outside the tag data", 6),
    "tag past the tag data": (instance_case(6, 0x14, "<I", 0xFFFFFFFF),
        "a tag's address lies outside the tag data", 6),
    "scenario handle past the tags": (tag_data_case("index", 0x04, "<I", 0xE174FFFF),
        "the scenario tag is missing, misplaced or not a scenario", None),
    "scenario handle with another salt": (tag_data_case("index", 0x04, "<I", 0x00010000),
        "the scenario tag is missing, misplaced or not a scenario", 0),
    "scenario handle of another group": (tag_data_case("index", 0x04, "<I", 0xE1760002),
        "the scenario tag is missing, misplaced or not a scenario", 2),
}


def test_a_halo_pc_cache_without_its_footer_is_not_recognized(report_tool, tmp_path):
    cache, path = write_pc_cache(tmp_path)
    returncode, report = report_one(report_tool, header_case(0x7FC, "<I", 0)(cache, path))
    assert returncode == 1
    assert report["identify"] == "the header or footer signature is wrong"
    assert "inspect" not in report


@pytest.mark.parametrize("case", MALFORMED_PC_CACHES)
def test_each_check_of_a_halo_pc_cache_refuses_alone(report_tool, tmp_path, case):
    damage, message, tag_index = MALFORMED_PC_CACHES[case]
    cache, path = write_pc_cache(tmp_path)
    returncode, report = report_one(report_tool, damage(cache, path))
    assert returncode == 1
    assert report["inspect"] == message
    assert report.get("problem_tag") == (None if tag_index is None else str(tag_index))
    # nothing of a refused cache is listed
    assert not {"tag_count", "scenario_tag", "model_data", "resource_maps_needed", "tag_groups"} & set(report)


def test_a_halo_pc_cache_has_the_same_model_data_limit(report_tool, tmp_path):
    cache, path = write_pc_cache(tmp_path)
    length = HEADER_BYTES + 0x1000 + 0x10000000
    patched(path, 0x08, "<I", length)
    with open(path, "r+b") as handle:  # (sparse: the zeros are never written)
        handle.truncate(length)
        for size, message in (
            (0x0FFFFFFF, "the model data is too large (the most the game loads is 0xFFFFFFE bytes)"),
            (0x0FFFFFFE, "ok"),
        ):
            handle.seek(cache.where["index"] + 0x20)
            handle.write(struct.pack("<I", size))
            handle.flush()
            _, report = report_one(report_tool, path)
            assert report["inspect"] == message, hex(size)


PC_CACHE_DAMAGE_PROBE = r"""
#include "cache_file_formats.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct memory_file { unsigned char *bytes; uint32_t size; };

static int memory_read(void *context, uint32_t offset, uint32_t size, void *buffer)
{
	struct memory_file const *file = context;

	if (offset > file->size || size > file->size - offset)
		return 0;
	memcpy(buffer, file->bytes + offset, size);
	return 1;
}

static int name_check(void *context, uint32_t group, char const *name, int is_scenario)
{
	(void)context;
	(void)group;
	(void)is_scenario;
	return strlen(name) <= 255;
}

static uint32_t random_state = 0x2A6D365B;

static uint32_t random_next(void)
{
	random_state ^= random_state << 13;
	random_state ^= random_state >> 17;
	return random_state ^= random_state << 5;
}

/* 1 for a cache that is accepted, 0 for one that is refused; ends the probe for a listing that is not within the file */
static int inspect(struct memory_file *file)
{
	struct cache_file_source source;
	struct cache_file_identity identity;
	struct pc_cache_listing listing;
	enum cache_file_status status;

	source.context = file;
	source.read = memory_read;
	source.size = file->size;
	status = cache_file_inspect(&source, &identity, &listing);
	(void)cache_file_tag_names(&source, name_check, NULL);
	if (status != _cache_file_status_ok)
		return 0;
	if (!listing.tag_count || listing.scenario_tag_index >= listing.tag_count || listing.problem_tag_index != -1 ||
		(uint64_t)listing.model_data_offset + listing.model_data_size > file->size ||
		(uint64_t)identity.tag_data_offset + identity.tag_data_size > file->size)
	{
		printf("accepted a listing outside the file\n");
		exit(3);
	}
	return 1;
}

static void put(struct memory_file *file, uint32_t offset, uint32_t value)
{
	memcpy(file->bytes + offset, &value, sizeof(value));
}

/* cache, tag data offset, tag count */
int main(int argc, char **argv)
{
	static uint32_t const edges[] = { 0, 1, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x40440000, 0x4043FFFF };
	struct memory_file whole = { NULL, 0 }, file;
	FILE *input = argc == 4 ? fopen(argv[1], "rb") : NULL;
	uint32_t tag_data_offset, table_bytes, size, round, accepted = 0, refused = 0;

	if (!input || fseek(input, 0, SEEK_END))
		return 2;
	whole.size = (uint32_t)ftell(input);
	whole.bytes = malloc(whole.size);
	file.bytes = malloc(whole.size);
	if (!whole.bytes || !file.bytes || fseek(input, 0, SEEK_SET) ||
		fread(whole.bytes, 1, whole.size, input) != whole.size)
		return 2;
	fclose(input);
	tag_data_offset = (uint32_t)strtoul(argv[2], NULL, 0);
	table_bytes = 0x28 + (uint32_t)strtoul(argv[3], NULL, 0) * 0x20;

	/* the file cut short everywhere from an empty file to the last byte of the instances */
	for (size = 0; size < tag_data_offset + table_bytes; size += size < 0x800 || size >= tag_data_offset ? 1 : 0x40)
	{
		file.size = size;
		memcpy(file.bytes, whole.bytes, size);
		if (inspect(&file))
			return 4;
	}
	/* a header that says so too: length 0 (the whole file) and tag data that ends where the file does */
	for (size = tag_data_offset; size < tag_data_offset + table_bytes; size++)
	{
		file.size = size;
		memcpy(file.bytes, whole.bytes, size);
		put(&file, 0x08, 0);
		put(&file, 0x14, size - tag_data_offset);
		if (inspect(&file))
			return 5;
	}
	/* a few words of the header, the index and the instances replaced */
	file.size = whole.size;
	for (round = 0; round < 60000; round++)
	{
		uint32_t changes = 1 + random_next() % 3;

		memcpy(file.bytes, whole.bytes, whole.size);
		while (changes--)
		{
			uint32_t offset = random_next() % 4 ? tag_data_offset + random_next() % (table_bytes / 4) * 4 :
				random_next() % 0x19 * 4;
			uint32_t old, value;

			memcpy(&old, file.bytes + offset, sizeof(old));
			switch (random_next() % 4)
			{
			case 0: value = random_next(); break;
			case 1: value = edges[random_next() % (sizeof(edges) / sizeof(*edges))]; break;
			case 2: value = old + random_next() % 0x2000 - 0x1000; break;
			default: value = old ^ 1u << random_next() % 32; break;
			}
			put(&file, offset, value);
		}
		if (inspect(&file))
			accepted++;
		else
			refused++;
	}
	printf("%s\n", accepted && refused > accepted ? "ok" : "the damage does not reach the checks");
	free(whole.bytes);
	free(file.bytes);
	return 0;
}
"""


def test_a_damaged_halo_pc_cache_is_refused_or_listed_within_the_file(tmp_path):
    """Cut short at every byte of its header, index and instances, and with 60,000 seeded changes to them: no read
    leaves a buffer (the probe is sanitized), and an accepted cache's listing stays within the file."""
    cache, path = write_pc_cache(tmp_path)
    source, probe = tmp_path / "damage.c", tmp_path / "damage"
    source.write_text(PC_CACHE_DAMAGE_PROBE)
    cc.build([source, MODULE], output=probe, includes=[MODULE.parent], std="c99", sanitize=True)
    result = subprocess.run([str(probe), str(path), str(cache.where["index"]), str(cache.where["tag_count"])],
                            capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert (result.returncode, result.stdout) == (0, "ok\n"), result.stderr[-2000:]


# Work done on a map before the tag validator, which refuses blocks that name the same elements: each block of these
# maps lies within the tags, but many name one block, so that the walks would visit thousands of millions of elements.

TOO_MUCH_WORK = "the tags share so much of their data that checking it all would take too long"
MAXIMUM_WORK = 0x4000000


def shared_model_blocks(count):
    """`count` regions that all name the same `count` permutations, which all name the same `count` markers."""
    def add(blob, address_of):
        markers = blob.reserve(count * 0x50)
        permutations = blob.reserve(count * 0x58)
        regions = blob.reserve(count * 0x4C)
        for index in range(count):
            blob.block(permutations + index * 0x58 + 0x4C, count, markers)
            blob.block(regions + index * 0x4C + 0x40, count, permutations)
        blob.block(address_of["test\\model"] + 0xC4, count, regions)
    return add


def shared_crosshair_items(count):
    """`count` weapon HUD crosshairs that all name the same `count` items, and draw a bitmap that halves their scale."""
    def add(blob, address_of):
        items = blob.reserve(count * 0x6C)
        crosshairs = blob.reserve(count * 0x68)
        bitmap_index = 2   # test\in map bitmap
        for index in range(count):
            blob.u32(crosshairs + index * 0x68 + 0x24 + 0x0C, bitmap_index)
            blob.block(crosshairs + index * 0x68 + 0x34, count, items)
        blob.block(address_of["test\\weapon hud"] + 0x84, count, crosshairs)
    return add


def shared_structure_bsp_materials(lightmap_count, material_count, vertex_count):
    """A structure BSP (and its size) whose lightmaps all name the same materials, which all name the same vertices."""
    materials = 0x2A0 + lightmap_count * 0x20
    vertices = materials + material_count * 0x100
    size = vertices + vertex_count * (56 + 20)
    address = BASE + TAG_CACHE_BYTES - size
    bsp = bytearray(structure_bsp_bytes(size, address))
    lightmap = bytearray(0x20)
    struct.pack_into("<iII", lightmap, 0x14, material_count, address + materials, 0)
    material = bytearray(0x100)
    struct.pack_into("<i", material, 0xB4, vertex_count)
    struct.pack_into("<i", material, 0xC8, vertex_count)
    struct.pack_into("<iIIII", material, 0xD8, vertex_count * (56 + 20), 0, 0, address + vertices, 0)
    struct.pack_into("<iII", bsp, 0x18 + 0x104, lightmap_count, address + 0x2A0, 0)
    bsp[0x2A0:materials] = bytes(lightmap) * lightmap_count
    bsp[materials:vertices] = bytes(material) * material_count
    return bytes(bsp)


def test_model_blocks_that_share_their_elements_are_refused_in_bounded_time(report_tool, tmp_path):
    path = Map(model={}, add_blocks=shared_model_blocks(3000)).write(tmp_path)
    assert path.stat().st_size < 0x100000
    _, report = report_one(report_tool, path)
    assert report["load"] == TOO_MUCH_WORK


def test_structure_bsp_lightmaps_that_share_their_materials_are_refused_in_bounded_time(report_tool, tmp_path):
    bsp = shared_structure_bsp_materials(1000, 1000, 10000)
    cache = Map(bsp_sizes=(len(bsp),))
    path = cache.write(tmp_path)
    data = bytearray(path.read_bytes())
    data[cache.where["bsp"]:cache.where["bsp"] + len(bsp)] = bsp
    path.write_bytes(data)
    _, report = report_one(report_tool, path)
    assert report["load"] == TOO_MUCH_WORK


def test_hud_blocks_that_share_their_elements_are_refused_in_bounded_time(report_tool, tmp_path):
    """The HUD's blocks are first walked by the conversion."""
    placements = [((1.0, 1.0), 0)] * 3
    cache = Map(weapon_hud=placements, hud_bitmap_flags=0x10, add_blocks=shared_crosshair_items(60000))
    _, report = report_one(report_tool, cache.write(tmp_path))
    assert report["load"] == "ok"
    assert report["convert"] == TOO_MUCH_WORK


def test_large_tags_that_share_nothing_load(report_tool, tmp_path):
    """The limit is on shared data: tags that fill the tag cache with small elements of their own are far under it."""
    count = 0x900000 // 0x20

    def add(blob, address_of):
        marker = blob.reserve(0x40)
        blob.block(address_of["test\\model"] + 0xAC, 1, marker)
        blob.block(marker + 0x34, count, blob.reserve(count * 0x20))

    _, report = report_one(report_tool, Map(model={}, add_blocks=add).write(tmp_path))
    assert report["load"] == "ok"
    assert count < int(report["load_work"]) < MAXIMUM_WORK / 10


def test_seeded_corruption_never_crashes_the_loader(report_tool, tmp_path):
    """Sampled robustness, not proof: flip bytes in the header, tag index,
    tag data and resource maps of a valid cache and require a clean verdict
    (exit 0 or 1, checked by run_report) every time."""
    cache = Map()
    pristine = cache.build()
    resource_maps = cache.resource_maps()
    generator = random.Random(20260926)
    for trial in range(120):
        folder = tmp_path / f"trial{trial}"
        folder.mkdir()
        data = bytearray(pristine)
        targets = {"map": data}
        for type_name, contents in resource_maps.items():
            targets[type_name] = bytearray(contents)
        for _ in range(generator.randint(1, 8)):
            name = generator.choice(sorted(targets))
            target = targets[name]
            if name == "map" and generator.random() < 0.7:
                offset = generator.randrange(cache.where["tag_data"], len(target))
            else:
                offset = generator.randrange(len(target))
            target[offset] = generator.randrange(256)
        (folder / "test.map").write_bytes(targets["map"])
        for type_name in resource_maps:
            (folder / f"{type_name}.map").write_bytes(targets[type_name])
        run_report(report_tool, folder / "test.map")


# ---------- real maps, when present (never committed)


def real_maps_directory():
    configured = os.environ.get("HALO_CUSTOM_EDITION_MAPS")
    folder = Path(configured) if configured else ROOT / "assets" / "custom_edition"
    return folder if (folder / "bitmaps.map").is_file() else None


STOCK_CUSTOM_EDITION_MAPS = [
    "beavercreek", "bloodgulch", "boardingaction", "carousel", "chillout", "damnation", "dangercanyon",
    "deathisland", "gephyrophobia", "hangemhigh", "icefields", "infinity", "longest", "prisoner",
    "putput", "ratrace", "sidewinder", "timberland", "ui", "wizard",
]


@pytest.fixture(scope="module")
def real_maps():
    folder = real_maps_directory()
    if folder is None:
        pytest.skip("no Custom Edition maps: set HALO_CUSTOM_EDITION_MAPS or extract them to assets/custom_edition")
    return folder


def test_real_maps_every_stock_map_loads_with_a_matching_checksum(report_tool, real_maps):
    present = [real_maps / f"{name}.map" for name in STOCK_CUSTOM_EDITION_MAPS if (real_maps / f"{name}.map").is_file()]
    if not present:
        pytest.skip("no stock Custom Edition maps present")
    returncode, blocks = run_report(report_tool, *present)
    assert returncode == 0
    for block in blocks:
        assert block["load"] == "ok", block["file"]
        assert block["computed_checksum"] == block["checksum"], block["file"]
        assert block["warnings"] == "none", block["file"]


def test_real_maps_resource_maps_are_valid(report_tool, real_maps):
    returncode, blocks = run_report(report_tool, real_maps / "bitmaps.map", real_maps / "sounds.map",
                                    real_maps / "loc.map")
    assert returncode == 0
    assert [b["resource_map"] for b in blocks] == ["ok", "ok", "ok"]


def test_real_maps_opensauce_caches_are_recognized(report_tool, real_maps):
    """Each .yelo map present is either refused for needing OpenSauce or
    identified as a Custom Edition cache (a .yelo that asks for nothing of
    OpenSauce's; the game never looks for .yelo files)."""
    paths = sorted(real_maps.glob("*.yelo"))
    if not paths:
        pytest.skip("no OpenSauce caches present")
    _, blocks = run_report(report_tool, *paths)
    for block in blocks:
        assert block["identify"] in (OPENSAUCE_REFUSED, "ok"), block["file"]


def test_real_maps_convert_as_recorded(report_tool, real_maps):
    """The map run in the native build (docs/custom_edition_caches.md)
    converts as recorded there."""
    recorded = {
        "bloodgulch.map": {"structure_bsp_materials_checked": "79", "shaders_renumbered": "21",
                           "chicago_extended_shaders_converted": "10", "bitmaps_prepared": "676",
                           "animation_overlays_disabled": "0",
                           "sounds_undecodable": "39", "hud_placements_rescaled": "32",
                           "score_hint_converted": "1"},
    }
    present = [real_maps / name for name in recorded if (real_maps / name).is_file()]
    if not present:
        pytest.skip("the recorded map is not present")
    returncode, blocks = run_report(report_tool, *present)
    assert returncode == 0
    for block in blocks:
        name = Path(block["file"]).name
        assert block["convert"] == "ok", name
        assert {key: block[key] for key in recorded[name]} == recorded[name], name
