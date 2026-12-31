/*
RENDER_OBJECTS.C

symbols in this file:
0017A740 00a0:
	_object_get_render_bounding_sphere (0000)
0017A7E0 0040:
	_render_objects_initialize (0000)
0017A820 0010:
	_render_objects_initialize_for_new_map (0000)
0017A830 0020:
	_render_objects_dispose_from_old_map (0000)
0017A850 0010:
	_render_objects_dispose (0000)
0017A860 0070:
	_code_0017a860 (0000)
0017A8D0 00b0:
	_code_0017a8d0 (0000)
0017A980 0060:
	_code_0017a980 (0000)
0017A9E0 0480:
	_code_0017a9e0 (0000)
0017AE60 00a0:
	_code_0017ae60 (0000)
0017AF00 00d0:
	_code_0017af00 (0000)
0017AFD0 00b0:
	_code_0017afd0 (0000)
0017B080 0100:
	_code_0017b080 (0000)
0017B180 0060:
	_code_0017b180 (0000)
0017B1E0 02d0:
	_code_0017b1e0 (0000)
0017B4B0 0320:
	_code_0017b4b0 (0000)
0017B7D0 0130:
	_code_0017b7d0 (0000)
0017B900 0050:
	_object_get_cached_render_lighting (0000)
0017B950 0270:
	_code_0017b950 (0000)
0017BBC0 0030:
	_code_0017bbc0 (0000)
0017BBF0 00c0:
	_render_objects (0000)
0017BCB0 0070:
	_render_object_shadows (0000)
0029FEB0 0016:
	??_C@_0BG@FKOKPMPP@render_object_shadows?$AA@ (0000)
0029FEC8 000f:
	??_C@_0P@LMDLJPAO@render_objects?$AA@ (0000)
0029FED8 001c:
	??_C@_0BM@HFAFBIOC@cached_object_render_states?$AA@ (0000)
0029FEF4 0027:
	??_C@_0CH@NBGGJMPB@c?3?2halo?2SOURCE?2render?2render_obj@ (0000)
0029FF1C 001c:
	??_C@_0BM@GFBNGBOK@cached?5object?5render?5states?$AA@ (0000)
0029FF38 0023:
	??_C@_0CD@FKDHABCL@MAXIMUM_RENDERED_OBJECTS?5exceede@ (0000)
0029FF5C 000c:
	??_C@_0M@EIIDIBKF@inactive?5?$CFs?$AA@ (0000)
0029FF68 0022:
	??_C@_0CC@IDEANNOJ@?$CD?$CD?$CD?5ERROR?5invalid?5modifier?5shade@ (0000)
0029FF8C 000f:
	??_C@_0P@POPICHFJ@data?9?$DOlighting?$AA@ (0000)
0029FF9C 0014:
	??_C@_0BE@MCONOJLA@parent_model_effect?$AA@ (0000)
0029FFB0 0091:
	??_C@_0JB@OHAJFPFN@state?9?$DOlighting?4point_light_indi@ (0000)
002A0044 002f:
	??_C@_0CP@MCHIMIAE@state?9?$DOdesired_lighting?4distant_@ (0000)
002A0074 0004:
	__real@4111745c (0000)
002A0078 0004:
	__real@3e428f5c (0000)
0030D588 0bf8:
	_render_shadows (0000)
004C0078 047e:
	_bss_004c0078 (0000)
	_debug_inactive_objects (047c)
*/

/* ---------- headers */

#include "cseries.h"
#include "cseries/errors.h"
#include "cseries/profile.h"
#include "memory/data.h"
#include "math/real_math.h"
#include "bitmaps/bitmaps.h"
#include "render/render.h"
#include "render/shadow_minimum_size.h"
#include "render/shadow_props.h"
#include "camera/camera_scripting.h"
#include "editor/editor_stubs.h"
#include "rasterizer/rasterizer.h"
#include "render/render_cameras_internal.h"
#include "render/render_debug.h"
#include "objects/objects.h"
#include "objects/object_definitions.h"
#include "objects/object_lights.h"
#include "objects/object_lights_rendering.h"
#include "objects/widgets/widgets.h"
#include "units/units.h"
#include "models/models.h"
/* port: the model tag's node count, for the first-person body */
#include "models/model_definitions.h"
#include "shaders/shader_definitions.h"
#include "shaders/shaders.h"
#include "game/players.h"
#include "interface/first_person_weapons.h"
#include "camera/director.h"
#include "cutscene/cinematics.h"
#include "tag_files/tag_files.h"
#include "scenario/scenario.h"
#include "structures/structures.h"
#include "saved games/game_state.h"
#include "rasterizer/rasterizer_console_vars.h"
#include "rasterizer/rasterizer_model_types.h"

/* ---------- constants */

enum
{
	/* the native builds' larger render state cache (halo_port_capacity.h) */
	MAXIMUM_CACHED_OBJECT_RENDER_STATES = HALO_PORT_MAXIMUM_CACHED_OBJECT_RENDER_STATES,
	NUMBER_OF_SHADOW_VOLUME_PLANES = 6,
	MAXIMUM_OBJECT_RENDER_STATE_AGE = 1000,
	OBJECT_RENDER_STATE_LARGE_INTERVAL = 3,
	OBJECT_RENDER_STATE_SMALL_INTERVAL = 10,
};

enum
{
	_render_model_effect_type_none = 0,
	_render_model_effect_type_active_camouflage,
	_render_model_effect_type_modifier,
};

enum
{
	_render_model_shadow_bit = 1,
	_render_model_no_planar_fog_bit,
	/* port: models.c's _render_model_lowest_lod_bit */
	_render_model_lowest_lod_bit = 4,
};

enum
{
	_render_planar_fog_mode_normal = 1,
};

#define OBJECT_RENDER_STATE_LARGE_PIXELS 400.f
#define OBJECT_RENDER_STATE_SMALL_PIXELS 100.f

#define OBJECT_SHADOW_MINIMUM_PIXELS 30.f
#define OBJECT_SHADOW_MINIMUM_DARKNESS 0.19f

#define OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA 0.03f
#define OBJECT_LIGHTING_MAXIMUM_SHADOW_VECTOR_DELTA 0.012f

/* ---------- macros */

#define object_render_state_get(index) \
	((struct object_render_state *)datum_get(cached_object_render_states, (index)))

/* ---------- structures */

struct object_render_data
{
	long object_index;
	struct render_lighting *lighting;
	boolean shadow;
	boolean no_planar_fog;
	word pad;
	real_matrix4x3 shadow_matrix;
	real shadow_bounding_radius;
	long unused44;
};

struct object_render_state
{
	struct datum_header header;
	long object_index;
	long refresh_frame_index;
	long render_scene_index;
	long render_frame_index;
	struct render_lighting lighting;
	struct render_lighting desired_lighting;
	real level_of_detail_pixels;
};

struct render_object_globals
{
	short rendered_object_count;
	word pad;
	long rendered_object_indices[MAXIMUM_RENDERED_OBJECTS];
};

typedef char render_model_effect_size_assert[
	sizeof(struct render_model_effect) == 0x28 ? 1 : -1];
typedef char object_render_data_size_assert[
	sizeof(struct object_render_data) == 0x48 ? 1 : -1];
typedef char object_render_state_size_assert[
	sizeof(struct object_render_state) == 0x100 ? 1 : -1];
/* the native builds render up to MAXIMUM_RENDERED_OBJECTS (objects.h) */
typedef char render_object_globals_size_assert[
	sizeof(struct render_object_globals) == 4 + MAXIMUM_RENDERED_OBJECTS * sizeof(long) ? 1 : -1];

/* ---------- prototypes */

static boolean object_is_first_person_camera(
	long object_index);
static void find_rendered_objects(
	void);
static real object_get_level_of_detail_pixels(
	long object_index);
static void render_object_list(
	struct object_render_data *data,
	struct render_model_effect const *parent_model_effect,
	long object_index);
static void interpolate_real_rgb_color(
	union real_rgb_color *color,
	union real_rgb_color const *desired_color,
	real maximum_delta);
static void interpolate_real_argb_color(
	union real_argb_color *color,
	union real_argb_color const *desired_color,
	real maximum_delta);
static void interpolate_normal(
	real_vector3d *normal,
	real_vector3d const *desired_normal,
	real maximum_delta);
static boolean render_object_shadow_begin(
	struct object_render_data *data,
	real level_of_detail);
static void shadow_volume_plane_pair(
	real_vector3d const *normal,
	real_point3d const *point,
	real_plane3d *plane,
	real_plane3d *opposite_plane);
static void render_object_shadow_end(
	struct object_render_data *data);
static void object_render_state_refresh(
	long render_state_index,
	long object_index,
	real level_of_detail_pixels,
	boolean rebuild);
static long object_get_cached_render_state(
	long object_index,
	real level_of_detail_pixels);
static void render_object(
	struct object_render_data *data);
static void process_rendered_objects(
	struct object_render_data *data);
/* port: head-tracked stereo's body (port/linux/game/first_person_body.c) */
static void render_first_person_body(
	struct object_render_data *data);
