"""Which bitmaps of a Custom Edition map can be drawn, and which are drawn with Halo PC's channel order.

Halo PC keeps a multipurpose map's and a HUD meter's channels in an order the Xbox renderer does not use, so
`custom_edition_bitmaps.c` lists those bitmaps when the map loads and says so as each one's pixels arrive. Everything
it reads comes from the map file.

Bug classes: untrusted bytes (a tag block outside the tag cache, a texture smaller than its dimensions need) and wrong
pictures (a bitmap reordered that is also drawn as it is, or a stale list after another map loads).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

BITMAPS = "port/linux/game/custom_edition_bitmaps.c"
BITMAP_GROUP = "source/bitmaps/bitmap_group.h"
FORMATS = "port/linux/game/cache_file_formats.h"

PRELUDE = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int /* the game's long is 32 bits */
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->elements)[index])
#define xbox_pointer(address) ((void *)(address))
#define _error_silent 0
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
typedef struct { float x0, x1, y0, y1; } real_rectangle2d;
typedef struct { float x, y; } real_point2d;
union point2d { struct { short x, y; } n; };
struct tag_block { long count; void *elements; };
struct tag_data { long size; void *address; };
struct tag_reference { long index; };
enum { _bitmap_type_2d, _bitmap_type_3d, _bitmap_type_cube_map };
enum { BITMAP_GROUP_TAG = 1, UNIT_HUD_INTERFACE_DEFINITION_TAG };

/* fake: names appear only in messages */
static const char *custom_edition_cache_tag_name(uint8_t *tag_cache, uint32_t loaded_bytes, int32_t tag_index)
{
    (void)tag_cache;
    (void)loaded_bytes;
    (void)tag_index;
    return "tag";
}

/* fake: messages are dropped */
static void error(short level, const char *format, ...)
{
    (void)level;
    (void)format;
}

/* fake: the fields the listing reads of the shader and HUD tags */
struct shader { long unused; };
struct static_hud_element_definition { struct tag_reference interface_bitmap; short sequence_index; };
struct meter_hud_element_definition { struct tag_reference meter_bitmap; short sequence_index; };
struct meter_panel { struct meter_hud_element_definition meter; struct static_hud_element_definition background; };
struct auxilary_overlay_definition { struct static_hud_element_definition static_element; };
struct auxilary_meter_definition { struct meter_panel panel; };
struct unit_hud_interface_definition {
    struct static_hud_element_definition background;
    struct meter_panel shield_meter, health_meter;
    struct { struct static_hud_element_definition background, foreground; } motion_sensor;
    struct { struct tag_block auxilary_overlays; } auxilary_panel;
    struct tag_block auxilary_meters;
};
"""

