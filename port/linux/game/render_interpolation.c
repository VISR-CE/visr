/*
RENDER_INTERPOLATION.C

Frames between the game's 30 Hz ticks, for the native ports (port/linux,
port/ios, port/windows; see port/linux/README.md, "Frame rate").

The game simulates in 30 Hz ticks and originally drew one frame per tick.
The ports draw at the display's refresh rate instead, and every frame shows
the world between the last two ticks: after each tick the camera, every
object's node matrices and the first-person weapon's pose are kept, and a
frame blends the previous and the latest by how far the game clock has run
into the next tick. That puts what is drawn one tick (33 ms) behind the
simulation, the usual price of interpolation. (A Catmull-Rom spline would
also need the tick after the pair it spans: two ticks behind.)

Rotations are blended as quaternions (normalised lerp, taking the shorter
way round), positions and scales linearly. Anything that moves further than
a tick of motion plausibly allows (teleports, respawns, camera cuts) snaps
instead of sweeping across the world, and so does a pose whose nodes moved
too far for one tick: two snapshots of different poses (a model swapped,
another weapon's skeleton, a pose left from seconds before) blended node by
node stretch vertices across the screen.

Particles, contrails and other effects already move every frame
(game_frame), so they need nothing here.

An object the distributed netcode moves to where the host has it
(port/linux/game/network_objects.c) is drawn gliding there over a few ticks
rather than jumping: its snapshots move with it, and the difference is drawn
on top of it, whole until the next tick and fading from then on (no more than
a few world units of it: further is a jump). A local player's view glides so
with their unit, and with what it rides.
*/

#include "photo_mode.h"
#include "cseries.h"
#include "math/real_math.h"
#include "objects/objects.h"
#include "camera/camera_scripting.h"
#include "camera/director.h"
#include "camera/observer.h"
#include "cutscene/cinematics.h"
#include "game/game.h"
#include "game/players.h"
#include "render/render_cameras.h"
#include "units/units.h"
#include "../src/halo_stereo.h"
#include "../src/input_replay.h"
#include "interpolation_lead.h"
#include "presentation_turn.h"
#include "motion_verdict.h"
#ifdef HALO_ILP32
#include "physics/collisions.h"
#include "units/bipeds.h"
#include "../src/port_graphics_modes.h"
#include "../src/turn_warp.h"
#include "turn_warp_guest.h"
#endif

/* main.c */
boolean main_port_main_menu_loaded(void);

/* port/linux/src/port_config.c */
int config_boolean(const char *name);
unsigned long config_changes(void);
int config_graphics_mode(void);

#include <math.h>
#include <stdlib.h>
#include <string.h>

/* the platform layer's (sdl_platform.c, xbox_kernel.c) */
int halo_frame_trace_enabled(void);
double halo_frame_trace_milliseconds(void);
int platform_fixed_timestep(void);
void platform_log(const char *format, ...);

/* ---------- constants */

/* (by absolute index: the object array's all) */
#define MAXIMUM_INTERPOLATED_OBJECTS MAXIMUM_OBJECTS_PER_MAP
#define MAXIMUM_INTERPOLATED_NODES 64

/* world units (10 feet each) a node may move in one tick before it snaps:
well beyond any vehicle, short of any teleport */
#define OBJECT_SNAP_DISTANCE MOTION_VERDICT_ROOT_JUMP
/* ... a node may move in the object's root node's frame in one tick before
the pose is taken for a new one, not blended to: further than any limb or
part of a model moves in 33 ms (37 m/s), short of the game changing a pose
at once (an actor waking from dormancy, a model swapped), which blended
sweeps the vertices through poses it never had. (In the root's frame, so
that the whole object turning moves nothing: measured in the world, a fast
turn swung the head and weapon far enough to snap, and characters moved
like robots.) */
#define NODE_SNAP_DISTANCE MOTION_VERDICT_NODE_CHANGE
/* ... a first-person node may move relative to the camera */
#define FIRST_PERSON_SNAP_DISTANCE 0.25f
/* a correction's difference left drawn after each tick (of 1) */
#define CORRECTION_DECAY 0.6f
/* ... and small enough to be none */
#define CORRECTION_NEGLIGIBLE 0.001f
/* ... or so large that it is no glide but a jump (corrections come one on
another: their sum is drawn): past the largest a client's own unit or
vehicle is corrected by (3 and 4 world units), short of a snap */
#define CORRECTION_MAXIMUM 8.0f

/* ---------- structures */

struct interpolation_quaternion
{
	real i, j, k, w;
};

/* a node's rotation: whether its basis is one a quaternion can hold, and
that quaternion */
struct interpolation_rotation
{
	struct interpolation_quaternion quaternion;
	boolean is_rotation;
};

struct interpolated_object
{
	long object_index; /* NONE when unused */
	long tick; /* the tick of the latest snapshot */
	short node_count;
	short node_capacity;
	boolean has_previous;
	byte latest; /* which snapshot is the latest */
	long blended_frame;
	/* where it is drawn from where it is: a correction fading, and those
	since the last tick, drawn whole until the next begins to fade them */
	real_vector3d correction;
	real_vector3d correction_pending;
	/* [0] and [1]: the two snapshots, [2]: the blend drawn this frame */
	real_matrix4x3 *nodes;
	/* ... the two snapshots' rotations, found when first blended */
	struct interpolation_rotation *rotations;
	boolean rotations_valid[2];
	/* what each snapshot's object rode, and the root's step over the tick
	before the two snapshots' (motion_verdict.h) */
	long parent_object_index[2];
	real_vector3d root_step_before;
	boolean has_step_before;
	/* what the game said it did to the object (motion_verdict_note): during
	the tick now running, and over the tick of the latest snapshot */
	long note_object_index;
	byte note;
	byte note_latest;
	/* the record (motion_verdict.h), kept at each snapshot. The root's step
	over the latest tick in the frame it moves in (its carrier's node when
	step_parent is one, else its own of a tick before), usable as the step
	before only when that tick was no jump; where the root is in its carrier's
	frame; each node's step in the root's frame and the tick they are of */
	real_vector3d step;
	long step_parent;
	boolean step_valid;
	boolean unwritten; /* it rode a carrier and the latest tick did not write its nodes */
	boolean drawn_carried; /* the last frame drew it on its carrier's node as drawn: with the carrier's correction, not its own */
	real followed_step; /* the longest step it took lately (motion_verdict.h) */
	long follows_host_tick; /* the last tick the netcode put it exactly where the host has it, or NONE */
	real_point3d carrier_local;
	long carrier_local_parent;
	/* the node it rides, and where the latest tick left that node */
	short carrier_node;
	real_matrix4x3 carrier_latest;
	real_vector3d *node_steps;
	long node_steps_tick;
	/* ... and what it says of the latest tick: the object's own motion, and
	the nodes whose pose changed (a bit each) */
	struct motion_record_motion motion;
	unsigned long long nodes_changed;
	/* how this tick's frames draw it: found at the first of them */
	long verdict_tick;
	struct motion_verdict verdict;
};

struct interpolated_camera
{
	long tick;
	boolean valid;
	boolean has_previous;
	struct observer_result previous;
	struct observer_result latest;
	struct observer_result blended;
	/* what each rode when it was kept (camera_carrier), NONE for a place in
	the world or an object the tick has no record of; and its place from that
	object's root as the tick left it (in the world, with no carrier). A pair
	one object carried is judged
	and drawn by those places, from the root as each frame draws it, so the
	camera goes where its carrier is drawn: between the ticks, at the latest
	one, gliding on a correction */
	long previous_carrier;
	long latest_carrier;
	real_point3d previous_offset;
	real_point3d latest_offset;
	/* HEAD mode: the head yaw each holds (halo_stereo_head_yaw_taken when it
	was kept: the first-person camera is posed each frame from the facing,
	which has the head's yaw the look had taken by then), and whether it was
	posed from the facing at all (camera_facing_posed) */
	real previous_head_yaw;
	real latest_head_yaw;
	boolean previous_facing_posed;
	boolean latest_facing_posed;
	/* how the frames between the two are drawn: judged once, when the latest
	was kept (camera_judge), and whether by the places from one carrier */
	struct motion_camera_step step;
	boolean carried;
	/* what the game said it did to the camera since the latest was kept
	(motion_camera_note; enum motion_camera_event): taken by the next one
	kept, which is then not blended from this one */
	byte note;
	/* the step the kept pair made, per tick, in the frame it was judged in
	(step_carrier: the carrier of a carried pair, NONE for the world), for
	the next pair to be judged against; step_known once a pair has made one */
	real_vector3d step_made;
	long step_carrier;
	boolean step_known;
	/* how far into its tick the frame that kept each sample was, by the
	game's clock (interpolation_tick_fraction: a script's camera moves by
	that clock's frame time, not by the blend the frame drew at), and the
	pair's step divided by the game time between those two frames, where
	there was enough of it to divide by: a camera that moves every frame has
	moved for that long, not for a whole tick */
	real previous_fraction;
	real latest_fraction;
	real_vector3d step_made_timed;
	boolean step_timed_known;
};

struct interpolated_first_person
{
	long tick;
	short node_count;
	boolean has_previous;
	real_matrix4x3 previous[MAXIMUM_INTERPOLATED_NODES];
	real_matrix4x3 latest[MAXIMUM_INTERPOLATED_NODES];
};

/* ---------- globals */

static struct interpolated_object *interpolated_objects;
static struct interpolated_camera interpolated_cameras[MAXIMUM_LOCAL_PLAYERS];
static struct interpolated_first_person interpolated_first_person[MAXIMUM_LOCAL_PLAYERS];
static long interpolation_tick;
/* how far into its tick the game's clock was when this frame began, as the
clock has it (the frame's blend, interpolation_fraction, is that corrected for
the display's lead and pinned: where things are drawn, not when the frame
was) */
static real interpolation_tick_fraction;
/* a tick ran since the loop clock's last read (the display's schedule, below) */
static int loop_frame_ticked;
static long interpolation_frame;
static boolean interpolation_rendering;
static real interpolation_fraction = 1.0f;

/* ---------- blending */

static real lerp(real a, real b, real t)
{
	return a + (b - a) * t;
}

static void point_lerp(real_point3d const *a, real_point3d const *b, real t, real_point3d *result)
{
	result->x = lerp(a->x, b->x, t);
	result->y = lerp(a->y, b->y, t);
	result->z = lerp(a->z, b->z, t);
}

static real vector_length(real_vector3d const *v)
{
	return (real)sqrt(v->i * v->i + v->j * v->j + v->k * v->k);
}

static void vector_nlerp(real_vector3d const *a, real_vector3d const *b, real t, real_vector3d *result)
{
	real length;

	result->i = lerp(a->i, b->i, t);
	result->j = lerp(a->j, b->j, t);
	result->k = lerp(a->k, b->k, t);
	length = vector_length(result);
	if (length > 1e-6f)
	{
		result->i /= length;
		result->j /= length;
		result->k /= length;
	}
	else
	{
		*result = *b;
	}
}

/* an orthonormal right-handed basis, which a quaternion can represent */
static boolean basis_is_rotation(real_matrix4x3 const *matrix)
{
	real_vector3d cross;
	real determinant;

	if (fabs(vector_length(&matrix->forward) - 1.0f) > 1e-2f ||
		fabs(vector_length(&matrix->left) - 1.0f) > 1e-2f ||
		fabs(vector_length(&matrix->up) - 1.0f) > 1e-2f)
	{
		return FALSE;
	}
	cross.i = matrix->forward.j * matrix->left.k - matrix->forward.k * matrix->left.j;
	cross.j = matrix->forward.k * matrix->left.i - matrix->forward.i * matrix->left.k;
	cross.k = matrix->forward.i * matrix->left.j - matrix->forward.j * matrix->left.i;
	determinant = cross.i * matrix->up.i + cross.j * matrix->up.j + cross.k * matrix->up.k;
	return determinant > 0.5f;
}

/* whether what the latest tick has on root LATEST can be carried to where the root is drawn on its way there from
PREVIOUS: a root that did not move carries it as it is; one that did has to be blended and turned back, which a
matrix with no scale or a basis that is not a rotation cannot be */
static boolean root_carries_pose(real_matrix4x3 const *previous, real_matrix4x3 const *latest)
{
	return !memcmp(previous, latest, sizeof(real_matrix4x3)) ||
		(previous->scale != 0.0f && latest->scale != 0.0f && basis_is_rotation(previous) && basis_is_rotation(latest));
}

/* the basis vectors are the matrix's columns (x forward, y left, z up) */
static void quaternion_from_basis(real_matrix4x3 const *matrix, struct interpolation_quaternion *q)
{
	real m00 = matrix->forward.i, m10 = matrix->forward.j, m20 = matrix->forward.k;
	real m01 = matrix->left.i, m11 = matrix->left.j, m21 = matrix->left.k;
	real m02 = matrix->up.i, m12 = matrix->up.j, m22 = matrix->up.k;
	real trace = m00 + m11 + m22;
	real s;

	if (trace > 0.0f)
	{
		s = 0.5f / (real)sqrt(trace + 1.0f);
		q->w = 0.25f / s;
		q->i = (m21 - m12) * s;
		q->j = (m02 - m20) * s;
		q->k = (m10 - m01) * s;
	}
	else if (m00 > m11 && m00 > m22)
	{
		s = 2.0f * (real)sqrt(1.0f + m00 - m11 - m22);
		q->w = (m21 - m12) / s;
		q->i = 0.25f * s;
		q->j = (m01 + m10) / s;
		q->k = (m02 + m20) / s;
	}
	else if (m11 > m22)
	{
		s = 2.0f * (real)sqrt(1.0f + m11 - m00 - m22);
		q->w = (m02 - m20) / s;
		q->i = (m01 + m10) / s;
		q->j = 0.25f * s;
		q->k = (m12 + m21) / s;
	}
	else
	{
		s = 2.0f * (real)sqrt(1.0f + m22 - m00 - m11);
		q->w = (m10 - m01) / s;
		q->i = (m02 + m20) / s;
		q->j = (m12 + m21) / s;
		q->k = 0.25f * s;
	}
}

static void basis_from_quaternion(struct interpolation_quaternion const *q, real_matrix4x3 *matrix)
{
	real ii = q->i * q->i, jj = q->j * q->j, kk = q->k * q->k;
	real ij = q->i * q->j, ik = q->i * q->k, jk = q->j * q->k;
	real wi = q->w * q->i, wj = q->w * q->j, wk = q->w * q->k;

	matrix->forward.i = 1.0f - 2.0f * (jj + kk);
	matrix->forward.j = 2.0f * (ij + wk);
	matrix->forward.k = 2.0f * (ik - wj);
	matrix->left.i = 2.0f * (ij - wk);
	matrix->left.j = 1.0f - 2.0f * (ii + kk);
	matrix->left.k = 2.0f * (jk + wi);
	matrix->up.i = 2.0f * (ik + wj);
	matrix->up.j = 2.0f * (jk - wi);
	matrix->up.k = 1.0f - 2.0f * (ii + jj);
}

static void rotation_from_matrix(real_matrix4x3 const *matrix, struct interpolation_rotation *rotation)
{
	rotation->is_rotation = basis_is_rotation(matrix);
	if (rotation->is_rotation)
		quaternion_from_basis(matrix, &rotation->quaternion);
}