/* port: the legs' shadow (port/linux/game/first_person_legs.c) */
static boolean first_person_legs_shadow(
	long object_index);

short structure_visibility_find_objects(
	long *object_indices,
	short maximum_object_count,
	long (*get_first_object_function)(long *reference_index, short cluster_index),
	long (*get_next_object_function)(long *reference_index),
	void (*get_bounding_sphere_function)(long object_index, real_point3d *center, real *radius),
	boolean (*unmarked_function)(long object_index),
	boolean (*mark_function)(long object_index));

/* port: display.clutter_distance (port/linux/game/clutter_distance.c) */
double config_real(const char *name);
int config_boolean(const char *name);
/* port: what a cost run of the device benchmark sets in place of the settings (port/linux/src/benchmark_suite.c);
   negative when none */
double halo_benchmark_clutter_distance(void);
int halo_benchmark_clutter_lowest_lod(void);
const struct render_camera *render_clutter_camera(void);
static boolean object_is_clutter(long object_index);
static double clutter_distance_limit(void);
static boolean object_is_distant_clutter(long object_index, struct render_camera const *camera, double limit);
/* port: debug.clutter_lowest_lod, read once per draw list */
static boolean clutter_lowest_lod = FALSE;

extern boolean debug_objects;
extern short debug_rasterizer_light_count;
/* port: rasterizer_xbox.c (per-pixel lighting's longer point light list) */
extern long rasterizer_port_point_light_object;

/* ---------- globals */

boolean render_shadows = TRUE;

/* port: display.shadow_props and debug.shadow_scenery (port/linux/src/port_config.c). The game marks every scenery
object, device, piece of equipment and garbage object shadowless when it makes it (scenery_new, device_new,
equipment_new, garbage_new), whatever its tag says, so none of them cast. With the setting on, the Covenant crates and
emitters named in shadow_prop_scenery_names, and every device of a size that fits, cast one: a render-only choice that
reads and changes no game state. What a definition's answer is stays until the next map. */
#define SHADOW_PROP_CACHE_SIZE 512
static boolean shadow_props_on = FALSE;
static long shadow_props_debug_mask = 0;
static long shadow_prop_chosen[SHADOW_PROP_MAXIMUM_PER_VIEW];
static short shadow_prop_chosen_count = 0;
static long shadow_prop_cache_definition[SHADOW_PROP_CACHE_SIZE];
static byte shadow_prop_cache_answer[SHADOW_PROP_CACHE_SIZE]; /* 0 unknown, 1 no, 2 yes */

static boolean shadow_prop_scenery_whitelisted(
	long definition_index)
{
	long slot = definition_index & (SHADOW_PROP_CACHE_SIZE - 1);

	if (shadow_prop_cache_answer[slot] == 0 || shadow_prop_cache_definition[slot] != definition_index)
	{
		shadow_prop_cache_definition[slot] = definition_index;
		shadow_prop_cache_answer[slot] = shadow_prop_scenery_name_matches(tag_get_name(definition_index)) ? 2 : 1;
	}
	return shadow_prop_cache_answer[slot] == 2;
}

static boolean shadow_prop_object_eligible(
	struct object_datum *object)
{
	boolean is_scenery = object->object.type == _object_type_scenery;

	return shadow_prop_eligible(
		is_scenery,
		TEST_FLAG(_object_mask_device, object->object.type),
		object->object.bounding_sphere_radius,
		is_scenery && shadow_prop_scenery_whitelisted(object->definition_index));
}

/* the (at most SHADOW_PROP_MAXIMUM_PER_VIEW) props of the frame's rendered objects that may cast and are nearest the
camera, chosen once before the frame's shadows are drawn. The center camera of a stereo frame, so both eyes agree */
static struct render_object_globals render_object_globals;

static void shadow_props_choose(
	void)
{
	static long candidates[MAXIMUM_RENDERED_OBJECTS];
	static float distances[MAXIMUM_RENDERED_OBJECTS];
	static unsigned char keep[MAXIMUM_RENDERED_OBJECTS];
	short count = 0;
	short index;

	shadow_prop_chosen_count = 0;
	if (!shadow_props_on)
		return;
	{
		struct render_camera const *camera = render_clutter_camera();
		real_point3d const *position = camera ? &camera->position : &render.camera.position;

		for (index = 0; index < render_object_globals.rendered_object_count; index++)
		{
			long object_index = render_object_globals.rendered_object_indices[index];
			struct object_datum *object = object_get(object_index);

			if (TEST_FLAG(object->object.flags, _object_shadowless_bit) &&
				!TEST_FLAG(object->object.flags, _object_invisible_bit) &&
				shadow_prop_object_eligible(object))
			{
				real dx = object->object.bounding_sphere_center.x - position->x;
				real dy = object->object.bounding_sphere_center.y - position->y;
				real dz = object->object.bounding_sphere_center.z - position->z;

				candidates[count] = object_index;
				distances[count++] = dx * dx + dy * dy + dz * dz;
			}
		}
	}
	shadow_prop_select_nearest(distances, count, SHADOW_PROP_MAXIMUM_PER_VIEW, keep);
	for (index = 0; index < count; index++)
	{
		if (keep[index])
			shadow_prop_chosen[shadow_prop_chosen_count++] = candidates[index];
	}
}

static boolean shadow_prop_object_allowed(
	long object_index,
	struct object_datum *object)
{
	short index;
	boolean chosen = FALSE;

	if (!shadow_props_on && !shadow_props_debug_mask)
		return FALSE;
	for (index = 0; index < shadow_prop_chosen_count; index++)
		chosen = chosen || shadow_prop_chosen[index] == object_index;
	return shadow_prop_allowed(
		object->object.type == _object_type_scenery,
		TEST_FLAG(_object_mask_device, object->object.type),
		object->object.type == _object_type_equipment || object->object.type == _object_type_garbage,
		shadow_props_debug_mask,
		shadow_props_on,
		shadow_props_on && shadow_prop_object_eligible(object),
		chosen);
}

/* port: deferred object shadows (rasterizer_xbox_shadows.c): a window's
shadows are all generated, each into targets of its own, before any is
applied, so the picture's pass is not split around every shadow; in stereo
the second eye applies the first eye's. display.shadow_batching = false
keeps the game's order, to compare */
#define MAXIMUM_DEFERRED_SHADOWS MAXIMUM_RENDERED_OBJECTS

struct deferred_shadow_apply
{
	long object_index;
	short handle; /* NONE: no slot was left; drawn the game's way when applied */
	real_matrix4x3 shadow_matrix;
	real shadow_bounding_radius;
};

static struct deferred_shadow_apply deferred_shadow_applies[MAXIMUM_DEFERRED_SHADOWS];
static short deferred_shadow_apply_count;
static boolean render_shadows_deferring = FALSE;

int config_boolean(const char *name);
boolean rasterizer_environment_shadows_defer_begin(void);
void rasterizer_environment_shadows_defer_end(void);
boolean rasterizer_environment_shadow_reused(void);
short rasterizer_environment_shadow_handle(void);
boolean rasterizer_environment_shadow_casters_begin(long object_index);
void rasterizer_environment_shadow_casters_end(void);
void rasterizer_environment_shadow_generate_end(void);
void rasterizer_environment_shadow_apply_begin(short handle);
void rasterizer_environment_shadows_apply_end(void);

/* port: display.shadow_minimum_size (port/linux/src/port_config.c,
shadow_minimum_size.h): units the local players ride with (their own, their
vehicle and its other riders) and a dead local player's body keep the game's
floor. Read once a frame by
render_object_shadows; the device benchmark's cost runs set it through
render_shadow_benchmark_minimum_size (negative: as configured) */
long config_integer(const char *name);
static long shadow_minimum_size_override = -1;
static long shadow_minimum_size = 0;
#define MAXIMUM_SHADOW_EXEMPT_ROOTS (2 * MAXIMUM_LOCAL_PLAYERS)
static long shadow_exempt_roots[MAXIMUM_SHADOW_EXEMPT_ROOTS];
static short shadow_exempt_root_count = 0;

void render_shadow_benchmark_minimum_size(
	long size)
{
	shadow_minimum_size_override = size;

	return;
}

static long object_root_index(
	long object_index)
{
	long parent_index;

	while ((parent_index = object_get(object_index)->object.parent_object_index) != NONE)
		object_index = parent_index;

	return object_index;
}

