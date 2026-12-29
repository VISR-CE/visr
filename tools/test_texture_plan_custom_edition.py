"""The texture upscaling plan of Custom Edition maps (port/runtime/texture_plan_custom_edition.c), on synthetic maps."""
import random
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from test_cache_file_formats import Map, bitmap_item, code, resource_map_file

ROOT = Path(__file__).resolve().parents[1]
IN_MAP_PIXELS = bytes(range(32))
POWER_OF_TWO, COMPRESSED, LINEAR, EXTERNAL = 1, 2, 0x10, 0x100
R5G6B5, A8R8G8B8, DXT1, DXT5 = 6, 11, 14, 16
IN_MAP = "test\\in map bitmap"
ITEM_BITMAP = 0x6C + 0x40 + 0x20  # bitmap_item's bitmap element


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("texture-plan")
    table = folder / "texture_policy_table.c"
    subprocess.run([sys.executable, str(ROOT / "tools/embed_texture_policy.py"),
                    str(ROOT / "port/assets/texture-policy.json"), str(table)], check=True)
    output = folder / "texture-plan-probe"
    cc.build([ROOT / "port/ios/tests/texture_plan_probe.c", ROOT / "port/runtime/texture_plan_custom_edition.c",
              ROOT / "port/runtime/texture_policy.c", ROOT / "port/linux/game/cache_file_formats.c", table],
             output=output, includes=[ROOT / "port/runtime", ROOT / "port/linux/src", ROOT / "port/linux/game"],
             libs=["z"], options=["-O1"], sanitize=True, port_stubs=True)
    return output


def run(probe, folder, *maps):
    return subprocess.run([str(probe), str(folder), *map(str, maps)], capture_output=True, text=True,
                          timeout=PROBE_RUN_SECONDS)


def plan(probe, folder, *maps):
    """The plan's entries by (hash, width, height), and its totals, which have to match the entries."""
    result = run(probe, folder, *maps)
    assert result.returncode == 0, result.stderr
    *lines, last = result.stdout.splitlines()
    entries = {}
    for line in lines:
        key, width, height, decision, _kind, scale, held, projected = line.split()
        entries[int(key, 16), int(width), int(height)] = (decision, int(scale), int(held), int(projected))
    words = last.split()
    totals = dict(zip(words[::2], map(int, words[1::2])))
    upscaled = [e for e in entries.values() if e[0] != "original" and not e[2]]
    assert totals["entries"] == len(lines) == len(entries)
    assert totals["upscaled"] == len(upscaled)
    assert totals["held"] == sum(e[2] for e in entries.values())
    assert totals["upscaled"] + totals["held"] + totals["original"] == totals["entries"]
    assert totals["projected"] == sum(e[3] for e in entries.values())
    for (_, width, height), (decision, scale, held, projected) in entries.items():
        costs = decision != "original" and not held
        assert projected == (width * height * scale * scale * 2 + 4096 if costs else 0)
    return entries, totals


def fnv1a64(data):
    value = 0xCBF29CE484222325
    for byte in data:
        value = (value ^ byte) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return value


def swizzled(pixels, width, height):
    """Rows of texels in the Xbox's order: x and y bits interleaved, then what is left of the longer side."""
    size = len(pixels) // (width * height)
    out = bytearray(len(pixels))
    for y in range(height):
        for x in range(width):
            index = shift = 0
            for bit in range(16):
                for value, side in ((x, width), (y, height)):
                    if 1 << bit < side:
                        index |= (value >> bit & 1) << shift
                        shift += 1
            texel = (y * width + x) * size
            out[index * size:index * size + size] = pixels[texel:texel + size]
    return bytes(out)


def reference(blocks, at, tag_index, salt=0xE174):
    blocks.u32(at, code("bitm"))
    blocks.u32(at + 12, ((salt + tag_index) << 16) | tag_index)


def referring(*uses, bitmap=2):
    """Tags that use one bitmap (the in-map one is tag 2, the external one tag 3), one per (group, slot offset)."""
    def add(blocks, address_of):
        for index, (_, slot) in enumerate(uses):
            address_of[f"test\\holder{index}"] = holder = blocks.reserve(0x400)
            reference(blocks, holder + slot, bitmap)

    return {"extra_tags": [(group, f"test\\holder{index}", False) for index, (group, _) in enumerate(uses)],
            "add_blocks": add}


