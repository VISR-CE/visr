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
HS_EXTERNAL = ROOT / "source/hs/hs_library_external.c"
HS_RUNTIME = ROOT / "source/hs/hs_runtime.c"
PROFILE = ROOT / "source/cseries/profile.c"
SCENARIO = ROOT / "source/scenario/scenario.c"
SHADOWS = ROOT / "source/rasterizer/xbox/rasterizer_xbox_shadows.c"
SOUND_CLASSES = ROOT / "source/sound/sound_classes.c"
UNITS = ROOT / "source/units/units.c"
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


# the script functions for which an empty string means everything
MATCHING_FUNCTIONS = (
    (HS_EXTERNAL, "hs_object_iterate_names_containing"), (HS_EXTERNAL, "hs_object_set_permutation"),
    (UNITS, "vehicle_scripting_find_available_seats"),
    (SOUND_CLASSES, "debug_sound_classes_enable"), (SOUND_CLASSES, "debug_sound_classes_set_distances"),
    (SOUND_CLASSES, "debug_sound_classes_set_wet"), (SOUND_CLASSES, "sound_class_set_gain"),
    (PROFILE, "profile_sections_activation"),
)

MATCHING = r"""
/* three of everything: "first", "alpha" and "last" */
#define csstrlen strlen
#define csstrcmp strcmp
#define csstrcpy strcpy
#define _stricmp strcmp
#define strlwr(string) ((void)(string))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
struct tag_block { long count; void *address; };
struct scenario_object_name { char name[32]; };
struct model_region { char name[32]; };
struct unit_seat { unsigned long flags; char label[32]; };
struct scenario { struct tag_block object_names; };
struct model { struct tag_block regions; };
struct object_datum { long definition_index; };
struct object_definition { struct { struct { long index; } model; } object; };
struct unit_datum { long definition_index; };
struct unit_definition { struct { struct tag_block seats; } unit; };
struct sound_class { real minimum_distance, maximum_distance, wet_gain; boolean disabled; };
struct sound_class_datum { real desired_gain; short ticks; };
struct profile_section { char const *name; boolean active; };
enum { _unit_seat_driver_bit = 2, _unit_seat_gunner_bit = 3 };
enum { NUMBER_OF_SOUND_CLASSES = 3 };
static struct scenario_object_name names[3] = { { "first" }, { "alpha" }, { "last" } };
static struct unit_seat seats[3] = { { 0, "first" }, { 0, "alpha" }, { 0, "last" } };
static struct scenario scenario = { { 3, names } };
static struct model model = { { 3, names } };
static struct object_datum object;
static struct object_definition object_definition;
static struct unit_datum unit;
static struct unit_definition unit_definition = { { { 3, seats } } };
static char const *sound_class_names[] = { "first", "alpha", "last" };
static struct sound_class sound_classes[3];
static struct sound_class_datum sound_class_data[3];
static struct profile_section sections[3] = { { "first", 0 }, { "alpha", 0 }, { "last", 0 } };
static struct { short section_count; struct profile_section *sections[3]; } profile_globals =
	{ 3, { &sections[0], &sections[1], &sections[2] } };
static struct scenario *global_scenario_get(void) { return &scenario; }
static struct model *model_definition_get(long index) { (void)index; return &model; }
static struct object_datum *object_get(long index) { (void)index; return &object; }
static struct object_definition *object_definition_get(long index) { (void)index; return &object_definition; }
static struct unit_datum *unit_get(long index) { (void)index; return &unit; }
static struct unit_definition *unit_definition_get(long index) { (void)index; return &unit_definition; }
static boolean unit_seat_filled(long index, short seat) { (void)index; (void)seat; return FALSE; }
static struct sound_class *sound_class_get(short index) { return &sound_classes[index]; }
static struct sound_class_datum *sound_class_datum_get(short index) { return &sound_class_data[index]; }
static boolean string_has_prefix(char const *string, char const *prefix)
{ return !strncmp(string, prefix, strlen(prefix)); }
static int permutes, permuted_region;
static void object_permute_region(long index, char const *permutation, short region, boolean permute)
{ (void)index; (void)permutation; (void)permute; permutes++; permuted_region = region; }
static int named;
static void name_matched(short index) { (void)index; named++; }
FUNCTIONS
static void check_matches(char const *name, int count, int region)
{
	short seat_indices[3];
	int disabled = 0, distances = 0, wet = 0, gains = 0, active = 0, index;

	named = 0;
	hs_object_iterate_names_containing(name, name_matched);
	CHECK(named == count);
	permutes = 0;
	hs_object_set_permutation(0, name, "red");
	CHECK(permutes == (count != 0) && (!permutes || permuted_region == region));
	CHECK(vehicle_scripting_find_available_seats(0, name, NONE, seat_indices, 3) == count);
	memset(sound_classes, 0, sizeof(sound_classes));
	memset(sound_class_data, 0, sizeof(sound_class_data));
	for (index = 0; index < 3; index++)
		sections[index].active = FALSE;
	debug_sound_classes_enable(name, FALSE);
	debug_sound_classes_set_distances(name, 1.f, 2.f);
	debug_sound_classes_set_wet(name, 0.5f);
	sound_class_set_gain(name, 1.f, 30);
	profile_sections_activation(name, TRUE);
	for (index = 0; index < 3; index++)
	{
		disabled += sound_classes[index].disabled != 0;
		distances += sound_classes[index].maximum_distance != 0.f;
		wet += sound_classes[index].wet_gain != 0.f;
		gains += sound_class_data[index].ticks != 0;
		active += sections[index].active != 0;
	}
	CHECK(disabled == count);
	CHECK(distances == count);
	CHECK(wet == count);
	CHECK(gains == count);
	CHECK(active == count);
}
"""