static void shadow_minimum_size_begin(
	void)
{
	shadow_minimum_size = shadow_minimum_size_override >= 0 ? shadow_minimum_size_override :
		config_integer("display.shadow_minimum_size");
	shadow_minimum_size = PIN(shadow_minimum_size, 0, 240);
	shadow_exempt_root_count = 0;
	if (shadow_minimum_size_pixels(shadow_minimum_size, FALSE) > OBJECT_SHADOW_MINIMUM_PIXELS)
	{
		short local_player_index;

		for (local_player_index = local_player_get_next(NONE);
			local_player_index != NONE && local_player_index < MAXIMUM_LOCAL_PLAYERS &&
				shadow_exempt_root_count < MAXIMUM_SHADOW_EXEMPT_ROOTS;
			local_player_index = local_player_get_next(local_player_index))
		{
			long player_index = local_player_get_player_index(local_player_index);
			long unit_index = player_index == NONE ? NONE : player_get(player_index)->unit_index;

			if (unit_index != NONE)
				shadow_exempt_roots[shadow_exempt_root_count++] = object_root_index(unit_index);
			/* the body a dead player's camera follows; multiplayer never
			clears the entry, so the body may be gone */
			if (players_globals->dead_units[local_player_index] != NONE &&
				object_try_and_get(players_globals->dead_units[local_player_index]) &&
				shadow_exempt_root_count < MAXIMUM_SHADOW_EXEMPT_ROOTS)
			{
				shadow_exempt_roots[shadow_exempt_root_count++] =
					object_root_index(players_globals->dead_units[local_player_index]);
			}
		}
	}

	return;
}

/* port: the floor this object's shadow fades in above */
static real object_shadow_minimum_pixels(
	long object_index)
{
	boolean exempt = FALSE;

	if (shadow_minimum_size_pixels(shadow_minimum_size, FALSE) > OBJECT_SHADOW_MINIMUM_PIXELS)
	{
		exempt = shadow_minimum_size_exempt(
			object_root_index(object_index),
			shadow_exempt_roots,
			shadow_exempt_root_count);
	}

	return shadow_minimum_size_pixels(shadow_minimum_size, exempt);
}

static boolean shadow_batching_enabled(
	void)
{
	static int enabled = -1;

	if (enabled < 0)
		enabled = config_boolean("display.shadow_batching") != FALSE;
	return enabled != 0;
}

static struct profile_section render_objects_section =
	{ "render_objects", NONE, TRUE };
static struct profile_section render_object_shadows_section =
	{ "render_object_shadows", NONE, TRUE };

struct data_array *cached_object_render_states;

static struct render_object_globals render_object_globals = { 0 };

boolean debug_inactive_objects = FALSE;

static boolean reported_rendered_object_overflow = FALSE;
/* port: while render_first_person_body draws the player's unit */
static boolean first_person_body_pass = FALSE;

/* ---------- public code */

void render_objects_initialize(
	void)
{
	cached_object_render_states = game_state_data_new(
		"cached object render states",
		MAXIMUM_CACHED_OBJECT_RENDER_STATES,
		sizeof(struct object_render_state));
	match_assert("c:\\halo\\SOURCE\\render\\render_objects.c", 125, cached_object_render_states);

	return;
}

void render_objects_initialize_for_new_map(
	void)
{
	csmemset(shadow_prop_cache_answer, 0, sizeof(shadow_prop_cache_answer));
	data_make_valid(cached_object_render_states);

	return;
}

void render_objects_dispose_from_old_map(
	void)
{
	if (cached_object_render_states && cached_object_render_states->valid)
	{
		data_make_invalid(cached_object_render_states);
	}

	return;
}

void render_objects_dispose(
	void)
{
	cached_object_render_states = NULL;

	return;
}

struct render_lighting *object_get_cached_render_lighting(
	long object_index,
	real level_of_detail_pixels)
{
	static struct render_lighting lighting_storage;
	long render_state_index = object_get_cached_render_state(
		object_index,
		level_of_detail_pixels);

	if (render_state_index != NONE)
	{
		return &object_render_state_get(render_state_index)->lighting;
	}

	lights_prepare_for_object_static(object_index, &lighting_storage);
	lights_prepare_for_object_dynamic(object_index, &lighting_storage);

	return &lighting_storage;
}

void render_objects(
	void)
{
	struct object_render_data data;
	boolean first_person_pass = FALSE;

	profile_enter(render_objects_section);

	rasterizer_models_begin(FALSE);
	find_rendered_objects();

	data.shadow = FALSE;

	do
	{
		if (first_person_pass != rasterizer_debug_options.draw_first_person_weapon_first)
		{
			first_person_weapon_draw();
		}
		else
		{
			process_rendered_objects(&data);
		}

		first_person_pass = !first_person_pass;
	}
	while (first_person_pass);

	/* port: the first-person body, after the first-person weapon, so the
	weapon pass's stencil (RASTERIZER_STENCIL_MODE_REJECT, left set when its
	last model ends) keeps the body off the arms and weapon whatever their
	depths */
	render_first_person_body(&data);

	rasterizer_models_end();

	profile_exit(render_objects_section);

	return;
}

/* port: port/linux/game/first_person_legs.c */
boolean first_person_legs_wanted(long object_index);
real_matrix4x3 const *first_person_legs_node_matrices(long object_index, real_matrix4x3 const *nodes);

/* port: a far scenery object (port/linux/game/stereo_far.c) for
rasterizer_eye_matrices: its matrices built for the eye pass the builder
runs in */
struct render_far_scenery
{
	char const *tag_name;
	real_matrix4x3 const *node_matrices;
};

static void render_far_scenery_eye_matrices(
	void *context,
	real_matrix4x3 *matrices,
	short count)
{
	struct render_far_scenery const *far = (struct render_far_scenery const *)context;

	csmemcpy(matrices, halo_stereo_far_matrices(far->tag_name, far->node_matrices, count, &render.camera.position),
		count * sizeof(*matrices));
	return;
}
real_matrix4x3 const *first_person_legs_shadow_node_matrices(long object_index, real_matrix4x3 const *nodes);
#include "traced_shadow_casters.h"

struct light_map_cone
{
	real_point3d const *position;
	real_vector3d const *forward;
	real tangent_half_angle;
	real cosine_half_angle;
	real radius;
	long owner_root;
};

static boolean light_map_cone_holds_caster(
	struct light_map_cone const *cone,
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	real_point3d center;
	real radius, along, distance_squared, across;
	real_vector3d offset;

	if (object_index == cone->owner_root || object->object.parent_object_index != NONE ||
		TEST_FLAG(FLAG(_object_type_projectile) | FLAG(_object_type_garbage), object->object.type) ||
		TEST_FLAG(object->object.flags, _object_invisible_bit))
		return FALSE;
	if (TEST_FLAG(_object_mask_unit, object->object.type) && unit_get(object_index)->unit.active_camouflage > 0.5f)
		return FALSE;
	object_get_bounding_sphere(object_index, &center, &radius);
	vector_from_points3d(cone->position, &center, &offset);
	along = dot_product3d(&offset, cone->forward);
	distance_squared = dot_product3d(&offset, &offset);
	/* (outside the light's sphere, behind it, or outside its cone by more than its radius) */
	if (distance_squared > (cone->radius + radius) * (cone->radius + radius) || along < -radius)
		return FALSE;
	across = (real)sqrt(MAX(distance_squared - along * along, 0.0f));
	return across * cone->cosine_half_angle - along * cone->tangent_half_angle * cone->cosine_half_angle <= radius;
}

/* The casters of a cone that the window does not draw, each once, for up to maximum_count: every object in the clusters
the light's sphere reaches, less the window's rendered objects. The filters run while collecting, so a crowd that casts
nothing cannot push a caster out. The object marker is taken and given back here, as find_rendered_objects does; it
writes only the objects' visit marks. */
static short light_map_cone_find_unseen_casters(
	struct light_map_cone const *cone,
	long *object_indices,
	short maximum_count)
{
	struct render_camera const *camera = render_clutter_camera();
	double clutter_limit = clutter_distance_limit();
	struct location location;
	short clusters[MAXIMUM_CLUSTERS_PER_STRUCTURE];
	short cluster_count, index, count = 0;
	boolean collideable;

	scenario_location_from_point(&location, cone->position);
	if (maximum_count <= 0 || location.cluster_index == NONE)
		return 0;
	cluster_count = structure_clusters_in_sphere(location.cluster_index, cone->position, cone->radius,
		NUMBEROF(clusters), clusters);
	object_marker_begin();
	for (index = 0; index < render_object_globals.rendered_object_count; index++)
		object_mark_function(render_object_globals.rendered_object_indices[index]);
	for (index = 0; index < cluster_count && count < maximum_count; index++)
	{
		for (collideable = 0; collideable <= 1 && count < maximum_count; collideable++)
		{
			long reference_index;
			long object_index = collideable ? cluster_get_first_collideable_object(&reference_index, clusters[index]) :
				cluster_get_first_noncollideable_object(&reference_index, clusters[index]);

			while (object_index != NONE && count < maximum_count)
			{
				if (object_mark_function(object_index) && light_map_cone_holds_caster(cone, object_index) &&
					!object_is_distant_clutter(object_index, camera, clutter_limit))
					object_indices[count++] = object_index;
				object_index = collideable ? cluster_get_next_collideable_object(&reference_index) :
					cluster_get_next_noncollideable_object(&reference_index);
			}
		}
	}
	object_marker_end();
	return count;
}

