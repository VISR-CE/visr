"""Results the game leaves partly or wholly unwritten hold a defined value.

Bug class: a local whose unwritten bytes are read. What the function returns, saves, draws or decides then depends
on what an earlier call left on the stack, so it differs between two builds and can differ between two runs.

Each probe compiles the production function with `-ftrivial-auto-var-init=pattern`, which fills every local that has
no initializer with 0xAA (floats included), calls it on the path that used to leave a value unwritten and checks what
comes out. A new instance gets its own probe here; tools/sim_determinism_check.py is the whole-game check.
"""
from pathlib import Path
import subprocess
import tempfile

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
HS_RUNTIME = ROOT / "source/hs/hs_runtime.c"
SCENARIO = ROOT / "source/scenario/scenario.c"
VEHICLES = ROOT / "source/units/vehicles.c"

COMMON = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int32_t
typedef float real;
typedef unsigned char byte;
typedef unsigned char boolean;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define FLAG(bit) (1u << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define csmemset memset
#define csmemcmp memcmp
#define match_assert(file, line, expression) \
	do { if (!(expression)) { printf("halt: %s\n", #expression); exit(3); } } while (0)
#define match_vassert(file, line, expression, message) match_assert(file, line, expression)
#define CHECK(condition) do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); failures++; } } while (0)
static int failures;
"""


def run(program):
    """builds a probe with every uninitialized local filled with the pattern, at -O0 and -O2, and runs it"""
    if not cc.available():
        pytest.skip("A C compiler is required")
    with tempfile.TemporaryDirectory(prefix="unset-values-") as directory:
        source = Path(directory) / "probe.c"
        source.write_text(COMMON + program)
        for optimization in ("-O0", "-O2"):
            binary = Path(directory) / f"probe{optimization}"
            cc.build([source], output=binary, options=[optimization, "-ftrivial-auto-var-init=pattern"],
                     relaxed=["unused-function", "unused-variable", "unused-but-set-variable", "uninitialized",
                              "sometimes-uninitialized", "unknown-pragmas", "multichar"])
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
            assert result.returncode == 0, f"{optimization}: {result.stdout}{result.stderr}"


SCRIPT_RESULTS = r"""
struct hs_stack_frame { long expression_index; };
struct hs_thread_datum { struct hs_stack_frame *stack; };
struct hs_syntax_node { short type; long data; long next_node_index; };
static struct hs_stack_frame frame;
static struct hs_thread_datum thread = { &frame };
static struct hs_syntax_node node = { 0, 0, NONE };
static struct hs_thread_datum *hs_thread_get(long index) { (void)index; return &thread; }
static struct hs_syntax_node *hs_syntax_get(long index) { (void)index; return &node; }
static short const hs_type_sizes[] = { 0, 0, 0, 0, 0, 1, 4, 2, 4 };
static long arguments_value[2];
static long *hs_arguments_evaluate(long index, short count, short const *types, boolean initialize)
{ (void)index; (void)count; (void)types; (void)initialize; return arguments_value; }
static long cells[8];
static int cell_count;
static void *hs_stack_allocate(long index, long size) { (void)index; (void)size; return &cells[cell_count++]; }
static void hs_evaluate(long index, long expression, long *result) { (void)index; (void)expression; (void)result; }
static long returned;
static void hs_return(long index, long value) { (void)index; returned = value; }
static long bits(real value) { long result; memcpy(&result, &value, sizeof(result)); return result; }
#define HS_TYPE_IS_ENUM(type) FALSE
PRODUCTION
int main(void)
{
	/* a boolean cell is 0 or 1 and a short's is its low word, with nothing above */
	CHECK(hs_long_to_boolean(0) == 1);
	CHECK(hs_long_to_boolean(0x12345678) == 0);
	CHECK(hs_short_to_boolean(0x12340000) == 1);
	CHECK(hs_real_to_short(bits(5.5f)) == 5);
	CHECK(hs_real_to_short(bits(-1.0f)) == 0xFFFF);
	CHECK(hs_long_to_short(0x12345678) == 0x5678);
	node.type = _hs_type_long_integer;
	arguments_value[0] = arguments_value[1] = 0x12345678;
	hs_evaluate_equality(_hs_function_equal, 0, FALSE);
	CHECK(returned == 1);
	hs_evaluate_equality(_hs_function_not_equal, 0, FALSE);
	CHECK(returned == 0);
	hs_evaluate_inequality(_hs_function_gte, 0, FALSE);
	CHECK(returned == 1);
	hs_evaluate_inequality(_hs_function_gt, 0, FALSE);
	CHECK(returned == 0);
	/* and, or with no argument left: the value it starts from */
	hs_evaluate_logical(_hs_function_and, 0, TRUE);
	CHECK(returned == 1);
	cell_count = 0;
	hs_evaluate_logical(_hs_function_or, 0, TRUE);
	CHECK(returned == 0);
	return failures != 0;
}
"""


def test_script_results_carry_no_stack_bytes():
    """a script's boolean and short results are copied whole into thread stacks and globals, and so into saves"""
    production = "\n".join([
        probe_source.enumeration(ROOT / "source/hs/hs.h", "_hs_type_boolean"),
        probe_source.enumeration(ROOT / "source/hs/hs.h", "_hs_function_equal"),
        probe_source.macro(HS_RUNTIME, "HS_EVALUATE_INEQUALITY"),
        *(probe_source.function(HS_RUNTIME, name) for name in (
            "hs_long_to_boolean", "hs_short_to_boolean", "hs_real_to_short", "hs_long_to_short",
            "hs_evaluate_equality", "hs_evaluate_inequality", "hs_evaluate_logical")),
    ])
    run(SCRIPT_RESULTS.replace("PRODUCTION", production))


FOG = r"""
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real red, green, blue; } real_rgb_color;
struct sky_atmospheric_fog { real_rgb_color color; real maximum_density, start_distance, opaque_distance; };
struct sky { struct sky_atmospheric_fog outdoor_fog, indoor_fog; struct { long index; } indoor_fog_screen; };
struct tag_reference { long index; };
struct render_fog { real_rgb_color atmospheric_color; real atmospheric_maximum_density, atmospheric_minimum_distance,
	atmospheric_maximum_distance, screen_external_intensity; };
static struct { struct { long count; } sky_references; } scenario, *global_scenario = &scenario;
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)NULL)
#define _ReadWriteBarrier()
static struct sky *sky_definition_get(long index) { (void)index; return NULL; }
static struct sky *scenario_get_sky(short index) { (void)index; return NULL; } /* a map with no sky */
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *result)
{ result->i = b->x - a->x; result->j = b->y - a->y; result->k = b->z - a->z; }
static real square_root(real value) { return sqrtf(value); }
static void interpolate_scalar(real *value, real target, real step) { (void)step; *value = target; }
static void interpolate_real_rgb_color(real_rgb_color *value, real_rgb_color const *target, real step)
{ (void)step; *value = *target; }
static struct { STATE atmospheric_fog[4]; } globals, *scenario_globals = &globals;
FUNCTION
int main(void)
{
	static struct render_fog const none;
	real_point3d camera = { 1.0f, 2.0f, 3.0f };
	int sky_index;
	for (sky_index = NONE; sky_index <= 0; sky_index++)
	{
		struct render_fog fog;
		memset(&fog, 0x55, sizeof(fog));
		scenario_get_atmospheric_fog(NONE, (short)sky_index, &camera, &fog);
		CHECK(!memcmp(&fog, &none, sizeof(fog)));
	}
	return failures != 0;
}
"""


def test_a_view_of_no_player_on_a_map_with_no_sky_has_no_fog():
    program = FOG.replace("STATE", probe_source.block(ROOT / "source/scenario/scenario.h", "struct atmospheric_fog_state"))
    run(program.replace("FUNCTION", probe_source.function(SCENARIO, "scenario_get_atmospheric_fog")))


VEHICLE = r"""
VEHICLE_TYPES
typedef struct { real x, y, z; } real_point3d;
struct mass_point_datum { unsigned int flags; real_point3d position; };
struct powered_mass_point_datum { real antigrav_fraction; };
struct vehicle_definition { short vehicle_type; };
/* every type the game knows fills its mass points (flags 0 and the position, as physics_update does) */
#define FILL { (void)vehicle_index; memset(mass_points, 0, 32 * sizeof(*mass_points)); (void)state; }
static void update_human_tank_physics(long vehicle_index, struct mass_point_datum *mass_points, struct powered_mass_point_datum *state) FILL
static void update_human_jeep_physics(long vehicle_index, struct mass_point_datum *mass_points, struct powered_mass_point_datum *state) FILL
static void update_human_boat_physics(long vehicle_index, struct mass_point_datum *mass_points, struct powered_mass_point_datum *state) FILL
static void update_human_plane_physics(long vehicle_index, struct powered_mass_point_datum *state, struct mass_point_datum *mass_points) FILL
static void update_alien_scout_physics(long vehicle_index, real steering, struct powered_mass_point_datum *state, struct mass_point_datum *mass_points) { (void)steering; FILL }
static void update_alien_fighter_physics(long vehicle_index, struct powered_mass_point_datum *state, struct mass_point_datum *mass_points) FILL
static void update_turret_physics(long vehicle_index, struct mass_point_datum *mass_points) { void *state = NULL; FILL }
static void update(short type)
{
	struct mass_point_datum mass_points[32];
	struct powered_mass_point_datum powered_mass_points[32];
	struct vehicle_definition vehicle = { type }, *definition = &vehicle;
	long vehicle_index = 0;
	real steering_angle = 0.0f;
	int index;

	SWITCH
	for (index = 0; index < 32; index++)
		CHECK(mass_points[index].flags == 0);
}
int main(void)
{
	int type;
	for (type = -1; type <= NUMBER_OF_VEHICLE_TYPES; type++)
		update((short)type);
	return failures != 0;
}
"""


def test_a_vehicle_of_no_known_type_has_no_mass_point_flags():
    """compute_airborne_ticks and the slipping and crashing effects read the flags of every vehicle that has physics"""
    program = VEHICLE.replace("VEHICLE_TYPES", probe_source.enumeration(VEHICLES, "NUMBER_OF_VEHICLE_TYPES"), 1)
    run(program.replace("SWITCH", probe_source.block(
        VEHICLES, "switch (definition->vehicle_type)\n\t\t{\n\t\tcase _vehicle_type_human_tank:\n\t\t\tupdate_human_tank_physics(")))
