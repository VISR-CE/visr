"""An object whose pose changes between two ticks keeps its root's motion in the frames drawn between them.

Bug class: split verdicts. Things seen together (a ship and its camera, a vehicle and its rider, a pose and its root)
each decided "did it jump?" alone, and a verdict about one aspect threw away another: a node that moved far in the
root's frame made the whole object draw at the latest tick, root motion included, so the object stepped thirty times a
second against whatever beside it was blended (the lifepod of a30's opening, whose air brake panels fall away at up to 2.6 units a tick, against its camera and
its pilot).

The harness compiles the object section of `render_interpolation.c` with `motion_verdict.h` and plays ticks into it:
a steady ship with a fast-turning part and a rider, then the cases a changed pose is the only sign of (an actor put
somewhere else, a seat entered, a first tick, a sharp turn), which must still draw whole at the latest tick. It checks
what the frames of each tick draw, not the verdict alone.
"""
from pathlib import Path
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/linux/game"

PREAMBLE = r"""
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef float real;
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_OBJECTS_PER_MAP 8
#define MAXIMUM_LOCAL_PLAYERS 4
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xffff)
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
struct observer_result { real_point3d position; real_vector3d forward, up; real field_of_view; };
static real_vector3d const zero_vector = { 0.0f, 0.0f, 0.0f };
static real_vector3d const *const global_zero_vector3d = &zero_vector;
static real_vector3d axis(real_matrix4x3 const *m, int n) { return n == 0 ? m->forward : n == 1 ? m->left : m->up; }
/* fakes: the game's matrix arithmetic (source/math/matrix_math.c), scale included */
static real_point3d *matrix4x3_inverse_transform_point(real_matrix4x3 const *m, real_point3d const *p, real_point3d *result)
{
	real d[3] = { p->x - m->position.x, p->y - m->position.y, p->z - m->position.z }, out[3];
	int n;

	for (n = 0; n < 3; n++)
	{
		real_vector3d a = axis(m, n);
		out[n] = m->scale != 0.0f ? (d[0] * a.i + d[1] * a.j + d[2] * a.k) / m->scale : 0.0f;
	}
	result->x = out[0]; result->y = out[1]; result->z = out[2];
	return result;
}
static void matrix4x3_multiply(real_matrix4x3 const *a, real_matrix4x3 const *b, real_matrix4x3 *result)
{
	real_matrix4x3 out;
	real_vector3d const *from[3] = { &b->forward, &b->left, &b->up };
	real_vector3d *to[3] = { &out.forward, &out.left, &out.up };
	int n;

	out.scale = a->scale * b->scale;
	for (n = 0; n < 3; n++)
	{
		to[n]->i = a->forward.i * from[n]->i + a->left.i * from[n]->j + a->up.i * from[n]->k;
		to[n]->j = a->forward.j * from[n]->i + a->left.j * from[n]->j + a->up.j * from[n]->k;
		to[n]->k = a->forward.k * from[n]->i + a->left.k * from[n]->j + a->up.k * from[n]->k;
	}
	out.position.x = a->position.x + a->scale * (a->forward.i * b->position.x + a->left.i * b->position.y + a->up.i * b->position.z);
	out.position.y = a->position.y + a->scale * (a->forward.j * b->position.x + a->left.j * b->position.y + a->up.j * b->position.z);
	out.position.z = a->position.z + a->scale * (a->forward.k * b->position.x + a->left.k * b->position.y + a->up.k * b->position.z);
	*result = out;
}
static void matrix4x3_inverse(real_matrix4x3 const *m, real_matrix4x3 *result)
{
	real_matrix4x3 out;
	real_point3d origin = { 0.0f, 0.0f, 0.0f };

	if (m->scale == 0.0f)
	{
		memset(result, 0, sizeof(*result)); /* (as the game's: nothing to turn back) */
		return;
	}
	out.scale = 1.0f / m->scale;
	out.forward.i = m->forward.i; out.forward.j = m->left.i; out.forward.k = m->up.i;
	out.left.i = m->forward.j; out.left.j = m->left.j; out.left.k = m->up.j;
	out.up.i = m->forward.k; out.up.j = m->left.k; out.up.k = m->up.k;
	matrix4x3_inverse_transform_point(m, &origin, &out.position);
	*result = out;
}
static int whole_snap_setting, camera_step_alone_setting;
static unsigned long config_revision;
unsigned long config_changes(void) { return config_revision; }  /* fake: the probe switches the setting */
int config_boolean(const char *name)  /* fake: the probe switches the settings */
{
	return (!strcmp(name, "debug.pose_snap_whole") && whole_snap_setting) ||
		(!strcmp(name, "debug.camera_step_alone") && camera_step_alone_setting);
}
int halo_frame_trace_enabled(void) { return 0; }
void platform_log(const char *format, ...);
struct object_datum
{
	long definition_index;
	struct { long parent_object_index, first_child_object_index, next_object_index; real_vector3d translational_velocity; } object;
};
/* the game's objects as the corrections walk them: nothing rides anything until world_attach says so */
#define WORLD_OBJECTS 16
static struct object_datum world_objects[WORLD_OBJECTS];
static void world_detach_all(void)
{
	int index;

	for (index = 0; index < WORLD_OBJECTS; index++)
	{
		world_objects[index].object.parent_object_index = NONE;
		world_objects[index].object.first_child_object_index = NONE;
		world_objects[index].object.next_object_index = NONE;
	}
}
static void world_attach(long child, long parent)
{
	world_objects[child].object.parent_object_index = parent;
	world_objects[child].object.next_object_index = world_objects[parent].object.first_child_object_index;
	world_objects[parent].object.first_child_object_index = child;
}
static struct object_datum *object_get(long object_index)
{
	return &world_objects[object_index];
}
static short object_get_type(long object_index) { (void)object_index; return 0; }
static const char *tag_get_name(long index) { (void)index; return ""; }
#include "motion_verdict.h"
"""

