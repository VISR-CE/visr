#!/usr/bin/env python3
"""A level's surface that no material has does not halt the game: it is drawn with the next material that has surfaces,
as it always was, or it is undrawn when no material follows it.

The class: a list walked beside another that must cover it. The triangles of every visible surface go into one
buffer, in order, and `structure_render_pass` walks the surfaces beside the lightmaps' materials to find each
material's run of them. A damaged or hand-edited map can leave surfaces with no material (a range cut to the level's
surfaces at load does too), past the last material, between two of them, or in a level with none.

The probe runs the real pass over a list of visible surfaces and prints each draw as the surfaces its triangles are.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

RENDER = "source/structures/structure_render.c"
PASS = "structure_render_pass"

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int  /* the game's long is 32 bits */
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
typedef unsigned char boolean;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
struct tag_block { long count; void *address; };
struct tag_reference { long index; };
struct bitmap_data { short index; };
struct vertex_buffer { long count; };
struct shader { struct { short type; } base; };
enum { _structure_material_coplanar_bit, _structure_material_fog_plane_bit };
struct structure_material
{
    struct tag_reference shader; short permutation_index; unsigned short flags; long first_surface_index;
    long surface_count; real_point3d centroid; long lighting; real_plane3d plane; short breakable_surface_index;
    struct vertex_buffer vertices;
};
struct structure_lightmap { short bitmap_index; struct tag_block materials; };
struct structure_bsp { struct tag_reference lightmap_group; struct tag_block lightmaps; };
static struct structure_bsp bsp;
static struct { real_vector3d fog_offset_vector; } structure_render_globals;
static real_vector3d zero_vector, *global_zero_vector3d = &zero_vector;
static void halt(char const *why) { printf("halt: %s\n", why); exit(3); }
static struct structure_bsp *global_structure_bsp_get(void) { return &bsp; }
static struct bitmap_data *bitmap_group_try_and_get_bitmap(long group, short index)
{ (void)group; (void)index; return NULL; }
static boolean breakable_surface_extant(short index) { return index == NONE; }
static boolean shader_type_is_transparent(short type) { return type != 0; }
static struct shader *structure_material_shader_try_and_get(struct structure_material *material)
{
    static struct shader opaque, transparent = { { 1 } };
    return material->shader.index == NONE ? NULL : material->shader.index ? &transparent : &opaque;
}
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index), sizeof(type)))
static void *element(struct tag_block *block, long index, size_t size)
{
    if (index < 0 || index >= block->count) halt("an element that is not the block's");
    return (char *)block->address + (size_t)index * size;
}
#define match_assert(file, line, expression) do { if (!(expression)) halt("assert " #line); } while (0)
#define match_vassert(file, line, expression, message) match_assert(file, line, expression)
'''

MAIN = r'''
static long visible[64];
static long visible_count;

static void draw(char const *kind, long first, long count, struct vertex_buffer const *vertices)
{
    long index;

    if (count <= 0 || first < 0 || first + count > visible_count) halt("triangles that are not the buffer's");
    printf("%s %d:", kind, vertices->count);
    for (index = first; index < first + count; index++) printf(" %d", visible[index]);
    printf("\n");
}
static void opaque(struct shader const *shader, short permutation, long buffer, long first, long count,
    struct vertex_buffer const *vertices)
{ (void)shader; (void)permutation; (void)buffer; draw("opaque", first, count, vertices); }
static void transparent(struct shader const *shader, short permutation, struct bitmap_data const *lightmap,
    long buffer, long first, long count, struct vertex_buffer const *vertices, real_point3d const *centroid,
    real_plane3d const *plane, real_vector3d const *offset, void const *lighting, unsigned long flags)
{
    (void)shader; (void)permutation; (void)lightmap; (void)buffer; (void)centroid; (void)plane; (void)offset;
    (void)lighting; (void)flags;
    draw("transparent", first, count, vertices);
}

/* probe LEVEL SURFACE...: LEVEL is a word per lightmap, split by '/', of FIRST+COUNT[t|n] materials split by ',' */
int main(int argc, char **argv)
{
    static struct structure_lightmap lightmaps[8];
    static struct structure_material materials[8][8];
    char const *cursor = argv[1];
    long name = 0;
    int index;

    bsp.lightmaps.address = lightmaps;
    for (bsp.lightmaps.count = 0; *cursor; )
    {
        struct structure_lightmap *lightmap = &lightmaps[bsp.lightmaps.count];

        lightmap->materials.address = materials[bsp.lightmaps.count++];
        while (*cursor && *cursor != '/')
        {
            struct structure_material *material =
                (struct structure_material *)lightmap->materials.address + lightmap->materials.count++;

            material->first_surface_index = strtol(cursor, (char **)&cursor, 10);
            material->surface_count = strtol(cursor, (char **)&cursor, 10);
            material->breakable_surface_index = NONE;
            material->vertices.count = name++;
            if (*cursor == 't') { material->shader.index = 1; cursor++; }
            if (*cursor == 'n') { material->shader.index = NONE; cursor++; }
            if (*cursor == ',') cursor++;
        }
        if (*cursor == '/') cursor++;
    }
    for (index = 2; index < argc; index++) visible[visible_count++] = atoi(argv[index]);
    structure_render_pass(visible, visible_count, 0, NULL, opaque, NULL, transparent);
    return 0;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(RENDER, PASS), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def draws(binary, level, surfaces):
    result = subprocess.run([str(binary), level, *map(str, surfaces)], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.splitlines()


# every surface has a material, so each is drawn once: the runs are the ones the original pass drew
@pytest.mark.parametrize("level,surfaces,expected", [
    ("0+3,3+2/5+3", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4", "opaque 2: 5 6 7"]),
    ("0+3,3+2/5+3", [1, 6, 7], ["opaque 0: 1", "opaque 2: 6 7"]),
    ("0+3,3+2t/5+3", range(8), ["opaque 0: 0 1 2", "transparent 1: 3 4", "opaque 2: 5 6 7"]),
    ("0+3,3+2n/5+3", range(8), ["opaque 0: 0 1 2", "opaque 2: 5 6 7"]),
    ("0+3,3+2/5+3/", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4", "opaque 2: 5 6 7"]),
    ("0+3,3+2/5+3", [], []),
], ids=["whole", "partly-visible", "transparent", "no-shader", "empty-last-lightmap", "nothing-visible"])
def test_a_covered_level_draws_every_visible_surface_with_its_material(binary, level, surfaces, expected):
    assert draws(binary, level, surfaces) == expected


@pytest.mark.parametrize("level,surfaces,expected", [
    ("0+3,3+2", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4"]),
    ("0+3,3+2", [6, 7], []),
    ("0+3,5+3", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4 5 6 7"]),
    ("0+3,5+3", [0, 4], ["opaque 0: 0", "opaque 1: 4"]),
    ("0+3,5+1t,6+2", range(8), ["opaque 0: 0 1 2", "transparent 1: 3 4 5", "opaque 2: 6 7"]),
    ("0+3/5+3", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4 5 6 7"]),
    ("2+3/5+3", range(8), ["opaque 0: 0 1 2 3 4", "opaque 1: 5 6 7"]),
    ("0+3,3+0,5+3", range(8), ["opaque 0: 0 1 2", "opaque 2: 3 4 5 6 7"]),
    ("0+3//3+5", range(8), ["opaque 0: 0 1 2", "opaque 1: 3 4 5 6 7"]),
    ("/", range(8), []),
    ("", range(8), []),
], ids=["past-the-last", "only-uncovered", "gap", "ends-in-a-gap", "gap-then-transparent", "gap-between-lightmaps",
        "before-the-first", "emptied-material", "lightmap-without-materials", "no-materials", "no-lightmaps"])
def test_a_surface_without_a_material_is_drawn_with_the_next_or_undrawn(binary, level, surfaces, expected):
    assert draws(binary, level, surfaces) == expected