/* a matrix a fraction t of the way from a to b, their rotations found */
static void matrix_blend_rotations(
	real_matrix4x3 const *a,
	real_matrix4x3 const *b,
	struct interpolation_rotation const *rotation_a,
	struct interpolation_rotation const *rotation_b,
	real t,
	real_matrix4x3 *result)
{
	result->scale = lerp(a->scale, b->scale, t);
	point_lerp(&a->position, &b->position, t, &result->position);
	if (rotation_a->is_rotation && rotation_b->is_rotation)
	{
		struct interpolation_quaternion qa = rotation_a->quaternion, qb = rotation_b->quaternion, q;
		real length;

		/* q and -q are the same rotation: take the shorter way round */
		if (qa.i * qb.i + qa.j * qb.j + qa.k * qb.k + qa.w * qb.w < 0.0f)
		{
			qb.i = -qb.i;
			qb.j = -qb.j;
			qb.k = -qb.k;
			qb.w = -qb.w;
		}
		q.i = lerp(qa.i, qb.i, t);
		q.j = lerp(qa.j, qb.j, t);
		q.k = lerp(qa.k, qb.k, t);
		q.w = lerp(qa.w, qb.w, t);
		length = (real)sqrt(q.i * q.i + q.j * q.j + q.k * q.k + q.w * q.w);
		if (length > 1e-6f)
		{
			q.i /= length;
			q.j /= length;
			q.k /= length;
			q.w /= length;
			basis_from_quaternion(&q, result);
			return;
		}
	}
	/* a basis a quaternion cannot hold (scaled or mirrored): blend it as is */
	result->forward.i = lerp(a->forward.i, b->forward.i, t);
	result->forward.j = lerp(a->forward.j, b->forward.j, t);
	result->forward.k = lerp(a->forward.k, b->forward.k, t);
	result->left.i = lerp(a->left.i, b->left.i, t);
	result->left.j = lerp(a->left.j, b->left.j, t);
	result->left.k = lerp(a->left.k, b->left.k, t);
	result->up.i = lerp(a->up.i, b->up.i, t);
	result->up.j = lerp(a->up.j, b->up.j, t);
	result->up.k = lerp(a->up.k, b->up.k, t);
}

/* the vector's parts' sum, large enough to be a correction (so written that
one not a number is none) */
static boolean correction_significant(real_vector3d const *correction)
{
	return fabs(correction->i) + fabs(correction->j) + fabs(correction->k) >= CORRECTION_NEGLIGIBLE;
}

/* a correction a tick on: what was drawn fades, what came since is drawn
whole from now on, fading from the next */
static void correction_advance(real_vector3d *correction, real_vector3d *pending)
{
	correction->i = correction->i * CORRECTION_DECAY + pending->i;
	correction->j = correction->j * CORRECTION_DECAY + pending->j;
	correction->k = correction->k * CORRECTION_DECAY + pending->k;
	*pending = *global_zero_vector3d;
	if (!correction_significant(correction))
		*correction = *global_zero_vector3d;
}

/* a correction as drawn this frame: fading through the tick as it does tick
to tick, and those since the tick whole */
static void correction_drawn(real_vector3d const *correction, real_vector3d const *pending, real_vector3d *drawn)
{
	real fade = lerp(1.0f, CORRECTION_DECAY, interpolation_fraction);

	drawn->i = correction->i * fade + pending->i;
	drawn->j = correction->j * fade + pending->j;
	drawn->k = correction->k * fade + pending->k;
}

/* a correction added (offset): all of it dropped when the sum is too large
to glide (or not a number) */
static void correction_add(real_vector3d *correction, real_vector3d *pending, real_vector3d const *offset)
{
	real i, j, k;

	pending->i += offset->i;
	pending->j += offset->j;
	pending->k += offset->k;
	i = correction->i + pending->i;
	j = correction->j + pending->j;
	k = correction->k + pending->k;
	if (!(i * i + j * j + k * k <= CORRECTION_MAXIMUM * CORRECTION_MAXIMUM))
	{
		*correction = *global_zero_vector3d;
		*pending = *global_zero_vector3d;
	}
}

static real distance_squared(real_point3d const *a, real_point3d const *b)
{
	real x = a->x - b->x, y = a->y - b->y, z = a->z - b->z;

	return x * x + y * y + z * z;
}

/* ---------- objects */

/* the game put the object somewhere else during the tick now running
(halo_linux_source_fixups.h): kept for the tick's snapshot. By the object's
index, so a note for an object created this tick is not taken for the one
that had its place */
void motion_verdict_note(long object_index, int event)
{
	long absolute_index;

	if (!interpolated_objects || object_index == NONE)
		return;
	absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	if (absolute_index >= MAXIMUM_INTERPOLATED_OBJECTS)
		return;
	/* (a relocation stands over a host's update noted the same tick) */
	if (event == _motion_verdict_event_follows_host &&
		interpolated_objects[absolute_index].note_object_index == object_index &&
		interpolated_objects[absolute_index].note != _motion_verdict_event_none)
	{
		return;
	}
	interpolated_objects[absolute_index].note_object_index = object_index;
	interpolated_objects[absolute_index].note = (byte)event;
}

/* The record of the tick just snapshotted (motion_verdict.h): whether the
object's root went on as it was going or jumped, and which nodes' poses
changed, from its steps against the tick before's. CARRIER: the node it rides,
where the tick left it (NULL for none). debug.frame_trace prints every object
it judged other than plain motion, with the numbers the margins are set from */
#define TRACE_ROOT_CHANGE 0.3f
/* how far a carrier goes under a rider before the rider's unmoved nodes mean nobody wrote them */
#define UNWRITTEN_CARRIER_MOVE 0.001f
/* how many ticks after a host's update a client's copy is still taken to be
following the host. In the co-op pair's traces a followed copy's updates landed
on every second tick; half a second is a wide margin over that and not a
measured bound on the gap. A copy the host stops updating is judged by its own
steps again once it has passed */
#define HOST_FOLLOW_TICKS 15
#define TRACE_NODE_CHANGE 0.3f
/* where a point is in a frame, in the world's units: the margins are distances
in the world, and a frame's own units are its scale of them (a model drawn at
half size, a carrier's scaled node). Every step the record judges and every
distance the self-check measures is taken through here */
static void frame_place(real_matrix4x3 const *frame, real_point3d const *point, real_point3d *place)
{
	matrix4x3_inverse_transform_point(frame, point, place);
	place->x *= frame->scale;
	place->y *= frame->scale;
	place->z *= frame->scale;
}

static void object_record(struct interpolated_object *record, long previous_tick, real_matrix4x3 const *carrier,
	short carrier_node, real_vector3d const *velocity)
{
	real_matrix4x3 const *previous = record->nodes + (record->latest ^ 1) * record->node_capacity;
	real_matrix4x3 const *latest = record->nodes + record->latest * record->node_capacity;
	long parent = record->parent_object_index[record->latest];
	boolean had_node_steps = record->node_steps_tick == previous_tick;
	boolean carried = carrier && parent != NONE;
	struct motion_record_root root = { 0 };
	real_point3d local = { 0.0f, 0.0f, 0.0f };
	real root_change = -1.0f, node_change = -1.0f;
	unsigned long long changed = 0;
	short node_index, node_most = NONE;

	if (carried)
		frame_place(carrier, &latest[0].position, &local);
	if (!record->has_previous)
	{
		/* (its first tick: nothing is drawn between, and nothing rides it smoothly) */
		record->motion.motion = _motion_verdict_jump;
		record->motion.reason = _motion_verdict_reason_no_step_before;
		record->step_valid = FALSE;
		record->unwritten = FALSE;
		record->nodes_changed = 0;
		record->node_steps_tick = NONE;
	}
	else
	{
		real_vector3d step;
		long step_parent = NONE;

		/* (a copy that follows the host goes on doing so between its updates) */
		if (record->note_latest == _motion_verdict_event_follows_host)
			record->follows_host_tick = record->tick;
		root.event = record->note_latest != _motion_verdict_event_none ? record->note_latest :
			record->follows_host_tick != NONE && record->tick - record->follows_host_tick <= HOST_FOLLOW_TICKS ?
				_motion_verdict_event_follows_host : _motion_verdict_event_none;
		root.world_step_squared = distance_squared(&previous[0].position, &latest[0].position);
		/* (still in the world to the bit while its carrier went on: nothing
		wrote it. Still on a still carrier is only still) */
		root.unwritten_on_carrier = carried && record->carrier_local_parent == parent &&
			!memcmp(&previous[0], &latest[0], sizeof(real_matrix4x3)) &&
			distance_squared(&local, &record->carrier_local) > UNWRITTEN_CARRIER_MOVE * UNWRITTEN_CARRIER_MOVE;
		root.unwritten_before = record->unwritten;
		record->unwritten = root.unwritten_on_carrier;
		if (carried && record->carrier_local_parent == parent)
		{
			/* on the same carrier as a tick before: its step there */
			step.i = local.x - record->carrier_local.x;
			step.j = local.y - record->carrier_local.y;
			step.k = local.z - record->carrier_local.z;
			step_parent = parent;
		}
		else
		{
			/* free, or its carrier changed: its step in its own frame of a
			tick before, so that a steady turn is a steady step */
			real_point3d now;

			frame_place(&previous[0], &latest[0].position, &now);
			step.i = now.x;
			step.j = now.y;
			step.k = now.z;
			if (velocity)
			{
				/* (where the game's velocity for it would have taken it, in the same frame) */
				real_point3d there = previous[0].position;

				there.x += velocity->i;
				there.y += velocity->j;
				there.z += velocity->k;
				frame_place(&previous[0], &there, &now);
				root.step_expected[0] = now.x;
				root.step_expected[1] = now.y;
				root.step_expected[2] = now.z;
			}
		}
		root.step[0] = step.i;
		root.step[1] = step.j;
		root.step[2] = step.k;
		root.has_step_before = record->step_valid && record->step_parent == step_parent;
		root.step_before[0] = record->step.i;
		root.step_before[1] = record->step.j;
		root.step_before[2] = record->step.k;
		root.followed_step = record->followed_step;
		record->motion = motion_record_root(&root);
		record->followed_step = motion_record_followed_step(&root);
		if (root.has_step_before)
		{
			real_vector3d change;

			change.i = step.i - record->step.i;
			change.j = step.j - record->step.j;
			change.k = step.k - record->step.k;
			root_change = vector_length(&change);
		}
		record->step = step;
		record->step_parent = step_parent;
		/* (a first step too far is a jump and a step all the same: what flies
		on at that speed is motion from the next tick; an unwritten rider made
		no step at all, and one found again made none it will repeat) */
		record->step_valid = !root.unwritten_on_carrier &&
			(record->motion.motion == _motion_verdict_continuous ||
				(record->motion.reason == _motion_verdict_reason_first_step && !root.unwritten_before));

		/* each node's step in the root's frame (so that the whole object
		turning moves nothing) against the tick before's */
		if (record->node_count > 1 &&
			!memcmp(previous, latest, record->node_count * sizeof(real_matrix4x3)) && had_node_steps)
		{
			/* (nothing moved: scenery, mostly) */
			for (node_index = 1; node_index < record->node_count; node_index++)
			{
				static const float still[3] = { 0.0f, 0.0f, 0.0f };

				if (motion_record_node_changed(still, TRUE, &record->node_steps[node_index].i))
					changed |= 1ull << node_index;
			}
			memset(record->node_steps, 0, record->node_count * sizeof(real_vector3d));
		}
		else
		{
			for (node_index = 1; node_index < record->node_count; node_index++)
			{
				real_point3d was, now;
				real_vector3d node_step;

				frame_place(&previous[0], &previous[node_index].position, &was);
				frame_place(&latest[0], &latest[node_index].position, &now);
				node_step.i = now.x - was.x;
				node_step.j = now.y - was.y;
				node_step.k = now.z - was.z;
				if (motion_record_node_changed(&node_step.i, had_node_steps, &record->node_steps[node_index].i))
					changed |= 1ull << node_index;
				if (had_node_steps && halo_frame_trace_enabled())
				{
					real_vector3d change;
					real length;

					change.i = node_step.i - record->node_steps[node_index].i;
					change.j = node_step.j - record->node_steps[node_index].j;
					change.k = node_step.k - record->node_steps[node_index].k;
					length = vector_length(&change);
					if (!(length <= node_change))
					{
						node_change = length;
						node_most = node_index;
					}
				}
				record->node_steps[node_index] = node_step;
			}
		}
		record->node_steps_tick = record->tick;
		record->nodes_changed = changed;
	}
	record->carrier_local = local;
	record->carrier_local_parent = carried ? parent : NONE;
	record->carrier_node = carried ? carrier_node : NONE;
	if (carried)
		record->carrier_latest = *carrier;
	if (halo_frame_trace_enabled() && record->has_previous &&
		(record->motion.motion == _motion_verdict_jump || changed ||
			record->parent_object_index[0] != record->parent_object_index[1] ||
			root_change > TRACE_ROOT_CHANGE || node_change > TRACE_NODE_CHANGE))
	{
		platform_log("frame trace record: tick %ld object %08lx %s type %d motion %s reason %s event %s parent %08lx was %08lx frame %s step %.3f change %.3f world %.3f nodes %llx node %d change %.3f",
			record->tick, (unsigned long)record->object_index,
			tag_get_name(object_get(record->object_index)->definition_index), (int)object_get_type(record->object_index),
			record->motion.motion == _motion_verdict_jump ? "jump" : "continuous",
			motion_verdict_reason_name(record->motion.reason), motion_verdict_event_name(record->note_latest),
			(unsigned long)parent, (unsigned long)record->parent_object_index[record->latest ^ 1],
			record->step_parent == NONE ? "own" : "carrier", vector_length(&record->step), root_change,
			(real)sqrt(root.world_step_squared), changed, (int)node_most, node_change);
	}
}

