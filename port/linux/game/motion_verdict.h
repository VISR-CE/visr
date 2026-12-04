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
	/* whole, where the latest tick has it on what it rides, the carrier drawn
	where it is between the two ticks: a rider that jumped by itself keeps
	its place on a carrier that did not */
	_motion_verdict_draw_latest_on_carrier,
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
	_motion_verdict_reason_event, /* the game said it put the object somewhere else (motion_verdict_note) */
	_motion_verdict_reason_step_jump, /* its step broke from the tick before's by more than anything physical does */
	_motion_verdict_reason_carrier, /* what it rides, or what that rides, jumped */
	_motion_verdict_reason_node_step, /* a node's step broke from the tick before's, or its first was a leap */
	_motion_verdict_reason_first_step, /* its first step was further than anything starts out */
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
	/* not a relocation: a network client put its copy exactly where the host
	has it (an unsteered vehicle, anything in a co-op cutscene). Its steps are
	the host's as the updates arrive, two ticks' worth and then none, so they
	say nothing: only the cap judges it. Any relocation noted the same tick
	stands */
	_motion_verdict_event_follows_host,
	NUMBER_OF_MOTION_VERDICT_EVENTS
};

static inline const char *motion_verdict_event_name(int event)
{
	static const char *const names[NUMBER_OF_MOTION_VERDICT_EVENTS] =
	{
		"none", "reset", "player teleport", "teleporter", "debug", "follows host",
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
		"whole snap setting", "event", "step jump", "carrier", "node step", "first step",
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

/* ---------- the record: one verdict a tick an object, from its steps

Distance from the tick before says little: a ship flies 0.8 units a tick and a
script puts an actor 0.7 units away. What tells them apart is whether the step
is like the step before it, in the frame the object moves in: its carrier's
when it rides one (a rider keeps its seat however the vehicle moves), else its
own of a tick before (a steady turn is a steady step).

The margins are from a census of every changed step over the campaign's
openings and cutscenes, three combat replays and a co-op pair (about 250,000
ticks): nothing physical changed a root's step by more than 0.5 units in a
tick (landings, melee, blasts, collisions), and no relocation the game did not
announce moved less than 4. */

/* ... a root's step may differ from the tick before's and still be motion */
#define MOTION_VERDICT_STEP_JUMP 1.0f
/* ... a root with no step before it may differ from the velocity the game
gives the object and still be setting out. What has no history is taken to
have been moving as the game says it moves: at rest, for an object made in one
tick and placed in the next (a spawn, a crew seated as a level loads: 2 units
in the census), which so does not slide there; at its own speed, for a bolt
that leaves a muzzle, which is drawn between its ticks from the second on */
#define MOTION_VERDICT_FIRST_STEP MOTION_VERDICT_STEP_JUMP
/* ... a node's step in the root's frame may differ from the tick before's and
still be the same pose moving (the census's largest was 0.68, once) */
#define MOTION_VERDICT_NODE_STEP_CHANGE 0.6f

/* an object's root over the latest tick */
struct motion_record_root
{
	int event; /* enum motion_verdict_event: what the game said it did */
	float world_step_squared; /* how far the root went, in the world */
	float step[3]; /* ... and its step in the frame it moves in */
	float step_expected[3]; /* ... what the game says it moves a tick, in that frame (nothing, on a carrier) */
	int has_step_before; /* the tick before made a step in the same frame, and was no jump */
	float step_before[3];
	/* it rides a carrier and the tick did not write its nodes (a holstered
	weapon nothing draws): where it is against its carrier means nothing, and
	it goes where the carrier goes */
	int unwritten_on_carrier;
	int unwritten_before; /* ... and it was so a tick before: written again now, it is found where it had not been */
};

struct motion_record_motion
{
	enum motion_verdict_motion motion;
	enum motion_verdict_reason reason;
};

/* (every comparison so written that a value that is not a number is a jump) */
static inline struct motion_record_motion motion_record_root(struct motion_record_root const *root)
{
	struct motion_record_motion result = { _motion_verdict_jump, _motion_verdict_reason_none };
	float change[3];

	if (root->event != _motion_verdict_event_none && root->event != _motion_verdict_event_follows_host)
		result.reason = _motion_verdict_reason_event;
	else if (root->unwritten_on_carrier)
		result.motion = _motion_verdict_continuous;
	else if (root->unwritten_before)
		result.reason = _motion_verdict_reason_first_step;
	else if (!(root->world_step_squared <= MOTION_VERDICT_ROOT_JUMP * MOTION_VERDICT_ROOT_JUMP))
		result.reason = _motion_verdict_reason_root_distance;
	else if (root->event == _motion_verdict_event_follows_host)
		result.motion = _motion_verdict_continuous;
	else if (!root->has_step_before)
	{
		change[0] = root->step[0] - root->step_expected[0];
		change[1] = root->step[1] - root->step_expected[1];
		change[2] = root->step[2] - root->step_expected[2];
		if (!(change[0] * change[0] + change[1] * change[1] + change[2] * change[2] <=
			MOTION_VERDICT_FIRST_STEP * MOTION_VERDICT_FIRST_STEP))
		{
			result.reason = _motion_verdict_reason_first_step;
		}
		else
			result.motion = _motion_verdict_continuous;
	}
	else
	{
		change[0] = root->step[0] - root->step_before[0];
		change[1] = root->step[1] - root->step_before[1];
		change[2] = root->step[2] - root->step_before[2];
		if (!(change[0] * change[0] + change[1] * change[1] + change[2] * change[2] <=
			MOTION_VERDICT_STEP_JUMP * MOTION_VERDICT_STEP_JUMP))
		{
			result.reason = _motion_verdict_reason_step_jump;
		}
		else
			result.motion = _motion_verdict_continuous;
	}
	return result;
}

/* whether a node's pose changed: its step in the root's frame against the
tick before's, or, with none before, a first step no limb makes from rest */
static inline int motion_record_node_changed(float const *step, int has_step_before, float const *step_before)
{
	float change[3];

	if (!has_step_before)
	{
		return !(step[0] * step[0] + step[1] * step[1] + step[2] * step[2] <=
			MOTION_VERDICT_NODE_CHANGE * MOTION_VERDICT_NODE_CHANGE);
	}
	change[0] = step[0] - step_before[0];
	change[1] = step[1] - step_before[1];
	change[2] = step[2] - step_before[2];
	return !(change[0] * change[0] + change[1] * change[1] + change[2] * change[2] <=
		MOTION_VERDICT_NODE_STEP_CHANGE * MOTION_VERDICT_NODE_STEP_CHANGE);
}

/* how the tick's frames draw an object the record judged. CARRIER_JUMPED: what
carries it, or what that rides, jumped (1: and is drawn at the latest tick's
place in the world; 2: and is drawn at the latest tick's place on its own
carrier, which went on steadily). ON_CARRIER: it rides something the
tick has a record of. NODES_CHANGED: some node's pose changed. OBJECT: the two
snapshots' root, for the guard that keeps a changed pose whole when the root
did not plainly go on as it was going (node_move_squared is not read).
_motion_verdict_draw_pose_on_blended_root here draws the changed nodes at the
latest pose on the root between the ticks and blends the rest */
static inline struct motion_verdict motion_record_draw(struct motion_record_motion own, int carrier_jumped,
	int on_carrier, int nodes_changed, struct motion_verdict_object const *object)
{
	struct motion_verdict verdict = { _motion_verdict_continuous, _motion_verdict_pose_continuous,
		_motion_verdict_draw_blend, _motion_verdict_reason_none };

	if (own.motion == _motion_verdict_jump || carrier_jumped)
	{
		verdict.motion = _motion_verdict_jump;
		verdict.draw = _motion_verdict_draw_latest;
		verdict.reason = own.motion == _motion_verdict_jump ? own.reason : _motion_verdict_reason_carrier;
	}
	else if (nodes_changed)
	{
		struct motion_verdict_object guarded = *object;

		guarded.node_move_squared = 4.0f * MOTION_VERDICT_NODE_CHANGE * MOTION_VERDICT_NODE_CHANGE;
		verdict = motion_verdict_object(&guarded, 0);
		if (verdict.draw == _motion_verdict_draw_pose_on_blended_root)
			verdict.reason = _motion_verdict_reason_node_step;
	}
	/* whatever puts it whole at the latest tick: the latest tick's place is a
	place on the carrier, as this frame draws the carrier (a carrier drawn in
	the world at the latest tick has its riders there too, to the bit) */
	if (verdict.draw == _motion_verdict_draw_latest && on_carrier && carrier_jumped != 1)
		verdict.draw = _motion_verdict_draw_latest_on_carrier;
	return verdict;
}

#endif