FAKES = r"""
#define CHECK(condition) \
    do { if (!(condition)) { printf("FAIL line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)

/* fake: the tag cache is a table of tags, and a handle is a tag's place in it */
static struct { unsigned long group; void *definition; } tags[32];
static int tag_count;
static int readable_elements = 1000; /* fake: elements of any block past this lie outside the tag cache */

static void *custom_edition_cache_tag_get(byte *cache, unsigned long bytes, unsigned long handle, unsigned long group,
    size_t size)
{
    (void)cache; (void)bytes; (void)size;
    return handle < (unsigned long)tag_count && tags[handle].group == group ? tags[handle].definition : NULL;
}

static void *custom_edition_cache_tag_next(byte *cache, unsigned long bytes, unsigned long group, size_t size,
    int32_t *index)
{
    (void)cache; (void)bytes; (void)size;
    while (++*index < tag_count)
        if (tags[*index].group == group) return tags[*index].definition;
    return NULL;
}

static void *custom_edition_cache_block_element(byte *cache, unsigned long bytes, struct tag_block const *block,
    long index, size_t size)
{
    (void)cache; (void)bytes;
    if (index < 0 || index >= block->count || index >= readable_elements) return NULL;
    return (byte *)block->elements + index * size;
}

/* fake: only the engine's signature check; the size is that of the largest level */
static boolean bitmap_verify(struct bitmap_data *bitmap, boolean import)
{
    (void)import;
    return bitmap->signature == BITMAP_GROUP_TAG;
}

static long bitmap_get_pixel_data_size(struct bitmap_data *bitmap)
{
    int bits = bitmap->format == _bitmap_format_dxt1 ? 4 :
        bitmap->format == _bitmap_format_a8r8g8b8 || bitmap->format == _bitmap_format_x8r8g8b8 ? 32 :
        bitmap->format == _bitmap_format_r5g6b5 ? 16 : 8;
    return bitmap->width * bitmap->height * bitmap->depth * bits / 8 * (bitmap->type == _bitmap_type_cube_map ? 6 : 1);
}

/* fake: the renderer keeps the last order it was told and counts its rebuilds */
static void *channels_pixels;
static int channels_order, channels_calls, rebuilds, forgets;
static struct bitmap_data *rebuilt;
static void halo_custom_edition_texels_channels(void *pixels, int order)
{
    channels_pixels = pixels;
    channels_order = order;
    channels_calls++;
}
static void halo_custom_edition_texels_forget(void) { forgets++; }
static boolean rasterizer_xbox_bitmap_rebuild_hardware_format(struct bitmap_data *bitmap)
{
    CHECK(channels_calls == rebuilds + 1); /* the order is known before the texture is built */
    rebuilt = bitmap;
    rebuilds++;
    return TRUE;
}

/* fake: an allocator that can be made to fail */
static int allocations_left = 1000;
static void *probe_realloc(void *block, size_t size)
{
    return allocations_left-- > 0 ? (realloc)(block, size) : NULL;
}
#define realloc probe_realloc
"""