/* a tick's snapshot of one object: its nodes as the tick left them, what it
rides, the velocity the game gives it (a tick's move, in the world), and (motion_verdict.h) the step its root made over the tick before */
static void object_snapshot(
	struct interpolated_object *record,
	long object_index,
	long parent_object_index,
	real_matrix4x3 const *node_matrices,
	short node_count,
	long previous_tick,
	real_matrix4x3 const *carrier,
	short carrier_node,
	real_vector3d const *velocity)
{
	boolean continuing;

	if (node_count <= 0 || node_count > MAXIMUM_INTERPOLATED_NODES)
	{
		record->object_index = NONE;
		return;
	}
	if (record->node_capacity < node_count)
	{
		real_matrix4x3 *nodes = realloc(record->nodes, 3 * node_count * sizeof(real_matrix4x3));
		struct interpolation_rotation *rotations;

		if (!nodes)
		{
			record->object_index = NONE;
			return;
		}
		record->nodes = nodes;
		rotations = realloc(record->rotations, 2 * node_count * sizeof(struct interpolation_rotation));
		if (!rotations)
		{
			record->object_index = NONE;
			return;
		}
		record->rotations = rotations;
		{
			real_vector3d *node_steps = realloc(record->node_steps, node_count * sizeof(real_vector3d));

			if (!node_steps)
			{
				record->object_index = NONE;
				return;
			}
			record->node_steps = node_steps;
		}
		record->node_capacity = node_count;
		record->object_index = NONE; /* the old snapshots moved */
	}
	continuing = record->object_index == object_index &&
		record->node_count == node_count &&
		record->tick == previous_tick;
	if (continuing)
	{
		/* the step the last two snapshots made, before the older is written over */
		record->has_step_before = record->has_previous;
		if (record->has_previous)
		{
			real_point3d const *earlier = &record->nodes[(record->latest ^ 1) * record->node_capacity].position;
			real_point3d const *later = &record->nodes[record->latest * record->node_capacity].position;

			record->root_step_before.i = later->x - earlier->x;
			record->root_step_before.j = later->y - earlier->y;
			record->root_step_before.k = later->z - earlier->z;
		}
		record->latest ^= 1;
		correction_advance(&record->correction, &record->correction_pending);
	}
	else
	{
		record->correction = *global_zero_vector3d;
		record->correction_pending = *global_zero_vector3d;
		record->has_step_before = FALSE;
	}
	record->parent_object_index[record->latest] = parent_object_index;
	record->verdict_tick = NONE;
	record->note_latest = record->note_object_index == object_index ? record->note : _motion_verdict_event_none;
	record->note = _motion_verdict_event_none;
	record->note_object_index = NONE;
	memcpy(
		record->nodes + record->latest * record->node_capacity,
		node_matrices,
		node_count * sizeof(real_matrix4x3));
	record->rotations_valid[record->latest] = FALSE;
	record->object_index = object_index;
	record->node_count = node_count;
	record->tick = interpolation_tick;
	record->has_previous = continuing;
	record->blended_frame = NONE;
	if (!continuing)
	{
		record->node_steps_tick = NONE;
		record->step_valid = FALSE;
		record->followed_step = 0.0f;
		record->carrier_local_parent = NONE;
		record->follows_host_tick = NONE;
	}
	object_record(record, previous_tick, carrier, carrier_node, velocity);
}

/* a debug boolean read again only when the config changed (the draw asks every object, every frame) */
struct cached_debug_flag
{
	int enabled;
	unsigned long read_at;
};

static int cached_debug_boolean(struct cached_debug_flag *flag, char const *name)
{
	if (flag->read_at != config_changes() + 1)
	{
		flag->read_at = config_changes() + 1;
		flag->enabled = config_boolean(name);
	}
	return flag->enabled;
}

/* debug.pose_snap_whole: an object whose pose changed is drawn whole at the
latest tick whatever its root did, as every build before drew it */
static int pose_snap_whole(void)
{
	static struct cached_debug_flag flag;

	return cached_debug_boolean(&flag, "debug.pose_snap_whole");
}

static struct motion_verdict const *object_verdict(struct interpolated_object *record,
	real_matrix4x3 const *previous, real_matrix4x3 const *latest);

/* the record of an object as tick TICK snapshotted it: NULL for no object,
one past the table, or one that tick did not snapshot. The one lookup: what
an object rides, the nodes a frame draws and what a camera rides all find
their record here */
static struct interpolated_object *object_record_at(long object_index, long tick)
{
	struct interpolated_object *record;
	long absolute_index;

	if (!interpolated_objects || object_index == NONE)
		return NULL;
	absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	if (absolute_index >= MAXIMUM_INTERPOLATED_OBJECTS)
		return NULL;
	record = &interpolated_objects[absolute_index];
	return record->object_index == object_index && record->tick == tick ? record : NULL;
}

/* how this tick's frames draw what the object rides, where it rides it
(motion_record_draw's CARRIER_DRAWN): a rider goes where its carrier is drawn.
The carrier's own verdict says, which has its carrier's in it, and so on up */
static int carrier_drawn(struct interpolated_object const *record)
{
	static int depth;
	struct interpolated_object *carrier = object_record_at(record->parent_object_index[record->latest], record->tick);
	int how = 0;

	if (!carrier || depth >= 8)
		return 0;
	/* (its first tick: not drawn between at all) */
	if (!carrier->has_previous)
		return 1;
	depth++;
	switch (object_verdict(carrier, carrier->nodes + (carrier->latest ^ 1) * carrier->node_capacity,
		carrier->nodes + carrier->latest * carrier->node_capacity)->draw)
	{
	case _motion_verdict_draw_latest:
		how = 1;
		break;
	case _motion_verdict_draw_latest_on_carrier:
		how = 2;
		break;
	case _motion_verdict_draw_pose_on_blended_root:
		/* (the node ridden took another pose: it is drawn at the latest
		one, on the root between the ticks) */
		if (record->carrier_node > 0 && record->carrier_node < carrier->node_count &&
			(carrier->nodes_changed >> record->carrier_node & 1))
		{
			how = 2;
		}
		break;
	default:
		break;
	}
	depth--;
	return how;
}

/* how the tick's frames draw the object, from its two snapshots: found at the
first frame that draws it and kept for the tick's others */
static struct motion_verdict const *object_verdict(
	struct interpolated_object *record,
	real_matrix4x3 const *previous,
	real_matrix4x3 const *latest)
{
	struct motion_verdict_object object;
	real forward, up;
	short node_index;
	int whole_snap = pose_snap_whole();

	if (record->verdict_tick == record->tick)
		return &record->verdict;
	object.root_step[0] = latest[0].position.x - previous[0].position.x;
	object.root_step[1] = latest[0].position.y - previous[0].position.y;
	object.root_step[2] = latest[0].position.z - previous[0].position.z;
	object.root_step_before[0] = record->root_step_before.i;
	object.root_step_before[1] = record->root_step_before.j;
	object.root_step_before[2] = record->root_step_before.k;
	object.has_step_before = record->has_step_before;
	forward = previous[0].forward.i * latest[0].forward.i + previous[0].forward.j * latest[0].forward.j +
		previous[0].forward.k * latest[0].forward.k;
	up = previous[0].up.i * latest[0].up.i + previous[0].up.j * latest[0].up.j + previous[0].up.k * latest[0].up.k;
	/* (so written that a direction not a number is the turn) */
	object.root_turn_cosine = forward <= up ? forward : up <= forward ? up : -1.0f;
	object.parent_changed = record->parent_object_index[0] != record->parent_object_index[1];
	object.node_move_squared = 0.0f;
	/* debug.pose_snap_whole: as builds before the record drew: the furthest
	a node moved in the root's frame, so that the whole object turning moves
	nothing (a position not a number is further than any) */
	for (node_index = 1; whole_snap && node_index < record->node_count; node_index++)
	{
		real_point3d previous_local, latest_local;
		real moved;

		matrix4x3_inverse_transform_point(&previous[0], &previous[node_index].position, &previous_local);
		matrix4x3_inverse_transform_point(&latest[0], &latest[node_index].position, &latest_local);
		moved = distance_squared(&previous_local, &latest_local);
		if (!(moved <= object.node_move_squared))
			object.node_move_squared = moved >= 0.0f ? moved : 1e30f;
		if (object.node_move_squared > NODE_SNAP_DISTANCE * NODE_SNAP_DISTANCE)
			break;
	}
	if (whole_snap)
		record->verdict = motion_verdict_object(&object, 1);
	else
	{
		record->verdict = motion_record_draw(record->motion, carrier_drawn(record), record->carrier_node != NONE,
			record->nodes_changed != 0, &object);
	}
	/* decided here and not where it is drawn: its riders, its lights and the
	camera on it read the verdict, and must be drawn at its time */
	if (record->verdict.draw == _motion_verdict_draw_pose_on_blended_root && !root_carries_pose(&previous[0], &latest[0]))
		record->verdict.draw = _motion_verdict_draw_latest;
	record->verdict_tick = record->tick;
	/* debug.frame_trace: every object whose pose changed, and how it is
	drawn. "pose on blended root" is where this build draws what earlier ones
	drew whole at the latest tick */
	if (record->verdict.draw != _motion_verdict_draw_blend && halo_frame_trace_enabled())
	{
		real_vector3d change;

		change.i = object.root_step[0] - object.root_step_before[0];
		change.j = object.root_step[1] - object.root_step_before[1];
		change.k = object.root_step[2] - object.root_step_before[2];
		platform_log("frame trace verdict: tick %ld object %08lx %s draw %s reason %s root step %.3f change %.3f turn %.4f parent %08lx",
			record->tick, (unsigned long)record->object_index, tag_get_name(object_get(record->object_index)->definition_index),
			record->verdict.draw == _motion_verdict_draw_pose_on_blended_root ? "pose-on-blended-root" :
				record->verdict.draw == _motion_verdict_draw_latest_on_carrier ? "latest-on-carrier" : "latest",
			motion_verdict_reason_name(record->verdict.reason),
			(real)sqrt(object.root_step[0] * object.root_step[0] + object.root_step[1] * object.root_step[1] +
				object.root_step[2] * object.root_step[2]),
			object.has_step_before ? vector_length(&change) : -1.0f, object.root_turn_cosine,
			(unsigned long)record->parent_object_index[record->latest]);
	}
	return &record->verdict;
}

real_matrix4x3 *render_interpolation_object_node_matrices(long object_index)
{
	struct interpolated_object *record;

	if (!interpolation_rendering)
		return NULL;
	record = object_record_at(object_index, interpolation_tick);
	if (!record || !record->has_previous)
		return NULL;
	if (record->blended_frame != interpolation_frame)
	{
		real_matrix4x3 const *previous = record->nodes + (record->latest ^ 1) * record->node_capacity;
		real_matrix4x3 const *latest = record->nodes + record->latest * record->node_capacity;
		real_matrix4x3 *blended = record->nodes + 2 * record->node_capacity;
		short node_index;
		/* whether the root went on as it was going, and whether the pose is
		the same one moving (motion_verdict.h), found once a tick */
		enum motion_verdict_draw draw = object_verdict(record, previous, latest)->draw;
		boolean snap = draw == _motion_verdict_draw_latest || draw == _motion_verdict_draw_latest_on_carrier;
		boolean carried = FALSE;

		if (!snap)
		{
			struct interpolation_rotation *previous_rotations =
				record->rotations + (record->latest ^ 1) * record->node_capacity;
			struct interpolation_rotation *latest_rotations =
				record->rotations + record->latest * record->node_capacity;
			short snapshot;

			/* (each snapshot's rotations found once, not every frame: its
			nodes' positions may move with a correction, their rotations
			never) */
			for (snapshot = 0; snapshot < 2; snapshot++)
			{
				if (!record->rotations_valid[snapshot])
				{
					real_matrix4x3 const *nodes = record->nodes + snapshot * record->node_capacity;
					struct interpolation_rotation *rotations = record->rotations + snapshot * record->node_capacity;

					for (node_index = 0; node_index < record->node_count; node_index++)
						rotation_from_matrix(&nodes[node_index], &rotations[node_index]);
					record->rotations_valid[snapshot] = TRUE;
				}
			}
			for (node_index = 0; node_index < record->node_count; node_index++)
			{
				matrix_blend_rotations(&previous[node_index], &latest[node_index], &previous_rotations[node_index],
					&latest_rotations[node_index], interpolation_fraction, &blended[node_index]);
			}
		}
		if (draw == _motion_verdict_draw_pose_on_blended_root)
		{
			/* some nodes took another pose, on a root that went on as it was
			going: those are drawn at the latest pose, carried where the root
			is between the two ticks, so the object keeps its place beside
			what is blended (its camera, its riders); the rest are blended,
			above */
			real_matrix4x3 latest_inverse, carry;

			if (!memcmp(&previous[0], &latest[0], sizeof(real_matrix4x3)))
			{
				/* (a root that did not move: the latest pose is where it is, to the bit) */
				blended[0] = latest[0];
				for (node_index = 1; node_index < record->node_count; node_index++)
				{
					if (record->nodes_changed >> node_index & 1)
						blended[node_index] = latest[node_index];
				}
			}
			else
			{
				matrix4x3_inverse(&latest[0], &latest_inverse);
				matrix4x3_multiply(&blended[0], &latest_inverse, &carry);
				for (node_index = 1; node_index < record->node_count; node_index++)
				{
					if (record->nodes_changed >> node_index & 1)
						matrix4x3_multiply(&carry, &latest[node_index], &blended[node_index]);
				}
			}
		}
		else if (snap)
		{
			memcpy(blended, latest, record->node_count * sizeof(real_matrix4x3));
			if (draw == _motion_verdict_draw_latest_on_carrier)
			{
				/* it jumped and what it rides did not: where the latest tick
				has it on the carrier's node, the node where this frame
				draws it (and with the carrier's own correction, not a second
				one). A carrier not drawn between ticks, or a node that
				cannot be turned back, leaves it at the latest tick, as the
				carrier is or as it always was */
				long parent = record->parent_object_index[record->latest];
				struct interpolated_object const *carrier_record = &interpolated_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(parent)];
				real_matrix4x3 const *carrier_nodes = render_interpolation_object_node_matrices(parent);
				struct interpolation_rotation rotation;

				rotation_from_matrix(&record->carrier_latest, &rotation);
				if (carrier_nodes && record->carrier_node < carrier_record->node_count &&
					record->carrier_latest.scale != 0.0f && rotation.is_rotation)
				{
					real_matrix4x3 latest_inverse, carry;

					matrix4x3_inverse(&record->carrier_latest, &latest_inverse);
					matrix4x3_multiply(&carrier_nodes[record->carrier_node], &latest_inverse, &carry);
					for (node_index = 0; node_index < record->node_count; node_index++)
						matrix4x3_multiply(&carry, &latest[node_index], &blended[node_index]);
					carried = TRUE;
				}
			}
		}
		record->drawn_carried = carried;
		if (!carried && (correction_significant(&record->correction) || correction_significant(&record->correction_pending)))
		{
			real_vector3d drawn;

			correction_drawn(&record->correction, &record->correction_pending, &drawn);
			for (node_index = 0; node_index < record->node_count; node_index++)
			{
				blended[node_index].position.x += drawn.i;
				blended[node_index].position.y += drawn.j;
				blended[node_index].position.z += drawn.k;
			}
		}
		record->blended_frame = interpolation_frame;
	}
	return record->nodes + 2 * record->node_capacity;
}

/* The self-check (debug.frame_trace): every object this frame drew on a
carrier this frame drew, and how far off the carrier it was drawn: its drawn
place in the carrier node's drawn frame against the way it went on that node
between the two ticks. The class the record is for shows here as a rider
drawn a part of the carrier's step off its seat (one tick's rider on another
tick's carrier). SPLIT: off by more than SELF_CHECK_SPLIT. Returns the pairs
checked. CORRECTED: pairs whose rider glides on a correction its carrier does
not share (a network client's copy the host moved by itself); that difference
is taken out before the pair is measured, so a split under it still shows */
/* (over about 2.5 million pairs in the campaign openings, three replays, a
16-player game and a co-op pair, a pair drawn on one timeline was never more
than 0.062 off, but for a weapon in a hand turning fast enough that blending
the two apart in the world cuts the corner: up to 0.19. The smallest split
seen was 0.29, and a split is a part of the carrier's step, 0.4 at a vehicle's
0.8 a tick halfway through. So the limit passes ordinary pairs and reports the
corner-cutting ones, which are not splits) */
#define SELF_CHECK_SPLIT 0.1f
static struct
{
	long frames, pairs, split, corrected;
	real worst;
	long worst_object_index;
	char worst_name[64];
} self_check;

