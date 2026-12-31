#!/usr/bin/env python3
"""A Custom Edition map's bitmap that passed the load check does not halt the game when it is swizzled.

`rasterizer_xbox_bitmap_swizzle` asserts that an uncompressed bitmap that is not linear carries the
power-of-two flag. The load check looks at the sizes themselves, so a map could leave the flag clear
on a bitmap of 64 by 64, pass the check, and halt the game when the bitmap's pixels arrived. The real
check and the real swizzle are built here, with small stand-ins for what they call.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import test_custom_edition_bitmaps as listing  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

SWIZZLE = "source/rasterizer/rasterizer_swizzle.c"

STAND_INS = r"""
#define NUMBER_OF_FACES_PER_CUBE 6
#define SET_FLAG(flags, bit, value) ((flags) = (value) ? ((flags) | FLAG(bit)) : ((flags) & ~FLAG(bit)))
#define match_assert(file, line, condition) \
    do { if (!(condition)) { printf("HALT %d\n", line); exit(3); } } while (0)
#define match_vassert(file, line, condition, message) match_assert(file, line, condition)
#define match_malloc(file, line, size) malloc(size)
#define match_free(file, line, pointer) free(pointer)

/* stand-ins: one mipmap, whole bytes per pixel, and a swizzle that copies */
static long bitmap_mipmap_get_pixel_data_size(struct bitmap_data *bitmap, short mipmap_index)
{
    (void)mipmap_index;
    return bitmap_get_pixel_data_size(bitmap);
}
static byte *bitmap_mipmap_address(struct bitmap_data *bitmap, short mipmap_index)
{
    (void)mipmap_index;
    return bitmap->base_address;
}
static short bitmap_mipmap_get_width(struct bitmap_data *bitmap, short mipmap_index) { (void)mipmap_index; return bitmap->width; }
static short bitmap_mipmap_get_height(struct bitmap_data *bitmap, short mipmap_index) { (void)mipmap_index; return bitmap->height; }
static short bitmap_mipmap_get_depth(struct bitmap_data *bitmap, short mipmap_index) { (void)mipmap_index; return bitmap->depth; }
static short bitmap_format_get_bits_per_pixel(short format) { (void)format; return 32; }
static void compute_swizzle_masks(short width, short height, short depth) { (void)width; (void)height; (void)depth; }
static int swizzles;
#define SWIZZLE2D(name) \
    static void name(void *destination, void *source, short width, short height) \
    { memcpy(destination, source, (size_t)width * height * 4); swizzles++; }
#define SWIZZLE3D(name) \
    static void name(void *destination, void *source, short width, short height, short depth) \
    { memcpy(destination, source, (size_t)width * height * depth * 4); swizzles++; }
SWIZZLE2D(rasterizer_xbox_bitmap_swizzle2d_byte)
SWIZZLE2D(rasterizer_xbox_bitmap_swizzle2d_word)
SWIZZLE2D(rasterizer_xbox_bitmap_swizzle2d_long)
SWIZZLE3D(rasterizer_xbox_bitmap_swizzle3d_byte)
SWIZZLE3D(rasterizer_xbox_bitmap_swizzle3d_word)
SWIZZLE3D(rasterizer_xbox_bitmap_swizzle3d_long)
"""

CASES = r"""
/* the load check on a tag of this one bitmap, then the swizzle its pixels get when they arrive */
static int checked_then_swizzled(unsigned short flags, short format, short width, short height)
{
    static byte pixels[64 * 64 * 4];
    struct bitmap_group group;
    struct bitmap_data bitmap;

    memset(&bitmap, 0, sizeof(bitmap));
    bitmap.signature = BITMAP_GROUP_TAG;
    bitmap.type = _bitmap_type_2d;
    bitmap.format = format;
    bitmap.flags = flags;
    bitmap.width = width;
    bitmap.height = height;
    bitmap.depth = 1;
    bitmap.pixels_size = bitmap_get_pixel_data_size(&bitmap);
    bitmap.base_address = pixels;
    memset(&group, 0, sizeof(group));
    group.bitmaps.count = 1;
    group.bitmaps.elements = &bitmap;
    tag_count = 0;
    tags[tag_count].group = BITMAP_GROUP_TAG;
    tags[tag_count].definition = &group;
    tag_count++;
    if (!custom_edition_bitmaps_verify(NULL, 0))
    {
        return -1;
    }
    swizzles = 0;
    rasterizer_xbox_bitmap_swizzle(&bitmap);
    printf("flags %d: 0x%X after the check\n", flags, bitmap.flags);
    return swizzles;
}

int main(void)
{
    int const power_of_two_flag = FLAG(_bitmap_has_power_of_two_dimensions_bit);
    int const compressed = FLAG(_bitmap_compressed_bit), linear = FLAG(_bitmap_linear_bit);

    /* as the editor writes it */
    CHECK(checked_then_swizzled(power_of_two_flag, _bitmap_format_a8r8g8b8, 64, 64) == 1);
    /* the flag left clear: the sizes are powers of two all the same */
    CHECK(checked_then_swizzled(0, _bitmap_format_a8r8g8b8, 64, 64) == 1);
    CHECK(checked_then_swizzled(0, _bitmap_format_a8r8g8b8, 64, 16) == 1);
    /* neither of these is swizzled, with the flag or without */
    CHECK(checked_then_swizzled(linear, _bitmap_format_a8r8g8b8, 60, 30) == 0);
    CHECK(checked_then_swizzled(compressed, _bitmap_format_dxt1, 64, 64) == 0);
    /* sizes that are not powers of two are still refused */
    CHECK(checked_then_swizzled(power_of_two_flag, _bitmap_format_a8r8g8b8, 60, 64) == -1);
    puts("PASS");
    return 0;
}
"""


@unittest.skipUnless(cc.available(), "needs a C compiler")
class CheckedBitmapSwizzleTests(unittest.TestCase):
    def test_a_checked_bitmap_without_the_power_of_two_flag_is_swizzled_without_a_halt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = Path(temporary) / "probe.c"
            unit.write_text(
                "\n".join(
                    [
                        listing.PRELUDE,
                        listing.engine_types(),
                        listing.FAKES,
                        listing.engine_functions(),
                        STAND_INS,
                        probe_source.function(SWIZZLE, "rasterizer_xbox_bitmap_swizzle"),
                        CASES,
                    ]
                ),
                encoding="utf-8",
            )
            program = cc.build([unit], output=Path(temporary) / "probe", sanitize=True)
            result = subprocess.run(
                [str(program)], capture_output=True, text=True, check=False, timeout=PROBE_RUN_SECONDS
            )
        self.assertEqual(
            (result.returncode, result.stdout.strip().splitlines()[-1:]), (0, ["PASS"]), result.stdout + result.stderr
        )


if __name__ == "__main__":
    unittest.main()