CASES = r"""
#undef realloc

static int tag_add(unsigned long group, void *definition)
{
    tags[tag_count].group = group;
    tags[tag_count].definition = definition;
    return tag_count++;
}

/* a tag of `count` bitmaps, which is all the listing needs of one */
static int plain_bitmaps_add(struct bitmap_group *group, int count)
{
    memset(group, 0, sizeof(*group));
    group->bitmaps.count = count;
    return tag_add(BITMAP_GROUP_TAG, group);
}

/* the order a bitmap is listed with, or NONE; each is listed at most once */
static int order_of(int handle, int bitmap_index)
{
    int index, order = NONE, found = 0;
    for (index = 0; index < custom_edition_bitmaps_globals.reordered_bitmap_count; index++)
    {
        struct reordered_bitmap *bitmap = &custom_edition_bitmaps_globals.reordered_bitmaps[index];
        if (bitmap->handle == handle && bitmap->bitmap_index == bitmap_index)
        {
            order = bitmap->channel_order;
            found++;
        }
    }
    CHECK(found <= 1);
    return order;
}

static int listed(void) { return custom_edition_bitmaps_globals.reordered_bitmap_count; }

static void map_unload(void)
{
    custom_edition_bitmaps_dispose();
    CHECK(listed() == 0 && custom_edition_bitmaps_globals.reordered_bitmaps == NULL);
    CHECK(custom_edition_bitmaps_globals.reordered_bitmap_capacity == 0);
    tag_count = 0;
    readable_elements = 1000;
    allocations_left = 1000;
}

static struct shader_model_maps shader_of(int base, int multipurpose, int detail, int reflection)
{
    struct shader_model_maps shader;
    memset(&shader, 0, sizeof(shader));
    shader.base_map.index = base;
    shader.multipurpose_map.index = multipurpose;
    shader.detail_map.index = detail;
    shader.reflection_cube_map.index = reflection;
    return shader;
}

static struct unit_hud_interface_definition empty_unit_hud(void)
{
    struct unit_hud_interface_definition hud;
    memset(&hud, 0, sizeof(hud));
    hud.background.interface_bitmap.index = NONE;
    hud.shield_meter.meter.meter_bitmap.index = hud.shield_meter.background.interface_bitmap.index = NONE;
    hud.health_meter.meter.meter_bitmap.index = hud.health_meter.background.interface_bitmap.index = NONE;
    hud.motion_sensor.background.interface_bitmap.index = hud.motion_sensor.foreground.interface_bitmap.index = NONE;
    return hud;
}

static struct bitmap_data bitmap_of(int type, int format, int flags, int width, int height, int depth)
{
    struct bitmap_data bitmap;
    memset(&bitmap, 0, sizeof(bitmap));
    bitmap.signature = BITMAP_GROUP_TAG;
    bitmap.type = type;
    bitmap.format = format;
    bitmap.flags = flags;
    bitmap.width = width;
    bitmap.height = height;
    bitmap.depth = depth;
    bitmap.pixels_size = bitmap_get_pixel_data_size(&bitmap);
    return bitmap;
}

static int drawable(struct bitmap_data bitmap)
{
    struct bitmap_group group;
    struct bitmap_data bitmaps[2];
    int verified;
    /* second in its tag, after one that can be drawn */
    bitmaps[0] = bitmap_of(_bitmap_type_2d, _bitmap_format_a8, 0, 4, 4, 1);
    bitmaps[1] = bitmap;
    memset(&group, 0, sizeof(group));
    group.bitmaps.count = 2;
    group.bitmaps.elements = bitmaps;
    tag_count = 0;
    tag_add(BITMAP_GROUP_TAG, &group);
    verified = custom_edition_bitmaps_verify(NULL, 0);
    tag_count = 0;
    return verified;
}

static void test_drawable(void)
{
    int const compressed = FLAG(_bitmap_compressed_bit), linear = FLAG(_bitmap_linear_bit);
    struct bitmap_data bitmap;

    CHECK(drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, 0, 64, 16, 1)));
    CHECK(drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_dxt1, compressed, 64, 64, 1)));
    CHECK(drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_p8_bump, 0, 64, 64, 1)));
    CHECK(drawable(bitmap_of(_bitmap_type_3d, _bitmap_format_y8, 0, 16, 16, 8)));
    CHECK(drawable(bitmap_of(_bitmap_type_cube_map, _bitmap_format_r5g6b5, 0, 32, 32, 1)));

    /* only an uncompressed flat picture may have other dimensions, and says it is linear */
    CHECK(drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, linear, 100, 30, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, 0, 100, 32, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, 0, 32, 100, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_3d, _bitmap_format_a8r8g8b8, 0, 32, 32, 3)));
    CHECK(!drawable(bitmap_of(_bitmap_type_3d, _bitmap_format_a8r8g8b8, linear, 32, 32, 4)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_dxt5, compressed | linear, 64, 64, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_p8_bump, linear, 64, 64, 1)));

    /* the flag and the format agree on compression */
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_dxt3, 0, 64, 64, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, compressed, 64, 64, 1)));

    CHECK(!drawable(bitmap_of(_bitmap_type_cube_map, _bitmap_format_a8r8g8b8, 0, 32, 16, 1)));
    CHECK(!drawable(bitmap_of(_bitmap_type_2d, _bitmap_format_p8_bump + 1, 0, 64, 64, 1)));

    bitmap = bitmap_of(_bitmap_type_2d, _bitmap_format_a8r8g8b8, 0, 64, 64, 1);
    bitmap.pixels_size--;
    CHECK(!drawable(bitmap));
    bitmap.pixels_size += 2;
    CHECK(drawable(bitmap));
    bitmap.signature = 0;
    CHECK(!drawable(bitmap));
}

static void test_shader_maps(void)
{
    struct bitmap_group groups[4];
    struct shader_model_maps first, second, third;
    int multipurpose = plain_bitmaps_add(&groups[0], 2);
    int base = plain_bitmaps_add(&groups[1], 1);
    int both = plain_bitmaps_add(&groups[2], 3);
    int last = plain_bitmaps_add(&groups[3], 1);
    int order;

    first = shader_of(base, multipurpose, NONE, NONE);
    second = shader_of(NONE, both, both, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &first);
    tag_add(SHADER_MODEL_GROUP_TAG, &first); /* a map two shaders share is listed once */
    tag_add(SHADER_MODEL_GROUP_TAG, &second);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 2);
    CHECK(order_of(multipurpose, 0) == _custom_edition_channels_multipurpose);
    CHECK(order_of(multipurpose, 1) == _custom_edition_channels_multipurpose);
    CHECK(order_of(base, 0) == NONE && order_of(both, 0) == NONE && order_of(last, 0) == NONE);
    map_unload();

    /* a base map or a reflection map of another shader keeps it as it is, whichever shader comes first */
    for (order = 0; order < 2; order++)
    {
        base = plain_bitmaps_add(&groups[0], 1);
        last = plain_bitmaps_add(&groups[1], 1);
        first = shader_of(base, NONE, NONE, last);
        second = shader_of(NONE, base, NONE, NONE);
        third = shader_of(NONE, last, NONE, NONE);
        tag_add(SHADER_MODEL_GROUP_TAG, order ? &second : &first);
        tag_add(SHADER_MODEL_GROUP_TAG, order ? &first : &second);
        tag_add(SHADER_MODEL_GROUP_TAG, &third);
        CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
        CHECK(listed() == 0);
        map_unload();
    }

    /* a missing map, and a handle to a tag of another kind */
    first = shader_of(NONE, 9, NONE, NONE);
    second = shader_of(NONE, 0, NONE, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &first);
    tag_add(SHADER_MODEL_GROUP_TAG, &second);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 0);
    map_unload();
}

static void test_hud_elements(void)
{
    struct bitmap_group sheet, shared, plain;
    struct bitmap_group_sequence sequences[3];
    struct bitmap_group_sprite sprites[3];
    struct unit_hud_interface_definition unit;
    struct auxilary_meter_definition meters[2];
    struct auxilary_overlay_definition overlay;
    struct weapon_hud_interface_elements weapon;
    struct weapon_hud_meter_element weapon_meters[2];
    struct weapon_hud_static_element weapon_static;
    int sheet_tag = plain_bitmaps_add(&sheet, 8);
    int shared_tag = plain_bitmaps_add(&shared, 2);
    int plain_tag = plain_bitmaps_add(&plain, 1);
    int pass;

    memset(sequences, 0, sizeof(sequences));
    memset(sprites, 0, sizeof(sprites));
    sequences[0].first_bitmap_index = 2; /* bitmaps 2 and 3 */
    sequences[0].bitmap_count = 2;
    sequences[1].sprites.count = 3; /* sprites cut from bitmaps 5, 5, and 6 */
    sequences[1].sprites.elements = sprites;
    sprites[0].bitmap_index = sprites[1].bitmap_index = 5;
    sprites[2].bitmap_index = 6;
    sheet.sequences.count = 3;
    sheet.sequences.elements = sequences;

    memset(meters, 0, sizeof(meters));
    meters[0].panel.meter.meter_bitmap.index = shared_tag;
    meters[0].panel.meter.sequence_index = NONE;
    meters[0].panel.background.interface_bitmap.index = NONE;
    meters[1].panel.meter.meter_bitmap.index = plain_tag;
    meters[1].panel.background.interface_bitmap.index = NONE;
    memset(&overlay, 0, sizeof(overlay));
    overlay.static_element.interface_bitmap.index = NONE;
    unit = empty_unit_hud();
    unit.shield_meter.meter.meter_bitmap.index = sheet_tag;
    unit.shield_meter.meter.sequence_index = 0;
    unit.auxilary_meters.count = 2;
    unit.auxilary_meters.elements = meters;
    unit.auxilary_panel.auxilary_overlays.count = 1;
    unit.auxilary_panel.auxilary_overlays.elements = &overlay;
    tag_add(UNIT_HUD_INTERFACE_DEFINITION_TAG, &unit);

    memset(&weapon, 0, sizeof(weapon));
    memset(weapon_meters, 0, sizeof(weapon_meters));
    memset(&weapon_static, 0, sizeof(weapon_static));
    weapon_meters[0].meter_element.meter_bitmap.index = NONE;
    weapon_meters[1].meter_element.meter_bitmap.index = sheet_tag;
    weapon_meters[1].meter_element.sequence_index = 1;
    weapon_static.static_element.interface_bitmap.index = NONE;
    weapon.meters.count = 2;
    weapon.meters.elements = weapon_meters;
    weapon.statics.count = 1;
    weapon.statics.elements = &weapon_static;
    tag_add(WEAPON_HUD_INTERFACE_GROUP_TAG, &weapon);

    /* a meter lists only the bitmaps of its own sequence */
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 7);
    CHECK(order_of(sheet_tag, 2) == _custom_edition_channels_hud_meter);
    CHECK(order_of(sheet_tag, 3) == _custom_edition_channels_hud_meter);
    CHECK(order_of(sheet_tag, 5) == _custom_edition_channels_hud_meter);
    CHECK(order_of(sheet_tag, 6) == _custom_edition_channels_hud_meter);
    CHECK(order_of(sheet_tag, 4) == NONE && order_of(sheet_tag, 7) == NONE);
    CHECK(order_of(shared_tag, 0) == _custom_edition_channels_hud_meter);
    CHECK(order_of(shared_tag, 1) == _custom_edition_channels_hud_meter);
    CHECK(order_of(plain_tag, 0) == _custom_edition_channels_hud_meter);
    custom_edition_bitmaps_dispose();

    /* each static element of a HUD keeps the bitmaps it draws as they are */
    for (pass = 0; pass < 8; pass++)
    {
        struct static_hud_element_definition *elements[8];
        elements[0] = &unit.background;
        elements[1] = &unit.shield_meter.background;
        elements[2] = &unit.health_meter.background;
        elements[3] = &unit.motion_sensor.background;
        elements[4] = &unit.motion_sensor.foreground;
        elements[5] = &overlay.static_element;
        elements[6] = &meters[1].panel.background;
        elements[7] = &weapon_static.static_element;
        elements[pass]->interface_bitmap.index = sheet_tag;
        elements[pass]->sequence_index = 1;
        CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
        CHECK(listed() == 5);
        CHECK(order_of(sheet_tag, 5) == NONE && order_of(sheet_tag, 6) == NONE);
        CHECK(order_of(sheet_tag, 2) == _custom_edition_channels_hud_meter);
        CHECK(order_of(plain_tag, 0) == _custom_edition_channels_hud_meter);
        elements[pass]->interface_bitmap.index = NONE;
        custom_edition_bitmaps_dispose();
    }

    /* a bitmap that is a multipurpose map and a meter has no one order, so it is kept */
    {
        struct shader_model_maps shader = shader_of(NONE, plain_tag, NONE, NONE);
        tag_add(SHADER_MODEL_GROUP_TAG, &shader);
        CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
        CHECK(listed() == 6 && order_of(plain_tag, 0) == NONE);
        custom_edition_bitmaps_dispose();
        tag_count--;
    }

    /* blocks that run past the tag cache: what can be read of them is listed */
    readable_elements = 2;
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(order_of(sheet_tag, 5) != NONE && order_of(sheet_tag, 6) == NONE);
    custom_edition_bitmaps_dispose();
    readable_elements = 1;
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 4);
    CHECK(order_of(sheet_tag, 2) != NONE && order_of(sheet_tag, 3) != NONE);
    CHECK(order_of(shared_tag, 0) != NONE && order_of(shared_tag, 1) != NONE);
    map_unload();
}

static void test_growth_and_failure(void)
{
    struct bitmap_group group, extra;
    struct shader_model_maps shader;
    int tag = plain_bitmaps_add(&group, 300), index;

    shader = shader_of(NONE, tag, NONE, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &shader);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 300);
    for (index = 0; index < 300; index++) CHECK(order_of(tag, index) == _custom_edition_channels_multipurpose);
    custom_edition_bitmaps_dispose();

    /* no memory for the list, at first and as it grows: the map fails to load, and then another loads */
    for (index = 0; index < 2; index++)
    {
        allocations_left = index;
        CHECK(!custom_edition_reordered_bitmaps_find(NULL, 0));
        custom_edition_bitmaps_dispose();
    }
    map_unload();
    tag = plain_bitmaps_add(&extra, 1);
    shader = shader_of(NONE, tag, NONE, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &shader);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 1);
    map_unload();
}

/* many shaders that name one large tag: the load gives up in place of looking every bitmap up for each of them */
static void test_listing_is_bounded(void)
{
    struct bitmap_group group;
    struct shader_model_maps reordered, plain;
    int tag = plain_bitmaps_add(&group, 1400);

    reordered = shader_of(NONE, tag, NONE, NONE);
    plain = shader_of(tag, NONE, NONE, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &reordered);
    tag_add(SHADER_MODEL_GROUP_TAG, &plain);
    CHECK(!custom_edition_reordered_bitmaps_find(NULL, 0));
    map_unload();

    /* the next map starts afresh */
    tag = plain_bitmaps_add(&group, 3);
    reordered = shader_of(NONE, tag, NONE, NONE);
    tag_add(SHADER_MODEL_GROUP_TAG, &reordered);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    CHECK(listed() == 3);
    map_unload();
}

static void test_pixels_arrive(void)
{
    static byte memory[4][16];
    struct bitmap_group group;
    struct bitmap_data bitmaps[3];
    struct shader_model_maps shader;
    int tag, before, other;

    memset(bitmaps, 0, sizeof(bitmaps));
    bitmaps[0].base_address = memory[0]; /* its old address: the cache has since given it to bitmap 1 */
    bitmaps[0].pixels_offset = 100;
    bitmaps[1].base_address = memory[0];
    bitmaps[1].pixels_offset = 200;
    bitmaps[2].base_address = memory[2];
    bitmaps[2].pixels_offset = 300;
    tag = plain_bitmaps_add(&group, 3);
    group.bitmaps.elements = bitmaps;

    /* no shader draws it as a multipurpose map yet */
    custom_edition_bitmap_pixels_arrived(NULL, 0, tag, 200, memory[0]);
    CHECK(rebuilds == 1 && rebuilt == &bitmaps[1]);
    CHECK(channels_pixels == memory[0] && channels_order == _custom_edition_channels_xbox);

    shader = shader_of(NONE, tag, NONE, NONE);
    other = tag_add(SHADER_MODEL_GROUP_TAG, &shader);
    CHECK(custom_edition_reordered_bitmaps_find(NULL, 0));
    custom_edition_bitmap_pixels_arrived(NULL, 0, tag, 300, memory[2]);
    CHECK(rebuilds == 2 && rebuilt == &bitmaps[2]);
    CHECK(channels_pixels == memory[2] && channels_order == _custom_edition_channels_multipurpose);

    /* pixels of no bitmap, and a handle that is not a bitmap tag's */
    before = channels_calls;
    custom_edition_bitmap_pixels_arrived(NULL, 0, tag, 300, memory[3]);
    custom_edition_bitmap_pixels_arrived(NULL, 0, tag, 999, memory[2]);
    custom_edition_bitmap_pixels_arrived(NULL, 0, other, 300, memory[2]);
    custom_edition_bitmap_pixels_arrived(NULL, 0, NONE, 300, memory[2]);
    CHECK(channels_calls == before && rebuilds == 2);

    /* the next map has the same handle and draws it as it is */
    before = forgets;
    map_unload();
    CHECK(forgets == before + 1);
    tag_add(BITMAP_GROUP_TAG, &group);
    custom_edition_bitmap_pixels_arrived(NULL, 0, tag, 300, memory[2]);
    CHECK(channels_order == _custom_edition_channels_xbox);
    map_unload();
}

int main(void)
{
    map_unload(); /* a map can fail before its bitmaps are listed */
    test_drawable();
    test_shader_maps();
    test_hud_elements();
    test_growth_and_failure();
    test_listing_is_bounded();
    test_pixels_arrive();
    puts("PASS");
    return 0;
}
"""