/* the correction the frame drew the object with: its own, or its carrier's
when it was drawn on the carrier's node (and so on up) */
static void object_drawn_correction(struct interpolated_object const *record, real_vector3d *drawn)
{
	int depth;

	*drawn = *global_zero_vector3d;
	for (depth = 0; depth < 8 && record->drawn_carried; depth++)
	{
		long parent = record->parent_object_index[record->latest];
		long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(parent);

		if (parent == NONE || absolute_index >= MAXIMUM_INTERPOLATED_OBJECTS ||
			interpolated_objects[absolute_index].object_index != parent)
		{
			return;
		}
		record = &interpolated_objects[absolute_index];
	}
	if (correction_significant(&record->correction) || correction_significant(&record->correction_pending))
		correction_drawn(&record->correction, &record->correction_pending, drawn);
}

static long objects_self_check(void)
{
	long absolute_index, pairs = 0;

	for (absolute_index = 0; interpolated_objects && absolute_index < MAXIMUM_INTERPOLATED_OBJECTS; absolute_index++)
	{
		struct interpolated_object const *record = &interpolated_objects[absolute_index];
		struct interpolated_object const *carrier;
		real_matrix4x3 const *drawn, *carrier_drawn, *carrier_previous;
		real_point3d at, was, now, place;
		real_vector3d along, off, own, shared;
		real length_squared, part, deviation;
		long parent;

		if (record->object_index == NONE || record->tick != interpolation_tick || !record->has_previous ||
			record->blended_frame != interpolation_frame || record->carrier_node == NONE || record->unwritten ||
			record->parent_object_index[0] != record->parent_object_index[1])
		{
			continue;
		}
		parent = record->parent_object_index[record->latest];
		if (DATUM_INDEX_TO_ABSOLUTE_INDEX(parent) >= MAXIMUM_INTERPOLATED_OBJECTS)
			continue;
		carrier = &interpolated_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(parent)];
		if (carrier->object_index != parent || carrier->tick != interpolation_tick || !carrier->has_previous ||
			carrier->blended_frame != interpolation_frame || record->carrier_node >= carrier->node_count)
		{
			continue;
		}
		drawn = record->nodes + 2 * record->node_capacity;
		carrier_drawn = carrier->nodes + 2 * carrier->node_capacity;
		carrier_previous = carrier->nodes + (carrier->latest ^ 1) * carrier->node_capacity;
		/* a glide of its own that its carrier does not share is off the
		seat by what the netcode said, not by a tick: counted, taken out, and
		the rest measured like any other pair */
		object_drawn_correction(record, &own);
		object_drawn_correction(carrier, &shared);
		own.i -= shared.i;
		own.j -= shared.j;
		own.k -= shared.k;
		if (correction_significant(&own))
			self_check.corrected++;
		place = drawn[0].position;
		place.x -= own.i;
		place.y -= own.j;
		place.z -= own.k;
		frame_place(&carrier_drawn[record->carrier_node], &place, &at);
		frame_place(&carrier_previous[record->carrier_node],
			&record->nodes[(record->latest ^ 1) * record->node_capacity].position, &was);
		frame_place(&record->carrier_latest, &record->nodes[record->latest * record->node_capacity].position, &now);
		/* (how far from the way between where it was on the node and where it is) */
		along.i = now.x - was.x;
		along.j = now.y - was.y;
		along.k = now.z - was.z;
		length_squared = along.i * along.i + along.j * along.j + along.k * along.k;
		part = length_squared > 0.0f ?
			((at.x - was.x) * along.i + (at.y - was.y) * along.j + (at.z - was.z) * along.k) / length_squared : 0.0f;
		part = part < 0.0f ? 0.0f : part > 1.0f ? 1.0f : part;
		off.i = at.x - (was.x + along.i * part);
		off.j = at.y - (was.y + along.j * part);
		off.k = at.z - (was.z + along.k * part);
		deviation = vector_length(&off);
		pairs++;
		self_check.pairs++;
		if (!(deviation <= SELF_CHECK_SPLIT))
			self_check.split++;
		if (!(deviation <= self_check.worst))
		{
			self_check.worst = deviation;
			self_check.worst_object_index = record->object_index;
			snprintf(self_check.worst_name, sizeof(self_check.worst_name), "%s",
				tag_get_name(object_get(record->object_index)->definition_index));
		}
	}
	self_check.frames++;
	return pairs;
}

/* (a line a tick, of the frames since the last) */
static void objects_self_check_report(long tick)
{
	if (self_check.pairs || self_check.corrected)
	{
		platform_log("frame trace self-check: tick %ld frames %ld pairs %ld split %ld worst %.3f corrected %ld object %08lx %s",
			tick, self_check.frames, self_check.pairs, self_check.split, self_check.worst, self_check.corrected,
			(unsigned long)self_check.worst_object_index, self_check.worst_name);
	}
	memset(&self_check, 0, sizeof(self_check));
}

/* how far between the last two ticks a frame draws what hangs on the object
(halo_linux_source_fixups.h): the one verdict the object's own nodes are drawn
by, so a chain is never blended across a jump its vehicle was not */
real render_interpolation_fraction(void);
float render_interpolation_object_shape_fraction(long object_index)
{
	struct interpolated_object *record = interpolation_rendering ? object_record_at(object_index, interpolation_tick) : NULL;

	if (!record || !record->has_previous)
		return render_interpolation_fraction();
	return object_verdict(record, record->nodes + (record->latest ^ 1) * record->node_capacity,
		record->nodes + record->latest * record->node_capacity)->motion == _motion_verdict_jump ?
			1.0f : render_interpolation_fraction();
}

/* ---------- ticks */

void render_interpolation_tick(void)
{
	struct object_iterator iterator;
	struct object_datum *object;
	long previous_tick = interpolation_tick++;

	/* this loop frame ran a tick (fraction_for_display's estimate) */
	loop_frame_ticked = TRUE;
	if (!halo_interpolation_enabled())
		return;
	if (halo_frame_trace_enabled())
		objects_self_check_report(previous_tick);
	if (!interpolated_objects)
	{
		long index;

		interpolated_objects = calloc(MAXIMUM_INTERPOLATED_OBJECTS, sizeof(*interpolated_objects));
		if (!interpolated_objects)
			return;
		for (index = 0; index < MAXIMUM_INTERPOLATED_OBJECTS; index++)
			interpolated_objects[index].object_index = NONE;
	}

	/* debug.frame_trace: the tick the census lines below are of, and whether a cinematic has it */
	if (halo_frame_trace_enabled())
	{
		platform_log("frame trace tick: %ld game %ld cinematic %d", interpolation_tick, (long)game_time_get(),
			(int)cinematic_in_progress());
	}
	object_iterator_new(&iterator, _object_mask_all, 0);
	while ((object = (struct object_datum *)object_iterator_next(&iterator)) != NULL)
	{
		long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(iterator.index);
		struct interpolated_object *record;
		short node_count = (short)(object->object.node_matrices.size / (short)sizeof(real_matrix4x3));
		short carrier_node;

		if (absolute_index >= MAXIMUM_INTERPOLATED_OBJECTS)
			continue;
		record = &interpolated_objects[absolute_index];
		carrier_node = (short)(object->object.parent_node_index < 0 ? 0 : object->object.parent_node_index);
		object_snapshot(record, iterator.index, object->object.parent_object_index,
			object_get_node_matrices(iterator.index), node_count, previous_tick,
			object->object.parent_object_index == NONE ? NULL :
				object_get_node_matrix(object->object.parent_object_index, carrier_node),
			carrier_node, &object->object.translational_velocity);
	}
}

/* a new map (game.c): its objects take the indices of the last one's, and
nothing of theirs is drawn from */
void render_interpolation_reset(void)
{
	long index;

	if (interpolated_objects)
	{
		for (index = 0; index < MAXIMUM_INTERPOLATED_OBJECTS; index++)
			interpolated_objects[index].object_index = NONE;
	}
	memset(interpolated_cameras, 0, sizeof(interpolated_cameras));
	for (index = 0; index < MAXIMUM_LOCAL_PLAYERS; index++)
	{
		interpolated_first_person[index].node_count = 0;
		interpolated_first_person[index].has_previous = FALSE;
	}
}

/* ---------- frames */

/* ---------- the display's schedule

A backend that schedules its frames on the display's refreshes says when each
frame will be on screen: Metal's flat present (port/ios/host/gpu_metal.m) at
each present, for the next frame, and the Compositor (stereo.c, from
host_stereo_frame) when the frame opens. The game clock was read when the loop
began (main_update_time_unthrottled), but the frame is seen some time later,
and that time varies from frame to frame (how far ahead the CPU ran, whether
the frame ran a tick, how long the Compositor made it wait). So the blend is
advanced by how far this frame's lead (its presentation minus the clock's
read) is from its average: the world then moves by the same amount between
any two presentations, a constant latency later (interpolation_lead.h).
Without a schedule (GL, the fixed timestep) the fraction is the clock's. */

static struct interpolation_lead display_lead = { -1.0, { 0.0, 0.0 }, { 0, 0 }, 0, 0.0 };
static struct interpolation_lead stereo_lead = { -1.0, { 0.0, 0.0 }, { 0, 0 }, 0, 0.0 };
static double next_frame_due_milliseconds; /* when the next flat frame shows, on halo_frame_trace_milliseconds' clock */
static double stereo_presentation_milliseconds; /* when this loop frame's Compositor frame shows */
static unsigned long stereo_presentation_frame;
static int stereo_leading; /* the last frame opened a Compositor frame: stereo's lead is in charge */
static int stereo_repeat; /* the repeat count stereo_lead's average was taken at */
/* frames left whose lead re-seeds the average after a repeat-count change (render_interpolation_presentation_due) */
static int stereo_reseeding;
/* the Compositor reads a new count back on the frame after it is set, but its predicted presentation may follow a
frame or two later: re-seeding for this many frames covers that lag, at the cost of as many uncorrected frames */
#define STEREO_RESEED_FRAMES 3
static unsigned long loop_frame; /* the loop clock's reads */
static double loop_clock_read_milliseconds;
static double frame_lead_milliseconds;
static double frame_lead_average_milliseconds;

void render_interpolation_clock_read(void)
{
	loop_frame++;
	loop_clock_read_milliseconds = halo_frame_trace_milliseconds();
	loop_frame_ticked = FALSE;
}

void render_interpolation_next_frame_due(unsigned long microseconds)
{
	/* a frame that opened a Compositor frame has its lead from there (render_interpolation_presentation_due); a
	present's schedule is the window's, so only a frame that showed in the window (no eyes, a two-eye frame that
	fell through to it, or the first after the eyes stopped without saying so) moves it */
	if (stereo_leading && stereo_presentation_frame == loop_frame)
		return;
	if (microseconds == 0 || platform_fixed_timestep())
	{
		next_frame_due_milliseconds = 0.0;
		interpolation_lead_reset(&display_lead);
		return;
	}
	next_frame_due_milliseconds = halo_frame_trace_milliseconds() + (double)microseconds / 1000.0;
}

/* REPEAT: the Compositor's frame repeat count the frame opened with. A change moves every lead (about 36 to about
61 ms from 0 to 1), so the average starts again from the new count's leads: STEREO_RESEED_FRAMES frames each seed
it afresh, so the last one, which carries the new count even when the predicted presentation follows the count a
frame or two late, is what the average starts from. A few uncorrected frames instead of half a second of fractions
pinned at 1 while the average caught up */
void render_interpolation_presentation_due(unsigned long microseconds, int repeat)
{
	if (microseconds == 0 || platform_fixed_timestep())
	{
		/* the space closed, or the frame has no eyes: the flat present's
		schedule again, from its next present */
		if (stereo_leading)
			interpolation_lead_reset(&stereo_lead);
		stereo_leading = FALSE;
		stereo_presentation_milliseconds = 0.0;
		return;
	}
	if (!stereo_leading)
	{
		/* the space opened: a fresh average, and the window's schedule is
		stale by the time it comes back */
		interpolation_lead_reset(&stereo_lead);
		next_frame_due_milliseconds = 0.0;
		interpolation_lead_reset(&display_lead);
		stereo_leading = TRUE;
		stereo_repeat = repeat;
		stereo_reseeding = 0;
	}
	else if (repeat != stereo_repeat)
	{
		stereo_reseeding = STEREO_RESEED_FRAMES;
		stereo_repeat = repeat;
	}
	if (stereo_reseeding > 0)
	{
		interpolation_lead_reset(&stereo_lead);
		stereo_reseeding--;
	}
	stereo_presentation_milliseconds = halo_frame_trace_milliseconds() + (double)microseconds / 1000.0;
	stereo_presentation_frame = loop_frame;
}

/* "interpolation: stereo lead" every 600 stereo frames (the headset cadence
measurements): the lead from the loop clock's read to the presentation, which
is also the controller's age at the presentation, by kind of frame, the
largest correction, and the frames whose corrected fraction was clamped to 0
or 1 (PINNED), by kind. Once a loop frame */
static void stereo_lead_summary(double lead, double correction, int pinned)
{
	static unsigned long counted_frame, frames, kind_frames[2], kind_pinned[2];
	static double kind_sum[2], shortest, longest, largest;
	int kind = loop_frame_ticked ? 1 : 0;

	if (counted_frame == loop_frame)
		return;
	counted_frame = loop_frame;
	if (frames == 0 || lead < shortest)
		shortest = lead;
	if (frames == 0 || lead > longest)
		longest = lead;
	if (fabs(correction) > largest)
		largest = fabs(correction);
	kind_sum[kind] += lead;
	kind_frames[kind]++;
	if (pinned)
		kind_pinned[kind]++;
	if (++frames < 600)
		return;
	platform_log("interpolation: stereo lead from the loop clock's read to the presentation: %.1f ms with a tick "
		"(%lu frames), %.1f ms without (%lu), %.1f to %.1f ms; correction up to %.1f ms; pinned %lu with a tick, "
		"%lu without",
		kind_frames[1] ? kind_sum[1] / (double)kind_frames[1] : 0.0, kind_frames[1],
		kind_frames[0] ? kind_sum[0] / (double)kind_frames[0] : 0.0, kind_frames[0], shortest, longest, largest,
		kind_pinned[1], kind_pinned[0]);
	frames = kind_frames[0] = kind_frames[1] = kind_pinned[0] = kind_pinned[1] = 0;
	kind_sum[0] = kind_sum[1] = largest = 0.0;
}

/* display.presentation_lead: off is the timing before the lead was measured
from the loop clock's read, for comparing the two in the headset (the
cadence session's knob, halo_presentation_lead_toggle): stereo frames get no
correction, and flat frames measure their lead from the moment the fraction is
asked for, averaging each time. The stereo lead is still measured and logged */
static int presentation_lead_setting = -1;

/* a fraction clamped by more than this (a hundredth of a tick, 0.33 ms) counts as pinned in the stereo lead line;
less is a microsecond's rounding in the lead */
#define PINNED_MARGIN 0.01f

