/* SPDX-License-Identifier: Apache-2.0 */
#ifndef MOTION_VERDICT_H
#define MOTION_VERDICT_H

/* Whether an object moved on from the tick before or jumped, and whether its
pose did: the one place that decides it for the frames drawn between ticks
(render_interpolation.c). Pure arithmetic on plain values, tested natively
(tools/test_motion_verdict.py).

An object has two things that can break between two ticks. Its motion: where
its root is. Its pose: where its nodes are in the root's frame. They are judged
apart, because one breaking says nothing of the other: a ship whose panels tear
off and fall behind still flies steadily, and drawn whole at the latest tick it steps thirty
times a second against a camera and a crew that are blended.

A changed pose used to be the only sign of some jumps, too: an actor put
somewhere else less than MOTION_VERDICT_ROOT_JUMP away takes a new pose on the
same tick, and so does a biped that enters a seat. So a changed pose is drawn
on the blended root only where the root plainly went on as it was going: the
same parent, a step like the tick before's, and no sharp turn. Anything else
is drawn whole at the latest tick, as before. */

/* world units (10 feet each) a root may move in one tick: well beyond any
vehicle, short of any teleport */
#define MOTION_VERDICT_ROOT_JUMP 10.0f
/* ... a node may move in the root's frame in one tick before the pose is
another one: further than any limb or part of a model moves in 33 ms, short of
the game changing a pose at once (an actor waking, a model swapped) */
#define MOTION_VERDICT_NODE_CHANGE 0.4f
/* ... a root's step may differ from the tick before's and still be the same
motion going on, when the pose changed: 3 units a second gained or lost in one
tick. More than a moving object's own acceleration; less than any relocation
that could be seen. A step that breaks by more keeps the whole-object snap */
#define MOTION_VERDICT_STEP_CHANGE 0.1f
/* ... the cosine of the turn a root may make in one tick and still be drawn
between, when the pose changed (about 15 degrees: 450 a second) */
#define MOTION_VERDICT_TURN_COSINE 0.966f

enum motion_verdict_motion
{
	_motion_verdict_continuous,
	_motion_verdict_jump,
};

enum motion_verdict_pose
{
	_motion_verdict_pose_continuous,
	_motion_verdict_pose_changed,
};

/* how the frames of the tick draw the object */
enum motion_verdict_draw
{
	_motion_verdict_draw_blend, /* every node between the two ticks */
	_motion_verdict_draw_pose_on_blended_root, /* the latest pose, carried on the root between the two ticks */
	_motion_verdict_draw_latest, /* whole, at the latest tick */
};

/* why (debug.frame_trace prints it) */
enum motion_verdict_reason
{
	_motion_verdict_reason_none,
	_motion_verdict_reason_root_distance, /* the root moved past MOTION_VERDICT_ROOT_JUMP, or to no number */
	_motion_verdict_reason_node_distance, /* a node moved past MOTION_VERDICT_NODE_CHANGE, or to no number */
	_motion_verdict_reason_parent_changed,
	_motion_verdict_reason_no_step_before, /* nothing to tell a steady step from */
	_motion_verdict_reason_step_changed,
	_motion_verdict_reason_turned,
	_motion_verdict_reason_whole_snap_setting, /* debug.pose_snap_whole */
	NUMBER_OF_MOTION_VERDICT_REASONS
};

/* what the game says it did to an object during a tick (motion_verdict_note): the callers that mean "this is somewhere
else now", never the ones that move things in the ordinary way (object_set_position is called by physics, vehicles and
every network correction) */
enum motion_verdict_event
{
	_motion_verdict_event_none,
	_motion_verdict_event_reset, /* object_reset: a script's teleport, an actor re-staged, a flag sent home */
	_motion_verdict_event_player_teleport, /* player_teleport: a checkpoint's safe place, co-op catch-up */
	_motion_verdict_event_teleporter, /* a multiplayer teleporter */
	_motion_verdict_event_debug, /* a cheat's or a test's teleport */
	NUMBER_OF_MOTION_VERDICT_EVENTS
};