def engine_types() -> str:
    return "\n".join(
        [
            probe_source.enumeration(BITMAPS, "_bitmap_format_p8_bump"),
            probe_source.enumeration(BITMAPS, "_bitmap_linear_bit"),
            probe_source.enumeration(BITMAPS, "SHADER_MODEL_GROUP_TAG"),
            probe_source.enumeration(FORMATS, "_custom_edition_channels_hud_meter"),
            *(
                probe_source.structure(BITMAP_GROUP, name)
                for name in ("bitmap_data", "bitmap_group", "bitmap_group_sequence", "bitmap_group_sprite")
            ),
            *(
                probe_source.structure(BITMAPS, name)
                for name in (
                    "shader_model_maps",
                    "weapon_hud_interface_elements",
                    "weapon_hud_static_element",
                    "weapon_hud_meter_element",
                    "reordered_bitmap",
                    "custom_edition_bitmaps_globals",
                )
            ),
            # a list of 1,400 bitmaps takes most of this, so that the test is quick
            "#define MAXIMUM_LISTING_WORK 0x100000UL",
            "static struct custom_edition_bitmaps_globals custom_edition_bitmaps_globals;",
        ]
    )


def engine_functions() -> str:
    return "\n".join(
        probe_source.function(BITMAPS, name)
        for name in (
            "power_of_two",
            "bitmap_format_drawable",
            "custom_edition_bitmap_drawable",
            "reordered_bitmap_index",
            "reordered_bitmap_mark",
            "reordered_bitmaps_mark",
            "meter_bitmaps_mark",
            "static_bitmaps_mark",
            "unit_hud_meters_add",
            "unit_hud_statics_note",
            "weapon_hud_meters_add",
            "weapon_hud_statics_note",
            "custom_edition_bitmaps_verify",
            "custom_edition_reordered_bitmaps_find",
            "custom_edition_bitmaps_dispose",
            "custom_edition_bitmap_pixels_arrived",
        )
    )