static int presentation_lead_enabled(void)
{
	if (presentation_lead_setting < 0)
	{
		presentation_lead_setting = config_boolean("display.presentation_lead") ? 1 : 0;
		if (!presentation_lead_setting)
			platform_log("interpolation: display.presentation_lead off: the lead is measured as before Nov 21");
	}
	return presentation_lead_setting;
}

void halo_presentation_lead_toggle(void)
{
	presentation_lead_setting = !presentation_lead_enabled();
	interpolation_lead_reset(&display_lead);
	interpolation_lead_reset(&stereo_lead);
	platform_log("interpolation: presentation lead %s (toggled)", presentation_lead_setting ? "on" : "off");
}

static real fraction_for_display(real fraction)
{
	struct interpolation_lead *state;
	double presentation, clock_read, correction;
	real corrected;
	static unsigned long legacy_calls;
	int enabled = presentation_lead_enabled();
	unsigned long frame = loop_frame;

	frame_lead_milliseconds = 0.0;
	/* (a stereo schedule no frame has reported for since the last one: its frames stopped without saying so) */
	if (stereo_leading && loop_frame - stereo_presentation_frame > 1)
		render_interpolation_presentation_due(0, 0);
	/* 1 while the game is paused */
	if (fraction >= 1.0f)
		return fraction;
	if (stereo_leading)
	{
		/* not opened yet this frame (game_time_update's call): the estimate */
		state = &stereo_lead;
		presentation = stereo_presentation_frame == loop_frame ? stereo_presentation_milliseconds : 0.0;
	}
	else
	{
		if (next_frame_due_milliseconds == 0.0)
			return fraction;
		state = &display_lead;
		presentation = next_frame_due_milliseconds;
	}
	clock_read = loop_clock_read_milliseconds > 0.0 ? loop_clock_read_milliseconds : halo_frame_trace_milliseconds();
	if (!enabled && !stereo_leading)
	{
		/* (off: from now, a sample each call) */
		clock_read = halo_frame_trace_milliseconds();
		frame = ~0ul - legacy_calls++;
	}
	correction = interpolation_lead_correction(state, frame, loop_frame_ticked, clock_read, presentation);
	corrected = fraction;
	if (enabled || !stereo_leading)
		corrected += (real)(correction / 1000.0 * TICKS_PER_SECOND * game_time_get_speed());
	if (presentation != 0.0)
	{
		frame_lead_milliseconds = state->lead;
		if (stereo_leading)
			stereo_lead_summary(state->lead, correction, corrected < -PINNED_MARGIN || corrected > 1.0f + PINNED_MARGIN);
	}
	frame_lead_average_milliseconds = state->average;
	return PIN(corrected, 0.0f, 1.0f);
}

/* d3d8_device.c: debug.render_scale_dpad's readout */
void halo_render_scale_overlay(void);
/* xbox_textures.c: debug.upscaled_textures_toggle's readout */
void halo_texture_upscale_overlay(void);

void render_interpolation_frame_begin(void)
{
	halo_render_scale_overlay();
	halo_texture_upscale_overlay();
	interpolation_rendering = halo_interpolation_enabled();
	interpolation_frame++;
	interpolation_tick_fraction = game_time_get_tick_fraction();
	interpolation_fraction = fraction_for_display(interpolation_tick_fraction);
}

void render_interpolation_frame_end(void)
{
	if (interpolation_rendering && halo_frame_trace_enabled())
		objects_self_check();
	interpolation_rendering = FALSE;
}

real render_interpolation_fraction(void)
{
	return interpolation_rendering ? interpolation_fraction : 1.0f;
}

/* ---------- corrections */

/* the object (and what it carries) moved by the netcode from where it was,
offset from where it is now: drawn from there, gliding */
static void correct_object(long object_index, real_vector3d const *offset, boolean carried)
{
	struct object_datum *object;
	long child_index;
	long absolute_index;

	absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	if (absolute_index < MAXIMUM_INTERPOLATED_OBJECTS &&
		interpolated_objects[absolute_index].object_index == object_index)
	{
		struct interpolated_object *record = &interpolated_objects[absolute_index];
		short snapshot;
		short node_index;

		/* the snapshots where it would have been, the difference drawn */
		for (snapshot = 0; snapshot < 2; snapshot++)
		{
			real_matrix4x3 *nodes = record->nodes + snapshot * record->node_capacity;

			for (node_index = 0; node_index < record->node_count; node_index++)
			{
				nodes[node_index].position.x -= offset->i;
				nodes[node_index].position.y -= offset->j;
				nodes[node_index].position.z -= offset->k;
			}
		}
		/* (the carrier's node it is judged and drawn against moved with the carrier) */
		if (carried && record->carrier_node != NONE)
		{
			record->carrier_latest.position.x -= offset->i;
			record->carrier_latest.position.y -= offset->j;
			record->carrier_latest.position.z -= offset->k;
		}
		correction_add(&record->correction, &record->correction_pending, offset);
		record->blended_frame = NONE;
	}
	/* a camera it carries (camera_carrier) glides with it by being drawn from
	its root, which holds the glide: the camera's place from the root is as
	it was. Its kept places in the world go with the snapshots, for a pair
	that comes to be judged there (the carrier changed) */
	{
		short local_player_index;

		for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
		{
			struct interpolated_camera *camera = &interpolated_cameras[local_player_index];

			if (!camera->valid)
				continue;
			if (camera->has_previous && camera->previous_carrier == object_index)
			{
				camera->previous.position.x -= offset->i;
				camera->previous.position.y -= offset->j;
				camera->previous.position.z -= offset->k;
			}
			if (camera->latest_carrier == object_index)
			{
				camera->latest.position.x -= offset->i;
				camera->latest.position.y -= offset->j;
				camera->latest.position.z -= offset->k;
			}
		}
	}
	object = object_get(object_index);
	for (child_index = object->object.first_child_object_index; child_index != NONE;
		child_index = object_get(child_index)->object.next_object_index)
	{
		correct_object(child_index, offset, TRUE);
	}
}

/* An object that rides another never glides by itself: its place is a place on
its carrier, where the next tick puts it whatever the netcode said, and a glide
of its own draws it off its seat. It glides with its carrier, above */
void render_interpolation_correct_object(long object_index, real_vector3d const *offset)
{
	/* (so written that an offset not a number is none) */
	if (!interpolated_objects || object_index == NONE ||
		!(offset->i * offset->i + offset->j * offset->j + offset->k * offset->k <= OBJECT_SNAP_DISTANCE * OBJECT_SNAP_DISTANCE))
	{
		return;
	}
	if (object_get(object_index)->object.parent_object_index != NONE)
		return;
	correct_object(object_index, offset, FALSE);
}

/* ---------- camera */

static real trace_yaw(real_vector3d const *forward)
{
	return (real)(atan2(forward->j, forward->i) * 180.0 / 3.14159265358979);
}

/* debug.frame_trace: one line a frame for player one's camera: the real
time, the tick and blend, and the yaw the frame shows against the two ticks
it blends between */
static void trace_camera(struct interpolated_camera const *camera, struct observer_result const *drawn,
	char const *how)
{
	platform_log("frame trace: %.3f ms tick %ld t %.3f lead %.2f (average %.2f) ms yaw %.2f (previous %.2f latest %.2f) %s",
		halo_frame_trace_milliseconds(), interpolation_tick, interpolation_fraction,
		frame_lead_milliseconds, frame_lead_average_milliseconds,
		trace_yaw(&drawn->forward), trace_yaw(&camera->previous.forward), trace_yaw(&camera->latest.forward), how);
}

static struct observer_result direct_cameras[MAXIMUM_LOCAL_PLAYERS];

/* how this frame's camera was made, for stereo (halo_stereo_camera_head_yaw):
the head yaw it holds, the blend and the way; source NULL until one is. And
whether it holds the facing with the look's yaw as of now
(halo_stereo_camera_posed): the observer posed from the facing this frame,
the direct camera, or a blend of two cameras both posed from it, each turned
to the yaw taken now; a blend with a side not posed from it (edge,
unposed) doesn't */
static struct
{
	real head_yaw;
	real fraction;
	char const *source;
	boolean holds_facing;
} camera_note;

/* the observer's camera is posed from the player's facing this frame: the
director's first person, not pausing on a change of camera
(director_peek_perspective), with the observer's orientation at its
command, not gliding toward it. A glide (leaving a seat) or any other
camera holds none of the facing's head yaw that stereo could take out, nor
does it hold the facing (camera_note's holds_facing) */
static boolean camera_facing_posed(short local_player_index)
{
	return director_peek_perspective(local_player_index) == _director_perspective_first_person &&
		observer_orientation_settled(local_player_index);
}

/* What a camera rides: the object the game poses it from, so that the camera
is judged and drawn against that object and not the world. The one place
that says so, with a case for each camera the director runs
(director_camera_kind); a kind without one is unclassified and rides nothing
(tools/test_camera_carrier.py fails on it).

A carrier without a record for the tick (object_record_at) leaves the camera
a place in the world.

It supplies a place only: the carrier's turn is deliberately not carried. On
Vision Pro the view turns only with the player's head or stick, so nothing
here turns a camera by what an object did. The game does take some facing
from a vehicle: in a seat with the first-person-camera flag the camera's
place, forward and up are the vehicle's "primary trigger" marker's
(first_person_camera.c), and in other seats up is built in the vehicle's
frame. Those reach the frames as every facing does, through the observer and
the blend of the two kept facings, not through the carrier. What that leaves:
when a carrier is drawn whole at the latest tick with no jump (a pose that
changed on a root the guard would not carry it on), the camera's place goes
there with it while its facing is still between the two kept, so the view
lags a drawn turret's turn by under a tick. And an object's nodes are blended
place by place, so a camera kept at a head or beside a root stays there by
its place from the root alone */
struct camera_carrier
{
	short kind; /* enum director_camera_kind */
	boolean classified;
	long object_index; /* NONE: a place in the world */
	boolean seated; /* what it rides rides something itself (a seat) */
};

static struct camera_carrier camera_carrier(short local_player_index)
{
	struct camera_carrier carrier = { NONE, TRUE, NONE, FALSE };

	carrier.kind = director_camera_kind(local_player_index);
	switch (carrier.kind)
	{
	case _director_camera_kind_first_person:
	case _director_camera_kind_following:
	case _director_camera_kind_orbiting:
		/* at the head of the player's unit, behind it, around it
		(unit_get_camera_position of that unit, seated or not) */
		carrier.object_index = player_control_get_unit_index(local_player_index);
		break;
	case _director_camera_kind_dead:
		/* about the body it watches, or a teammate */
		carrier.object_index = director_dead_camera_unit(local_player_index);
		break;
	case _director_camera_kind_scripted:
		/* beside the object the script named (camera_set_relative), or at
		the head or about the body of a unit it named
		(camera_set_first_person, camera_set_dead); a camera point or an
		animation by itself is a place in the world */
		carrier.object_index = scripted_camera_object_relative_to();
		break;
	case _director_camera_kind_flying:
	case _director_camera_kind_editor:
		/* flown by hand */
		break;
	default:
		carrier.classified = FALSE;
		break;
	}
	if (carrier.object_index != NONE)
	{
		struct object_datum *object = object_try_and_get(carrier.object_index);

		if (object)
			carrier.seated = object->object.parent_object_index != NONE;
		else
			carrier.object_index = NONE;
	}
	return carrier;
}

/* a carrier's root as the latest tick left it, and as this frame draws it
(the latest tick's for an object not drawn between ticks) */
static void camera_carrier_roots(struct interpolated_object *record, real_point3d *latest, real_point3d *drawn)
{
	*latest = record->nodes[record->latest * record->node_capacity].position;
	if (drawn)
	{
		real_matrix4x3 const *nodes = render_interpolation_object_node_matrices(record->object_index);

		*drawn = nodes ? nodes[0].position : *latest;
	}
}

static void camera_noted(real head_yaw, char const *source, boolean holds_facing)
{
	camera_note.head_yaw = head_yaw;
	camera_note.fraction = render_interpolation_fraction();
	camera_note.source = source;
	camera_note.holds_facing = holds_facing;
}

static struct observer_result const *render_interpolation_blended_camera(
	short local_player_index,
	struct observer_result const *observer);

/* (display.late_look, below; unused on Android, which has no direct camera) */
#ifdef HALO_ILP32
/* display.turn_warp: 1, once a frame, if the frame's camera is the player's own first-person one */
static int turn_warp_camera;

/* the turn the re-aim takes back: the camera's yaw past the facing, and its pitch */
static real camera_added_yaw;
static real turn_warp_added_pitch;

/* display.turn_warp's guards (turn_warp.h), for player one's camera at TICK: whether the tick is a jump, and how many ticks of its
move the prediction may carry on before the level stops it. The trace reads the collision as the rasterizer's does; the
game is not touched */
static void turn_warp_guard(struct observer_result const *camera, long tick)
{
	static real_point3d last;
	static long last_tick = -1, last_unit = NONE, last_parent = NONE;
	static float free_ticks = (float)TURN_WARP_MOST_AHEAD;
	static int cut = 1, last_carried;
	long unit = player_control_get_unit_index(0), parent = NONE, root, ticks = tick - last_tick;
	int carried;

	if (unit != NONE)
		parent = object_get(unit)->object.parent_object_index;
	/* carried: the camera rides something that moves (a seat in a vehicle or a dropship, a scripted camera set relative
	to an object). Its place is not predicted: what rides with it (a cabin, the marines beside the player) stays put in the
	view while the world goes by, so a predicted place would split the near from the far. Only the turn is re-aimed, which
	no depth changes */
	carried = parent != NONE || (halo_scripted_director_camera() && scripted_camera_object_relative_to() != NONE);
	if (last_tick < 0 || ticks != 0)
	{
		real_vector3d step;
		real length;

		step.i = camera->position.x - last.x;
		step.j = camera->position.y - last.y;
		step.k = camera->position.z - last.z;
		if (ticks > 0)
			scale_vector3d(&step, 1.0f / (real)ticks, &step);
		length = magnitude3d(&step);
		cut = last_tick < 0 || carried != last_carried || turn_warp_guard_cut(ticks, length, unit == last_unit && parent == last_parent);
		free_ticks = (float)TURN_WARP_MOST_AHEAD;
		if (!cut && length > 0.0001f)
		{
			struct collision_result collision;
			real_vector3d ray;
			real_point3d from = camera->position;
			real size = 0.0f, reach;

			/* the body that moves: on foot the player's pill, about the eye; riding, the vehicle's bounding sphere */
			for (root = unit; root != NONE && object_get(root)->object.parent_object_index != NONE;)
				root = object_get(root)->object.parent_object_index;
			if (root != NONE && root == unit && object_get_type(unit) == _object_type_biped)
			{
				real_point3d base;
				real height;

				biped_get_physics_pill(unit, &base, &height, &size);
			}
			else if (root != NONE)
				object_get_bounding_sphere(root, &from, &size);
			size += (real)TURN_WARP_WALL_MARGIN;
			reach = length * (real)TURN_WARP_MOST_AHEAD + size;
			scale_vector3d(&step, reach / length, &ray);
			/* (what the body can come up against: the level, its invisible walls, and scenery, machines and vehicles
			other than the one the player rides) */
			if (collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
				FLAG(_collision_test_objects_bit) | _collision_test_objects_sight_blocking_flags, &from, &ray, root, &collision))
				free_ticks = (float)turn_warp_free_ticks(length, 1, collision.t * reach, size);
		}
		last = camera->position;
		last_tick = tick;
		last_unit = unit;
		last_parent = parent;
		last_carried = carried;
	}
	host_turn_warp_guard(free_ticks, cut, carried);
}

