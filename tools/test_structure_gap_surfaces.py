#!/usr/bin/env python3
"""A level's surface that lies between two materials names vertices the material that draws it has.

`structure_render_pass` draws such a surface with the next material that has surfaces, so the check at load bounds its
vertices as it bounds that material's own. The class: a bound checked for the list an element belongs to, and read
through the list it is drawn with.

The probe runs the real checks over a level and then walks it as the pass does, for every single visible surface and
for all of them, and stops on a vertex the drawing material does not have.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
RENDER = "source/structures/structure_render.c"
CLAMP = "structure_material_surfaces_clamp"

PRELUDE = r'''
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int  /* the game's long is 32 bits */
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define MIN(a,b) ((a)>(b)?(b):(a))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define PIN(n,lo,hi) ((n)<(lo)?(lo):((n)>(hi)?(hi):(n)))
#define NUMBEROF(array) (sizeof(array)/sizeof((array)[0]))
#define MAXIMUM_VERTICES_PER_STRUCTURE_MATERIAL 64000
#define UNCOMPRESSED_ENVIRONMENT_VERTEX_SIZE 56
#define COMPRESSED_ENVIRONMENT_VERTEX_SIZE 32
#define UNCOMPRESSED_ENVIRONMENT_LIGHTMAP_VERTEX_SIZE 20
#define COMPRESSED_ENVIRONMENT_LIGHTMAP_VERTEX_SIZE 8
enum { _rasterizer_vertex_type_environment_uncompressed, _rasterizer_vertex_type_environment_compressed,
    _rasterizer_vertex_type_environment_lightmap_uncompressed, _rasterizer_vertex_type_environment_lightmap_compressed };
typedef unsigned char boolean;
typedef unsigned short word;
struct tag_block { long count; void *address; };
struct tag_data { long size; };
struct vertex_buffer { short type; long count; void *hardware_format; };
struct tag_validation { int corrections; };
struct structure_surface { word vertex_indices[3]; };
struct structure_material { long first_surface_index, surface_count; struct vertex_buffer vertices, lightmap_vertices;
    struct tag_data uncompressed_vertex_data, compressed_vertex_data; };
struct structure_lightmap { short bitmap_index; struct tag_block materials; };
struct structure_bsp { struct tag_block surfaces, lightmaps; };
static boolean tag_validate_custom_edition(struct tag_validation *validation) { (void)validation; return FALSE; }
static void structure_vertex_buffer_check(struct tag_validation *validation, struct vertex_buffer *vertices,
    boolean lightmap, short lightmap_index, short material_index)
{ (void)validation; (void)vertices; (void)lightmap; (void)lightmap_index; (void)material_index; }
static void tag_validate_correct(struct tag_validation *validation, char const *format, ...)
{
    va_list arguments;
    va_start(arguments, format);
    vfprintf(stderr, format, arguments);
    fprintf(stderr, "\n");
    va_end(arguments);
    validation->corrections++;
}
'''

MAIN = r'''
#define SURFACES 8

/* structure_render_pass's walk (test_structure_uncovered_surfaces.py runs the real one) */
static void pass(struct structure_bsp *bsp, long first, long end)
{
    struct structure_surface *surfaces = bsp->surfaces.address;
    long l, m, v;

    for (l = 0; l < bsp->lightmaps.count; l++)
    {
        struct structure_lightmap *lightmap = (struct structure_lightmap *)bsp->lightmaps.address + l;
        struct structure_material *materials = lightmap->materials.address;
        struct structure_material *last = materials + lightmap->materials.count - 1;

        if (!lightmap->materials.count || first >= end || first >= last->first_surface_index + last->surface_count)
            continue;
        for (m = 0; m < lightmap->materials.count; m++)
            for (; first < end && first < materials[m].first_surface_index + materials[m].surface_count; first++)
                for (v = 0; v < 3; v++)
                    if (surfaces[first].vertex_indices[v] >= materials[m].vertices.count)
                    {
                        printf("surface %d names vertex %d of %d\n", first, surfaces[first].vertex_indices[v],
                            materials[m].vertices.count);
                        exit(3);
                    }
    }
}

/* level: lightmaps separated by '/', materials by ',', each FIRST+COUNT:VERTICES; then each surface's vertex */
int main(int argc, char **argv)
{
    static struct structure_surface surfaces[SURFACES];
    static struct structure_lightmap lightmaps[4];
    static struct structure_material materials[4][4];
    struct structure_bsp bsp = { { SURFACES, surfaces }, { 0, lightmaps } };
    struct tag_validation validation = { 0 };
    long previous_surface_end = 0;
    long index;
    char *text = argv[1];
    char *lightmap_text;

    while ((lightmap_text = strsep(&text, "/")) != NULL)
    {
        struct structure_lightmap *lightmap = &lightmaps[bsp.lightmaps.count];
        char *material_text;

        lightmap->bitmap_index = NONE;
        lightmap->materials.address = materials[bsp.lightmaps.count++];
        while ((material_text = strsep(&lightmap_text, ",")) != NULL)
        {
            struct structure_material *material =
                (struct structure_material *)lightmap->materials.address + lightmap->materials.count++;
            if (sscanf(material_text, "%d+%d:%d", &material->first_surface_index, &material->surface_count,
                    &material->vertices.count) != 3) return 2;
            material->vertices.type = _rasterizer_vertex_type_environment_compressed;
            material->lightmap_vertices.type = _rasterizer_vertex_type_environment_lightmap_compressed;
            material->compressed_vertex_data.size = material->vertices.count * COMPRESSED_ENVIRONMENT_VERTEX_SIZE;
        }
    }
    for (index = 0; index < SURFACES; index++)
        surfaces[index].vertex_indices[index % 3] = (word)atoi(argv[2 + index]);

    for (index = 0; index < bsp.lightmaps.count; index++)
        structure_lightmap_materials_check(&validation, &bsp, (short)index, &previous_surface_end);
    pass(&bsp, 0, SURFACES);
    for (index = 0; index < SURFACES; index++) pass(&bsp, index, index + 1);

    printf("%d corrected:", validation.corrections);
    for (index = 0; index < SURFACES; index++) printf(" %d", surfaces[index].vertex_indices[index % 3]);
    printf("\n");
    return argc - argc;
}
'''


@pytest.fixture(scope="module")
def binary():
    parts = [PRELUDE, probe_source.function(SCHEMA, CLAMP).replace("long long", "int64_t"), probe_source.function(SCHEMA, "structure_material_check"),
             probe_source.function(SCHEMA, "structure_lightmap_materials_check"), MAIN]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="gnu11", extra_warnings=True, sanitize=True,
                 relaxed=["unused-function", "sign-compare"])
        yield output


@pytest.mark.parametrize("level,vertices,expected", [
    # a level in order, and one with surfaces in a gap whose vertices the next material has: as they are
    ("0+3:4,3+5:9", [3, 0, 3, 8, 8, 0, 8, 8], "0 corrected: 3 0 3 8 8 0 8 8"),
    ("0+3:4,5+3:9", [3, 0, 3, 8, 8, 0, 8, 8], "0 corrected: 3 0 3 8 8 0 8 8"),
    # surfaces no material follows are undrawn: whatever they name is left
    ("0+3:4,3+2:9", [3, 0, 3, 8, 8, 60000, 60000, 60000], "0 corrected: 3 0 3 8 8 60000 60000 60000"),
    ("0+3:4,5+3:9", [3, 0, 3, 9, 60000, 0, 8, 8], "2 corrected: 3 0 3 0 0 0 8 8"),
    ("0+3:4/5+3:9", [3, 0, 3, 9, 60000, 0, 8, 8], "2 corrected: 3 0 3 0 0 0 8 8"),
    # a material with no vertices takes no surface: the one after it does
    ("0+3:4,3+2:0,5+3:9", [3, 0, 3, 8, 9, 0, 8, 8], "2 corrected: 3 0 3 8 0 0 8 8"),
    ("0+3:4,5+0:0,5+3:9", [3, 0, 3, 8, 8, 0, 8, 8], "1 corrected: 3 0 3 8 8 0 8 8"),
    ("0+3:4,2+6:0", [3, 0, 3, 8, 8, 8, 8, 8], "1 corrected: 3 0 3 8 8 8 8 8"),
    # materials out of order: the surfaces past the last one's end are the next lightmap's
    ("5+3:9,0+3:4/7+1:2", [3, 0, 3, 8, 8, 8, 8, 8], "5 corrected: 3 0 3 0 0 0 0 0"),
], ids=["in-order", "gap", "past-the-last", "gap-past-the-next", "gap-between-lightmaps", "no-vertices",
        "no-vertices-after-a-gap", "no-vertices-last", "out-of-order"])
def test_every_surface_drawn_names_a_vertex_of_the_material_that_draws_it(binary, level, vertices, expected):
    result = subprocess.run([str(binary), level, *map(str, vertices)], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == expected, result.stderr