@unittest.skipUnless(cc.available(), "needs a C compiler")
class CustomEditionBitmapTests(unittest.TestCase):
    def run_with(self, functions: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as temporary:
            unit = Path(temporary) / "probe.c"
            unit.write_text("\n".join([PRELUDE, engine_types(), FAKES, functions, CASES]), encoding="utf-8")
            program = cc.build([unit], output=Path(temporary) / "probe", sanitize=True)
            return subprocess.run([str(program)], capture_output=True, text=True, check=False)

    def test_bitmaps_are_verified_listed_and_reordered(self) -> None:
        result = self.run_with(engine_functions())
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "PASS"), result.stdout + result.stderr)

    def test_the_probe_notices_a_bitmap_reordered_though_drawn_as_it_is(self) -> None:
        listing = probe_source.function(BITMAPS, "custom_edition_reordered_bitmaps_find")
        broken = probe_source.mutated(listing, "shader->base_map.index", "NONE")
        result = self.run_with(probe_source.mutated(engine_functions(), listing, broken))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("listed() == 0", result.stdout)

    def test_the_probe_notices_a_list_without_a_limit(self) -> None:
        charge = "globals->listing_work += (unsigned long)globals->reordered_bitmap_count + 1;"
        result = self.run_with(probe_source.mutated(engine_functions(), charge, ""))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("!custom_edition_reordered_bitmaps_find", result.stdout)

    def test_the_probe_notices_a_texture_with_too_few_pixels(self) -> None:
        check = "bitmap->pixels_size >= bitmap_get_pixel_data_size(bitmap)"
        result = self.run_with(probe_source.mutated(engine_functions(), check, "TRUE"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("!drawable(bitmap)", result.stdout)


if __name__ == "__main__":
    unittest.main()