/* the in-game A/B switch (development builds only, xinput_sdl.c and sdl_platform.c): off shows every frame as drawn
while the presenter keeps running, so the two can be compared live without restarting it */
static int turn_warp_switched_off;

int render_interpolation_turn_warp_switch(void)
{
	turn_warp_switched_off = !turn_warp_switched_off;
	platform_log("turn warp: SMOOTH VIEW switched %s (A/B)", turn_warp_switched_off ? "off" : "on");
	return !turn_warp_switched_off;
}

int render_interpolation_turn_warp_switched_on(void)
{
	return !turn_warp_switched_off;
}

/* the decision itself, from the game's state as it stands: asked before the frame's camera is turned (late_look, so a
frame shown as drawn is drawn where the game has it) and again where its camera is set (main.c). Both ask here, so
they cannot disagree. REASON, when given: why a frame whose camera was made is not re-aimed, or NULL */
static int turn_warp_frame_decide(int made, int first_player, int zoomed, const char **reason)
{
	extern boolean ui_widgets_active(void);
	extern boolean custom_edition_cache_tags_loaded(void);
	extern boolean custom_edition_cache_stock_content(void);
	int hardcore = config_graphics_mode() == GRAPHICS_MODE_HARDCORE;
	int menu_up = ui_widgets_active() != FALSE, paused = game_time_get_paused() != FALSE;
	int custom_map = made && turn_warp_map_unvetted(custom_edition_cache_tags_loaded() != FALSE,
		custom_edition_cache_tags_loaded() && custom_edition_cache_stock_content());

	if (turn_warp_switched_off)
	{
		if (reason)
			*reason = "SMOOTH VIEW is switched off (A/B)";
		return 0;
	}
	/* (a zoomed view is shown as drawn: its scope is fixed to the screen) */
	if (reason)
		*reason = turn_warp_frame_reason(first_player, zoomed, menu_up, paused, custom_map, hardcore);
	return turn_warp_frame_reaimed(made, first_player, zoomed, menu_up, paused, custom_map, hardcore);
}

int render_interpolation_turn_warp_frame(int made, int first_player, int zoomed)
{
	const char *reason;
	int reaimed = turn_warp_frame_decide(made, first_player, zoomed, &reason);

	if (first_player)
	{
		/* (said when it changes, and again at each map's load: the game's clock starts over) */
		static const char *logged = "";
		static long logged_tick;
		long tick = game_time_get();

		if (made && (reason != logged || tick < logged_tick))
		{
			logged = reason;
			if (reason)
				platform_log("turn warp: frames are shown as drawn: %s", reason);
			else
				platform_log("turn warp: frames are handed to the re-aim");
		}
		if (made)
			logged_tick = tick;
	}
	return reaimed;
}

int render_interpolation_turn_warp(real *added_yaw, real *added_pitch)
{
	int made = turn_warp_camera;

	turn_warp_camera = 0;
	*added_yaw = camera_added_yaw;
	*added_pitch = turn_warp_added_pitch;
	return made;
}
#endif

static void late_look(struct observer_result *camera) __attribute__((unused));

/* A first-person view is posed from the player's facing, which the input
turns every frame (player_control.c), but the observer keeps it as of the
last tick and the blend above draws it a tick later still. On foot, the view
points where the player aims now (display.direct_camera). In a vehicle's
seat or a cinematic the view is the seat's or the script's: left as it is.
Not on Android: display.direct_camera is not an Android setting, and its
default would otherwise apply there. */
static struct observer_result const *render_interpolation_direct_camera(
	short local_player_index,
	struct observer_result const *observer)
{
#ifdef HALO_ANDROID
	(void)local_player_index;
	return observer;
#else
	static int enabled;
	static unsigned long read_at = (unsigned long)-1;
	struct observer_result *direct;
	struct camera_carrier carrier;
	extern int halo_controller_network_head_camera(short local_player_index);
#ifdef HALO_ILP32
	/* display.turn_warp: every first-person camera the player aims is re-aimed, a seat's and a cutscene's (the
	Pelican at the start of b30) too */
	int any_seat = local_player_index == 0 && host_turn_warp_presenting();
#else
	const int any_seat = 0;
#endif

	if (read_at != config_changes())
	{
		read_at = config_changes();
		enabled = config_boolean("display.direct_camera");
	}
	/* Network hand aim is ordinary simulated facing. The headset keeps the
	head even with direct_camera off and after tracking has eased back out. */
	if ((!enabled && !halo_controller_network_head_camera(local_player_index)) ||
		!observer || input_replay_controls_facing(local_player_index) ||
		director_get_perspective(local_player_index) != _director_perspective_first_person ||
		director_inhibited_facing(local_player_index) ||
		(cinematic_in_progress() && !any_seat))
	{
		return observer;
	}
	/* (on foot: the first-person camera of the player's unit, in no seat) */
	carrier = camera_carrier(local_player_index);
	if (carrier.kind != _director_camera_kind_first_person || carrier.object_index == NONE || (carrier.seated && !any_seat))
		return observer;

	direct = &direct_cameras[local_player_index];
	*direct = *observer;
	player_control_get_facing_direction(local_player_index, &direct->forward);
	observer_up_from_forward(&direct->forward, &direct->up);
	/* (display.late_look: player one's, turned by what the stick has done since) */
	if (local_player_index == 0)
		late_look(direct);
	camera_noted(halo_stereo_head_yaw_taken(), "direct", TRUE);
	return direct;
#endif
}

/* display.late_look: the first-person view turned by what the stick has
done since the game read it this frame.

The game reads the controller at the start of a frame, turns the player's
facing by the stick over the frame's time (player_control.c), and only then
runs the tick if one is due and builds the camera, a fraction of a
millisecond later on most frames and a few milliseconds on a tick's. The
late look reads the stick again here, just before the camera is used, and
turns the camera (not the facing) by the turn the stick asks for over that
gap. The next frame's own turn covers the same span of time, so the facing
catches up and nothing is counted twice.

How far a stick turns the view in a second depends on the sensitivity, the
zoom, the look acceleration and the aim assist, all the game's. Instead of
repeating them, the rate is taken from what the game just did: this frame's
change of facing over the stick that caused it. So it needs the stick to
have been deflected when the game read it; a stick that leaves rest inside
the gap is not seen until the next frame, as now.

It moves only the picture: the facing, the simulation and what a shot hits
are the game's as before, and a shot goes where the facing points at its
tick, as now. Off by default; never under debug.fixed_timestep, a test's
input or a replay (halo_look_stick_latest answers 0), so those play the
same. Player one's controller only. The log says every 600 frames how old
the game's read was when the camera was built, on or off: that age is all
there is to gain. */
/* probe-region: look timing */
#define LATE_LOOK_STICK 0.25f          /* a stick this far over gives a rate */
#define LATE_LOOK_MAXIMUM 0.05f        /* radians a frame, about 3 degrees */

int halo_look_stick_latest(float *read_x, float *read_y, float *now_x, float *now_y, float *age_seconds);
float halo_look_read_age(void);
double halo_frame_trace_milliseconds(void);
int halo_look_live(void);

static int late_look_setting = -1;
/* display.presentation_turn (presentation_turn.h), read once with display.late_look */
static int presentation_turn_setting = -1;
static struct presentation_turn presentation_turn;

static void late_look_read_settings(void)
{
	if (late_look_setting < 0)
		late_look_setting = config_boolean("display.late_look") ? 1 : 0;
	if (presentation_turn_setting < 0)
		presentation_turn_setting = config_boolean("display.presentation_turn") ? 1 : 0;
}

/* this frame's presentation time on the loop clock, 0 when it is not known (a fixed timestep, no schedule yet, or a
stereo frame not opened yet) */
static double loop_frame_presentation(void)
{
	if (platform_fixed_timestep() || loop_clock_read_milliseconds <= 0.0)
		return 0.0;
	if (stereo_leading)
		return stereo_presentation_frame == loop_frame ? stereo_presentation_milliseconds : 0.0;
	return next_frame_due_milliseconds;
}

/* the development builds' look timing switch (sdl_platform.c): off, the late look, then the presentation turn while a
presentation time is known, then off */
void halo_late_look_toggle(void)
{
	late_look_read_settings();
	if (presentation_turn_setting)
		late_look_setting = presentation_turn_setting = 0;
	else if (!late_look_setting)
		late_look_setting = 1;
	else if (loop_frame_presentation() != 0.0)
		presentation_turn_setting = 1;
	else
		late_look_setting = 0;
	presentation_turn_reset(&presentation_turn);
	if (presentation_turn_setting)
		platform_log("late look on, presentation turn on (toggled)");
	else
		platform_log("late look %s (toggled)", late_look_setting ? "on" : "off");
}

/* the camera turned past its yaw and pitch */
static void look_turn_camera(struct observer_result *camera, real yaw, real pitch, real more_yaw, real more_pitch)
{
	real new_pitch = pitch + more_pitch;

	if (more_yaw == 0.0f && more_pitch == 0.0f)
		return;
	new_pitch = new_pitch > 1.5f ? 1.5f : new_pitch < -1.5f ? -1.5f : new_pitch;
	camera->forward.i = (real)(cos(new_pitch) * cos(yaw + more_yaw));
	camera->forward.j = (real)(cos(new_pitch) * sin(yaw + more_yaw));
	camera->forward.k = (real)sin(new_pitch);
	observer_up_from_forward(&camera->forward, &camera->up);
}

/* the turn the stick makes, at the presentation's time (presentation_turn.h). EXACT: the headset's smooth turn, whose
rate the look says; else the rate is the game's turn this frame, TURN_YAW and TURN_PITCH over SECONDS, while a
gamepad's stick made it (a mouse's, a finger's and the keys' turn is used up the frame it comes: there is no rate to
carry on). The stick read again at the camera (late look) scales the rate down as far as it has come back since, never
up past what the game read. 0 when there is nothing to time the turn by */
static int presentation_turn_look(struct observer_result *camera, real yaw, real pitch, int exact, float exact_rate,
	real turn_yaw, real turn_pitch, real seconds)
{
	struct presentation_turn_frame frame;
	float read_x = 0.0f, read_y = 0.0f, now_x, now_y, age, extra[PRESENTATION_TURN_AXES];
	int stick;

	frame.presentation = loop_frame_presentation();
	if (frame.presentation == 0.0 || !halo_look_live())
		return 0;
	stick = halo_look_stick_latest(&read_x, &read_y, &now_x, &now_y, &age);
	if (!exact && !stick)
		return 0;
	frame.clock_read = frame.known_until = loop_clock_read_milliseconds;
	frame.rate[0] = frame.rate[1] = 0.0f;
	if (exact)
		frame.rate[0] = exact_rate;
	else if (seconds > 0.002f && seconds < 0.1f)
	{
		if (read_x != 0.0f && fabsf(turn_yaw) < PRESENTATION_TURN_FASTEST * seconds)
			frame.rate[0] = turn_yaw / seconds;
		if (read_y != 0.0f && fabsf(turn_pitch) < PRESENTATION_TURN_FASTEST * seconds)
			frame.rate[1] = turn_pitch / seconds;
	}
	/* (a rate with the stick near rest is not this stick's: the other stick's look) */
	if (late_look_setting && stick && (frame.rate[0] == 0.0f || fabsf(read_x) > LATE_LOOK_STICK_AT_REST) &&
		(frame.rate[1] == 0.0f || fabsf(read_y) > LATE_LOOK_STICK_AT_REST))
	{
		frame.known_until = halo_frame_trace_milliseconds();
		if (frame.rate[0] != 0.0f)
			frame.rate[0] *= PIN(now_x / read_x, 0.0f, 1.0f);
		if (frame.rate[1] != 0.0f)
			frame.rate[1] *= PIN(now_y / read_y, 0.0f, 1.0f);
	}
	presentation_turn_step(&presentation_turn, &frame, extra);
	look_turn_camera(camera, yaw, pitch, extra[0], extra[1]);
	return 1;
}