def write_bitmaps(folder, pixels, width, height, bitmap_format, flags, size=None):
    """bitmaps.map with one real bitmap in it, in the place of the builder's."""
    item = bytearray(bitmap_item(16, len(pixels) if size is None else size))
    struct.pack_into("<HH", item, ITEM_BITMAP + 4, width, height)
    struct.pack_into("<HHH", item, ITEM_BITMAP + 0x0A, 0, bitmap_format, flags | EXTERNAL)
    data, _ = resource_map_file(1, [("test\\external bitmap__pixels", pixels), ("test\\external bitmap", item)])
    (folder / "bitmaps.map").write_bytes(data)


@pytest.mark.parametrize("width, height, bitmap_format", [(8, 8, DXT1), (4, 4, DXT5)])
def test_a_compressed_bitmaps_key_is_the_hash_of_the_files_bytes(probe, tmp_path, width, height, bitmap_format):
    path = Map(in_map_bitmap=(width, height, 0, bitmap_format, POWER_OF_TWO | COMPRESSED)).write(tmp_path)
    size = 32 if bitmap_format == DXT1 else 16
    entries, totals = plan(probe, tmp_path, path)
    assert list(entries) == [(fnv1a64(IN_MAP_PIXELS[:size]), width, height)]
    assert totals["maps"] == totals["keyed"] == 1


@pytest.mark.parametrize("width, height, bitmap_format", [(4, 4, R5G6B5), (8, 2, R5G6B5), (2, 8, R5G6B5),
                                                          (4, 2, A8R8G8B8)])
def test_an_uncompressed_bitmaps_key_is_the_hash_of_what_the_game_uploads(probe, tmp_path, width, height,
                                                                          bitmap_format):
    path = Map(in_map_bitmap=(width, height, 0, bitmap_format, POWER_OF_TWO)).write(tmp_path)
    entries, _ = plan(probe, tmp_path, path)
    expected = swizzled(IN_MAP_PIXELS, width, height)
    assert expected != IN_MAP_PIXELS or width == 2  # two columns are already in the Xbox's order
    assert list(entries) == [(fnv1a64(expected), width, height)]