DRIVER = r"""
real render_interpolation_fraction(void) { return interpolation_rendering ? interpolation_fraction : 1.0f; }  /* fake: the frames section's own, which the probe leaves out */
#define SHIP 1
#define RIDER 2
#define NODES 3
#define FRAMES 4
static int failures;
static long previous_tick;

static void check(int ok, const char *test, const char *what, double value)
{
	if (!ok)
	{
		printf("FAIL %s: %s (%g)\n", test, what, value);
		failures++;
	}
}

static real_matrix4x3 placed(real x, real y, real z, real yaw)
{
	real_matrix4x3 m;

	m.scale = 1.0f;
	m.forward.i = cosf(yaw); m.forward.j = sinf(yaw); m.forward.k = 0.0f;
	m.left.i = -sinf(yaw); m.left.j = cosf(yaw); m.left.k = 0.0f;
	m.up.i = 0.0f; m.up.j = 0.0f; m.up.k = 1.0f;
	m.position.x = x; m.position.y = y; m.position.z = z;
	return m;
}

/* the ship's root as the ticks leave it: its scale, and whether its basis is one no rotation has (a stretched axis) */
static real ship_scale = 1.0f;
static int ship_stretched;

static real_matrix4x3 ship_root(real x, real y, real z, real yaw)
{
	real_matrix4x3 m = placed(x, y, z, yaw);

	m.scale = ship_scale;
	if (ship_stretched)
	{
		m.forward.i *= 1.5f; m.forward.j *= 1.5f;
	}
	return m;
}

static void begin(void)
{
	long index;

	if (world_objects[0].object.parent_object_index != NONE)
		world_detach_all();
	if (!interpolated_objects)
		interpolated_objects = calloc(MAXIMUM_INTERPOLATED_OBJECTS, sizeof(*interpolated_objects));
	for (index = 0; index < MAXIMUM_INTERPOLATED_OBJECTS; index++)
		interpolated_objects[index].object_index = NONE;
	whole_snap_setting = 0;
	config_revision++;
}

static void tick_begin(void) { previous_tick = interpolation_tick++; }

/* the ship as a tick leaves it: its root, a part ARM from the root turned to PART, and a still part */
static void ship_tick(real_matrix4x3 root, real arm, real part, long parent)
{
	real_matrix4x3 nodes[NODES], local;

	nodes[0] = root;
	local = placed(arm * cosf(part), arm * sinf(part), 0.2f, part);
	matrix4x3_multiply(&root, &local, &nodes[1]);
	local = placed(0.3f, 0.0f, 0.1f, 0.0f);
	matrix4x3_multiply(&root, &local, &nodes[2]);
	object_snapshot(&interpolated_objects[SHIP], SHIP, parent, nodes, NODES, previous_tick, NULL, NONE, NULL);
}

static void rider_tick(real_matrix4x3 ship_root)
{
	real_matrix4x3 local = placed(0.5f, 0.2f, 0.3f, 0.0f), node;

	matrix4x3_multiply(&ship_root, &local, &node);
	object_snapshot(&interpolated_objects[RIDER], RIDER, SHIP, &node, 1, previous_tick, NULL, NONE, NULL);
}

static real_matrix4x3 *drawn(long object, real fraction)
{
	interpolation_rendering = TRUE;
	interpolation_frame++;
	interpolation_fraction = fraction;
	return render_interpolation_object_node_matrices(object);
}

static double distance(real_point3d const *a, real_point3d const *b)
{
	return sqrt(distance_squared(a, b));
}

/* A ship flying steadily at SPEED a tick with a part that turns TURN a tick, and its rider, over TICKS ticks.
Returns the furthest the rider is drawn from its seat (the pair split between two ticks), and through *uneven how much
the ship's drawn step across a tick's end differs at most from its step within a tick (a sawtooth). *held: whether
every frame drew the latest pose on the root (the part where the latest tick has it, in the root's frame) */
static double fly(real speed, real turn, int ticks, int whole, double *uneven, int *held, int *drawn_between)
{
	double split = 0.0;
	real_point3d last = { 0.0f, 0.0f, 0.0f };
	int tick, frame, have_last = 0;

	begin();
	whole_snap_setting = whole;
	config_revision++;
	*uneven = 0.0;
	*held = 1;
	*drawn_between = 1;
	for (tick = 0; tick < ticks; tick++)
	{
		real_matrix4x3 root = ship_root(speed * (real)tick, 0.3f * speed * (real)tick, 5.0f, 0.02f * (real)tick);

		tick_begin();
		ship_tick(root, 1.5f, turn * (real)tick, NONE);
		rider_tick(root);
		if (tick < 3)
			continue; /* (the first ticks have no step before them) */
		for (frame = 0; frame < FRAMES; frame++)
		{
			real fraction = (real)frame / (real)FRAMES;
			real_matrix4x3 *ship = drawn(SHIP, fraction), *rider = drawn(RIDER, fraction);
			real_point3d seat, part, part_latest;
			real_matrix4x3 const *latest = interpolated_objects[SHIP].nodes +
				interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;
			double step;

			if (!ship || !rider)
			{
				check(0, "fly", "an object was not drawn", tick);
				return 1e9;
			}
			/* the rider in the ship's drawn frame against its seat */
			matrix4x3_inverse_transform_point(&ship[0], &rider[0].position, &seat);
			{
				real_point3d at = { 0.5f, 0.2f, 0.3f };
				double d = distance(&seat, &at);

				if (d > split)
					split = d;
			}
			matrix4x3_inverse_transform_point(&ship[0], &ship[1].position, &part);
			matrix4x3_inverse_transform_point(&latest[0], &latest[1].position, &part_latest);
			if (distance(&part, &part_latest) > 1e-3)
				*held = 0;
			if (frame > 0 && distance(&ship[0].position, &latest[0].position) < 1e-6 && speed > 0.01f)
				*drawn_between = 0;
			if (have_last)
			{
				double expected = sqrt(speed * speed * 1.09) / FRAMES;

				step = distance(&ship[0].position, &last);
				if (fabs(step - expected) > *uneven)
					*uneven = fabs(step - expected);
			}
			last = ship[0].position;
			have_last = 1;
		}
	}
	return split;
}

/* the ship drawn over the tick after two steady ones at SPEED, when that tick moved it by JUMP more, changed its
parent to PARENT, turned it by YAW, or gave its part a new place (POSE): 1 if every frame drew it whole at the latest
tick */
static int latest_whole(real speed, real jump, long parent, real yaw, int pose, int ticks_before)
{
	int tick, frame, whole = 1;

	begin();
	for (tick = 0; tick <= ticks_before; tick++)
	{
		int last = tick == ticks_before;
		real_matrix4x3 root = ship_root(speed * (real)tick + (last ? jump : 0.0f), 0.0f, 5.0f, last ? yaw : 0.0f);

		tick_begin();
		ship_tick(root, 1.5f, last && pose ? 2.0f : 0.0f, last ? parent : NONE);
	}
	for (frame = 0; frame < FRAMES; frame++)
	{
		real_matrix4x3 *ship = drawn(SHIP, (real)frame / (real)FRAMES);
		real_matrix4x3 const *latest = interpolated_objects[SHIP].nodes +
			interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;
		int node;

		if (!ship)
			return ticks_before == 0; /* a first tick is not drawn between at all */
		for (node = 0; node < NODES; node++)
			if (distance(&ship[node].position, &latest[node].position) > 1e-5)
				whole = 0;
	}
	return whole;
}

/* a root that does not move at all, under a pose that changes every tick: 1 if every frame's nodes are the latest
tick's to the bit */
static int still_root_exact(void)
{
	int tick, frame, exact = 1;

	begin();
	for (tick = 0; tick < 8; tick++)
	{
		tick_begin();
		ship_tick(ship_root(3.0f, 4.0f, 5.0f, 0.7f), 1.5f, 2.1f * (real)tick, NONE);
		if (tick < 3)
			continue;
		check(interpolated_objects[SHIP].has_previous, "still root", "not drawn between", tick);
		for (frame = 0; frame < FRAMES; frame++)
		{
			real_matrix4x3 *ship = drawn(SHIP, (real)frame / (real)FRAMES);
			real_matrix4x3 const *latest = interpolated_objects[SHIP].nodes +
				interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;

			/* (the root and the part whose pose changed to the bit; the still part blended in place) */
			if (!ship || memcmp(ship, latest, 2 * sizeof(real_matrix4x3)) ||
				distance(&ship[2].position, &latest[2].position) > 1e-5)
			{
				exact = 0;
			}
		}
		check(interpolated_objects[SHIP].verdict.pose == _motion_verdict_pose_changed, "still root", "the pose did not change", tick);
	}
	return exact;
}

/* the netcode moves the ship by OFFSET between two frames of one tick (render_interpolation_correct_object): both
snapshots move alike, so the tick's verdict and the pose's place on the root stay as they were */
static void corrected_mid_tick(void)
{
	real_vector3d offset = { 0.3f, -0.2f, 0.1f };
	int tick, frame;

	begin();
	for (tick = 0; tick < 6; tick++)
	{
		tick_begin();
		ship_tick(ship_root(0.82f * (real)tick, 0.0f, 5.0f, 0.0f), 1.5f, 2.1f * (real)tick, NONE);
	}
	for (frame = 0; frame < FRAMES; frame++)
	{
		real_matrix4x3 *ship;
		real_matrix4x3 const *latest = interpolated_objects[SHIP].nodes +
			interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;
		real_point3d part, part_latest;

		if (frame == 2)
			render_interpolation_correct_object(SHIP, &offset);
		ship = drawn(SHIP, (real)frame / (real)FRAMES);
		check(ship != NULL, "correction mid-tick", "not drawn", frame);
		if (!ship)
			return;
		check(interpolated_objects[SHIP].verdict.draw == _motion_verdict_draw_pose_on_blended_root, "correction mid-tick",
			"the tick's verdict changed at frame", frame);
		matrix4x3_inverse_transform_point(&ship[0], &ship[1].position, &part);
		matrix4x3_inverse_transform_point(&latest[0], &latest[1].position, &part_latest);
		check(distance(&part, &part_latest) < 1e-3, "correction mid-tick", "the part left its place on the root at frame", frame);
		/* the root between the two ticks, the correction drawn on top: never at the latest tick's place before the tick ends */
		check(frame == 0 || distance(&ship[0].position, &latest[0].position) > 0.1, "correction mid-tick",
			"the root is drawn at the latest tick at frame", frame);
	}
}

/* a tick the object was not snapshotted on (it was not in the game's list) leaves no step to compare the next with */
static void missed_tick(void)
{
	int tick;

	begin();
	for (tick = 0; tick < 8; tick++)
	{
		tick_begin();
		if (tick == 5)
			continue;
		ship_tick(ship_root(0.82f * (real)tick, 0.0f, 5.0f, 0.0f), 1.5f, 2.1f * (real)tick, NONE);
		if (tick == 6)
			check(drawn(SHIP, 0.5f) == NULL, "missed tick", "drawn between ticks that are not one apart", tick);
		if (tick == 7)
		{
			real_matrix4x3 *ship = drawn(SHIP, 0.5f);
			real_matrix4x3 const *latest = interpolated_objects[SHIP].nodes +
				interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;

			check(ship && interpolated_objects[SHIP].verdict.reason == _motion_verdict_reason_no_step_before, "missed tick",
				"a step from before the gap was compared with", interpolated_objects[SHIP].verdict.reason);
			check(ship && !memcmp(ship, latest, NODES * sizeof(real_matrix4x3)), "missed tick", "not drawn whole at the latest tick", 0);
		}
	}
}

/* ---------- the record: jumps from what the game says and from broken steps, carriers, and poses node by node */

#define CRATE 3
#define CARRIER 4
#define PASSENGER 5
#define HELD 6 /* what the passenger holds */
static int jumps_by_reason[NUMBER_OF_MOTION_VERDICT_REASONS];
static int reason_then; /* the reason on the tick a scene is about */
static real_vector3d const *object_velocity; /* what the game says the scene's object moves a tick (NULL: nothing said) */

/* one object's tick: NODES matrices (world), riding PARENT at CARRIER_NODE, its node 1 (NULL for none) */
static short carrier_node_index = 1; /* the carrier's node the next object_tick's object rides */

static void object_tick(long object, real_matrix4x3 const *nodes, short count, long parent, real_matrix4x3 const *carrier_node)
{
	object_snapshot(&interpolated_objects[object], object, parent, nodes, count, previous_tick, carrier_node, carrier_node_index, object_velocity);
}

/* how the object is drawn halfway through the tick: 0 blended, 1 whole at the latest tick, 2 changed nodes carried,
3 whole at the latest tick's place on its carrier; -1 not drawn between at all. Counts the jump's reason */
static int drawn_how(long object)
{
	real_matrix4x3 *nodes = drawn(object, 0.5f);
	struct interpolated_object const *record = &interpolated_objects[object];

	if (!nodes)
		return -1;
	if (record->verdict.motion == _motion_verdict_jump)
		jumps_by_reason[record->verdict.reason]++;
	return record->verdict.draw == _motion_verdict_draw_blend ? 0 :
		record->verdict.draw == _motion_verdict_draw_latest ? 1 :
		record->verdict.draw == _motion_verdict_draw_latest_on_carrier ? 3 : 2;
}

static real crate_scale = 1.0f; /* the scale of the crate's root below (a model drawn at half size has 0.5) */

/* A crate that moves SPEED a tick along a circle, turning TURN a tick (0: a line), for seven ticks; on tick 5 it is put
OFFSET further on, with the game saying so (NOTE) or not, and on tick 6 it goes on from there. *after: whether tick 6
is drawn wrongly: it is motion again, unless the crate goes faster than anything sets out from rest, when it is one
tick more at the latest tick (its step has nothing before it to be told from a placing by); tick 7 is motion at any
speed. Returns how tick 5 is drawn */
static int crate_moved(real speed, real turn, real offset, int note, int *after)
{
	real x = 0.0f, y = 0.0f, heading = 0.0f;
	int tick, how = -2;

	begin();
	for (tick = 0; tick < 8; tick++)
	{
		real_matrix4x3 node;

		tick_begin();
		heading += turn;
		x += speed * cosf(heading) + (tick == 5 ? offset : 0.0f);
		y += speed * sinf(heading);
		node = placed(x, y, 2.0f, heading);
		node.scale = crate_scale;
		if (tick == 5 && note)
			motion_verdict_note(CRATE, note);
		object_tick(CRATE, &node, 1, NONE, NULL);
		if (tick == 4)
		{
			check(drawn_how(CRATE) == 0, "crate", "steady motion is not blended at speed", speed);
			check(render_interpolation_object_shape_fraction(CRATE) == 0.5f, "shape", "a chain on a steady object is not drawn between its shapes at speed", speed);
		}
		if (tick == 5)
		{
			how = drawn_how(CRATE);
			/* what hangs on it is drawn by the same verdict: never a chain blended across a jump */
			check((render_interpolation_object_shape_fraction(CRATE) == 1.0f) == (how != 0), "shape", "a chain is drawn by another verdict than its object at speed", speed);
		}
		if (tick == 6 && after)
			*after = how != 0 ? drawn_how(CRATE) != (speed > MOTION_VERDICT_FIRST_STEP) : drawn_how(CRATE);
		if (tick == 7)
			check(isnan(offset) || drawn_how(CRATE) == 0, "crate", "motion two ticks after a move is not blended at speed", speed);
	}
	return how;
}

/* A ship already in flight: it moves SPEED a tick along a line, steady from the first tick; on tick 5 it is put OFFSET
further on, with the game saying so (NOTE) or not. Returns how tick 5 is drawn (tick 4 is checked steady); *reason_then
is the verdict's reason on tick 5 */
static int reason_then;
static int ship_flew(real speed, real offset, int note)
{
	real x = 0.0f;
	int tick, how = -2;

	begin();
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 node;

		tick_begin();
		x += speed + (tick == 5 ? offset : 0.0f);
		node = placed(x, 0.0f, 2.0f, 0.0f);
		if (tick == 5 && note)
			motion_verdict_note(CRATE, note);
		object_tick(CRATE, &node, 1, NONE, NULL);
		if (tick == 4)
			check((drawn_how(CRATE) == 0) == (speed <= MOTION_CAMERA_FLIGHT_LIMIT), "flight", "a ship in steady flight is blended, or one past the limit is not, at speed", speed);
		if (tick == 5)
		{
			how = drawn_how(CRATE);
			reason_then = interpolated_objects[CRATE].verdict.reason;
		}
	}
	return how;
}

/* A carrier that flies SPEED a tick and turns TURN a tick, with a passenger on its node 1, three units out. On tick 5
the carrier is put CARRIER_OFFSET further on and the passenger moves SEAT_OFFSET in the carrier's frame. Returns how
the passenger is drawn on tick 5; *carrier_how: the carrier */
static int ride(real speed, real turn, real carrier_offset, real seat_offset, int *carrier_how)
{
	real x = 0.0f, heading = 0.0f;
	int tick, how = -2;

	begin();
	memset(&self_check, 0, sizeof(self_check));
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider, held;

		tick_begin();
		heading += turn;
		x += speed + (tick == 5 ? carrier_offset : 0.0f);
		nodes[0] = placed(x, 0.0f, 5.0f, heading);
		seat = placed(3.0f, 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(tick >= 5 ? seat_offset : 0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, &rider, 1, CARRIER, &nodes[1]);
		seat = placed(0.1f, 0.0f, 0.2f, 0.0f);
		matrix4x3_multiply(&rider, &seat, &held);
		carrier_node_index = 0;
		object_tick(HELD, &held, 1, PASSENGER, &rider);
		carrier_node_index = 1;
		if (tick == 4)
		{
			check(drawn_how(CARRIER) == 0 && drawn_how(PASSENGER) == 0, "ride", "a steady ride is not blended at turn", turn);
		}
		if (tick == 5)
		{
			real_matrix4x3 const *rider_drawn, *carrier_drawn;
			real_point3d at, latest_at;

			*carrier_how = drawn_how(CARRIER);
			how = drawn_how(PASSENGER);
			reason_then = interpolated_objects[PASSENGER].verdict.reason;
			check((render_interpolation_object_shape_fraction(PASSENGER) == 1.0f) == (how != 0), "shape", "a rider's chain is drawn by another verdict than the rider at turn", turn);
			/* the coupled pair: whatever each did, the rider is drawn on the seat where the latest tick has it on the
			seat, never the latest tick's rider beside a seat drawn between the ticks (the same frame's carrier: read
			where the rider's drawing left it) */
			rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			carrier_drawn = interpolated_objects[CARRIER].nodes + 2 * interpolated_objects[CARRIER].node_capacity;
			matrix4x3_inverse_transform_point(&carrier_drawn[1], &rider_drawn[0].position, &at);
			matrix4x3_inverse_transform_point(&nodes[1], &rider.position, &latest_at);
			if (how != 0)
				check(distance(&at, &latest_at) < 1e-3, "ride", "a rider that jumped is drawn off its seat by", (int)(1000.0 * distance(&at, &latest_at)));
			/* ... and what the rider holds goes with the rider, drawn the rider's way: in the world when the rider is,
			on the rider as this frame draws it when the rider is drawn on its seat */
			check(drawn_how(HELD) == how, "ride", "what a rider holds is drawn another way than the rider", drawn_how(HELD));
			rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			matrix4x3_inverse_transform_point(&rider_drawn[0],
				&(interpolated_objects[HELD].nodes + 2 * interpolated_objects[HELD].node_capacity)[0].position, &at);
			matrix4x3_inverse_transform_point(&rider, &held.position, &latest_at);
			if (how != 0)
				check(distance(&at, &latest_at) < 1e-3, "ride", "what a rider that jumped holds is drawn out of its hand by", (int)(1000.0 * distance(&at, &latest_at)));
		}
		/* the game's own self-check sees the same on every tick's frame (both drawn in the one frame) */
		if (tick >= 1)
		{
			drawn(PASSENGER, 0.5f);
			render_interpolation_object_node_matrices(CARRIER);
			render_interpolation_object_node_matrices(HELD);
			check(objects_self_check() == 2, "self-check", "the pair was not checked on tick", tick);
		}
	}
	/* (blended apart in the world, a rider three units out on a carrier turning 0.8 a tick is a quarter unit off its
	seat between ticks, as it always was: the check's limit is for turns a vehicle makes) */
	check(self_check.split == 0 || turn > 0.5f, "self-check", "a rider drawn off its carrier, at turn", turn);
	objects_self_check_report(0);
	check(self_check.pairs == 0, "self-check", "the report does not start the count again", 0);
	return how;
}

/* A steady ride on a network client: a carrier, its passenger, and what the passenger holds. On tick 4 the netcode
moves something OFFSET (render_interpolation_correct_object). MODE 0: the passenger, which rides: it does not glide by
itself. 1: the carrier, and with it all it carries. 2: the carrier, on the tick the passenger is also put two units
along it, so that it and what it holds are drawn at the latest tick's place on the carrier. 3: the passenger, which the
game's own objects say rides nothing (it left its seat, and the snapshots have yet to see it): the one glide a carrier
does not share. The self-check must call nothing split, and count as corrected only mode 3's */
static void corrected_ride(int mode, real offset)
{
	real_vector3d by = { 0.0f, offset, 0.0f };
	real x = 0.0f;
	int tick;

	begin();
	world_detach_all();
	if (mode != 3)
		world_attach(PASSENGER, CARRIER);
	world_attach(HELD, PASSENGER);
	memset(&self_check, 0, sizeof(self_check));
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider, held;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, 0.0f);
		seat = placed(3.0f, 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(mode == 2 && tick >= 4 ? 2.0f : 0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		seat = placed(0.1f, 0.0f, 0.2f, 0.0f);
		matrix4x3_multiply(&rider, &seat, &held);
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, &rider, 1, CARRIER, &nodes[1]);
		carrier_node_index = 0;
		object_tick(HELD, &held, 1, PASSENGER, &rider);
		carrier_node_index = 1;
		if (tick == 4)
			render_interpolation_correct_object(mode == 0 || mode == 3 ? PASSENGER : CARRIER, &by);
		drawn(HELD, 0.5f);
		render_interpolation_object_node_matrices(PASSENGER);
		render_interpolation_object_node_matrices(CARRIER);
		check(objects_self_check() == 2 || tick == 0, "self-check", "a corrected ride's pairs are not checked, in mode", mode);
		check(self_check.split == 0, "self-check", "a corrected ride is called split, in mode", mode);
		if (tick == 4)
		{
			real_matrix4x3 const *carrier_drawn = interpolated_objects[CARRIER].nodes + 2 * interpolated_objects[CARRIER].node_capacity;
			real_matrix4x3 const *rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			real_point3d at, latest_at;

			check((self_check.corrected != 0) == (mode == 3), "self-check", "pairs counted as corrected, in mode", mode);
			/* (the snapshots moved by what the netcode said, so the seat is read where the pair is drawn) */
			matrix4x3_inverse_transform_point(&carrier_drawn[1], &rider_drawn[0].position, &at);
			matrix4x3_inverse_transform_point(&nodes[1], &rider.position, &latest_at);
			if (mode != 3)
				check(distance(&at, &latest_at) < (mode == 2 ? 1e-3 : 0.01), "corrected ride", "the passenger is drawn off its seat, in mode", mode);
		}
	}
	world_detach_all();
}

/* A carrier flying steadily whose panel (node 1) leaps LEAP out on tick 5, with a passenger on the panel. The panel is
drawn at its latest pose on the root between the ticks, so the passenger is drawn where the latest tick has it on the
panel, never between the ticks beside it. Returns how the passenger is drawn; *carrier_how: the carrier */
static int panel_ride(real leap, int *carrier_how)
{
	real x = 0.0f;
	int tick, how = -2;

	begin();
	memset(&self_check, 0, sizeof(self_check));
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, 0.0f);
		seat = placed(3.0f, tick >= 5 ? leap : 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, &rider, 1, CARRIER, &nodes[1]);
		if (tick == 5)
		{
			real_matrix4x3 const *rider_drawn, *carrier_drawn;
			real_point3d at, latest_at;

			how = drawn_how(PASSENGER);
			*carrier_how = interpolated_objects[CARRIER].verdict.draw == _motion_verdict_draw_pose_on_blended_root ? 2 :
				interpolated_objects[CARRIER].verdict.draw == _motion_verdict_draw_blend ? 0 : 1;
			render_interpolation_object_node_matrices(CARRIER);
			rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			carrier_drawn = interpolated_objects[CARRIER].nodes + 2 * interpolated_objects[CARRIER].node_capacity;
			matrix4x3_inverse_transform_point(&carrier_drawn[1], &rider_drawn[0].position, &at);
			matrix4x3_inverse_transform_point(&nodes[1], &rider.position, &latest_at);
			check(distance(&at, &latest_at) < 1e-3, "panel ride", "a rider on a panel that leaped is drawn off the panel by", (int)(1000.0 * distance(&at, &latest_at)));
			check(objects_self_check() == 1 && self_check.split == 0, "panel ride", "the self-check calls the pair split", (int)self_check.split);
		}
	}
	return how;
}

/* A carrier flying steadily whose part (node 1) leaps on tick 5, the tick its root also turns TURN: a changed pose on a
root the guard will not carry it on, so the carrier is drawn whole at the latest tick though nothing jumped. Its
passenger goes with it. Returns how the passenger is drawn; *carrier_whole: the carrier is drawn whole at the latest
tick and its record says its motion went on */
static int guarded_ride(real turn, int *carrier_whole)
{
	real x = 0.0f;
	int tick, how = -2;

	begin();
	memset(&self_check, 0, sizeof(self_check));
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, tick >= 5 ? turn : 0.0f);
		seat = placed(3.0f, tick >= 5 ? 1.0f : 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, &rider, 1, CARRIER, &nodes[1]);
		if (tick == 5)
		{
			real_matrix4x3 const *rider_drawn, *carrier_drawn;
			real_point3d at, latest_at;

			how = drawn_how(PASSENGER);
			reason_then = interpolated_objects[PASSENGER].verdict.reason;
			*carrier_whole = interpolated_objects[CARRIER].verdict.draw == _motion_verdict_draw_latest &&
				interpolated_objects[CARRIER].motion.motion == _motion_verdict_continuous;
			render_interpolation_object_node_matrices(CARRIER);
			rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			carrier_drawn = interpolated_objects[CARRIER].nodes + 2 * interpolated_objects[CARRIER].node_capacity;
			matrix4x3_inverse_transform_point(&carrier_drawn[1], &rider_drawn[0].position, &at);
			matrix4x3_inverse_transform_point(&nodes[1], &rider.position, &latest_at);
			check(distance(&at, &latest_at) < 1e-3, "guarded ride", "a rider on a carrier drawn whole for its pose is drawn off its seat by", (int)(1000.0 * distance(&at, &latest_at)));
			check(objects_self_check() == 1 && self_check.split == 0, "guarded ride", "the self-check calls the pair split", (int)self_check.split);
		}
	}
	return how;
}

/* A carrier flying steadily with a mirrored root, whose part (node 1) leaps on tick 5: the part cannot be carried on a
root no quaternion holds, so the carrier is drawn whole at the latest tick. Its passenger sits on the root, which took
no other pose, and goes with it all the same. Returns how the passenger is drawn; *carrier_how: the carrier */
static int mirrored_ride(int *carrier_how)
{
	real x = 0.0f;
	int tick, how = -2;

	begin();
	memset(&self_check, 0, sizeof(self_check));
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, 0.0f);
		nodes[0].left.j = -nodes[0].left.j;
		seat = placed(3.0f, tick >= 5 ? 1.0f : 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &rider);
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		carrier_node_index = 0;
		object_tick(PASSENGER, &rider, 1, CARRIER, &nodes[0]);
		carrier_node_index = 1;
		if (tick == 5)
		{
			real_matrix4x3 const *rider_drawn, *carrier_drawn;
			real_point3d at, latest_at;

			how = drawn_how(PASSENGER);
			*carrier_how = interpolated_objects[CARRIER].verdict.draw;
			render_interpolation_object_node_matrices(CARRIER);
			rider_drawn = interpolated_objects[PASSENGER].nodes + 2 * interpolated_objects[PASSENGER].node_capacity;
			carrier_drawn = interpolated_objects[CARRIER].nodes + 2 * interpolated_objects[CARRIER].node_capacity;
			matrix4x3_inverse_transform_point(&carrier_drawn[0], &rider_drawn[0].position, &at);
			matrix4x3_inverse_transform_point(&nodes[0], &rider.position, &latest_at);
			check(distance(&at, &latest_at) < 1e-3, "mirrored ride", "a rider on a carrier whose root cannot carry its pose is drawn off its seat by", (int)(1000.0 * distance(&at, &latest_at)));
			check(distance(&carrier_drawn[1].position, &nodes[1].position) < 1e-3, "mirrored ride", "the part is not drawn where the latest tick has it, off by", (int)(1000.0 * distance(&carrier_drawn[1].position, &nodes[1].position)));
		}
	}
	return how;
}

/* A passenger that has flown steadily by itself is, on tick 5, on a carrier the game made that tick: the carrier has
no tick before and is not drawn between ticks at all, so the passenger is drawn at the latest tick with it. Returns how
the passenger is drawn */
static int new_carrier_ride(void)
{
	real x = 0.0f;
	int tick, how = -2;

	begin();
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, 0.0f);
		seat = placed(3.0f, 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		if (tick >= 5)
			object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, &rider, 1, tick >= 5 ? CARRIER : NONE, tick >= 5 ? &nodes[1] : NULL);
		if (tick == 4)
			check(drawn_how(PASSENGER) == 0, "new carrier", "a passenger flying steadily by itself is not blended", 0);
		if (tick == 5)
		{
			how = drawn_how(PASSENGER);
			reason_then = interpolated_objects[PASSENGER].verdict.reason;
			check(interpolated_objects[PASSENGER].motion.motion == _motion_verdict_continuous, "new carrier", "the passenger's own motion is called a jump, for reason", interpolated_objects[PASSENGER].motion.reason);
		}
	}
	return how;
}

/* A crate at SCALE flying steadily, whose part (node 1) is put LEAP of the world's units further out on tick 5.
Returns whether the record called the part's pose changed on that tick */
static int scaled_part(real scale, real leap)
{
	real x = 0.0f;
	int tick, changed = -1;

	begin();
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[2], part;

		tick_begin();
		x += 0.8f;
		nodes[0] = placed(x, 0.0f, 5.0f, 0.0f);
		nodes[0].scale = scale;
		part = placed(1.0f + (tick >= 5 ? leap / scale : 0.0f), 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &part, &nodes[1]);
		object_tick(CRATE, nodes, 2, NONE, NULL);
		if (tick == 5)
			changed = (int)(interpolated_objects[CRATE].nodes_changed >> 1 & 1);
	}
	return changed;
}

/* A copy on a network client: the host's object flies SPEED a tick and its updates land on every other tick, so the
copy moves two ticks' worth, then not at all. On tick 6 an update puts it LEAP further. MODE 0: each update says it
followed the host; 1: nothing is said; 2: tick 6 is also noted as a reset, before the update. Returns the most any
tick from 3 on is drawn away from blended (0: all blended) */
static int host_follower(real speed, real leap, int mode)
{
	real x = 0.0f;
	int tick, worst = 0;

	begin();
	for (tick = 0; tick < 9; tick++)
	{
		real_matrix4x3 node;

		tick_begin();
		if (tick % 2 == 0)
		{
			x += 2.0f * speed + (tick == 6 ? leap : 0.0f);
			if (mode == 2 && tick == 6)
				motion_verdict_note(CRATE, _motion_verdict_event_reset);
			if (mode != 1)
				motion_verdict_note(CRATE, _motion_verdict_event_follows_host);
		}
		node = placed(x, 0.0f, 2.0f, 0.0f);
		object_tick(CRATE, &node, 1, NONE, NULL);
		if (tick >= 3)
		{
			int how = drawn_how(CRATE);

			if ((leap != 0.0f || mode == 2) && tick != 6)
				continue;
			worst = how > worst ? how : worst;
		}
	}
	return worst;
}

/* The ride, with a rider nothing writes from tick 2 to tick 5 (its nodes stay where tick 1 left them, in the world)
and writes again on tick 6. On tick 5 the carrier is put CARRIER_OFFSET further on. Checks tick 6 (found again: drawn
at the latest tick) and tick 7 (riding again: blended). Returns how the rider is drawn on tick 5. With SPEED 0 the
carrier stands until tick 5 and the rider is written every tick: returns how the rider is drawn on tick 5, as the
carrier sets out */
static int unwritten_rider(real speed, real turn, real carrier_offset)
{
	real x = 0.0f, heading = 0.0f;
	real_matrix4x3 stale = placed(0.0f, 0.0f, 0.0f, 0.0f);
	int tick, how = -2, still = speed == 0.0f;

	begin();
	for (tick = 0; tick < 8; tick++)
	{
		real_matrix4x3 nodes[2], seat, rider;

		tick_begin();
		heading += turn;
		x += (still ? (tick >= 5 ? 0.8f : 0.0f) : speed) + (tick == 5 ? carrier_offset : 0.0f);
		nodes[0] = placed(x, 0.0f, 5.0f, heading);
		seat = placed(3.0f, 0.0f, 0.5f, 0.0f);
		matrix4x3_multiply(&nodes[0], &seat, &nodes[1]);
		seat = placed(0.0f, 0.2f, 0.1f, 0.0f);
		matrix4x3_multiply(&nodes[1], &seat, &rider);
		if (tick <= 1)
			stale = rider;
		object_tick(CARRIER, nodes, 2, NONE, NULL);
		object_tick(PASSENGER, !still && tick >= 2 && tick <= 5 ? &stale : &rider, 1, CARRIER, &nodes[1]);
		if (!still && tick >= 2 && tick <= 4)
			check(interpolated_objects[PASSENGER].motion.motion == _motion_verdict_continuous, "unwritten rider", "an unwritten rider jumps on tick", tick);
		if (tick == 5)
		{
			how = drawn_how(PASSENGER);
			reason_then = interpolated_objects[PASSENGER].verdict.reason;
		}
		if (!still && tick == 6)
			check(drawn_how(PASSENGER) == 3, "unwritten rider", "a rider found written again is drawn between where it was and where it is", 0);
		if (tick == 7)
			check(drawn_how(PASSENGER) == 0, "unwritten rider", "a rider written again does not ride smoothly", 0);
	}
	return how;
}

static real first_step_velocity; /* the velocity the game gives the crate below */

/* A crate made on tick 0 that goes FIRST on tick 1 and NEXT a tick after that. *after: how tick 2 is drawn. Returns
how tick 1 is drawn */
static int first_step(real first, real next, int *after)
{
	real x = 0.0f;
	real_vector3d velocity = { first_step_velocity, 0.0f, 0.0f };

	int tick, how = -2;

	begin();
	for (tick = 0; tick < 5; tick++)
	{
		real_matrix4x3 node;

		tick_begin();
		x += tick == 0 ? 0.0f : tick == 1 ? first : next;
		node = placed(x, 0.0f, 2.0f, 0.0f);
		object_velocity = &velocity;
		object_tick(CRATE, &node, 1, NONE, NULL);
		object_velocity = NULL;
		if (tick == 1)
			how = drawn_how(CRATE);
		if (tick == 2)
		{
			*after = drawn_how(CRATE);
			reason_then = interpolated_objects[CRATE].motion.reason;
		}
		if (tick == 4)
			check(drawn_how(CRATE) == 0, "first step", "steady motion after a first step is not blended", first);
	}
	return how;
}

/* A hull with two panels. Panel 1 falls away SPEED a tick from tick 3 on, gathering speed over RAMP ticks; panel 2
stays, and on tick 6 is put LEAP away in the hull's frame. On tick 6: *falling is how far panel 1 is drawn from where
the latest tick has it (in the hull's frame, halfway through the tick), *leaped the same for panel 2. Returns how the
hull is drawn on tick 6 */
static int panels(real speed, int ramp, real leap, double *falling, double *leaped)
{
	real fallen = 0.0f;
	int tick, how = -2;

	begin();
	for (tick = 0; tick < 7; tick++)
	{
		real_matrix4x3 nodes[3], local, *hull;
		real_matrix4x3 const *latest;
		real_point3d at, latest_at;

		tick_begin();
		if (tick >= 3)
			fallen += speed * (tick - 3 < ramp ? (real)(tick - 2) / (real)(ramp + 1) : 1.0f);
		nodes[0] = placed(0.82f * (real)tick, 0.0f, 5.0f, 0.0f);
		local = placed(-1.0f - fallen, 0.4f, 0.0f, 0.3f * fallen);
		matrix4x3_multiply(&nodes[0], &local, &nodes[1]);
		local = placed(-1.0f, -0.4f, tick == 6 ? leap : 0.0f, 0.0f);
		matrix4x3_multiply(&nodes[0], &local, &nodes[2]);
		object_tick(SHIP, nodes, 3, NONE, NULL);
		if (tick < 6)
			continue;
		how = drawn_how(SHIP);
		hull = drawn(SHIP, 0.5f);
		latest = interpolated_objects[SHIP].nodes + interpolated_objects[SHIP].latest * interpolated_objects[SHIP].node_capacity;
		matrix4x3_inverse_transform_point(&hull[0], &hull[1].position, &at);
		matrix4x3_inverse_transform_point(&latest[0], &latest[1].position, &latest_at);
		*falling = distance(&at, &latest_at);
		matrix4x3_inverse_transform_point(&hull[0], &hull[2].position, &at);
		matrix4x3_inverse_transform_point(&latest[0], &latest[2].position, &latest_at);
		*leaped = distance(&at, &latest_at);
		/* (and the hull itself between the two ticks, whatever its panels did) */
		check(fabs(distance(&hull[0].position, &latest[0].position) - 0.41) < 1e-3, "panels", "the hull is not drawn between the ticks", leap);
	}
	return how;
}

static void record_cases(void)
{
	real scale;
	int mode;
	double falling, leaped;
	real speed, turn;
	int after, carrier_how, reason;

	/* the game says it put the object somewhere else: a jump however near, and the tick after is motion again */
	check(crate_moved(0.3f, 0.0f, 0.5f, _motion_verdict_event_reset, &after) == 1 && after == 0, "event", "a noted move of half a unit slides, or the tick after it jumps", after);
	check(crate_moved(0.0f, 0.0f, 0.0f, _motion_verdict_event_reset, &after) == 1, "event", "a noted re-facing in place is drawn between", 0);
	/* ... and with nothing said (a call site nobody hooked): a step that breaks by more than anything physical does is
	a jump all the same, at every speed, so a missed hook costs only moves under MOTION_VERDICT_STEP_JUMP */
	for (speed = 0.0f; speed < 4.1f; speed += 0.5f)
	{
		check(crate_moved(speed, 0.0f, 1.5f, 0, &after) == 1 && after == 0, "events off", "an unsaid move of 1.5 units slides at speed", speed);
		check(crate_moved(speed, 0.0f, -4.0f, 0, &after) == 1 && after == 0, "events off", "an unsaid move of 4 units slides at speed", speed);
		check(crate_moved(speed, 0.0f, 50.0f, 0, &after) == 1 && after == 0, "events off", "a teleport is drawn between at speed", speed);
		/* an impulse is motion: a blast, a landing, a wall (the census's largest was half a unit) */
		check(crate_moved(speed, 0.0f, 0.9f, 0, &after) == 0 && after == 0, "impulse", "a step broken by 0.9 units jumps at speed", speed);
		check(crate_moved(speed, 0.0f, -0.9f, 0, &after) == 0, "impulse", "a step broken by -0.9 units jumps at speed", speed);
		/* a steady turn is a steady step in the object's own frame, however much its step turns in the world */
		for (turn = 0.2f; turn < 1.1f; turn += 0.4f)
			check(crate_moved(speed, turn, 0.0f, 0, &after) == 0 && after == 0, "steady turn", "an orbit jumps at speed", speed);
	}
	check(crate_moved(0.5f, 0.0f, (real)NAN, 0, NULL) != 0, "not a number", "a root at no number is blended", 0);
	/* the margins are distances in the world, whatever scale the root's own frame has (the a10 lifepods are drawn at
	half size, and fly in uneven steps of 0.8 and 1.6 units) */
	for (crate_scale = 0.5f; crate_scale < 2.1f; crate_scale += 1.5f)
	{
		check(crate_moved(0.8f, 0.0f, 0.9f, 0, &after) == 0, "scaled root", "a step broken by 0.9 units jumps at scale", crate_scale);
		check(crate_moved(0.8f, 0.3f, 0.0f, 0, &after) == 0 && after == 0, "scaled root", "an orbit jumps at scale", crate_scale);
		check(crate_moved(0.8f, 0.0f, 1.5f, 0, &after) == 1, "scaled root", "an unsaid move of 1.5 units slides at scale", crate_scale);
	}
	crate_scale = 1.0f;
	/* verdicts by reason: every jump above came from what its scene did */
	check(jumps_by_reason[_motion_verdict_reason_event] == 2, "census", "jumps from events", jumps_by_reason[_motion_verdict_reason_event]);
	check(jumps_by_reason[_motion_verdict_reason_step_jump] == 18 + 2, "census", "jumps from broken steps (two of them the scaled roots')", jumps_by_reason[_motion_verdict_reason_step_jump]);
	check(jumps_by_reason[_motion_verdict_reason_root_distance] == 9 + 1, "census", "jumps past the cap", jumps_by_reason[_motion_verdict_reason_root_distance]);
	/* (the tick after each unsaid move, for the six speeds nothing sets out at) */
	check(jumps_by_reason[_motion_verdict_reason_first_step] == 18, "census", "jumps from first steps", jumps_by_reason[_motion_verdict_reason_first_step]);
	for (reason = 0; reason < NUMBER_OF_MOTION_VERDICT_REASONS; reason++)
	{
		if (reason != _motion_verdict_reason_event && reason != _motion_verdict_reason_step_jump &&
			reason != _motion_verdict_reason_root_distance && reason != _motion_verdict_reason_first_step)
		{
			check(jumps_by_reason[reason] == 0, "census", "a jump nothing in a scene made, reason", reason);
		}
	}

	/* a ship a flying camera follows, at 10 to 27 units a tick, flies on: the camera blends up to 50 units a tick, so the
	subject it follows must too, or it is drawn at the latest tick against a blended camera. Only a flight goes on that
	way: a leap, a stop that is no flight's, a step past the limit, or a noted move is still a jump */
	for (speed = 12.0f; speed < 27.1f; speed += 7.5f)
	{
		check(ship_flew(speed, 0.0f, 0) == 0, "flight", "a ship flying on at speed is not blended", speed);
		check(ship_flew(speed, 0.0f, 0) == 0 && reason_then == _motion_verdict_reason_none, "flight", "a ship flying on at speed is a jump by reason", reason_then);
		check(ship_flew(speed, 30.0f, 0) == 1, "flight", "a leap of 30 units out of a flight is drawn between at speed", speed);
		check(ship_flew(speed, 0.0f, _motion_verdict_event_reset) == 1, "flight", "a noted move in a flight is drawn between at speed", speed);
	}
	check(ship_flew(60.0f, 0.0f, 0) == 1, "flight", "a ship past the limit of a flight is drawn between", 60);
	check(ship_flew(40.0f, 20.0f, 0) == 1, "flight", "a flight sped up past the limit is drawn between", 0);
	check(ship_flew(20.0f, -30.0f, 0) == 1, "flight", "a flight put back 10 units is drawn between", 0);

	/* a rider goes where its carrier went: judged in the carrier's frame, so a carrier that turns hard under it is no
	jump of the rider's, and the carrier's jump is */
	for (turn = 0.0f; turn < 0.9f; turn += 0.4f)
	{
		check(ride(0.8f, turn, 0.0f, 0.0f, &carrier_how) == 0 && carrier_how == 0, "ride", "a rider on a steady carrier is not blended at turn", turn);
		check(ride(0.8f, turn, 3.0f, 0.0f, &carrier_how) == 1 && carrier_how == 1, "ride", "a carrier's jump leaves its rider blended at turn", turn);
		check(reason_then == _motion_verdict_reason_carrier, "ride", "the rider's jump is not its carrier's", reason_then);
		check(ride(0.8f, turn, 0.0f, 2.0f, &carrier_how) == 3 && carrier_how == 0, "ride", "a rider put two units along its carrier slides, or leaves the carrier, at turn", turn);
		check(ride(0.8f, turn, 0.0f, 0.3f, &carrier_how) == 0, "ride", "a rider shifting in its seat jumps at turn", turn);
	}

	for (mode = 0; mode < 4; mode++)
		corrected_ride(mode, 0.5f);

	/* a rider on a part of its carrier that took another pose goes with the part */
	check(panel_ride(1.0f, &carrier_how) == 3 && carrier_how == 2, "panel ride", "a rider on a leaping panel is not drawn on the panel; the carrier is drawn", carrier_how);
	check(panel_ride(0.0f, &carrier_how) == 0 && carrier_how == 0, "panel ride", "a rider on a still panel is not blended", carrier_how);

	/* a carrier drawn whole because its pose changed on a root that turned too sharply to carry it (nothing jumped)
	takes its rider with it */
	check(guarded_ride(0.5f, &carrier_how) == 1 && carrier_how == 1 && reason_then == _motion_verdict_reason_carrier, "guarded ride", "a rider is not drawn whole with a carrier drawn whole for its pose; the carrier's case held", carrier_how);
	/* ... and so does one drawn whole because its root cannot be turned back */
	check(mirrored_ride(&carrier_how) == 1 && carrier_how == _motion_verdict_draw_latest, "mirrored ride", "a rider is not drawn whole with a carrier whose root cannot carry its pose; the carrier is drawn", carrier_how);
	/* ... and so does a carrier in its first tick, which is not drawn between ticks at all */
	check(new_carrier_ride() == 1 && reason_then == _motion_verdict_reason_carrier, "new carrier", "a rider on a carrier made this tick is not drawn at the latest tick with it, reason", reason_then);

	/* a part's step is a distance in the world too, whatever the root's scale */
	for (scale = 0.5f; scale < 2.1f; scale += 1.5f)
	{
		check(scaled_part(scale, 0.5f) == 0, "scaled part", "a part put half a unit out is another pose at scale", scale);
		check(scaled_part(scale, 0.8f) == 1, "scaled part", "a part put 0.8 units out is the same pose at scale", scale);
	}

	/* a network client's copy put exactly where the host has it moves as the updates arrive, two ticks' worth and then
	none: those steps say nothing, so it is drawn between as every build drew it; past the cap it is a jump all the
	same, and so is a relocation the game noted on the same tick */
	check(host_follower(0.8f, 0.0f, 0) == 0, "follows host", "a copy moved on every other tick's update is not blended", 0);
	check(host_follower(0.8f, 0.0f, 1) != 0, "follows host", "the scene shows nothing: the same steps unnoted are blended", 0);
	check(host_follower(0.8f, 30.0f, 0) == 1, "follows host", "a copy put 30 units away is drawn between", 0);
	check(host_follower(0.8f, 6.0f, 0) == 1, "follows host", "a copy the host put 6 units away is drawn between", 0);
	check(host_follower(3.0f, 0.0f, 0) == 0, "follows host", "a fast copy is not blended once it is going", 0);
	check(host_follower(0.8f, 0.0f, 2) == 1, "follows host", "a relocation noted beside the host's update is drawn between", 0);

	/* a rider whose nodes no tick writes (a holstered weapon nothing draws) made no step of its own, whatever its
	carrier did under it; found written again, it is drawn where it is, and after that it rides like any other */
	check(unwritten_rider(0.8f, 0.5f, 0.0f) == 0, "unwritten rider", "an unwritten rider's place against its carrier was read as its step", reason_then);
	check(unwritten_rider(0.8f, 0.5f, 3.0f) == 1 && reason_then == _motion_verdict_reason_carrier, "unwritten rider", "an unwritten rider does not follow its carrier's jump", reason_then);
	check(unwritten_rider(0.0f, 0.0f, 0.0f) == 0, "still rider", "a rider still on a still carrier jumps when the carrier sets out", reason_then);

	/* an object made in one tick and placed in the next has no step to break: a first step too far is the jump, and
	the stop after it is not drawn between either; what flies on that fast is motion from its third tick */
	check(first_step(5.8f, 0.02f, &after) == 1 && after == 1, "first step", "a spawn placed 5.8 units away slides there", after);
	check(first_step(2.0f, 0.03f, &after) == 1 && after == 1, "first step", "a crew seated 2 units away slides there", after);
	check(reason_then == _motion_verdict_reason_step_jump, "first step", "the stop after the placing", reason_then);
	check(first_step(6.0f, 6.0f, &after) == 1 && after == 0, "first step", "a fast flier is never motion", after);
	/* ... and from its second when the game gives it that speed (a bolt leaving a muzzle); a speed the object does not
	move at excuses nothing */
	first_step_velocity = 6.0f;
	check(first_step(6.0f, 6.0f, &after) == 0 && after == 0, "first step", "a bolt with its own velocity is drawn at the latest tick", after);
	check(first_step(0.0f, 0.02f, &after) == 1, "first step", "an object that stays where a velocity says it leaves is drawn between", after);
	first_step_velocity = 0.0f;
	check(first_step(0.9f, 0.9f, &after) == 0 && after == 0, "first step", "an object setting out at 0.9 units a tick jumps", after);

	/* poses node by node: a panel that falls away steadily is the same pose moving, however fast (the a30 lifepod's
	panels), and is drawn between; a panel put somewhere else is drawn where the latest tick has it, alone */
	for (speed = 0.5f; speed < 3.1f; speed += 0.5f)
	{
		check(panels(speed, 6, 0.0f, &falling, &leaped) == 0, "panels", "a panel gathering speed changes the pose at speed", speed);
		check(falling > 0.2 * speed && leaped < 1e-4, "panels", "a falling panel is drawn at the latest tick at speed", speed);
		check(panels(speed, 2, 0.0f, &falling, &leaped) == 0 || speed > 1.7f, "panels", "a panel torn off over two ticks changes the pose at speed", speed);
		check(panels(speed, 6, 2.0f, &falling, &leaped) == 2, "panels", "a panel put two units away is not carried at speed", speed);
		check(leaped < 1e-4 && falling > 0.2 * speed, "panels", "the leaping panel is not at its latest place, or took the falling one with it, at speed", speed);
	}
}

int main(void)
{
	double uneven, split;
	int held, between;
	real speed;
	struct motion_verdict_object object;
	struct motion_verdict verdict;

	/* (the section's parts this harness leaves alone) */
	(void)interpolated_cameras, (void)interpolated_first_person, (void)loop_frame_ticked, (void)interpolation_tick_fraction;
	(void)vector_nlerp;
	/* the class: a pose that changes every tick on a root that flies steadily. The rider keeps its seat and the ship
	moves by the same amount every frame, at any speed below a jump, on either side of every old threshold */
	for (speed = 0.0f; speed < 9.3f; speed += 0.4f)
	{
		split = fly(speed, 2.1f, 12, 0, &uneven, &held, &between);
		check(split < 2e-3, "steady root, turning part", "the rider is drawn out of its seat at speed", speed);
		check(uneven < 2e-3 + 0.02 * speed, "steady root, turning part", "the ship's drawn steps are uneven at speed", speed);
		check(held, "steady root, turning part", "the part is not where the latest tick has it at speed", speed);
		check(between, "steady root, turning part", "the ship is drawn at the latest tick at speed", speed);
	}
	/* the same with a pose that does not change: every node between, as before */
	split = fly(0.82f, 0.05f, 12, 0, &uneven, &held, &between);
	check(split < 2e-3 && uneven < 0.02 && between, "steady pose", "the ship or its rider is not drawn between the ticks", split);
	/* the old drawing, by its setting: the test sees the bug it is for (the rider out of its seat by most of a tick's move) */
	split = fly(0.82f, 2.1f, 12, 1, &uneven, &held, &between);
	check(split > 0.5 && !between, "debug.pose_snap_whole", "the old drawing does not show the split the test looks for", split);

	/* a root of another scale carries the pose as well (the game's models are scaled at the root) */
	for (ship_scale = 0.5f; ship_scale < 2.1f; ship_scale += 1.5f)
	{
		split = fly(0.82f, 2.1f, 12, 0, &uneven, &held, &between);
		check(split < 2e-3 && uneven < 0.02 && held && between, "scaled root", "the ship or its rider is not drawn between the ticks at scale", ship_scale);
	}
	ship_scale = 1.0f;
	/* a root whose basis is not a rotation cannot carry a pose: whole at the latest tick, as before */
	ship_stretched = 1;
	check(latest_whole(0.4f, 0.0f, NONE, 0.0f, 1, 4), "stretched root", "a pose was carried on a basis that is not a rotation", 0);
	check(interpolated_objects[SHIP].verdict.motion != _motion_verdict_jump && interpolated_objects[SHIP].nodes_changed != 0, "stretched root",
		"the case is a jump or has no changed pose, so it says nothing of the carry", interpolated_objects[SHIP].verdict.motion);
	check(interpolated_objects[SHIP].verdict.draw == _motion_verdict_draw_latest, "stretched root",
		"the verdict the ship's riders read is not how it is drawn", interpolated_objects[SHIP].verdict.draw);
	ship_stretched = 0;
	/* a root that did not move draws exactly what it drew before */
	check(still_root_exact(), "still root", "a changed pose on a still root is not the latest tick's nodes to the bit", 0);
	corrected_mid_tick();
	missed_tick();
	record_cases();

	/* what a changed pose is the only sign of stays drawn whole at the latest tick */
	check(latest_whole(0.0f, 2.0f, NONE, 0.0f, 1, 4), "put elsewhere", "an actor moved 2 units with a new pose slides", 0);
	check(latest_whole(0.4f, 0.5f, NONE, 0.0f, 1, 4), "broken step", "a step that broke by half a unit with a new pose slides", 0);
	check(latest_whole(0.4f, 0.0f, 3, 0.0f, 1, 4), "seat entered", "a new parent with a new pose slides", 0);
	check(latest_whole(0.4f, 0.0f, NONE, 1.5f, 1, 4), "sharp turn", "a root turned 86 degrees with a new pose swings", 0);
	check(latest_whole(0.4f, 0.0f, NONE, 0.0f, 1, 1), "second tick", "a new pose with no step before it slides", 0);
	check(latest_whole(0.4f, 12.0f, NONE, 0.0f, 0, 4), "teleport", "a root moved past the jump distance is drawn between", 0);
	check(latest_whole(0.4f, (real)NAN, NONE, 0.0f, 0, 4), "not a number", "a root at no number is drawn between", 0);
	/* ... and what broke nothing but its step is drawn between, as before (a collision, a blast) */
	check(!latest_whole(0.4f, 0.5f, NONE, 0.0f, 0, 4), "impulse", "a broken step with the same pose is drawn at the latest tick", 0);

	/* the verdict's own table, at both sides of each limit */
	memset(&object, 0, sizeof(object));
	object.has_step_before = 1;
	object.root_turn_cosine = 1.0f;
	object.root_step[0] = object.root_step_before[0] = 0.8f;
	object.node_move_squared = 0.39f * 0.39f;
	verdict = motion_verdict_object(&object, 0);
	check(verdict.draw == _motion_verdict_draw_blend && verdict.pose == _motion_verdict_pose_continuous, "table", "a node under the limit changed the pose", 0);
	object.node_move_squared = 0.41f * 0.41f;
	verdict = motion_verdict_object(&object, 0);
	check(verdict.draw == _motion_verdict_draw_pose_on_blended_root && verdict.pose == _motion_verdict_pose_changed &&
		verdict.motion == _motion_verdict_continuous, "table", "a node over the limit on a steady root", verdict.draw);
	object.root_step[0] = 0.8f + 0.09f;
	check(motion_verdict_object(&object, 0).draw == _motion_verdict_draw_pose_on_blended_root, "table", "a step change under the limit", 0);
	object.root_step[0] = 0.8f + 0.11f;
	verdict = motion_verdict_object(&object, 0);
	check(verdict.draw == _motion_verdict_draw_latest && verdict.reason == _motion_verdict_reason_step_changed, "table", "a step change over the limit", verdict.reason);
	object.root_step[0] = 0.8f;
	object.root_turn_cosine = 0.96f;
	check(motion_verdict_object(&object, 0).reason == _motion_verdict_reason_turned, "table", "a turn past the limit", 0);
	object.root_turn_cosine = (real)NAN;
	check(motion_verdict_object(&object, 0).draw == _motion_verdict_draw_latest, "table", "a turn that is no number", 0);
	object.root_turn_cosine = 1.0f;
	object.node_move_squared = (real)NAN;
	check(motion_verdict_object(&object, 0).draw != _motion_verdict_draw_blend, "table", "a node at no number blends", 0);
	object.node_move_squared = 1.0f;
	object.root_step_before[1] = (real)NAN;
	check(motion_verdict_object(&object, 0).draw == _motion_verdict_draw_latest, "table", "a step before that is no number", 0);
	object.root_step_before[1] = 0.0f;
	check(motion_verdict_object(&object, 1).reason == _motion_verdict_reason_whole_snap_setting, "table", "the setting", 0);
	object.root_step[2] = 10.1f;
	verdict = motion_verdict_object(&object, 0);
	check(verdict.motion == _motion_verdict_jump && verdict.draw == _motion_verdict_draw_latest, "table", "a root past the jump distance", 0);

	/* the camera: its two kept samples judged once, per tick of game time between them */
	{
		struct motion_camera_pair pair = { 1, 1, 0, 0, 0.0f, 1.0f, 0, 0, 0.0f, 0.0f, 0, 0.0f, 0.0f, 0.0f, 0 };
		struct motion_camera_step step;
		long ticks;
		int posing;

		for (posing = 0; posing <= 1; posing++)
		for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
		{
			/* across a change of posing the pair is held to one tick's limits however far apart */
			long allowed = posing ? 1 : ticks;
			real per_tick;
			int degrees;

			pair.posing_changed = posing;
			pair.ticks = ticks;
			pair.turn_cosine = 1.0f;
			for (per_tick = 0.0f; per_tick < 6.0f; per_tick += 0.25f)
			{
				pair.step_squared = per_tick * allowed * per_tick * allowed;
				step = motion_camera_pair(&pair);
				check((step.draw == _motion_camera_draw_cut_distance) == (per_tick > MOTION_CAMERA_CUT_DISTANCE),
					posing ? "camera posing" : "camera", "a camera's step is judged per tick, at ticks, units a tick", (double)ticks * 100 + per_tick);
				check(step.draw != _motion_camera_draw_blend ||
					fabsf(step.previous_share - (real)(allowed - 1) / (real)allowed) < 1e-6f,
					posing ? "camera posing" : "camera", "the earlier sample is brought one tick back, at ticks", (double)ticks);
			}
			pair.step_squared = 0.0f;
			/* 60 degrees a tick is the limit: under it a turn, over it a cut, and from three ticks on (half a circle) no turn cuts */
			for (degrees = 5; degrees <= 175; degrees += 10)
			{
				pair.turn_cosine = (real)cos(degrees * 3.14159265358979 / 180.0);
				step = motion_camera_pair(&pair);
				check((step.draw == _motion_camera_draw_cut_turn) == (degrees > 60 * allowed),
					posing ? "camera posing" : "camera", "a camera's turn is judged per tick, at ticks, degrees", (double)ticks * 1000 + degrees);
				check(allowed < 3 || step.draw == _motion_camera_draw_blend, "camera", "no turn cuts from three ticks on", (double)degrees);
			}
		}
		/* a respawn 5 units away on a frame that ran two ticks: a cut, as on any frame */
		pair.posing_changed = 1;
		pair.ticks = 2;
		pair.turn_cosine = 1.0f;
		pair.step_squared = 25.0f;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera posing", "a respawn on a two-tick frame cuts", 0);
		pair.posing_changed = 0;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_blend, "camera", "2.5 units a tick over two ticks is motion", 0);
		/* past the cap what was kept is no history, whatever it says */
		pair.step_squared = 0.0f;
		pair.ticks = MOTION_CAMERA_MAXIMUM_TICKS + 1;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_no_history, "camera", "a pair past the cap is no history", 0);
		pair.ticks = 300;
		pair.step_squared = 100.0f;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_no_history, "camera", "a pair hundreds of ticks apart is no history", 0);
		pair.ticks = 2;
		pair.step_squared = (real)NAN;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera", "a place that is no number cuts", 0);
		pair.step_squared = 0.0f;
		pair.turn_cosine = (real)NAN;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_turn, "camera", "a turn that is no number cuts", 0);
		pair.ticks = 1;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_turn, "camera", "a turn that is no number cuts in one tick", 0);
		pair.turn_cosine = 1.0000001f;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_blend, "camera", "a cosine past one by rounding is no turn", 0);
		/* what it rides jumped: a cut whatever the camera's own step, over any ticks still read as one motion; with
		nothing kept, or what was kept too old, there is nothing to cut from */
		pair.carrier_jumped = 1;
		pair.step_squared = 0.0f;
		for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
		{
			pair.ticks = ticks;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_carrier, "camera carrier", "a carrier's jump does not cut a still camera, at ticks", (double)ticks);
		}
		check(motion_camera_draw_is_cut(_motion_camera_draw_cut_carrier) && !motion_camera_draw_is_cut(_motion_camera_draw_first) &&
			!motion_camera_draw_is_cut(_motion_camera_draw_no_history) && !motion_camera_draw_is_cut(_motion_camera_draw_blend),
			"camera carrier", "which draws are cuts", 0);
		pair.ticks = MOTION_CAMERA_MAXIMUM_TICKS + 1;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_no_history, "camera carrier", "an old pair on a carrier that jumped is no history", 0);
		/* the game noted another shot: a cut whatever the step, over any ticks still read as one motion; behind the
		carrier's jump, and with nothing kept or what was kept too old there is nothing to cut from */
		{
			int event;

			pair.carrier_jumped = 0;
			for (event = 1; event < NUMBER_OF_MOTION_CAMERA_EVENTS; event++)
			for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
			{
				pair.event = event;
				pair.ticks = ticks;
				check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_event, "camera event", "a noted shot does not cut a still camera, at event", (double)event * 10 + ticks);
				check(strcmp(motion_camera_event_name(event), "?") && strcmp(motion_camera_event_name(event), "none"), "camera event", "an event has no name", event);
			}
			pair.ticks = 1;
			pair.carrier_jumped = 1;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_carrier, "camera event", "a carrier's jump comes after the camera's event", 0);
			pair.carrier_jumped = 0;
			pair.ticks = MOTION_CAMERA_MAXIMUM_TICKS + 1;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_no_history, "camera event", "an old pair with an event is no history", 0);
			check(motion_camera_draw_is_cut(_motion_camera_draw_cut_event), "camera event", "an event's cut is no cut", 0);
			pair.event = _motion_camera_event_none;
			pair.carrier_jumped = 1;
		}
		/* a step past the limit that goes on from the step before it is a flight, not a cut: at any speed up to the
		flight limit, over any ticks, with the sampling's unevenness (half the longer step); a break in the step is
		the cut, and so is any step past the flight limit */
		pair.carrier_jumped = 0;
		pair.event = 0;
		pair.turn_cosine = 1.0f;
		{
			real speed, uneven;

			for (ticks = 1; ticks <= MOTION_CAMERA_MAXIMUM_TICKS; ticks++)
			for (speed = 3.5f; speed < 60.0f; speed += 3.25f)
			{
				pair.ticks = ticks;
				pair.step_squared = speed * speed * (real)(ticks * ticks);
				pair.has_step_before = 1;
				pair.new_shot = 0;
				/* the step before was the same step */
				pair.step_before_squared = speed * speed;
				pair.step_change_squared = 0.0f;
				check((motion_camera_pair(&pair).draw == _motion_camera_draw_blend) == (speed <= MOTION_CAMERA_FLIGHT_LIMIT),
					"camera flight", "a steady flight is cut, or one past the flight limit is not, at speed", speed * 10 + ticks);
				/* ... or shorter or longer by a share of it */
				for (uneven = 0.1f; uneven < 0.95f; uneven += 0.2f)
				{
					pair.step_before_squared = speed * (1.0f - uneven) * speed * (1.0f - uneven);
					pair.step_change_squared = speed * uneven * speed * uneven;
					check((motion_camera_pair(&pair).draw == _motion_camera_draw_blend) ==
						(speed <= MOTION_CAMERA_FLIGHT_LIMIT && (uneven <= MOTION_CAMERA_STEP_CONTINUES || speed * uneven <= MOTION_CAMERA_CUT_DISTANCE)),
						"camera flight", "an uneven flight is judged wrongly, at speed and share", speed * 10 + uneven);
				}
				/* a camera at rest that leaps is a cut, as before; so is a flight that turns back */
				pair.step_before_squared = 0.0f;
				pair.step_change_squared = speed * speed;
				check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a leap from rest is no cut, at speed", speed);
				pair.step_before_squared = speed * speed;
				pair.step_change_squared = 4.0f * speed * speed;
				check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a flight turned back is no cut, at speed", speed);
				/* with no step before it: a cut, unless the pair before said it was the start of a shot */
				pair.has_step_before = 0;
				check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a fast step with nothing before it is no cut, at speed", speed);
				pair.new_shot = 1;
				check((motion_camera_pair(&pair).draw == _motion_camera_draw_blend) == (speed <= MOTION_CAMERA_FLIGHT_LIMIT),
					"camera flight", "a new shot's first step is judged wrongly, at speed", speed);
				/* across a change of posing nothing goes on */
				pair.has_step_before = 1;
				pair.step_before_squared = speed * speed;
				pair.step_change_squared = 0.0f;
				pair.posing_changed = 1;
				check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a flight goes on across a change of posing, at speed", speed);
				pair.posing_changed = 0;
			}
			/* steps that differ by more than the share as kept (30 and 10 units a tick: a camera kept half a tick
			late and then on time) are one flight when they are the same step by the time between the keeping frames;
			a broken step is a cut by either count, and with no such time the ticks alone decide */
			pair.ticks = 1;
			pair.has_step_before = 1;
			pair.new_shot = 0;
			pair.step_squared = 900.0f;
			pair.step_before_squared = 100.0f;
			pair.step_change_squared = 400.0f;
			pair.has_timed_steps = 1;
			pair.timed_step_squared = 400.0f;
			pair.timed_step_before_squared = 400.0f;
			pair.timed_step_change_squared = 0.0f;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_blend, "camera timed", "a flight kept unevenly is cut though its steps agree by the time between the frames", 0);
			check(motion_camera_pair(&pair).flight == _motion_camera_flight_by_time, "camera timed", "the flight is not said to be one by the time alone", motion_camera_pair(&pair).flight);
			/* a step over the flight limit as kept (60 units, by a frame half a tick late) and under it by the time
			(40 units a tick) is a flight: how fast it flies is the timed speed */
			pair.step_squared = 3600.0f;
			pair.step_before_squared = 1600.0f;
			pair.step_change_squared = 400.0f;
			pair.timed_step_squared = 1600.0f;
			pair.timed_step_before_squared = 1600.0f;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_blend, "camera timed", "a step past the flight limit only as kept is a cut", 0);
			pair.timed_step_squared = 3600.0f;
			pair.timed_step_before_squared = 3600.0f;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera timed", "a step past the flight limit by the time as well is a flight", 0);
			pair.step_squared = 900.0f;
			pair.step_before_squared = 100.0f;
			pair.timed_step_squared = 400.0f;
			pair.timed_step_before_squared = 400.0f;
			{
				/* which comparison held, for the trace */
				struct motion_camera_pair said = pair;

				said.step_before_squared = 900.0f;
				said.step_change_squared = 0.0f;
				check(motion_camera_pair(&said).flight == _motion_camera_flight_by_both, "camera timed", "a flight by both counts is not said to be", motion_camera_pair(&said).flight);
				said.has_timed_steps = 0;
				check(motion_camera_pair(&said).flight == _motion_camera_flight_by_tick, "camera timed", "a flight by the tick is not said to be", motion_camera_pair(&said).flight);
				said.has_step_before = 0;
				said.new_shot = 1;
				check(motion_camera_pair(&said).flight == _motion_camera_flight_new_shot, "camera timed", "a new shot's first step is not said to be", motion_camera_pair(&said).flight);
				said.step_squared = 1.0f;
				check(motion_camera_pair(&said).flight == _motion_camera_flight_none, "camera timed", "a short step is said to be a flight", motion_camera_pair(&said).flight);
			}
			pair.has_timed_steps = 0;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera timed", "steps with no time between frames are compared by it", 0);
			pair.has_timed_steps = 1;
			pair.timed_step_change_squared = 400.0f;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera timed", "a step broken by either count is a flight", 0);
			pair.timed_step_change_squared = (real)NAN;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera timed", "a timed change that is no number is a flight", 0);
			pair.has_timed_steps = 0;
			pair.timed_step_squared = pair.timed_step_before_squared = pair.timed_step_change_squared = 0.0f;
			/* a change that is no number is no flight */
			pair.ticks = 1;
			pair.step_squared = 25.0f;
			pair.step_before_squared = 25.0f;
			pair.step_change_squared = (real)NAN;
			pair.new_shot = 0;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a change that is no number is a flight", 0);
			pair.step_squared = (real)NAN;
			pair.step_change_squared = 0.0f;
			pair.new_shot = 1;
			check(motion_camera_pair(&pair).draw == _motion_camera_draw_cut_distance, "camera flight", "a step that is no number is a flight", 0);
			pair.has_step_before = 0;
			pair.new_shot = 0;
			pair.step_squared = 0.0f;
			pair.step_before_squared = 0.0f;
		}
		pair.carrier_jumped = 1;
		pair.ticks = 1;
		pair.has_previous = 0;
		check(motion_camera_pair(&pair).draw == _motion_camera_draw_first, "camera", "nothing kept before", 0);
	}

	printf("%s\n", failures ? "FAILED" : "ok");
	return failures != 0;
}
"""