/* the camera turned a little more by the stick read again (display.late_look), or by the turn timed to the
presentation (display.presentation_turn) */
static void late_look(struct observer_result *camera)
{
	static real previous_yaw, previous_pitch;
	static double previous_ms, previous_clock_read;
	static real rate_yaw, rate_pitch;      /* radians a second at full stick, from the game's last turns */
	static float previous_head_yaw;
	static double ages;
	static real turned;
	static unsigned long counted, applied;
	float read_x, read_y, now_x, now_y, age;
	int stick_turn;
	float smooth_rate = halo_stereo_smooth_turn_rate_take();
	real yaw = (real)atan2(camera->forward.j, camera->forward.i);
	real pitch = (real)asin(camera->forward.k < -1.0f ? -1.0f : camera->forward.k > 1.0f ? 1.0f : camera->forward.k);
	double now_ms = halo_frame_trace_milliseconds(), previous_clock = previous_clock_read;
	real seconds = (real)((now_ms - previous_ms) / 1000.0);
	/* the head's turn the look took this frame is in the facing's too (display.stereo = "head"): the stick's turn is
	the facing's less the head's */
	float head_yaw = halo_stereo_head_yaw_taken();
	real turn_yaw = yaw - previous_yaw - remainderf(head_yaw - previous_head_yaw, (float)(2.0 * M_PI));
	real turn_pitch = pitch - previous_pitch;

	late_look_read_settings();
	previous_head_yaw = head_yaw;
	previous_yaw = yaw;
	previous_pitch = pitch;
	previous_ms = now_ms;
	previous_clock_read = loop_clock_read_milliseconds;
	/* the age is logged whether or not there is a stick to read again: it is what a re-read could gain */
	ages += halo_look_read_age();
	if (++counted >= 600)
	{
		platform_log("late look %s: the game's read of the controller was %.2f ms old at the camera on average over 600 "
			"frames; %lu frames turned, by %.3f degrees on average", late_look_setting ? "on" : "off",
			ages / (double)counted * 1000.0, applied, applied ? (double)turned / (double)applied * 57.29578 : 0.0);
		ages = 0.0;
		turned = 0.0f;
		counted = applied = 0;
	}
#ifdef HALO_ILP32
	/* display.turn_warp: the camera turned all the way to its first showing, which the re-aim then starts from. A frame
	shown as drawn (zoomed, under a menu or the pause) is drawn where the game has it, with none of the turn or the
	place a re-aim would have taken back */
	if (host_turn_warp_presenting())
	{
		float age_ms = host_turn_warp_age(), lead_ms = host_turn_warp_shown_in();
		float extra[PRESENTATION_TURN_AXES] = { 0.0f, 0.0f };
		float added[3] = { 0.0f, 0.0f, 0.0f };
		int reaimed = turn_warp_frame_decide(1, 1, player_control_get_zoom_level(0) != NONE, NULL);

		/* drawn as at the middle of the refreshes it is shown for, in place as well as in turn */
		turn_warp_guard(camera, (long)game_time_get());
		lead_ms += host_turn_warp_middle(camera->position.x, camera->position.y, camera->position.z, (int)game_time_get(), added);
		if (!reaimed)
			added[0] = added[1] = added[2] = 0.0f;
		camera->position.x += added[0];
		camera->position.y += added[1];
		camera->position.z += added[2];
		turn_warp_camera = 1;
		if (age_ms + lead_ms < 100.0f)
		{
			extra[0] = (float)turn_warp_drawn_ahead(reaimed, host_turn_warp_rate(), (age_ms + lead_ms) / 1000.0f);
			extra[1] = (float)turn_warp_drawn_ahead(reaimed, host_turn_warp_rate_pitch(), (age_ms + lead_ms) / 1000.0f);
			/* (no further than the facing can go) */
			extra[1] = PIN(pitch + extra[1], -TURN_WARP_PITCH_LIMIT, TURN_WARP_PITCH_LIMIT) -
				PIN(pitch, -TURN_WARP_PITCH_LIMIT, TURN_WARP_PITCH_LIMIT);
		}
		camera_added_yaw = extra[0];
		turn_warp_added_pitch = extra[1];
		/* (debug.turn_warp_yaw_log: the frame as the game draws it, for the frames shown as drawn too) */
		if (host_turn_warp_option(TURN_WARP_OPTION_YAW_LOG))
			platform_log("turn warp: frame log: %.4f tick %ld game %.3f %.3f ahead %.3f %.3f rate %.1f zoom %d %s",
				now_ms / 1000.0, (long)game_time_get(), yaw * 57.29578, pitch * 57.29578, extra[0] * 57.29578,
				extra[1] * 57.29578, host_turn_warp_rate() * 57.29578, (int)player_control_get_zoom_level(0),
				reaimed ? "re-aimed" : "as-drawn");
		look_turn_camera(camera, yaw, pitch, extra[0], extra[1]);
		return;
	}
#endif
	/* head-driven look: the stick's turn is a snap or nothing (no rate to carry on), or smooth yaw alone */
	stick_turn = halo_stereo_late_look_turn();
	if (stick_turn < 0)
		return;
	while (turn_yaw > (real)M_PI)
		turn_yaw -= (real)(2.0 * M_PI);
	while (turn_yaw < -(real)M_PI)
		turn_yaw += (real)(2.0 * M_PI);
	if (presentation_turn_setting && presentation_turn_look(camera, yaw, pitch, stick_turn > 0, smooth_rate, turn_yaw,
		turn_pitch, (real)((loop_clock_read_milliseconds - previous_clock) / 1000.0)))
		return;
	if (!halo_look_stick_latest(&read_x, &read_y, &now_x, &now_y, &age))
		return;
	/* the game's rate, while the stick it read was well over and the frame was a frame */
	if (seconds > 0.002f && seconds < 0.1f)
	{
		if (fabsf(read_x) > LATE_LOOK_STICK)
			rate_yaw = turn_yaw / (read_x * seconds);
		if (fabsf(read_y) > LATE_LOOK_STICK && stick_turn == 0)
			rate_pitch = turn_pitch / (read_y * seconds);
	}
	if (late_look_setting && age > 0.0f && age < 0.05f)
	{
		real more_yaw = rate_yaw * now_x * age, more_pitch = stick_turn ? 0.0f : rate_pitch * now_y * age;

		more_yaw = more_yaw > LATE_LOOK_MAXIMUM ? LATE_LOOK_MAXIMUM : more_yaw < -LATE_LOOK_MAXIMUM ? -LATE_LOOK_MAXIMUM : more_yaw;
		more_pitch = more_pitch > LATE_LOOK_MAXIMUM ? LATE_LOOK_MAXIMUM :
			more_pitch < -LATE_LOOK_MAXIMUM ? -LATE_LOOK_MAXIMUM : more_pitch;
		if (more_yaw != 0.0f || more_pitch != 0.0f)
		{
			look_turn_camera(camera, yaw, pitch, more_yaw, more_pitch);
			turned += fabsf(more_yaw) + fabsf(more_pitch);
			applied++;
		}
	}
}

/* probe-region-end: look timing */

/* The replay trace separates the tick observer, the selected base camera, and
   main.c's camera effects. Stereo orientation is applied after this trace. */
static struct
{
	struct input_replay_camera_sample action;
	real_vector3d observer, base, recorded, previous_recorded, control;
	real_euler_angles2d control_angles;
	unsigned long frame;
	long parent, perspective;
	short zoom;
	boolean pending;
} replay_camera_trace;

static void replay_camera_note(short local_player_index, struct observer_result const *observer,
	struct observer_result const *base)
{
	long player_index, unit_index;
	real_euler_angles2d angles;
	struct input_replay_camera_sample *sample = &replay_camera_trace.action;

	if (local_player_index != 0)
		return;
	replay_camera_trace.frame++;
	replay_camera_trace.pending = FALSE;
	if (!observer || !base || !input_replay_camera_sample(sample))
		return;
	player_index = local_player_get_player_index(0);
	unit_index = player_control_get_unit_index(0);
	if (player_index == NONE || unit_index == NONE)
		return;
	replay_camera_trace.parent = object_get(unit_index)->object.parent_object_index;
	replay_camera_trace.perspective = director_get_perspective(0);
	replay_camera_trace.control_angles = *player_control_get_facing_angles(0);
	replay_camera_trace.zoom = player_control_get_zoom_level(0);
	player_control_get_facing_direction(0, &replay_camera_trace.control);
	angles.yaw = sample->facing[0];
	angles.pitch = sample->facing[1];
	player_aiming_vector_from_facing(player_index, &replay_camera_trace.recorded, &angles);
	angles.yaw = sample->previous_facing[0];
	angles.pitch = sample->previous_facing[1];
	player_aiming_vector_from_facing(player_index, &replay_camera_trace.previous_recorded, &angles);
	replay_camera_trace.observer = observer->forward;
	replay_camera_trace.base = base->forward;
	replay_camera_trace.pending = TRUE;
}

void render_interpolation_replay_camera_trace(short local_player_index, real_vector3d const *rendered)
{
	struct input_replay_camera_sample *s = &replay_camera_trace.action;
	if (local_player_index != 0 || !replay_camera_trace.pending)
		return;
	replay_camera_trace.pending = FALSE;
	platform_log("replay camera: frame %lu wall_ms %.3f segment %ld action_tick %ld applied %d previous_tick %ld previous_valid %d "
		"game_tick %ld fraction %.6f timeline %.4f recorded %.9f %.9f zoom %d previous %.9f %.9f "
		"control %.9f %.9f zoom %d recorded_world %.9f %.9f %.9f previous_world %.9f %.9f %.9f "
		"control_world %.9f %.9f %.9f observer %.9f %.9f %.9f base %.9f %.9f %.9f rendered %.9f %.9f %.9f "
		"source %s perspective %ld parent %ld cinematic %d paused %d direct %d",
		replay_camera_trace.frame, halo_frame_trace_milliseconds(), s->segment, s->tick, s->valid,
		s->previous_tick, s->previous_valid, game_time_get(), render_interpolation_fraction(), s->timeline,
		s->facing[0], s->facing[1], s->zoom, s->previous_facing[0], s->previous_facing[1],
		replay_camera_trace.control_angles.yaw, replay_camera_trace.control_angles.pitch, replay_camera_trace.zoom,
		replay_camera_trace.recorded.i, replay_camera_trace.recorded.j, replay_camera_trace.recorded.k,
		replay_camera_trace.previous_recorded.i, replay_camera_trace.previous_recorded.j, replay_camera_trace.previous_recorded.k,
		replay_camera_trace.control.i, replay_camera_trace.control.j, replay_camera_trace.control.k,
		replay_camera_trace.observer.i, replay_camera_trace.observer.j, replay_camera_trace.observer.k,
		replay_camera_trace.base.i, replay_camera_trace.base.j, replay_camera_trace.base.k,
		rendered->i, rendered->j, rendered->k, camera_note.source ? camera_note.source : "none",
		replay_camera_trace.perspective, replay_camera_trace.parent, cinematic_in_progress(), game_time_get_paused(),
		config_boolean("display.direct_camera"));
}

struct observer_result const *render_interpolation_camera(
	short local_player_index,
	struct observer_result const *observer)
{
	struct observer_result const *result;

	if (local_player_index < 0 || local_player_index >= MAXIMUM_LOCAL_PLAYERS)
		return observer;
	/* port: use the live flying observer throughout the frozen framing session. */
	if (photo_mode_active()) return observer;
	camera_note.source = NULL;
	result = render_interpolation_direct_camera(local_player_index,
		render_interpolation_blended_camera(local_player_index, observer));
	/* (stereo is player one's) */
	if (local_player_index == 0 && result && camera_note.source)
		halo_stereo_camera_head_yaw(camera_note.head_yaw, camera_note.fraction, camera_note.source);
	/* and, once a frame, whether that camera holds the facing with the
	look's yaw as of now (camera_note's holds_facing): the next frame's look
	gives the facing the yaw the eye cameras kept (a seat's leftover, the
	head's turn through a third-person camera) only then, so the view
	doesn't move; and a fold this frame into a camera that doesn't hold it
	(a camera change in the fold's tick) is covered by stereo's cut */
	if (local_player_index == 0 && result)
		halo_stereo_camera_posed(camera_note.source && camera_note.holds_facing);
	replay_camera_note(local_player_index, observer, result);
	return result;
}

/* v turned about the world's up (k) by angle, left positive as the game's yaw */
static void vector_turn_about_up(real_vector3d *v, real angle)
{
	real c = (real)cos(angle), s = (real)sin(angle);
	real i = v->i, j = v->j;

	v->i = i * c - j * s;
	v->j = i * s + j * c;
}

/* a kept camera's facing (and up, if any) as it holds the head yaw to_yaw: one
posed from the player's facing held the head yaw the look had taken when it
was kept, and is turned about the world's up by what the look took since; any
other camera never held the head's turn and stays as it is. The one place a
kept camera is turned: the pair's verdict, the share and each frame's blend
all read facings through here, so the head's own turn is never taken for the
camera's */
static void camera_facing_at(boolean facing_posed, real held_yaw, real to_yaw,
	real_vector3d *forward, real_vector3d *up)
{
	real turn;

	if (!facing_posed)
		return;
	turn = remainderf(to_yaw - held_yaw, 2.0f * _pi);
	if (turn != 0.0f)
	{
		vector_turn_about_up(forward, turn);
		if (up)
			vector_turn_about_up(up, turn);
	}
}

/* The game's own word that a camera is another shot now (the callers are
listed with enum motion_camera_event): latched here, in the tick or the frame
that says it, and taken when the next camera is kept, the first frame drawn
after a tick. A script's cut runs in a tick, so the frame after it is that
one. The director changes a camera in a frame, so the frames left of that
tick still draw the pair kept before, as they did when only the step could
tell (under a tick late). The latest event stands.

A note waits for the next camera kept, however long that is: while nothing
draws between ticks (a menu, a loading screen, smooth motion off) none is,
and the note taken afterwards is stale. After a long gap that costs nothing:
the camera kept then has nothing kept before it, or what it has is too old
(first, no-history), and both come before the event in the verdict's order.
After a gap of a few ticks it is one cut, on a pair that spans the gap */
void motion_camera_note(short local_player_index, int event)
{
	short index;

	for (index = 0; index < MAXIMUM_LOCAL_PLAYERS; index++)
	{
		if (local_player_index == NONE || local_player_index == index)
			interpolated_cameras[index].note = (byte)event;
	}
}

/* debug.camera_step_alone: the camera's step is judged by its length alone,
as every build before the flight rule judged it */
static int camera_step_alone(void)
{
	static struct cached_debug_flag flag;

	return cached_debug_boolean(&flag, "debug.camera_step_alone");
}

/* the kept pair judged (motion_camera_pair), once, when the latest is kept:
a cut, or a blend and how far back the earlier lies; with the earlier's
facing as it holds the latest's head yaw */
static void camera_judge(struct interpolated_camera *camera, long ticks)
{
	struct motion_camera_pair pair;
	int event = camera->note;
	real_vector3d forward = camera->previous.forward;
	struct interpolated_object *carrier = object_record_at(camera->latest_carrier, interpolation_tick);
	real_vector3d made = { 0.0f, 0.0f, 0.0f }, made_timed, change;
	real per_tick = ticks > 1 ? 1.0f / (real)ticks : 1.0f;
	/* the game time, in ticks, between the two frames that kept the pair */
	real kept_apart = (real)(ticks > 1 ? ticks : 1) + camera->latest_fraction - camera->previous_fraction;
	boolean timed = camera->has_previous && kept_apart >= MOTION_CAMERA_KEPT_APART_MINIMUM;
	long made_in;
	int draw_before = camera->step.draw;

	pair.has_previous = camera->has_previous;
	pair.ticks = ticks;
	pair.posing_changed = camera->previous_facing_posed != camera->latest_facing_posed;
	/* what the game noted since the earlier was kept, taken once */
	pair.event = event;
	camera->note = _motion_camera_event_none;
	/* what it rides jumped: the object's own verdict, which has in it the
	game's events and whatever that object rides. A carrier in its first
	tick is not drawn between ticks at all, and has no earlier snapshot to
	read a verdict from */
	pair.carrier_jumped = carrier && (!carrier->has_previous ||
		object_verdict(carrier, carrier->nodes + (carrier->latest ^ 1) * carrier->node_capacity,
			carrier->nodes + carrier->latest * carrier->node_capacity)->motion == _motion_verdict_jump);
	camera_facing_at(camera->previous_facing_posed, camera->previous_head_yaw, camera->latest_head_yaw, &forward, NULL);
	/* one carrier has both: the camera's own step is the change of its place
	from that carrier, whatever the carrier did in the world. Otherwise (no
	carrier, or another one) the two are places in the world */
	camera->carried = camera->has_previous && carrier && camera->previous_carrier == camera->latest_carrier;
	if (camera->carried)
	{
		made.i = camera->latest_offset.x - camera->previous_offset.x;
		made.j = camera->latest_offset.y - camera->previous_offset.y;
		made.k = camera->latest_offset.z - camera->previous_offset.z;
	}
	else if (camera->has_previous)
	{
		made.i = camera->latest.position.x - camera->previous.position.x;
		made.j = camera->latest.position.y - camera->previous.position.y;
		made.k = camera->latest.position.z - camera->previous.position.z;
	}
	made_in = camera->carried ? camera->latest_carrier : NONE;
	pair.step_squared = made.i * made.i + made.j * made.j + made.k * made.k;
	made_timed = made;
	if (timed)
	{
		made_timed.i /= kept_apart;
		made_timed.j /= kept_apart;
		made_timed.k /= kept_apart;
	}
	/* the step against the one the pair before made, per tick and in the
	same frame: a flight going on is no cut however fast (motion_verdict.h).
	And whether the pair before was the start of a shot that the record
	knew of, so that this step is the shot's first */
	/* (per tick of the frame's ticks, here, for every pair. The verdict holds
	a pair across a change of posing to one tick's limits whatever its ticks,
	and goes on from no step there, so it reads none of this for that pair;
	the pair after it gets the step as it was made) */
	made.i *= per_tick;
	made.j *= per_tick;
	made.k *= per_tick;
	pair.has_step_before = camera->has_previous && camera->step_known && camera->step_carrier == made_in;
	change.i = made.i - camera->step_made.i;
	change.j = made.j - camera->step_made.j;
	change.k = made.k - camera->step_made.k;
	pair.step_before_squared = pair.has_step_before ? camera->step_made.i * camera->step_made.i +
		camera->step_made.j * camera->step_made.j + camera->step_made.k * camera->step_made.k : 0.0f;
	pair.step_change_squared = pair.has_step_before ? change.i * change.i + change.j * change.j + change.k * change.k : 0.0f;
	/* ... and the same by the time between the keeping frames */
	pair.has_timed_steps = pair.has_step_before && timed && camera->step_timed_known;
	change.i = made_timed.i - camera->step_made_timed.i;
	change.j = made_timed.j - camera->step_made_timed.j;
	change.k = made_timed.k - camera->step_made_timed.k;
	pair.timed_step_squared = made_timed.i * made_timed.i + made_timed.j * made_timed.j + made_timed.k * made_timed.k;
	pair.timed_step_before_squared = pair.has_timed_steps ? camera->step_made_timed.i * camera->step_made_timed.i +
		camera->step_made_timed.j * camera->step_made_timed.j + camera->step_made_timed.k * camera->step_made_timed.k : 0.0f;
	pair.timed_step_change_squared = pair.has_timed_steps ? change.i * change.i + change.j * change.j + change.k * change.k : 0.0f;
	pair.new_shot = camera->has_previous && motion_camera_draw_is_noted_cut(draw_before);
	if (camera_step_alone())
	{
		pair.has_step_before = 0;
		pair.new_shot = 0;
	}
	pair.turn_cosine = forward.i * camera->latest.forward.i +
		forward.j * camera->latest.forward.j +
		forward.k * camera->latest.forward.k;
	camera->step = motion_camera_pair(&pair);
	/* this pair's step, for the next: none from a pair that was no motion
	of one camera (nothing kept, an event, the carrier's jump) */
	camera->step_known = camera->has_previous && motion_camera_draw_made_step(camera->step.draw);
	camera->step_made = made;
	camera->step_carrier = made_in;
	camera->step_made_timed = made_timed;
	camera->step_timed_known = camera->step_known && timed;
	if (camera == &interpolated_cameras[0] && halo_frame_trace_enabled())
	{
		platform_log("frame trace camera: tick %ld ticks %ld step %.3f yaw %.2f (as kept %.2f) to %.2f %s share %.2f "
			"carrier %08lx %s event %s kept %.2f flight %s",
			interpolation_tick, ticks, sqrt((double)pair.step_squared),
			trace_yaw(&forward), trace_yaw(&camera->previous.forward), trace_yaw(&camera->latest.forward),
			motion_camera_draw_name(camera->step.draw), (double)camera->step.previous_share,
			(unsigned long)camera->latest_carrier,
			camera->carried ? "carried" : camera->latest_carrier != NONE ? "new" : "world",
			motion_camera_event_name(event), (double)kept_apart, motion_camera_flight_name(camera->step.flight));
	}
}

