#!/usr/bin/env python3
"""A level's material or mirror that names no shader, a material whose surfaces are not the level's, or a mirror whose
plane is no plane does not halt the game, and does not hide the level's other materials.

The class: a reference a map may leave empty, or a range a map may get wrong, that the game then follows without
asking. A level's material draws and lights its surfaces with its shader, and a mirror reflects as its shader says;
both fetch the shader tag with the index the map holds, and fetching a tag with no index halts. The map's own tools
never write such a level, so only a damaged or hand-edited map holds one.

A lightmap's materials are searched by their surfaces, in order (`structure_bsp_find_material_for_surface`), so a
correction must not move a material: emptying one to the start of the level's surfaces hides the materials around it,
and the search then ended on a material without the surface and halted. A material with no shader therefore keeps
its surfaces and is passed over where it is read, and a range that is not the level's is cut to the part that is.

The probe runs the real search, the real range correction and the real shader fetch of a material over a small
level with the damaged material first, in the middle and last in its lightmap, and the real mirror correction.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

SCHEMA = "port/linux/game/tag_schema_collision.c"
DEFINITIONS = "source/structures/structure_bsp_definitions.c"
DEFINITIONS_HEADER = "source/structures/structure_bsp_definitions.h"
REAL_MATH = "source/math/real_math.h"
SEARCH = "structure_bsp_find_material_for_surface"
CLAMP = "structure_material_surfaces_clamp"
FETCH = "structure_material_shader_try_and_get"
MIRRORS = "structure_cluster_mirrors_check"
READERS = (
    ("source/structures/structure_render.c", "structure_render_pass"),
    ("source/objects/object_lights.c", "light_particle"),
    ("source/objects/object_lights.c", "lights_distant_lighting_at_point"),
    ("port/linux/game/traced_shadow_casters.c", "world_send"),
)

PRELUDE = r'''
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define MIN(a,b) ((a)>(b)?(b):(a))
#define MAX(a,b) ((a)>(b)?(a):(b))
typedef unsigned char boolean;
struct tag_block { long count; void *address; };
struct tag_reference { long index; };
struct tag_validation { int corrections; };
struct shader { long index; };
struct structure_material { struct tag_reference shader; long first_surface_index; long surface_count; };
struct structure_lightmap { struct tag_block materials; };
struct structure_bsp { struct tag_block lightmaps; };
typedef float real;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
struct structure_mirror { real_plane3d plane; struct tag_reference shader; int name; };
struct structure_cluster_schema { struct tag_block mirrors; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)element((block), (index), sizeof(type)))
static void halt(char const *why) { printf("halt: %s\n", why); exit(3); }
static void *element(struct tag_block *block, long index, size_t size)
{
    if (index < 0 || index >= block->count) halt("an element that is not the block's");
    return (char *)block->address + (size_t)index * size;
}
#define match_assert(file, line, expression) do { if (!(expression)) halt("assert " #line); } while (0)
static struct shader *shader_definition_get(long index)
{
    static struct shader shader;
    if (index == NONE) halt("a tag fetched with no index");
    shader.index = index;
    return &shader;
}
static void tag_validate_correct(struct tag_validation *validation, char const *format, ...)
{
    va_list arguments;
    va_start(arguments, format);
    printf("corrected: ");
    vprintf(format, arguments);
    printf("\n");
    va_end(arguments);
    validation->corrections++;
}
'''

MAIN = r'''
#define SURFACES 30

/* three lightmaps of three materials of ten surfaces each would be the
whole level; the damaged material is in the middle lightmap, so the search
crosses a lightmap on each side of it */
int main(int argc, char **argv)
{
    char kind = argc > 1 ? argv[1][0] : 's';
    int where = argc > 2 ? atoi(argv[2]) : 0;
    struct tag_validation validation = { 0 };
    struct structure_material before[1] = { { { 5 }, 0, 10 } };
    struct structure_material materials[3] = { { { 6 }, 10, 10 }, { { 7 }, 20, 10 }, { { 8 }, 30, 10 } };
    struct structure_material after[1] = { { { 9 }, 40, 10 } };
    struct structure_lightmap lightmaps[3] = { { { 1, before } }, { { 3, materials } }, { { 1, after } } };
    struct structure_bsp bsp = { { 3, lightmaps } };
    struct structure_mirror mirrors[3] = {
        { { { 0, 0, 1 }, 0 }, { 11 }, 'a' }, { { { 0, 1, 0 }, 0 }, { kind == 's' || kind == 'p' ? 12 : NONE }, 'b' },
        { { { 1, 0, 0 }, 0 }, { 13 }, 'c' } };
    struct structure_cluster_schema cluster = { { 3, mirrors } };
    long total = 50;
    long surface;
    long found = 0;
    long index;

    if (kind == 'n') materials[where].shader.index = NONE;        /* no shader */
    if (kind == 'l') materials[where].surface_count = 100000;     /* runs past the level's surfaces */
    if (kind == 'b') { materials[where].first_surface_index -= 2000000000; materials[where].surface_count += 2000000000; }
    if (kind == 'w') materials[where].first_surface_index = 2000000000;  /* nowhere in the level */
    if (kind == 'm') materials[where].surface_count = -3;         /* a count that is no count */

    if (kind == 'p' && where == 0) mirrors[1].plane.n.i = NAN;    /* a plane that is no plane */
    if (kind == 'p' && where == 1) mirrors[1].plane.n.j = INFINITY;
    if (kind == 'p' && where == 2) mirrors[1].plane.n.j = 0;
    if (kind == 'p' && where == 3) mirrors[1].plane.n.j = 1e30f;
    if (kind == 'p' && where == 4) mirrors[1].plane.d = NAN;
    if (kind == 'p' && where == 5) mirrors[1].plane.n.j = 0.70710678f; /* a view along it has no direction */
    if (kind == 'p' && where == 6) mirrors[1].plane.n.j = 1.001f;      /* not quite a unit, but a plane */
    if (kind == 'p' && where == 7) mirrors[1].plane.n.j = 0.95f;

    for (index = 0; index < 3; index++)
    {
        if (structure_material_surfaces_clamp(&materials[index], total)) validation.corrections++;
    }
    structure_cluster_mirrors_check(&validation, &cluster, 0);

    for (surface = 0; surface < total; surface++)
    {
        short lightmap_index, material_index;
        if (structure_bsp_find_material_for_surface(&bsp, surface, &lightmap_index, &material_index))
        {
            struct structure_material *material = TAG_BLOCK_GET_ELEMENT(
                &TAG_BLOCK_GET_ELEMENT(&bsp.lightmaps, lightmap_index, struct structure_lightmap)->materials,
                material_index, struct structure_material);
            if (surface < material->first_surface_index ||
                surface >= material->first_surface_index + material->surface_count)
            {
                halt("the search found a material without the surface");
            }
            found++;
        }
    }
    printf("found %ld of %ld\n", found, total);
    for (index = 0; index < 3; index++)
    {
        struct shader *shader = structure_material_shader_try_and_get(&materials[index]);
        printf("material %ld: %ld from %ld, %s\n", index, materials[index].surface_count,
            materials[index].first_surface_index, shader ? "drawn" : "passed over");
    }
    for (index = 0; index < cluster.mirrors.count; index++)
    {
        struct structure_mirror *mirror = (struct structure_mirror *)cluster.mirrors.address + index;
        printf("mirror %c shader %ld\n", mirror->name, shader_definition_get(mirror->shader.index)->index);
    }
    printf("corrections %d\n", validation.corrections);
    return 0;
}
'''

POSITIONS = (0, 1, 2)


@pytest.fixture(scope="module")
def binary():
    parts = [
        PRELUDE,
        "#define long int  /* the game's long is 32 bits */\n#define __inline static",
        probe_source.inline(REAL_MATH, "dot_product3d"),
        probe_source.function(REAL_MATH, "valid_real"),
        probe_source.function(REAL_MATH, "square_root"),
        "#undef __inline\n#undef long",
        probe_source.macro(DEFINITIONS_HEADER, FETCH),
        probe_source.function(SCHEMA, CLAMP),
        probe_source.macro(SCHEMA, "MIRROR_NORMAL_COLLAPSE_MARGIN"),
        probe_source.macro(SCHEMA, "MAXIMUM_MIRROR_NORMAL_LENGTH_SQUARED"),
        probe_source.macro(SCHEMA, "MIRROR_CLIP_PLANE_NUDGE"),
        probe_source.macro(SCHEMA, "MIRROR_CLIP_PLANE_NUDGE_MARGIN"),
        probe_source.function(SCHEMA, "mirror_plane_reflects"),
        probe_source.function(SCHEMA, MIRRORS),
        probe_source.function(DEFINITIONS, SEARCH),
        MAIN,
    ]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.c"
        output = Path(folder) / "probe"
        path.write_text("\n".join(parts), encoding="latin-1")
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-function"])
        yield output


def run(binary, kind, where=0):
    result = subprocess.run([str(binary), kind, str(where)], capture_output=True, text=True,
                            timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
    return [line for line in result.stdout.splitlines() if not line.startswith("corrected: ")]


def materials(lines):
    return [line for line in lines if line.startswith("material ")]


STOCK_MATERIALS = ["material 0: 10 from 10, drawn", "material 1: 10 from 20, drawn", "material 2: 10 from 30, drawn"]


def test_a_level_whose_materials_and_mirrors_are_sound_is_left_alone(binary):
    assert run(binary, "stock") == ["found 50 of 50"] + STOCK_MATERIALS + [
        "mirror a shader 11", "mirror b shader 12", "mirror c shader 13", "corrections 0"]


@pytest.mark.parametrize("where", POSITIONS)
def test_a_material_without_a_shader_keeps_its_surfaces_and_is_passed_over(binary, where):
    lines = run(binary, "noshader", where)
    assert lines[0] == "found 50 of 50"
    expected = list(STOCK_MATERIALS)
    expected[where] = expected[where].replace("drawn", "passed over")
    assert materials(lines) == expected
    assert lines[-1] == "corrections 1", "only the mirror is corrected: the material's surfaces stay where they are"


@pytest.mark.parametrize("where", POSITIONS)
@pytest.mark.parametrize("kind", ["long", "before"])
def test_a_range_partly_outside_the_level_is_cut_and_every_surface_is_still_found(binary, kind, where):
    lines = run(binary, kind, where)
    assert lines[0] == "found 50 of 50"
    first = 10 + 10 * where
    cut = f"material {where}: {50 - first} from {first}, drawn" if kind == "long" else \
        f"material {where}: {first + 10} from 0, drawn"
    expected = list(STOCK_MATERIALS)
    expected[where] = cut
    assert materials(lines) == expected


@pytest.mark.parametrize("where", POSITIONS)
@pytest.mark.parametrize("kind", ["wild", "minus"])
def test_a_range_with_nothing_of_the_level_is_empty_and_the_search_does_not_halt(binary, kind, where):
    lines = run(binary, kind, where)
    emptied = materials(lines)[where]
    assert emptied.startswith(f"material {where}: 0 from "), emptied
    found = int(lines[0].split()[1])
    # (nothing says where a range with no surface of the level belonged, so the materials the search passes on its
    # way may be hidden with it: those surfaces are then not lit by a lightmap, which is all the search is for. What
    # is found is checked by the probe to hold the surface, and nothing halts.)
    assert 10 <= found <= 40, lines[0]
    if kind == "minus":
        assert found == 40, "a material emptied where it stands hides no other material"


def test_a_mirror_without_a_shader_is_dropped(binary):
    lines = run(binary, "noshader", 1)
    assert [line for line in lines if line.startswith("mirror ")] == ["mirror a shader 11", "mirror c shader 13"]


@pytest.mark.parametrize("where", range(6), ids=["nan", "infinite", "zero", "long", "nan-distance", "half"])
def test_a_mirror_whose_plane_is_no_plane_is_dropped(binary, where):
    lines = run(binary, "plane", where)
    assert [line for line in lines if line.startswith("mirror ")] == ["mirror a shader 11", "mirror c shader 13"]
    assert lines[-1] == "corrections 1"


@pytest.mark.parametrize("where", [6, 7], ids=["long", "short"])
def test_a_mirror_whose_normal_is_not_quite_a_unit_is_left_alone(binary, where):
    lines = run(binary, "plane", where)
    assert [line for line in lines if line.startswith("mirror ")] == [
        "mirror a shader 11", "mirror b shader 12", "mirror c shader 13"]
    assert lines[-1] == "corrections 0"


@pytest.mark.parametrize("path,name", READERS)
def test_every_reader_of_a_material_shader_asks_first(path, name):
    probe_source.assert_reaches(path, name, FETCH + "(", depth=1)