/* port: flashlight shadow maps (display.flashlight_shadows; object_lights.c's lights_render_light_maps).
Between rasterizer_light_map_begin and _end, the objects inside the light's cone draw their shadow
parts into its map: units, vehicles, weapons, equipment, devices and scenery, never the light's owner family (the
owner's root object and everything attached to it: the weapon it holds, the vehicle it rides and that vehicle's
other riders), projectiles, garbage, or a unit whose camouflage is above half. The window's rendered objects
come first, then the ones outside its view, whose shadows still reach into it. Answers the casters drawn. */
short render_objects_light_map_casters(
	long owner_object_index,
	real_point3d const *light_position,
	real_vector3d const *forward,
	real tangent_half_angle,
	real light_radius,
	short maximum_casters)
{
	/* (a shadow draw reads no lighting; an object outside the view does not take a cached lighting slot for it) */
	static struct render_lighting no_lighting;
	struct object_render_data data;
	struct light_map_cone cone;
	long unseen[LIGHT_MAP_CASTERS];
	short index, unseen_count, casters = 0;

	match_assert(
		"c:\\halo\\SOURCE\\render\\render_objects.c",
		__LINE__,
		maximum_casters<=LIGHT_MAP_CASTERS);
	cone.position = light_position;
	cone.forward = forward;
	cone.tangent_half_angle = tangent_half_angle;
	cone.cosine_half_angle = 1.0f / (real)sqrt(1.0f + tangent_half_angle * tangent_half_angle);
	cone.radius = light_radius;
	cone.owner_root = owner_object_index;
	while (cone.owner_root != NONE && object_get(cone.owner_root)->object.parent_object_index != NONE)
		cone.owner_root = object_get(cone.owner_root)->object.parent_object_index;
	csmemset(&data, 0, sizeof(data));
	data.shadow = TRUE;
	for (index = 0; index < render_object_globals.rendered_object_count && casters < maximum_casters; index++)
	{
		long object_index = render_object_globals.rendered_object_indices[index];

		if (!light_map_cone_holds_caster(&cone, object_index))
			continue;
		data.object_index = object_index;
		data.lighting = object_get_cached_render_lighting(object_index, object_get_level_of_detail_pixels(object_index));
		render_object_list(&data, NULL, object_index);
		casters++;
	}
	unseen_count = light_map_cone_find_unseen_casters(&cone, unseen, maximum_casters - casters);
	data.lighting = &no_lighting;
	for (index = 0; index < unseen_count; index++)
	{
		data.object_index = unseen[index];
		render_object_list(&data, NULL, unseen[index]);
		casters++;
	}
	return casters;
}

void render_object_shadows(
	void)
{
	profile_enter(render_object_shadows_section);

	if (render_shadows)
	{
		struct object_render_data data;

		shadow_props_on = config_boolean("display.shadow_props") != FALSE;
		shadow_props_debug_mask = config_integer("debug.shadow_scenery");
		shadow_props_choose();
		shadow_minimum_size_begin();
		rasterizer_environment_shadows_begin();

		data.shadow = TRUE;
		if (shadow_batching_enabled() && rasterizer_environment_shadows_defer_begin())
		{
			short index;
			/* port: display.traced_shadows (port/linux/game/traced_shadow_casters.c): this window's shadows are
			traced, not drawn into maps */
			boolean traced = traced_shadow_casters_window_begin(render.frustum.projection_matrix[1][1]);

			deferred_shadow_apply_count = 0;
			/* port: the second eye's replay: the frame's shadows are generated in eye 0's pass alone (eye 1's
			reuses them: rasterizer_environment_shadow_begin), so the replay does not generate them again */
			halo_stereo_replay_eye(HALO_STEREO_REPLAY_EYE_0);
			render_shadows_deferring = TRUE;
			process_rendered_objects(&data);
			render_shadows_deferring = FALSE;
			rasterizer_environment_shadows_defer_end();
			halo_stereo_replay_eye(HALO_STEREO_REPLAY_BOTH);
			if (traced)
				traced_shadow_casters_commit();
			for (index = 0; index < deferred_shadow_apply_count; index++)
			{
				struct deferred_shadow_apply *apply = &deferred_shadow_applies[index];

				data.object_index = apply->object_index;
				if (apply->handle != NONE)
				{
					rasterizer_environment_shadow_apply_begin(apply->handle);
					data.shadow_matrix = apply->shadow_matrix;
					data.shadow_bounding_radius = apply->shadow_bounding_radius;
					render_object_shadow_end(&data);
				}
				else
				{
					/* port: a shadow without a slot this frame is drawn, blurred and applied the game's own way,
					in the game's own pair of targets: not in the last applied shadow's, and not skipping the
					blur as a deferred one does (it was not blurred when the window's were generated) */
					rasterizer_environment_shadows_apply_end();
					render_object(&data);
				}
			}
			rasterizer_environment_shadows_apply_end();
			if (traced)
				traced_shadow_casters_window_end();
		}
		else
		{
			process_rendered_objects(&data);
		}

		rasterizer_environment_shadows_end();
	}

	profile_exit(render_object_shadows_section);

	return;
}

/* ---------- private code */

static boolean object_is_first_person_camera(
	long object_index)
{
	long unit_index = (local_player_get_player_index(render.local_player_index) == NONE)
		? NONE
		: player_get(local_player_get_player_index(render.local_player_index))->unit_index;

	return (unit_index == object_index &&
		director_get_perspective(render.local_player_index) ==
			_director_perspective_first_person) ||
		scripted_camera_object_is_first_person_camera(object_index);
}

/* port: whether the player's own body, whose legs draw in first person
(display.first_person_legs), casts its shadow in this view: wherever the
legs themselves draw */
static boolean first_person_legs_shadow(
	long object_index)
{
	return !render.camera.mirrored && object_is_first_person_camera(object_index) &&
		!halo_first_person_body(object_index) && halo_first_person_legs_apply() &&
		first_person_legs_wanted(object_index);
}

/* port: what display.clutter_distance and debug.clutter_lowest_lod act on: a
dead biped, a weapon or equipment nobody holds, garbage. A held weapon, a unit
in a seat and the living are left alone */
static boolean object_is_clutter(
	long object_index)
{
	struct object_datum *object = object_get(object_index);

	if (object->object.parent_object_index != NONE)
		return FALSE;
	switch (object->object.type)
	{
		case _object_type_biped:
			return TEST_FLAG(object->object.damage_flags, _object_dead_bit);
		case _object_type_weapon:
		case _object_type_equipment:
		case _object_type_garbage:
			return TRUE;
	}
	return FALSE;
}

/* port: the distance display.clutter_distance and its overrides ask for; 0 leaves everything in */
static double clutter_distance_limit(
	void)
{
	double distance = halo_benchmark_clutter_distance() >= 0.0 ? halo_benchmark_clutter_distance() :
		config_real("debug.clutter_distance");

	return distance < 0.0 ? config_real("display.clutter_distance") : distance;
}

static boolean object_is_distant_clutter(
	long object_index,
	struct render_camera const *camera,
	double limit)
{
	real limit_squared = (real)(limit * limit);
	struct object_datum *object;
	real dx, dy, dz;

	if (limit <= 0.0 || !camera || !object_is_clutter(object_index))
		return FALSE;
	object = object_get(object_index);
	dx = object->object.bounding_sphere_center.x - camera->position.x;
	dy = object->object.bounding_sphere_center.y - camera->position.y;
	dz = object->object.bounding_sphere_center.z - camera->position.z;
	return !(dx * dx + dy * dy + dz * dz <= limit_squared);
}

static void find_rendered_objects(
	void)
{
	object_marker_begin();

	render_object_globals.rendered_object_count = structure_visibility_find_objects(
		render_object_globals.rendered_object_indices,
		MAXIMUM_RENDERED_OBJECTS,
		cluster_get_first_collideable_object,
		cluster_get_next_collideable_object,
		object_get_render_bounding_sphere,
		object_unmarked_function,
		object_mark_function);

	render_object_globals.rendered_object_count += structure_visibility_find_objects(
		&render_object_globals.rendered_object_indices[
			render_object_globals.rendered_object_count],
		MAXIMUM_RENDERED_OBJECTS - render_object_globals.rendered_object_count,
		cluster_get_first_noncollideable_object,
		cluster_get_next_noncollideable_object,
		object_get_render_bounding_sphere,
		object_unmarked_function,
		object_mark_function);

	object_marker_end();

	clutter_lowest_lod = halo_benchmark_clutter_lowest_lod() >= 0 ? halo_benchmark_clutter_lowest_lod() != 0 :
		config_boolean("debug.clutter_lowest_lod") != FALSE;

	/* port: display.clutter_distance: beyond it from the frame's camera (the
	center camera in a stereo eye, so both eyes agree) bodies, items on the
	ground and garbage are left out of the frame's draw list. Render-only: it
	reads the object and changes nothing of it */
	{
		double distance = clutter_distance_limit();

		if (distance > 0.0)
		{
			struct render_camera const *camera = render_clutter_camera();
			long source_index, kept = 0;

			for (source_index = 0; source_index < render_object_globals.rendered_object_count; source_index++)
			{
				long object_index = render_object_globals.rendered_object_indices[source_index];

				if (!object_is_distant_clutter(object_index, camera, distance))
					render_object_globals.rendered_object_indices[kept++] = object_index;
			}
			render_object_globals.rendered_object_count = (short)kept;
		}
	}

	if (render_object_globals.rendered_object_count == MAXIMUM_RENDERED_OBJECTS &&
		!reported_rendered_object_overflow)
	{
		error(_error_silent, "MAXIMUM_RENDERED_OBJECTS exceeded.");
		reported_rendered_object_overflow = TRUE;
	}

	return;
}