static inline const char *motion_verdict_event_name(int event)
{
	static const char *const names[NUMBER_OF_MOTION_VERDICT_EVENTS] =
	{
		"none", "reset", "player teleport", "teleporter", "debug",
	};

	return (unsigned)event < NUMBER_OF_MOTION_VERDICT_EVENTS ? names[event] : "?";
}

/* what two ticks' snapshots of one object say */
struct motion_verdict_object
{
	float root_step[3]; /* the root's move from the earlier tick to the latest */
	float root_step_before[3]; /* ... and over the tick before that */
	int has_step_before;
	float root_turn_cosine; /* the least of the root's forward and up against their own a tick earlier */
	float node_move_squared; /* the furthest a node moved in the root's frame, squared */
	int parent_changed; /* what it rides is not what it rode a tick earlier */
};

struct motion_verdict
{
	enum motion_verdict_motion motion;
	enum motion_verdict_pose pose;
	enum motion_verdict_draw draw;
	enum motion_verdict_reason reason; /* of the pose's change or the jump; for a changed pose drawn whole, why whole */
};

static inline const char *motion_verdict_reason_name(enum motion_verdict_reason reason)
{
	static const char *const names[NUMBER_OF_MOTION_VERDICT_REASONS] =
	{
		"none", "root distance", "node distance", "parent changed", "no step before", "step changed", "turned",
		"whole snap setting",
	};

	return (unsigned)reason < NUMBER_OF_MOTION_VERDICT_REASONS ? names[reason] : "?";
}

/* WHOLE_SNAP (debug.pose_snap_whole): a changed pose always draws the object whole at the latest tick, as every build
before did. Every comparison is so written that a value that is not a number takes the cautious side */
static inline struct motion_verdict motion_verdict_object(struct motion_verdict_object const *object, int whole_snap)
{
	struct motion_verdict verdict = { _motion_verdict_continuous, _motion_verdict_pose_continuous,
		_motion_verdict_draw_blend, _motion_verdict_reason_none };
	float const *step = object->root_step;
	float change[3], change_squared;

	if (!(step[0] * step[0] + step[1] * step[1] + step[2] * step[2] <=
		MOTION_VERDICT_ROOT_JUMP * MOTION_VERDICT_ROOT_JUMP))
	{
		verdict.motion = _motion_verdict_jump;
		verdict.draw = _motion_verdict_draw_latest;
		verdict.reason = _motion_verdict_reason_root_distance;
		return verdict;
	}
	if (object->node_move_squared <= MOTION_VERDICT_NODE_CHANGE * MOTION_VERDICT_NODE_CHANGE)
		return verdict;

	verdict.pose = _motion_verdict_pose_changed;
	verdict.draw = _motion_verdict_draw_latest;
	change[0] = step[0] - object->root_step_before[0];
	change[1] = step[1] - object->root_step_before[1];
	change[2] = step[2] - object->root_step_before[2];
	change_squared = change[0] * change[0] + change[1] * change[1] + change[2] * change[2];
	if (whole_snap)
		verdict.reason = _motion_verdict_reason_whole_snap_setting;
	else if (object->parent_changed)
		verdict.reason = _motion_verdict_reason_parent_changed;
	else if (!object->has_step_before)
		verdict.reason = _motion_verdict_reason_no_step_before;
	else if (!(change_squared <= MOTION_VERDICT_STEP_CHANGE * MOTION_VERDICT_STEP_CHANGE))
		verdict.reason = _motion_verdict_reason_step_changed;
	else if (!(object->root_turn_cosine >= MOTION_VERDICT_TURN_COSINE))
		verdict.reason = _motion_verdict_reason_turned;
	else
	{
		verdict.draw = _motion_verdict_draw_pose_on_blended_root;
		verdict.reason = _motion_verdict_reason_node_distance;
	}
	return verdict;
}

#endif