def object_section(source=None) -> str:
    """The object section and the corrections of `render_interpolation.c`, or of SOURCE (that file's text, changed)."""
    if source is None:
        source = (GAME / "render_interpolation.c").read_text()
    start = source.index("/* ---------- constants */")
    end = source.index("/* ---------- ticks */")
    # ... and the netcode's corrections, which move an object's snapshots between frames
    corrections = source[source.index("/* ---------- corrections */"):source.index("/* ---------- camera */")]
    return source[start:end] + corrections


def run(tmp_path, mutate=None):
    """Builds the harness and runs it. MUTATE: (which, old, new), which being `header` or `source`: the text to break,
    which must occur exactly once."""
    header = (GAME / "motion_verdict.h").read_text().replace(
        '#include "../include/motion_verdict_event.h"', f'#include "{ROOT / "port/linux/include/motion_verdict_event.h"}"')
    section = object_section()
    if mutate:
        which, old, new = mutate
        text = header if which == "header" else section
        assert text.count(old) == 1, old
        text = text.replace(old, new)
        header, section = (text, section) if which == "header" else (header, text)
    (tmp_path / "motion_verdict.h").write_text(header)
    harness = tmp_path / "motion_verdict_harness.c"
    harness.write_text(PREAMBLE + section + DRIVER)
    executable = tmp_path / "motion-verdict"
    cc.build([harness], output=executable, std="c99", extra_warnings=True, includes=[tmp_path], port_stubs=True)
    return subprocess.run([str(executable)], capture_output=True, text=True)