static real object_get_level_of_detail_pixels(
	long object_index)
{
	real_point3d center;
	real radius;

	if (cinematic_in_progress() &&
		TEST_FLAG(object_get(object_index)->object.flags, _object_movie_star_bit))
	{
		return REAL_MAX;
	}

	object_get_bounding_sphere(object_index, &center, &radius);

	return render_frustum_sphere_diameter_in_pixels(&render.frustum, &center, radius);
}

static void render_object_list(
	struct object_render_data *data,
	struct render_model_effect const *parent_model_effect,
	long object_index)
{
	while (object_index != NONE)
	{
		struct object_datum *object = object_get(object_index);
		/* port: in head-tracked stereo the player's own unit draws below the
		view, without its head or children, in its own pass after the
		first-person weapon (render_first_person_body), and casts its shadow
		(port/linux/game/first_person_body.c), on foot or in a vehicle's
		first-person seat */
		boolean first_person_body = halo_first_person_body(object_index) && !render.camera.mirrored;
		/* port: the player's own legs, seen looking down in first person
		(port/linux/game/first_person_legs.c): its body drawn from the waist
		down, nothing it carries. On a flat view only
		(port/linux/game/first_person_view.c): a stereo frame draws
		display.first_person_body instead, and the two never draw together */
		boolean legs = !first_person_body && !data->shadow && !render.camera.mirrored &&
			object_is_first_person_camera(object_index) && halo_first_person_legs_apply() &&
			first_person_legs_wanted(object_index);
		real_matrix4x3 const *legs_node_matrices = legs ?
			first_person_legs_node_matrices(object_index, object_get_node_matrices(object_index)) : NULL;
		/* port: and the shadow of that body, whole, set back as its legs were */
		boolean legs_shadow = data->shadow && first_person_legs_shadow(object_index);
		real_matrix4x3 const *legs_shadow_node_matrices = legs_shadow ?
			first_person_legs_shadow_node_matrices(object_index, object_get_node_matrices(object_index)) : NULL;

		if (!object_is_first_person_camera(object_index) || render.camera.mirrored ||
			(first_person_body && (data->shadow || first_person_body_pass)) || (legs && legs_node_matrices) ||
			(legs_shadow && legs_shadow_node_matrices))
		{
			struct render_model_effect model_effect;

			if (!data->shadow)
			{
				match_assert(
					"c:\\halo\\SOURCE\\render\\render_objects.c",
					390,
					parent_model_effect);

				model_effect = *parent_model_effect;

				/* a modifier effect is not inherited by an object's children */
				if (parent_model_effect->type == _render_model_effect_type_modifier)
				{
					model_effect.type = _render_model_effect_type_none;
					model_effect.modifier_shader = NULL;
					model_effect.modifier_animation.values = NULL;
					model_effect.modifier_animation.colors = NULL;
				}
				else
				{
					/* January copies the parent effect again on this path (a second block copy in
					   both the PC and Xbox builds) */
					model_effect = *parent_model_effect;
				}
			}

			if (!TEST_FLAG(object->object.flags, _object_invisible_bit))
			{
				struct object_definition *definition =
					object_definition_get(object->definition_index);
				real level_of_detail_pixels = object_get_level_of_detail_pixels(object_index);
				/* port: the first-person body's are a render-only copy, and its
				shadow's another, both set back along the facing */
				real_matrix4x3 const *node_matrices = legs ? legs_node_matrices :
					legs_shadow ? legs_shadow_node_matrices : object_get_node_matrices(object_index);
				/* port: the center moves with a drawn projectile, below. */
				real_point3d bounding_sphere_center;

				if (first_person_body && definition->object.model.index != NONE)
				{
					short node_count = (short)(object->object.node_matrices.size / (short)sizeof(real_matrix4x3));
					short model_node_count = (short)model_definition_get(definition->object.model.index)->nodes.count;
					/* the world facing: a seated unit's forward is in its seat's
					node frame */
					real_vector3d facing;

					node_count = MIN(node_count, model_node_count);
					object_get_orientation(object_index, &facing, NULL);
					node_matrices = halo_first_person_body_matrices(
						definition->object.model.index,
						node_matrices,
						node_count,
						&facing.i,
						&render.camera.position.x,
						first_person_weapon_visible(render.local_player_index),
						object->object.parent_object_index != NONE,
						data->shadow);
					if (!data->shadow && !halo_first_person_body_fill())
					{
						halo_first_person_body_log(object_index, node_matrices, node_count);
					}
				}
				/* port: in a stereo eye pass, far scenery (a10's ring) draws a render-only copy that moves
				with the eye, so it has no disparity and reads as far away (port/linux/game/stereo_far.c) */
				if (!data->shadow && halo_stereo_eye_position())
				{
					struct render_far_scenery far;

					far.tag_name = tag_get_name(object->definition_index);
					far.node_matrices = node_matrices;
					node_matrices = halo_stereo_far_matrices(far.tag_name, node_matrices,
						(short)(object->object.node_matrices.size / (short)sizeof(real_matrix4x3)),
						&render.camera.position);
					/* port: the second eye's replay: eye 1's copy moves with eye 1 */
					if (node_matrices != far.node_matrices)
					{
						rasterizer_eye_matrices(node_matrices,
							(short)(object->object.node_matrices.size / (short)sizeof(real_matrix4x3)),
							render_far_scenery_eye_matrices, &far);
					}
				}
				/* port: controller aim: the local player's own projectile, while young, draws a
				render-only copy moved toward the drawn gun's muzzle, and its bounding sphere with it
				(port/linux/game/projectile_offset.c) */
				{
					real_matrix4x3 const *halo_projectile_matrices(long, real_matrix4x3 const *, short);
					int halo_projectile_offset(long, float *);
					real_matrix4x3 const *object_node_matrices = node_matrices;

					object_get_drawn_bounding_sphere_center(object_index, &bounding_sphere_center);
					node_matrices = halo_projectile_matrices(
						object_index,
						node_matrices,
						(short)(object->object.node_matrices.size / (short)sizeof(real_matrix4x3)));
					if (node_matrices != object_node_matrices)
					{
						float offset[3];

						halo_projectile_offset(object_index, offset);
						bounding_sphere_center.x += offset[0];
						bounding_sphere_center.y += offset[1];
						bounding_sphere_center.z += offset[2];
					}
				}

				match_assert(
					"c:\\halo\\SOURCE\\render\\render_objects.c",
					415,
					data->lighting);

				if (!data->shadow)
				{
					if (definition->object.modifier_shader.index != NONE)
					{
						model_effect.modifier_shader = shader_definition_get(
							definition->object.modifier_shader.index);
						if (shader_type_is_valid_for_modifier(
							model_effect.modifier_shader->base.type))
						{
							model_effect.modifier_animation.colors =
								object->object.outgoing_change_colors;
							model_effect.modifier_animation.values =
								object->object.outgoing_function_values;
						}
						else
						{
							error(
								_error_silent,
								"### ERROR invalid modifier shader",
								model_effect.modifier_shader->base.type);
							model_effect.modifier_shader = NULL;
						}
					}

					if (TEST_FLAG(_object_mask_unit, object->object.type))
					{
						struct unit_datum *unit = unit_get(object_index);

						if (unit->unit.active_camouflage > 0.f)
						{
							model_effect.type =
								_render_model_effect_type_active_camouflage;
							model_effect.source_object_index = object_index;
							/* port: (as it is drawn: the pass sorts by it) */
							object_get_drawn_bounding_sphere_center(
								object_index,
								&model_effect.source_object_centroid);
							model_effect.intensity = unit->unit.active_camouflage;
							model_effect.parameter =
								unit->unit.active_camouflage_super_amount;
						}
					}

					if (TEST_FLAG(
						definition->object.flags,
						_object_transparency_self_occludes_bit))
					{
						model_effect.type = _render_model_effect_type_modifier;
						model_effect.source_object_index = object_index;
						object_get_drawn_bounding_sphere_center(
							object_index,
							&model_effect.source_object_centroid);
					}

					{
						struct object_header_datum *object_header =
							object_header_get(object_index);
						/* port: automatic zeroing of this large local was a top cost in the 128-player game-thread profile; only the debug text below uses it, after sprintf writes it Measured: with these first nine opt-outs, memset fell from 2.2% to 0.74% of the game thread and the zeroing cost per tick from 9.1% to 2.8% (M6, 128 players). */
						SIM_UNINITIALIZED char name[512];
						real_point3d text_point;

						if (debug_inactive_objects &&
							object->object.parent_object_index == NONE &&
							!TEST_FLAG(object_header->flags, _object_header_active_bit) &&
							definition->object.model.index != NONE)
						{
							/* point_from_line3d(center, global_up3d, 0.2f, &text_point), expanded so this
							   object does not emit the real_math.h point_from_line3d COMDAT */
							real_point3d const *center = &object->object.bounding_sphere_center;

							text_point.x = global_up3d->i * 0.2f + center->x;
							text_point.y = global_up3d->j * 0.2f + center->y;
							text_point.z = global_up3d->k * 0.2f + center->z;

							sprintf(
								name,
								"inactive %s",
								tag_name_strip_path(tag_get_name(object->definition_index)));

							render_debug_point(
								FALSE,
								center,
								object->object.bounding_sphere_radius,
								global_real_argb_blue);
							render_debug_string_at_point(
								FALSE,
								&text_point,
								name,
								global_real_argb_blue);
						}
					}

					render_model(
						definition->object.model.index,
						level_of_detail_pixels,
						node_matrices,
						object->object.region_permutations,
						object->object.outgoing_change_colors,
						object->object.outgoing_function_values,
						data->lighting,
						&bounding_sphere_center,
						object->object.bounding_sphere_radius,
						&model_effect,
						object_index,
						object->object.forced_shader_permutation_index,
						(data->no_planar_fog ? FLAG(_render_model_no_planar_fog_bit) : 0) |
						(clutter_lowest_lod && object_is_clutter(object_index) ? FLAG(_render_model_lowest_lod_bit) : 0));

					if (debug_objects)
					{
						object_type_render_debug(object_index);
					}
				}
				else
				{
					render_model(
						definition->object.model.index,
						level_of_detail_pixels * 0.3f,
						node_matrices,
						object->object.region_permutations,
						object->object.outgoing_change_colors,
						object->object.outgoing_function_values,
						data->lighting,
						&bounding_sphere_center,
						object->object.bounding_sphere_radius,
						NULL,
						object_index,
						object->object.forced_shader_permutation_index,
						FLAG(_render_model_shadow_bit));
				}
			}

			/* port: the body's widgets and children (the third-person weapon)
			go with its hidden torso */
			if (!data->shadow && !legs && object->object.first_widget_index != NONE && !first_person_body)
			{
				struct render_animation animation;

				animation.colors = object->object.outgoing_change_colors;
				animation.values = object->object.outgoing_function_values;
				widgets_render(object_index, data->lighting, &animation);
			}

			if (object->object.first_child_object_index != NONE && !first_person_body && !legs && !legs_shadow)
			{
				render_object_list(
					data,
					data->shadow ? NULL : &model_effect,
					object->object.first_child_object_index);
			}
		}

		/* port: the body pass draws the player's unit alone: seated, its next
		object is a seat-mate on the vehicle's child list, who would draw a
		second time under the weapon's stencil with the player's lighting (on
		foot the unit has no next object) */
		if (first_person_body_pass)
		{
			return;
		}

		object_index = object->object.next_object_index;
	}

	return;
}