/* whether the frames between the kept pair are drawn as a blend of the two
(else as the observer stands: a cut, or nothing to blend from) */
static boolean camera_blends(struct interpolated_camera const *camera)
{
	return camera->step.draw == _motion_camera_draw_blend;
}

/* the camera as it stood one tick before its latest, when the frame that
kept the latest ran more than one tick. The observer moves once a frame, so
the camera kept before is ticks ticks back: blended over one tick's time it
would cover ticks ticks of motion while every object covers one, and what the
camera rides (a vehicle's seat) is drawn ahead of it for that frame, then
back. Taken as the share the pair's verdict gives ((ticks - 1) / ticks) of
the way from the earlier camera to the latest; a cut between them stays a
cut */
static void camera_previous_one_tick_back(struct interpolated_camera *camera)
{
	real share = camera->step.previous_share;
	real_vector3d forward, up;

	/* (a cut's share is none) */
	if (share <= 0.0f)
		return;
	forward = camera->previous.forward;
	up = camera->previous.up;
	/* the earlier turned to the latest's head yaw first, so the share turns
	only what the camera did */
	camera_facing_at(camera->previous_facing_posed, camera->previous_head_yaw, camera->latest_head_yaw, &forward, &up);
	point_lerp(&camera->previous.position, &camera->latest.position, share, &camera->previous.position);
	/* (and its place from its carrier, which is what a carried pair draws) */
	point_lerp(&camera->previous_offset, &camera->latest_offset, share, &camera->previous_offset);
	vector_nlerp(&forward, &camera->latest.forward, share, &camera->previous.forward);
	vector_nlerp(&up, &camera->latest.up, share, &camera->previous.up);
	camera->previous.field_of_view = lerp(camera->previous.field_of_view, camera->latest.field_of_view, share);
	camera->previous_head_yaw = camera->latest_head_yaw;
}

static struct observer_result const *render_interpolation_blended_camera(
	short local_player_index,
	struct observer_result const *observer)
{
	struct interpolated_camera *camera;
	real t = interpolation_fraction;
	real_vector3d previous_forward, previous_up, latest_forward, latest_up;
	struct interpolated_object *carrier;
	real_point3d root_latest, root_drawn;
	real taken;

	if (!interpolation_rendering || !observer)
	{
		/* the observer as posed this frame: all the look took, or (not
		posed from the facing) nothing to take out */
		camera_noted(halo_stereo_head_yaw_taken(), "live", camera_facing_posed(local_player_index));
		return observer;
	}
	camera = &interpolated_cameras[local_player_index];
	/* the observer as it stood after each tick (the first frame drawn
	after the tick) */
	if (!camera->valid || camera->tick != interpolation_tick)
	{
		long ticks = camera->valid ? interpolation_tick - camera->tick : 0;
		struct interpolated_object *kept_on =
			object_record_at(camera_carrier(local_player_index).object_index, interpolation_tick);

		camera->has_previous = camera->valid;
		camera->previous = camera->latest;
		camera->latest = *observer;
		/* what it rides, and where it is from that as the tick left both */
		camera->previous_carrier = camera->latest_carrier;
		camera->previous_offset = camera->latest_offset;
		camera->latest_carrier = kept_on ? kept_on->object_index : NONE;
		camera->latest_offset = observer->position;
		if (kept_on)
		{
			real_point3d root;

			camera_carrier_roots(kept_on, &root, NULL);
			camera->latest_offset.x -= root.x;
			camera->latest_offset.y -= root.y;
			camera->latest_offset.z -= root.z;
		}
		camera->previous_head_yaw = camera->latest_head_yaw;
		camera->latest_head_yaw = halo_stereo_head_yaw_taken();
		camera->previous_facing_posed = camera->latest_facing_posed;
		camera->latest_facing_posed = camera_facing_posed(local_player_index);
		camera->tick = interpolation_tick;
		camera->valid = TRUE;
		camera->previous_fraction = camera->latest_fraction;
		camera->latest_fraction = interpolation_tick_fraction;
		/* judged once for the tick's frames, then one tick apart, as every
		object's (render_interpolation_tick) */
		camera_judge(camera, ticks);
		camera_previous_one_tick_back(camera);
	}
	/* HEAD mode: each camera posed from the facing turned about the world's
	up by the head yaw the look has taken since it was kept, so it holds the
	head yaw as of now: the head's turn is neither blended a tick late nor
	taken for a cut, and stereo.c adds only what the look hasn't taken yet
	(halo_stereo_head_orient). With both posed this is the later one's turn
	passed through the blend (a rotation about one axis does). A glide or
	another camera, never turned by the facing, stays as it is, so a blend
	between one and a posed camera moves from the head as it is now to that
	camera's own pose without a step at either end. Elsewhere every camera
	holds none and nothing turns */
	taken = halo_stereo_head_yaw_taken();
	previous_forward = camera->previous.forward;
	previous_up = camera->previous.up;
	latest_forward = camera->latest.forward;
	latest_up = camera->latest.up;
	camera_facing_at(camera->previous_facing_posed, camera->previous_head_yaw, taken, &previous_forward, &previous_up);
	camera_facing_at(camera->latest_facing_posed, camera->latest_head_yaw, taken, &latest_forward, &latest_up);
	carrier = object_record_at(camera->latest_carrier, interpolation_tick);
	if (carrier)
		camera_carrier_roots(carrier, &root_latest, &root_drawn);
	if (!camera_blends(camera))
	{
		/* a cut, or nothing to blend from: the observer as it stands, which
		is where the latest tick has it. On a carrier it stands where it does
		from the carrier, and the carrier is drawn where this frame draws it:
		at the latest tick when it jumped (the observer as it is, to the bit),
		between the ticks when the cut was the camera's own */
		struct observer_result const *drawn = observer;

		if (carrier && memcmp(&root_drawn, &root_latest, sizeof(root_drawn)))
		{
			camera->blended = *observer;
			camera->blended.position.x += root_drawn.x - root_latest.x;
			camera->blended.position.y += root_drawn.y - root_latest.y;
			camera->blended.position.z += root_drawn.z - root_latest.z;
			drawn = &camera->blended;
		}
		if (local_player_index == 0 && halo_frame_trace_enabled())
			trace_camera(camera, drawn, motion_camera_draw_name(camera->step.draw));
		/* ("cut", or with nothing kept before, why not) */
		camera_noted(halo_stereo_head_yaw_taken(),
			motion_camera_draw_is_cut(camera->step.draw) ? "cut" : motion_camera_draw_name(camera->step.draw),
			camera_facing_posed(local_player_index));
		return drawn;
	}

	camera->blended = camera->latest;
	if (camera->carried && carrier)
	{
		/* on its carrier: its place from the carrier's root between the two
		kept, from the root as this frame draws it (the carrier's own blend,
		its jump, its glide on a correction) */
		real_point3d from;

		point_lerp(&camera->previous_offset, &camera->latest_offset, t, &from);
		camera->blended.position.x = root_drawn.x + from.x;
		camera->blended.position.y = root_drawn.y + from.y;
		camera->blended.position.z = root_drawn.z + from.z;
	}
	else
	{
		point_lerp(&camera->previous.position, &camera->latest.position, t, &camera->blended.position);
	}
	vector_nlerp(&previous_forward, &latest_forward, t, &camera->blended.forward);
	vector_nlerp(&previous_up, &latest_up, t, &camera->blended.up);
	{
		/* keep up perpendicular to forward */
		real_vector3d *forward = &camera->blended.forward;
		real_vector3d *up = &camera->blended.up;
		real along = up->i * forward->i + up->j * forward->j + up->k * forward->k;
		real length;

		up->i -= forward->i * along;
		up->j -= forward->j * along;
		up->k -= forward->k * along;
		length = vector_length(up);
		if (length > 1e-6f)
		{
			up->i /= length;
			up->j /= length;
			up->k /= length;
		}
		else
		{
			*up = latest_up;
		}
	}
	camera->blended.field_of_view = lerp(camera->previous.field_of_view, camera->latest.field_of_view, t);
	/* the head yaw as of now, whatever it blends */
	camera_noted(taken, camera->previous_facing_posed && camera->latest_facing_posed ? "blended" :
		camera->previous_facing_posed || camera->latest_facing_posed ? "edge" : "unposed",
		camera->previous_facing_posed && camera->latest_facing_posed);
	if (local_player_index == 0 && halo_frame_trace_enabled())
		trace_camera(camera, &camera->blended, "blended");
	return &camera->blended;
}

/* ---------- first-person weapon */

/* The first-person weapon and hands are posed in world space from the drawn
camera each frame, from animation state that changes once a tick: blend the
pose relative to the camera. */
void render_interpolation_first_person(
	short local_player_index,
	real_matrix4x3 *node_matrices,
	short node_count,
	struct render_camera const *camera)
{
	struct interpolated_first_person *first_person;
	real_matrix4x3 camera_matrix;
	real_matrix4x3 inverse_camera;
	struct interpolation_rotation previous_rotations[MAXIMUM_INTERPOLATED_NODES];
	struct interpolation_rotation latest_rotations[MAXIMUM_INTERPOLATED_NODES];
	short node_index;

	if (!interpolation_rendering ||
		local_player_index < 0 || local_player_index >= MAXIMUM_LOCAL_PLAYERS ||
		node_count <= 0 || node_count > MAXIMUM_INTERPOLATED_NODES)
	{
		return;
	}
	first_person = &interpolated_first_person[local_player_index];
	matrix4x3_from_point_and_vectors(&camera_matrix, &camera->position, &camera->forward, &camera->up);
	matrix4x3_inverse(&camera_matrix, &inverse_camera);
	if (first_person->tick != interpolation_tick)
	{
		/* the pose drawn last, if that was at the end of the tick just
		before: not one left from before the view was last away from first
		person (zoomed, in a vehicle, dead, in a cinematic), seconds old */
		first_person->has_previous = first_person->tick == interpolation_tick - 1 &&
			first_person->node_count == node_count;
		memcpy(first_person->previous, first_person->latest, sizeof(first_person->previous));
		first_person->tick = interpolation_tick;
	}
	for (node_index = 0; node_index < node_count; node_index++)
		matrix4x3_multiply(&inverse_camera, &node_matrices[node_index], &first_person->latest[node_index]);
	first_person->node_count = node_count;
	if (!first_person->has_previous)
		return;
	/* a node that jumped further in the camera's frame than a tick allows:
	the last pose was another weapon's skeleton (of as many nodes), not this
	one moving (so written that a position not a number snaps) */
	for (node_index = 0; node_index < node_count; node_index++)
	{
		real_matrix4x3 const *previous = &first_person->previous[node_index];
		real_matrix4x3 const *latest = &first_person->latest[node_index];

		if (!(distance_squared(&previous->position, &latest->position) <=
			FIRST_PERSON_SNAP_DISTANCE * FIRST_PERSON_SNAP_DISTANCE))
		{
			return;
		}
		rotation_from_matrix(previous, &previous_rotations[node_index]);
		rotation_from_matrix(latest, &latest_rotations[node_index]);
	}
	for (node_index = 0; node_index < node_count; node_index++)
	{
		real_matrix4x3 blended;

		matrix_blend_rotations(
			&first_person->previous[node_index],
			&first_person->latest[node_index],
			&previous_rotations[node_index],
			&latest_rotations[node_index],
			interpolation_fraction,
			&blended);
		matrix4x3_multiply(&camera_matrix, &blended, &node_matrices[node_index]);
	}
}

/* ---------- time */

/* game time for animated shaders, continuous between ticks: the time of
the frame drawn (a tick behind the simulation, like the objects) */
real render_interpolation_game_time_sec(long ticks)
{
	real time;

	if (!interpolation_rendering)
		return (real)ticks * (1.0f / TICKS_PER_SECOND);
	time = ((real)ticks - 1.0f + interpolation_fraction) * (1.0f / TICKS_PER_SECOND);
	return time > 0.0f ? time : 0.0f;
}

/* the game tick the frame being drawn shows, -1 outside a game: debug.screenshot_clock = "ticks" names shots by it
(port/linux/src/screenshot_schedule.h) */
long render_interpolation_shown_tick(void)
{
	return game_time_initialized() && game_in_progress() && !main_port_main_menu_loaded() ? game_time_get() : -1;
}