SCRIPT_ARGUMENTS = r"""
/* a script's string is an address in a long */
#undef long
struct hs_stack_frame { long expression_index; };
struct hs_thread_datum { struct hs_stack_frame *stack; };
struct hs_syntax_node { short type; long data; long next_node_index; };
#define match_hs_assert(file, line, thread_index, expression, message) CHECK(expression)
static struct hs_stack_frame frames[2] = { { 0 }, { 3 } };
static struct hs_thread_datum threads[2] = { { &frames[0] }, { &frames[1] } };
/* (function <if> <long>), and the if: (if <condition> <then>), with no else */
static struct hs_syntax_node nodes[] = {
	{ 0, 1, NONE }, { 0, 0, 2 }, { _hs_type_string, 0, 7 },
	{ 0, 4, NONE }, { 0, 0, 5 }, { _hs_type_boolean, 0, 6 }, { _hs_type_string, 0, NONE },
	{ _hs_type_long_integer, 0, NONE },
};
char const *_hs_type_string_default = "";
static char hs_missing_string[1];
static struct hs_thread_datum *hs_thread_get(long index) { return &threads[index]; }
static struct hs_syntax_node *hs_syntax_get(long index) { return &nodes[index]; }
static long cells[2][8];
static int cell_count[2];
static void *hs_stack_allocate(long index, long size)
{
	long *result = &cells[index][cell_count[index]];

	cell_count[index] += (int)((size + sizeof(long) - 1) / sizeof(long));
	return result;
}
static boolean script_error(long index, char const *reason, char const *expression)
{ (void)index; (void)reason; (void)expression; CHECK(FALSE); return FALSE; }
static long returned;
static boolean has_returned;
static void hs_return(long index, long value) { (void)index; returned = value; has_returned = TRUE; }
static boolean condition;
void hs_evaluate_if(short function_index, long thread_index, boolean initialize);
static void hs_evaluate(long index, long expression, long *result)
{
	(void)index;
	switch (expression)
	{
	case 2:
		has_returned = FALSE;
		hs_evaluate_if(_hs_function_if, 1, TRUE);
		while (!has_returned)
		{
			cell_count[1] = 0;
			hs_evaluate_if(_hs_function_if, 1, FALSE);
		}
		cell_count[1] = 0;
		*result = returned;
		break;
	case 5: *result = condition; break;
	case 6: *result = (long)"named"; break;
	case 7: *result = 0; break;
	default: CHECK(FALSE); break;
	}
}
PRODUCTION
static long *arguments(boolean holds)
{
	short const types[] = { _hs_type_string, _hs_type_long_integer };
	long *values;
	boolean initialize = TRUE;

	condition = holds;
	do
	{
		cell_count[0] = 0;
		values = hs_arguments_evaluate(0, 2, types, initialize);
		initialize = FALSE;
	}
	while (!values);
	return values;
}
MATCHING
int main(void)
{
	long *values = arguments(TRUE);

	CHECK(values[0] && !strcmp((char const *)values[0], "named"));
	CHECK(values[1] == 0);
	values = arguments(FALSE);
	CHECK(values[0] && !strcmp((char const *)values[0], ""));
	/* and no other type's zero is changed */
	CHECK(values[1] == 0);
	/* no name matches nothing; an empty one, and an unset string global, still match everything */
	check_matches((char const *)values[0], 0, 0);
	check_matches("", 3, NONE);
	check_matches(_hs_type_string_default, 3, NONE);
	check_matches("alpha", 1, 1);
	return failures != 0;
}
"""


def test_script_string_arguments_are_strings():
    """an `if` with no `else` has no value when it is false; a function that takes a string reads an empty one, which
    does not mean everything as a script's own empty string does"""
    production = "\n".join([
        probe_source.enumeration(ROOT / "source/hs/hs.h", "_hs_type_boolean"),
        probe_source.enumeration(ROOT / "source/hs/hs.h", "_hs_function_equal"),
    ])
    functions = "\n".join(
        probe_source.function(HS_RUNTIME, name) for name in (
            "hs_arguments_evaluate", "hs_string_argument_missing", "hs_evaluate_if"))
    matching = MATCHING.replace(
        "FUNCTIONS", "\n".join([
            probe_source.enumeration(UNITS, "_vehicle_seat_desire_not_driver"),
            *(probe_source.function(path, name) for path, name in MATCHING_FUNCTIONS),
        ]))
    run(production + SCRIPT_ARGUMENTS.replace("PRODUCTION", functions).replace("MATCHING", matching))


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