def test_changed_pose_keeps_the_roots_motion(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


# each rule's line broken, and the case that must then fail: a case that passes either way proves nothing
MUTATIONS = {
    "what a carried jumper holds is drawn in the world": (
        "header", "on_carrier && carrier_drawn != 1)", "on_carrier && !carrier_drawn)",
        "self-check: a corrected ride is called split, in mode (2)"),
    "a rider on a leaping panel is blended": (
        "source", "(carrier->nodes_changed >> record->carrier_node & 1))", "0)",
        "panel ride: a rider on a panel that leaped is drawn off the panel"),
    "a step is measured in the frame's own units": (
        "source", "\tplace->x *= frame->scale;\n\tplace->y *= frame->scale;\n\tplace->z *= frame->scale;\n", "",
        "scaled part:"),
    "an attached object glides by itself": (
        "source", "\tif (object_get(object_index)->object.parent_object_index != NONE)\n\t\treturn;\n", "",
        "self-check: pairs counted as corrected, in mode (0)"),
    "a glide the carrier does not share is measured as a split": (
        "source", "\t\tplace.x -= own.i;\n\t\tplace.y -= own.j;\n\t\tplace.z -= own.k;\n", "",
        "self-check: a corrected ride is called split, in mode (3)"),
    "only a carrier that jumped takes its riders to the latest tick": (
        "source", "\tcase _motion_verdict_draw_latest:\n\t\thow = 1;", "\tcase _motion_verdict_draw_latest:\n\t\thow = carrier->verdict.motion == _motion_verdict_jump;",
        "guarded ride:"),
    "a carrier whose root cannot carry its pose says it is drawn at the latest tick": (
        "source", "_motion_verdict_draw_pose_on_blended_root && !root_carries_pose(&previous[0], &latest[0]))",
        "_motion_verdict_draw_pose_on_blended_root && !root_carries_pose(&previous[0], &latest[0]) && 0)",
        "a rider is not drawn whole with a carrier whose root cannot carry its pose"),
    "a camera's step is judged per tick of game time": (
        "header", "MOTION_CAMERA_CUT_DISTANCE * MOTION_CAMERA_CUT_DISTANCE * ticks * ticks", "MOTION_CAMERA_CUT_DISTANCE * MOTION_CAMERA_CUT_DISTANCE",
        "camera: a camera's step is judged per tick"),
    "a camera's turn is judged per tick of game time": (
        "header", "acosf(MOTION_CAMERA_CUT_COSINE) * ticks)", "acosf(MOTION_CAMERA_CUT_COSINE))",
        "camera: a camera's turn is judged per tick"),
    "a change of posing is held to one tick's limits": (
        "header", "if (pair->ticks > 1 && !pair->posing_changed)", "if (pair->ticks > 1)",
        "camera posing: a respawn on a two-tick frame cuts"),
    "the earlier camera is brought one tick back": (
        "header", "step.previous_share = (ticks - 1.0f) / ticks;", "step.previous_share = 0.0f;",
        "camera: the earlier sample is brought one tick back"),
    "a carrier's jump cuts the camera it carries": (
        "header", "\tif (pair->carrier_jumped)\n", "\tif (0)\n",
        "camera carrier: a carrier's jump does not cut a still camera"),
    "a noted shot cuts the camera": (
        "header", "\tif (pair->event != _motion_camera_event_none)\n", "\tif (0)\n",
        "camera event: a noted shot does not cut a still camera"),
    "a flight is a step that goes on from the one before": (
        "header", "(pair->has_step_before ? goes_on : pair->new_shot);", "(pair->has_step_before ? goes_on || 1 : pair->new_shot);",
        "camera flight: a flight turned back is no cut"),
    "no camera flies past the flight limit": (
        "header", "\t\t\tspeed_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT &&\n",
        "\t\t\t(speed_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT || 1) &&\n",
        "camera flight: a steady flight is cut, or one past the flight limit is not"),
    "a followed step past the longest it took lately is a jump": (
        "header", "\t\tif (!(step <= MOTION_FOLLOWED_STEP_FLOOR ||", "\t\tif (0 && !(step <= MOTION_FOLLOWED_STEP_FLOOR ||",
        "follows host: a copy the host put 6 units away is drawn between"),
    "a followed step is judged against the longest it took lately": (
        "header", "MOTION_FOLLOWED_STEP_TIMES * root->followed_step", "0.0f * root->followed_step",
        "follows host: a fast copy is not blended once it is going"),
    "a ship in flight is a jump past the distance": (
        "header", "\telse if (far_root && !(flies && root->event != _motion_verdict_event_follows_host))\n",
        "\telse if (far_root)\n", "flight: a ship flying on at speed is not blended"),
    "a ship's first step at flight speed is a distance jump": (
        "header", "\telse if (far_root && !root->has_step_before && root->event != _motion_verdict_event_follows_host &&\n",
        "\telse if (0 && far_root && !root->has_step_before && root->event != _motion_verdict_event_follows_host &&\n",
        "flight: a ship in steady flight is blended"),
    "a ship past the flight limit flies": (
        "header", "\t\tflies = root->world_step_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT &&\n",
        "\t\tflies = 1 &&\n", "flight: a flight sped up past the limit is drawn between"),
    "a flight does not go on across a change of posing": (
        "header", "\t\tflying = !pair->posing_changed &&\n", "\t\tflying =\n",
        "camera flight: a flight goes on across a change of posing"),
    "a fast step with nothing before it is a cut": (
        "header", "(pair->has_step_before ? goes_on : pair->new_shot);", "(!pair->has_step_before || goes_on);",
        "camera flight: a fast step with nothing before it is no cut"),
    "a flight may go on by the time between the keeping frames": (
        "header", "\t\tby_time = pair->has_timed_steps && pair->timed_step_change_squared <= timed_allowed;\n", "\t\tby_time = 0 && pair->timed_step_change_squared <= timed_allowed;\n",
        "camera timed: a flight kept unevenly is cut"),
    "a flight's speed is the timed one where that is the shorter": (
        "header", "float speed_squared = pair->has_timed_steps && pair->timed_step_squared < per_tick_squared ?",
        "float speed_squared = 0 && pair->timed_step_squared < per_tick_squared ?",
        "camera timed: a step past the flight limit only as kept is a cut"),
    "the timed comparison needs timed steps": (
        "header", "\t\tby_time = pair->has_timed_steps && pair->timed_step_change_squared <= timed_allowed;\n",
        "\t\tby_time = pair->timed_step_change_squared <= timed_allowed;\n", "camera timed: steps with no time between frames are compared by it"),
    "a camera kept long ago is no history": (
        "header", "if (pair->ticks > MOTION_CAMERA_MAXIMUM_TICKS)", "if (0)",
        "camera: a pair hundreds of ticks apart is no history"),
    "a carried rider's carrier node stays where it was when the carrier glides": (
        "source", "if (carried && record->carrier_node != NONE)", "if (carried && 0)",
        "in mode (2)"),
}


def test_each_rule_has_a_case_that_fails_without_it(tmp_path, subtests):
    for name, (which, old, new, expected) in MUTATIONS.items():
        with subtests.test(name):
            folder = tmp_path / str(abs(hash(name)))
            folder.mkdir()
            result = run(folder, (which, old, new))
            assert result.returncode != 0 and expected in result.stdout, result.stdout[:2000]