static void interpolate_real_rgb_color(
	union real_rgb_color *color,
	union real_rgb_color const *desired_color,
	real maximum_delta)
{
	color->red += PIN(
		desired_color->red - color->red,
		-maximum_delta,
		maximum_delta);

	color->green += PIN(
		desired_color->green - color->green,
		-maximum_delta,
		maximum_delta);

	color->blue += PIN(
		desired_color->blue - color->blue,
		-maximum_delta,
		maximum_delta);

	return;
}

static void interpolate_real_argb_color(
	union real_argb_color *color,
	union real_argb_color const *desired_color,
	real maximum_delta)
{
	color->alpha += PIN(
		desired_color->alpha - color->alpha,
		-maximum_delta,
		maximum_delta);

	color->red += PIN(
		desired_color->red - color->red,
		-maximum_delta,
		maximum_delta);

	color->green += PIN(
		desired_color->green - color->green,
		-maximum_delta,
		maximum_delta);

	color->blue += PIN(
		desired_color->blue - color->blue,
		-maximum_delta,
		maximum_delta);

	return;
}

static void interpolate_normal(
	real_vector3d *normal,
	real_vector3d const *desired_normal,
	real maximum_delta)
{
	normal->i += PIN(
		desired_normal->i - normal->i,
		-maximum_delta,
		maximum_delta);

	normal->j += PIN(
		desired_normal->j - normal->j,
		-maximum_delta,
		maximum_delta);

	normal->k += PIN(
		desired_normal->k - normal->k,
		-maximum_delta,
		maximum_delta);

	normalize3d(normal);

	return;
}

static boolean render_object_shadow_begin(
	struct object_render_data *data,
	real level_of_detail)
{
	real_point3d center;
	real radius;
	real_vector3d shadow_right;
	union real_rgb_color shadow_color;
	struct object_datum *object;
	real shadow_intensity = level_of_detail;

	object_get_bounding_sphere(data->object_index, &center, &radius);
	/* port: the shadow is projected about the object as the frame draws it */
	object_get_drawn_bounding_sphere_center(data->object_index, &center);

	perpendicular3d(&data->lighting->shadow_vector, &shadow_right);
	normalize3d(&shadow_right);
	matrix4x3_from_point_and_vectors(
		&data->shadow_matrix,
		&center,
		&shadow_right,
		&data->lighting->shadow_vector);

	shadow_color = data->lighting->shadow_color;

	object = object_get(data->object_index);
	if (TEST_FLAG(_object_mask_unit, object->object.type))
	{
		struct unit_datum *unit = unit_get(data->object_index);

		if (unit->unit.active_camouflage > 0.f)
		{
			shadow_intensity = (1.f - unit->unit.active_camouflage) * level_of_detail;
		}
	}

	shadow_color.red = shadow_color.red * shadow_intensity + (1.f - shadow_intensity);
	shadow_color.green = shadow_color.green * shadow_intensity + (1.f - shadow_intensity);
	shadow_color.blue = shadow_color.blue * shadow_intensity + (1.f - shadow_intensity);

	return rasterizer_environment_shadow_begin(
		data->object_index,
		&data->shadow_matrix,
		&shadow_color,
		radius,
		&data->shadow_bounding_radius);
}

static void shadow_volume_plane_pair(
	real_vector3d const *normal,
	real_point3d const *point,
	real_plane3d *plane,
	real_plane3d *opposite_plane)
{
	plane->n = *normal;
	plane->d = dot_product3d(normal, (real_vector3d const *)point);
	negate_vector3d(&plane->n, &opposite_plane->n);
	opposite_plane->d = -plane->d;

	return;
}

static void render_object_shadow_end(
	struct object_render_data *data)
{
	real_plane3d shadow_volume_planes[NUMBER_OF_SHADOW_VOLUME_PLANES];
	real_rectangle3d shadow_volume_bounds;

	shadow_volume_plane_pair(
		&data->shadow_matrix.up,
		&data->shadow_matrix.position,
		&shadow_volume_planes[0],
		&shadow_volume_planes[1]);
	shadow_volume_planes[0].d -= data->shadow_bounding_radius * 0.5f;
	shadow_volume_planes[1].d -= data->shadow_bounding_radius * 4.f;

	shadow_volume_plane_pair(
		&data->shadow_matrix.forward,
		&data->shadow_matrix.position,
		&shadow_volume_planes[2],
		&shadow_volume_planes[3]);
	shadow_volume_planes[2].d -= data->shadow_bounding_radius;
	shadow_volume_planes[3].d -= data->shadow_bounding_radius;

	shadow_volume_plane_pair(
		&data->shadow_matrix.left,
		&data->shadow_matrix.position,
		&shadow_volume_planes[4],
		&shadow_volume_planes[5]);
	shadow_volume_planes[4].d -= data->shadow_bounding_radius;
	shadow_volume_planes[5].d -= data->shadow_bounding_radius;

	shadow_volume_bounds.x1 =
		ABS(data->shadow_matrix.forward.i) + ABS(data->shadow_matrix.left.i);
	shadow_volume_bounds.x0 = -shadow_volume_bounds.x1;
	shadow_volume_bounds.y1 =
		ABS(data->shadow_matrix.forward.j) + ABS(data->shadow_matrix.left.j);
	shadow_volume_bounds.y0 = -shadow_volume_bounds.y1;
	shadow_volume_bounds.z1 =
		ABS(data->shadow_matrix.forward.k) + ABS(data->shadow_matrix.left.k);
	shadow_volume_bounds.z0 = -shadow_volume_bounds.z1;

	shadow_volume_bounds.x0 += (data->shadow_matrix.up.i <= 0.f)
		? data->shadow_matrix.up.i * 4.f
		: data->shadow_matrix.up.i * -0.5f;
	shadow_volume_bounds.x1 += (data->shadow_matrix.up.i > 0.f)
		? data->shadow_matrix.up.i * 4.f
		: data->shadow_matrix.up.i * -0.5f;
	shadow_volume_bounds.y0 += (data->shadow_matrix.up.j <= 0.f)
		? data->shadow_matrix.up.j * 4.f
		: data->shadow_matrix.up.j * -0.5f;
	shadow_volume_bounds.y1 += (data->shadow_matrix.up.j > 0.f)
		? data->shadow_matrix.up.j * 4.f
		: data->shadow_matrix.up.j * -0.5f;
	shadow_volume_bounds.z0 += data->shadow_matrix.up.k * 4.f;
	shadow_volume_bounds.z1 -= data->shadow_matrix.up.k * 0.5f;