SHADOW = r"""
#define IDirect3DDevice8_SetRenderState(device, state, value) ((void)0)
#define IDirect3DDevice8_SetVertexShaderConstant(device, first, values, count) ((void)(values))
enum { _rasterizer_target_render_primary, _rasterizer_target_render_secondary };
enum { _rasterizer_statistics_mode_disabled, _rasterizer_statistics_mode_enabled };
enum { TRACED_SHADOW_NONE = -1, DEFERRED_SHADOW_ENTRIES = 4 };
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real red, green, blue; } real_rgb_color;
typedef struct { real scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
struct deferred_shadow { long object_index; real_matrix4x3 matrix; real_rgb_color color; real radius; long traced_id; };
static struct { short rasterizer_target; } global_window_parameters;
static struct { boolean draw_environment_shadows, shadow_debug_enabled; short statistics_mode; } rasterizer_debug_options;
static struct { long shadow_count; } rasterizer_frame_statistics;
static struct deferred_shadow deferred_shadows[DEFERRED_SHADOW_ENTRIES];
static boolean deferred_shadows_generating, deferred_shadows_drawn, deferred_shadow_reused;
static long deferred_shadow_count, deferred_shadow_current, traced_shadow_id;
static void *global_d3d_device = &global_window_parameters;
static real_matrix4x3 local_shadow_matrix;
static real_rgb_color local_shadow_color;
static real local_object_bounding_radius;
static long local_parameters;
static boolean shadow_setup, shadow_used, shadow_restored;
static boolean deferred_shadow_usable_here(struct deferred_shadow const *entry) { return entry != NULL; }
static boolean deferred_shadows_in_atlas(void) { return FALSE; }
static long rasterizer_shadow_atlas_capacity(void) { return 0; }
static boolean rasterizer_shadow_atlas_select(long index) { (void)index; return FALSE; }
static long rasterizer_shadow_slot_count(void) { return 2; }
static boolean rasterizer_shadow_slot_select(long index) { (void)index; return TRUE; }
static void shadow_caster_pixel_shader_set(void) { }
static real dot_product3d(real_vector3d const *a, real_vector3d const *b) { return a->i * b->i + a->j * b->j + a->k * b->k; }
static void rasterizer_set_target(short target, short level, unsigned int color, boolean clear, boolean depth) { (void)target; (void)level; (void)color; (void)clear; (void)depth; }
static void rasterizer_set_stencil_mode(short mode) { (void)mode; }
static long traced_shadow_casters_begin(long object_index) { (void)object_index; return TRACED_SHADOW_NONE; }
BEGIN
/* render_object_shadows goes on to the shadow's surfaces, with the radius it was given, when begin returns TRUE */
static boolean begun(short target, boolean draw, boolean generating, long object_index)
{
	real_matrix4x3 matrix = { 1.0f, { 1.0f, 0.0f, 0.0f }, { 0.0f, 1.0f, 0.0f }, { 0.0f, 0.0f, 1.0f }, { 0.0f, 0.0f, 0.0f } };
	real_rgb_color color = { 0.5f, 0.5f, 0.5f };
	real radius = NAN;
	boolean result;

	global_window_parameters.rasterizer_target = target;
	rasterizer_debug_options.draw_environment_shadows = draw;
	deferred_shadows_generating = generating;
	result = _rasterizer_environment_shadow_begin(object_index, &matrix, &color, 2.5f, &radius);
	CHECK(!result || radius == 2.5f);
	return result;
}
int main(void)
{
	CHECK(begun(_rasterizer_target_render_primary, TRUE, FALSE, 1));
	/* a mirror's window */
	CHECK(!begun(_rasterizer_target_render_secondary, TRUE, FALSE, 1));
	CHECK(!begun(_rasterizer_target_render_primary, FALSE, FALSE, 1));
	/* generated ahead of the windows: a new shadow, the same one again, and one with no slot left */
	CHECK(begun(_rasterizer_target_render_primary, TRUE, TRUE, 1));
	CHECK(!deferred_shadow_reused);
	CHECK(begun(_rasterizer_target_render_primary, TRUE, TRUE, 1));
	CHECK(deferred_shadow_reused);
	CHECK(!begun(_rasterizer_target_render_primary, TRUE, TRUE, 2));
	return failures != 0;
}
"""


def test_a_shadow_that_was_begun_has_a_radius():
    """a mirror's window begins no shadow, and the surfaces of one with an unset radius halted at structures.c #135"""
    run(SHADOW.replace("BEGIN", probe_source.function(SHADOWS, "_rasterizer_environment_shadow_begin"), 1))
