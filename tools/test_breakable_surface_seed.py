"""Breaking glass must not halt the game on a map whose breakable surface names another one's collision surface.

Bug class: a reachable assertion on map data. An explosion, and a break a cooperative host sends, start the effect at
the collision surface stored in the map's breakable surface; shipped builds halt on a failed assertion. The probe
compiles the game's own `breakable_surface_effect` down to where it starts to visit surfaces.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/physics/breakable_surfaces.c"
FIRST_VISIT = "while (surface_queue_read_index<surface_queue_write_index)"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
typedef float real;
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define PIN(v, low, high) ((v) < (low) ? (low) : (v) > (high) ? (high) : (v))
#define MAXIMUM_BREAKABLE_SURFACE_QUEUE_SIZE 8
#define MAXIMUM_VERTICES_PER_COLLISION_SURFACE 8
#define MAXIMUM_PARTICLE_EFFECTS_PER_BREAKABLE_SURFACE_DEFINITION 2
#define match_assert(file, line, condition) \
	do { if (!(condition)) { printf("halted: %s\n", #condition); exit(3); } } while (0)
struct tag_block { long count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
typedef struct { real x, y; } real_point2d;
typedef struct { real x, y, z; } real_point3d;
typedef real_point3d real_vector3d;
typedef struct { real_vector3d n; real d; } real_plane3d;
typedef struct { real x0, x1, y0, y1; } real_rectangle2d;
typedef struct { real x0, x1, y0, y1, z0, z1; } real_rectangle3d;
struct damage_data { real_point3d epicenter; };
struct collision_surface { short material_index; unsigned char breakable_surface_index; };
struct collision_bsp { struct tag_block surfaces; };
struct structure_collision_material { short runtime_physics_material_type; };
struct structure_bsp { struct tag_block collision_materials; };
struct breakable_surface { struct tag_block particle_effects; };
struct material_definition { struct breakable_surface breakable_surface; };
struct game_globals { struct tag_block materials; };

/* surfaces 0 and 1 are the glass of breakable surface 0, surface 2 that of breakable surface 1 */
static struct collision_surface surfaces[] = { { 0, 0 }, { 0, 0 }, { 0, 1 } };
static struct collision_bsp collision = { { 3, surfaces } };
static struct structure_collision_material collision_material;
static struct structure_bsp structure = { { 1, &collision_material } };
static struct material_definition material;
static struct game_globals game = { { 1, &material } };
static struct structure_bsp *global_structure_bsp_get(void) { return &structure; }
static struct collision_bsp *global_collision_bsp_get(void) { return &collision; }
static struct game_globals *scenario_get_game_globals(void) { return &game; }
static boolean collision_bsp_valid_surface_index(struct collision_bsp *bsp, long index)
{
	return index >= 0 && index < bsp->surfaces.count;
}
static boolean breakable_surface_effect_enabled = TRUE;
static boolean warned_about_breakable_surfaces;
static int warnings, effects;
static long started_at;
enum { _error_silent };
#define error(...) (++warnings)
#define BREAKABLE_SURFACE_EFFECT_STARTS (++effects, started_at = surface_queue[0])

PRODUCTION

#define EXPECT(condition) do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); return 1; } } while (0)
int main(void)
{
	struct damage_data damage = { { 0, 0, 0 } };

	/* a seed of the surface that breaks starts its effect there */
	breakable_surface_effect(0, &damage, 1);
	EXPECT(effects == 1 && started_at == 1 && warnings == 0);
	/* another breakable surface's: no effect, and one warning however many break */
	breakable_surface_effect(0, &damage, 2);
	breakable_surface_effect(1, &damage, 0);
	EXPECT(effects == 1 && warnings == 1);
	/* and the next good one still has its effect */
	breakable_surface_effect(1, &damage, 2);
	EXPECT(effects == 2 && started_at == 2);
	puts("ok");
	return 0;
}
"""


def effect_down_to_its_first_visit() -> str:
    body = probe_source.function(SOURCE, "breakable_surface_effect")
    return body[:body.index(FIRST_VISIT)] + "BREAKABLE_SURFACE_EFFECT_STARTS;\n\t}\n}\n"


def test_a_seed_that_is_another_breakable_surfaces_breaks_with_no_effect():
    with tempfile.TemporaryDirectory() as tmp:
        source, program = Path(tmp) / "probe.c", Path(tmp) / "probe"
        source.write_text(PROBE.replace("PRODUCTION", effect_down_to_its_first_visit()))
        cc.build([source], output=program, port_stubs=True,
                 relaxed=["unused-function", "unused-variable", "unused-but-set-variable"])
        result = subprocess.run([str(program)], capture_output=True, text=True)
        assert result.returncode == 0 and result.stdout.strip() == "ok", result.stdout + result.stderr