	shadow_volume_bounds.x0 = shadow_volume_bounds.x0 * data->shadow_bounding_radius +
		data->shadow_matrix.position.x;
	shadow_volume_bounds.x1 = shadow_volume_bounds.x1 * data->shadow_bounding_radius +
		data->shadow_matrix.position.x;
	shadow_volume_bounds.y0 = shadow_volume_bounds.y0 * data->shadow_bounding_radius +
		data->shadow_matrix.position.y;
	shadow_volume_bounds.y1 = shadow_volume_bounds.y1 * data->shadow_bounding_radius +
		data->shadow_matrix.position.y;
	shadow_volume_bounds.z0 = shadow_volume_bounds.z0 * data->shadow_bounding_radius +
		data->shadow_matrix.position.z;
	shadow_volume_bounds.z1 = shadow_volume_bounds.z1 * data->shadow_bounding_radius +
		data->shadow_matrix.position.z;

	structure_render_shadow(
		&data->shadow_matrix.position,
		data->shadow_bounding_radius * 4.f,
		&shadow_volume_bounds,
		NUMBER_OF_SHADOW_VOLUME_PLANES,
		shadow_volume_planes);

	rasterizer_environment_shadow_end();

	return;
}

static void object_render_state_refresh(
	long render_state_index,
	long object_index,
	real level_of_detail_pixels,
	boolean rebuild)
{
	struct object_render_state *state = object_render_state_get(render_state_index);
	long scene_age = render.scene_index - state->render_scene_index;
	long render_age = render.frame_index - state->render_frame_index;
	/* The native builds draw several frames per tick
	(port/linux/game/render_interpolation.c), and a refresh moves the lighting
	a fixed step toward its target: refresh at the intervals in ticks the
	Xbox refreshed at in frames, so lighting changes as fast as it did. */
	long refresh_age = game_time_get() - state->refresh_frame_index;
	boolean refresh = FALSE;

	if (refresh_age < 0 || scene_age < 0)
	{
		scene_age = 1;
		refresh_age = 1;
	}

	if (TEST_FLAG(object_get(object_index)->object.flags, _object_static_lighting_recompute_bit))
	{
		if (level_of_detail_pixels > OBJECT_RENDER_STATE_LARGE_PIXELS)
		{
			refresh = refresh_age > 0;
		}
		else if (level_of_detail_pixels > OBJECT_RENDER_STATE_SMALL_PIXELS)
		{
			refresh = refresh_age > OBJECT_RENDER_STATE_LARGE_INTERVAL;
		}
		else
		{
			refresh = refresh_age > OBJECT_RENDER_STATE_SMALL_INTERVAL;
		}
	}

	if (refresh &&
		render_age > 1 &&
		TEST_FLAG(
			object_get(object_index)->object.flags,
			_object_static_lighting_recompute_bit))
	{
		rebuild = TRUE;
	}

	if (rebuild || refresh)
	{
		state->object_index = object_index;
		lights_prepare_for_object_static(object_index, &state->desired_lighting);
		state->level_of_detail_pixels = level_of_detail_pixels;
		state->refresh_frame_index = game_time_get();
	}

	if (rebuild || scene_age > 0)
	{
		lights_prepare_for_object_dynamic(object_index, &state->desired_lighting);
	}

	if (!rebuild && !refresh)
	{
		if (scene_age > 0)
		{
			state->lighting.point_light_count = state->desired_lighting.point_light_count;
			state->lighting.point_light_indices[0] =
				state->desired_lighting.point_light_indices[0];
			state->lighting.point_light_indices[1] =
				state->desired_lighting.point_light_indices[1];
		}
	}
	else if (!rebuild && object_light_interpolate)
	{
		real_vector3d velocity;
		struct render_lighting *lighting = &state->lighting;
		struct render_lighting *desired_lighting = &state->desired_lighting;

		match_assert(
			"c:\\halo\\SOURCE\\render\\render_objects.c",
			635,
			state->desired_lighting.distant_light_count==2);

		object_get_velocities(object_index, &velocity, NULL);
		if (velocity.i != 0.f ||
			velocity.j != 0.f ||
			velocity.k != 0.f ||
			object_try_and_get_and_verify_type(object_index, _object_mask_machine))
		{
			interpolate_real_rgb_color(
				&lighting->ambient_color,
				&desired_lighting->ambient_color,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_real_argb_color(
				&lighting->reflection_tint_color,
				&desired_lighting->reflection_tint_color,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_real_rgb_color(
				&lighting->distant_lights[0].color,
				&desired_lighting->distant_lights[0].color,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_normal(
				&lighting->distant_lights[0].direction,
				&desired_lighting->distant_lights[0].direction,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_real_rgb_color(
				&lighting->distant_lights[1].color,
				&desired_lighting->distant_lights[1].color,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_normal(
				&lighting->distant_lights[1].direction,
				&desired_lighting->distant_lights[1].direction,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
			interpolate_normal(
				&lighting->shadow_vector,
				&desired_lighting->shadow_vector,
				OBJECT_LIGHTING_MAXIMUM_SHADOW_VECTOR_DELTA);
			interpolate_real_rgb_color(
				&lighting->shadow_color,
				&desired_lighting->shadow_color,
				OBJECT_LIGHTING_MAXIMUM_COLOR_DELTA);
		}

		state->lighting.point_light_count = state->desired_lighting.point_light_count;
		state->lighting.point_light_indices[0] =
			state->desired_lighting.point_light_indices[0];
		state->lighting.point_light_indices[1] =
			state->desired_lighting.point_light_indices[1];
	}
	else
	{
		state->lighting = state->desired_lighting;
	}

	{
		short point_light_index;

		for (point_light_index = 0;
			point_light_index < state->lighting.point_light_count;
			point_light_index++)
		{
			match_assert(
				"c:\\halo\\SOURCE\\render\\render_objects.c",
				690,
				state->lighting.point_light_indices[point_light_index]>=0 &&
					state->lighting.point_light_indices[point_light_index]<debug_rasterizer_light_count);
		}
	}

	state->render_scene_index = render.scene_index;
	state->render_frame_index = render.frame_index;

	return;
}

static long object_get_cached_render_state(
	long object_index,
	real level_of_detail_pixels)
{
	struct object_datum *object = object_get(object_index);
	long render_state_index = NONE;

	if (object->object.cached_render_state_index != NONE &&
		object_render_state_get(object->object.cached_render_state_index)->object_index ==
			object_index)
	{
		render_state_index = object->object.cached_render_state_index;
	}

	if (render_state_index == NONE)
	{
		render_state_index = datum_new(cached_object_render_states);
		if (render_state_index == NONE)
		{
			real oldest_age = REAL_MIN;
			long index;

			for (index = data_next_index(cached_object_render_states, NONE);
				index != NONE;
				index = data_next_index(cached_object_render_states, index))
			{
				real age = (real)(render.scene_index -
					object_render_state_get(index)->render_scene_index);

				if (age < 0.f)
				{
					age = MAXIMUM_OBJECT_RENDER_STATE_AGE;
				}

				if (age > oldest_age)
				{
					oldest_age = age;
					render_state_index = index;
				}
			}
		}

		if (render_state_index != NONE)
		{
			object_render_state_refresh(
				render_state_index,
				object_index,
				level_of_detail_pixels,
				TRUE);
			object->object.cached_render_state_index = render_state_index;
		}
	}
	else
	{
		object_render_state_refresh(
			render_state_index,
			object_index,
			level_of_detail_pixels,
			FALSE);
	}

	return render_state_index;
}

/* port: blocked lights' caster walker (light_visibility.h): an object with no shadow this frame (too faint in the
dark, or of a shadowless kind such as a door) that stands in a traced light's reach still blocks it. Its models are
drawn in shadow mode and name their parts as casters, with no map and no apply (rasterizer_xbox_shadows.c) */
static void render_object_light_casters(
	struct object_render_data *data)
{
	if (!lights_object_blocks_light(data->object_index) ||
		!rasterizer_environment_shadow_casters_begin(data->object_index))
		return;
	data->lighting = object_get_cached_render_lighting(
		data->object_index,
		object_get_level_of_detail_pixels(data->object_index));
	render_object_list(data, NULL, data->object_index);
	rasterizer_environment_shadow_casters_end();
}

/* port: debug.savings_counters (port/linux/src/savings_counters.h, d3d8_device.c): whether a shadow map about to be
generated has the inputs the frame before generated it from: the shadow's matrix and radius, and for the caster and
everything it carries (the objects render_object_list draws) the node matrices as drawn and the region permutations.
Counts only. The model's level of detail is left out, so the count is the most a kept map could save */
extern int halo_savings_counters_on;
void halo_savings_caster_begin(void);
void halo_savings_caster_add(const void *data, unsigned long size);
void halo_savings_caster_end(long absolute_index, long frame);

enum { SAVINGS_CASTER_DEPTH = 8 };

static void savings_caster_list(
	long object_index,
	short depth)
{
	while (object_index != NONE)
	{
		struct object_datum *object = object_get(object_index);
		long words[2];

		words[0] = object_index;
		words[1] = object->object.node_matrices.size;
		halo_savings_caster_add(words, sizeof(words));
		if (object->object.node_matrices.size > 0)
		{
			halo_savings_caster_add(
				object_get_node_matrices(object_index),
				(unsigned long)object->object.node_matrices.size);
		}
		halo_savings_caster_add(
			object->object.region_permutations,
			sizeof(object->object.region_permutations) & ~3UL);
		if (object->object.first_child_object_index != NONE && depth < SAVINGS_CASTER_DEPTH)
		{
			savings_caster_list(object->object.first_child_object_index, depth + 1);
		}
		object_index = object->object.next_object_index;
	}

	return;
}

static void savings_caster_note_inputs(
	struct object_render_data const *data)
{
	halo_savings_caster_begin();
	halo_savings_caster_add(&data->shadow_matrix, sizeof(data->shadow_matrix));
	halo_savings_caster_add(&data->shadow_bounding_radius, sizeof(data->shadow_bounding_radius));
	savings_caster_list(data->object_index, 0);
	halo_savings_caster_end(DATUM_INDEX_TO_ABSOLUTE_INDEX(data->object_index), render.frame_index);

	return;
}

static void render_object(
	struct object_render_data *data)
{
	if (data->shadow)
	{
		struct object_datum *object = object_get(data->object_index);

		if (!object_is_first_person_camera(data->object_index) &&
			TEST_FLAG(object->object.flags, _object_shadowless_bit) &&
			!shadow_prop_object_allowed(data->object_index, object) &&
			!TEST_FLAG(object->object.flags, _object_invisible_bit))
		{
			render_object_light_casters(data);
			return;
		}

		/* port: the first-person body casts its shadow (first_person_body.c),
		except in a mirror, as in mono */
		if ((!object_is_first_person_camera(data->object_index) ||
				(halo_first_person_body(data->object_index) && !render.camera.mirrored) ||
				first_person_legs_shadow(data->object_index)) &&
			(!TEST_FLAG(object->object.flags, _object_shadowless_bit) || shadow_prop_object_allowed(data->object_index, object)) &&
			(!TEST_FLAG(object->object.flags, _object_invisible_bit) ||
				object->object.first_child_object_index != NONE))
		{
			real level_of_detail_pixels;
			real shadow_darkness;
			/* port: display.shadow_minimum_size */
			real minimum_pixels = object_shadow_minimum_pixels(data->object_index);

			if (minimum_pixels > OBJECT_SHADOW_MINIMUM_PIXELS &&
				shadow_minimum_size_culled(
					object_get_level_of_detail_pixels(data->object_index),
					minimum_pixels))
			{
				return;
			}

			data->lighting = object_get_cached_render_lighting(
				data->object_index,
				object_get_level_of_detail_pixels(data->object_index));

			level_of_detail_pixels = object_get_level_of_detail_pixels(data->object_index);
			shadow_darkness = 1.f - real_rgb_color_brightness(&data->lighting->shadow_color);

			if (level_of_detail_pixels > minimum_pixels && shadow_darkness > OBJECT_SHADOW_MINIMUM_DARKNESS)
			{
				real size_fraction =
					shadow_minimum_size_fraction(level_of_detail_pixels, minimum_pixels);
				real darkness_fraction =
					(shadow_darkness - OBJECT_SHADOW_MINIMUM_DARKNESS) * 9.0909081f;

				size_fraction = PIN(size_fraction, 0.f, 1.f);
				darkness_fraction = PIN(darkness_fraction, 0.f, 1.f);

				if (render_object_shadow_begin(data, darkness_fraction * size_fraction))
				{
					/* port: generated now and applied with the window's
					others (render_object_shadows), or applied as the game
					does */
					short handle = rasterizer_environment_shadow_handle();

					if (!rasterizer_environment_shadow_reused())
					{
						/* port: debug.savings_counters */
						if (halo_savings_counters_on)
							savings_caster_note_inputs(data);
						render_object_list(data, NULL, data->object_index);
					}
					if (handle != NONE && deferred_shadow_apply_count < MAXIMUM_DEFERRED_SHADOWS)
					{
						struct deferred_shadow_apply *apply = &deferred_shadow_applies[deferred_shadow_apply_count++];

						rasterizer_environment_shadow_generate_end();
						apply->object_index = data->object_index;
						apply->handle = handle;
						apply->shadow_matrix = data->shadow_matrix;
						apply->shadow_bounding_radius = data->shadow_bounding_radius;
					}
					else
					{
						if (handle != NONE)
							rasterizer_environment_shadow_generate_end();
						render_object_shadow_end(data);
					}
				}
				else if (render_shadows_deferring && deferred_shadow_apply_count < MAXIMUM_DEFERRED_SHADOWS)
				{
					/* port: no slot left this frame */
					struct deferred_shadow_apply *apply = &deferred_shadow_applies[deferred_shadow_apply_count++];

					apply->object_index = data->object_index;
					apply->handle = NONE;
				}
			}
			else
				render_object_light_casters(data);
		}
	}
	else
	{
		struct object_datum *object = object_get(data->object_index);
		boolean needs_lighting;

		if (!TEST_FLAG(object->object.flags, _object_invisible_bit) ||
			object->object.first_child_object_index != NONE ||
			widgets_need_lighting(object->object.first_widget_index))
		{
			needs_lighting = TRUE;
		}
		else
		{
			needs_lighting = FALSE;
		}

		if (needs_lighting || object->object.first_widget_index != NONE)
		{
			struct object_definition *definition =
				object_definition_get(object->definition_index);

			if (needs_lighting)
			{
				data->lighting = object_get_cached_render_lighting(
					data->object_index,
					object_get_level_of_detail_pixels(data->object_index));
			}
			else
			{
				data->lighting = NULL;
			}

			if (editor_preprocess_rendered_object(data->object_index, data->lighting))
			{
				struct render_model_effect model_effect;
				real_point3d drawn_center; /* port: */

				model_effect.type = _render_model_effect_type_none;
				model_effect.modifier_shader = NULL;
				model_effect.modifier_animation.values = NULL;
				model_effect.modifier_animation.colors = NULL;

				object_get_drawn_bounding_sphere_center(data->object_index, &drawn_center);
				data->no_planar_fog =
					render.fog.planar_mode != _render_planar_fog_mode_normal ||
					plane3d_distance_to_point(
						&render.fog.plane,
						&drawn_center) >
						definition->object.bounding_radius;

				/* port: the object whose lights a longer point light list is gathered for, while it and its
				attachments are drawn (rasterizer_set_model_lighting) */
				rasterizer_port_point_light_object = data->object_index;
				render_object_list(data, &model_effect, data->object_index);
				rasterizer_port_point_light_object = NONE;
			}
		}
	}

	return;
}

static void process_rendered_objects(
	struct object_render_data *data)
{
	short rendered_object_index;

	for (rendered_object_index = 0;
		rendered_object_index < render_object_globals.rendered_object_count;
		rendered_object_index++)
	{
		data->object_index =
			render_object_globals.rendered_object_indices[rendered_object_index];
		render_object(data);
	}

	return;
}

/* port: head-tracked stereo's body: the player's unit, which the object
pass skipped as in mono, drawn alone after the first-person weapon
(port/linux/game/first_person_body.c), then again with the cull reversed
for the inside faces its cut neck shows, in a flat dark color
(halo_first_person_body_fill, rasterizer_xbox_models.c), both under the
weapon pass's stencil reject, with its depth clamped rather than clipped
at the near plane (halo_first_person_body_set_depth_clamp). It draws when its root (the vehicle when
seated, the unit itself on foot) is in the rendered list: a seated unit is
a child object, never in a cluster, so the list holds only its vehicle.
Never in a mirror's window, where the object pass draws the whole player
already */
static void render_first_person_body(
	struct object_render_data *data)
{
	long player_index = local_player_get_player_index(render.local_player_index);
	long unit_index = player_index == NONE ? NONE : player_get(player_index)->unit_index;
	long root_index;
	short rendered_object_index;

	if (unit_index == NONE || render.camera.mirrored || !halo_first_person_body(unit_index))
	{
		return;
	}

	root_index = unit_index;
	while (object_get(root_index)->object.parent_object_index != NONE)
	{
		root_index = object_get(root_index)->object.parent_object_index;
	}

	for (rendered_object_index = 0;
		rendered_object_index < render_object_globals.rendered_object_count;
		rendered_object_index++)
	{
		if (render_object_globals.rendered_object_indices[rendered_object_index] == root_index)
		{
			first_person_body_pass = TRUE;
			halo_first_person_body_set_depth_clamp(TRUE);
			data->object_index = unit_index;
			render_object(data);
			halo_first_person_body_set_fill(TRUE);
			render_object(data);
			halo_first_person_body_set_fill(FALSE);
			halo_first_person_body_set_depth_clamp(FALSE);
			first_person_body_pass = FALSE;
			break;
		}
	}

	return;
}