def test_a_bitmap_two_maps_share_is_planned_once(probe, tmp_path):
    first = Map().write(tmp_path, "first.map")
    second = Map(in_map_bitmap=(8, 8, 0, DXT1, POWER_OF_TWO | COMPRESSED)).write(tmp_path, "second.map")
    pixels = random.Random(1).randbytes(64 * 64 // 2)
    write_bitmaps(tmp_path, pixels, 64, 64, DXT1, POWER_OF_TWO | COMPRESSED)
    entries, totals = plan(probe, tmp_path, first, second)
    assert set(entries) == {(fnv1a64(pixels), 64, 64), (fnv1a64(IN_MAP_PIXELS), 8, 8)}
    assert totals["maps"] == 2 and totals["keyed"] == 3


MODEL_BASE, MULTIPURPOSE = ("soso", 0xA4), ("soso", 0xBC)


@pytest.mark.parametrize("uses, upscales, held", [
    ([MODEL_BASE], 1, 0), ([MULTIPURPOSE], 0, 1), ([MODEL_BASE, MULTIPURPOSE], 0, 1),
    ([MODEL_BASE, ("unhi", 0x60)], 0, 1), ([MODEL_BASE, ("wphi", 0x60)], 0, 1),
    ([("unhi", 0x60)], 0, 0), ([], 0, 0)])  # the policy keeps HUD art and art nothing uses as it is
def test_a_bitmap_the_game_reorders_is_held(probe, tmp_path, uses, upscales, held):
    path = Map(in_map_bitmap=(8, 8, 0, DXT1, POWER_OF_TWO | COMPRESSED), **referring(*uses)).write(tmp_path)
    _, totals = plan(probe, tmp_path, path)
    assert (totals["upscaled"], totals["held"], totals["entries"]) == (upscales, held, 1)


@pytest.mark.parametrize("bitmap", [
    (4, 4, 0, R5G6B5, POWER_OF_TWO | LINEAR), (4, 4, 0, R5G6B5, 0), (5, 3, 0, R5G6B5, 0),
    (5, 3, 0, R5G6B5, POWER_OF_TWO), (8, 8, 0, DXT1, POWER_OF_TWO), (4, 4, 0, R5G6B5, POWER_OF_TWO | COMPRESSED),
    (0, 0, 0, DXT1, COMPRESSED), (0xFFFF, 0xFFFF, 0, DXT1, COMPRESSED), (0x8000, 1, 0, R5G6B5, POWER_OF_TWO),
    (0x7FFF, 0x7FFF, 0, DXT1, COMPRESSED), (16, 16, 0, DXT1, POWER_OF_TWO | COMPRESSED),
    (8, 8, 0, 0xFFFF, POWER_OF_TWO | COMPRESSED)])
def test_a_bitmap_the_game_does_not_look_up_has_no_key(probe, tmp_path, bitmap):
    result = run(probe, tmp_path, Map(in_map_bitmap=bitmap).write(tmp_path))
    assert "Sanitizer" not in result.stderr
    assert result.returncode in (0, 1)
    if result.returncode == 0:
        assert " keyed 0 " in result.stdout


@pytest.mark.parametrize("offset, size, keyed", [(16, 32, 1), (16, 31, 0), (0xFFFFFFF0, 32, None),
                                                 (0x7FFFFFFF, 32, None), (16, 0xFFFFFFFF, None)])
def test_pixels_outside_the_file_have_no_key(probe, tmp_path, offset, size, keyed):
    path = Map().write(tmp_path)
    write_bitmaps(tmp_path, bytes(32), 8, 8, DXT1, POWER_OF_TWO | COMPRESSED)
    data = bytearray((tmp_path / "bitmaps.map").read_bytes())
    at = data.index(struct.pack("<II", 16, 32), 48)  # the element's pixel offset and size
    struct.pack_into("<II", data, at, offset, size)
    (tmp_path / "bitmaps.map").write_bytes(data)
    result = run(probe, tmp_path, path)
    assert "Sanitizer" not in result.stderr
    if keyed is None:  # the game refuses to load such a map, and so does the plan
        assert result.returncode == 1 and "lie outside their file" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert f" keyed {keyed} " in result.stdout


def test_a_bitmap_too_big_to_generate_stays_original(probe, tmp_path):
    path = Map(**referring(MODEL_BASE, bitmap=3)).write(tmp_path)
    for width, height, upscales in ((64, 64, 1), (2048, 1024, 0)):
        pixels = random.Random(width).randbytes(width * height // 2)
        write_bitmaps(tmp_path, pixels, width, height, DXT1, POWER_OF_TWO | COMPRESSED)
        entries, totals = plan(probe, tmp_path, path)
        assert (fnv1a64(pixels), width, height) in entries and totals["upscaled"] == upscales


def test_missing_resource_maps_and_files_are_reported(probe, tmp_path):
    good = Map(in_map_bitmap=(8, 8, 0, DXT1, POWER_OF_TWO | COMPRESSED)).write(tmp_path)
    result = run(probe, tmp_path, tmp_path / "absent.map", good)
    assert result.returncode == 1 and "absent: cannot be opened" in result.stderr
    assert "maps 1 " in result.stdout
    empty = tmp_path / "empty"
    empty.mkdir()
    result = run(probe, empty, good)
    assert "Sanitizer" not in result.stderr and result.returncode == 1


def test_damaged_maps_are_refused_or_planned_without_a_fault(probe, tmp_path):
    source = Map(in_map_bitmap=(8, 8, 0, DXT1, POWER_OF_TWO | COMPRESSED), **referring(MODEL_BASE, MULTIPURPOSE))
    whole = source.write(tmp_path).read_bytes()
    start = source.where["tag_data"]
    rng = random.Random(127)
    damaged = [whole[:length] for length in range(0, len(whole), max(1, len(whole) // 60))]
    for _ in range(300):
        data = bytearray(whole)
        for _ in range(rng.randint(1, 4)):
            at = rng.randrange(start, len(data) - 4) & ~3
            struct.pack_into("<I", data, at, rng.choice([0, 1, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x40440000,
                                                         rng.getrandbits(32), len(data)]))
        damaged.append(bytes(data))
    paths = []
    for index, data in enumerate(damaged):
        paths.append(tmp_path / f"damaged{index}.map")
        paths[-1].write_bytes(data)
    refused = 0
    for at in range(0, len(paths), 20):
        result = run(probe, tmp_path, *paths[at:at + 20])
        assert result.returncode in (0, 1), result.stderr[-3000:]
        assert "Sanitizer" not in result.stderr and "runtime error" not in result.stderr, result.stderr[-3000:]
        refused += sum(not line.endswith(" ms") for line in result.stderr.splitlines())
    assert 60 <= refused < len(paths)
