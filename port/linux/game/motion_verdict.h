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
/* ... but a root that went on from a step before it at a step like it flies, up to this far in a tick: the most any
camera follows one (the cutscene census of every campaign map measured 27 at the fastest, d40; the shortest leaps nobody
noted were 60 to 82, d20). The share a step may change by is the camera's, so a subject and its camera agree */
#define MOTION_CAMERA_FLIGHT_LIMIT 50.0f
#define MOTION_CAMERA_STEP_CONTINUES 0.5f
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

#include "../include/motion_verdict_event.h"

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

/* The guard on a changed pose: whether the root plainly went on as it was going (the same parent, a step like the tick
before's, no sharp turn), so that the latest pose may be carried on the root between the ticks. Returns
_motion_verdict_reason_none when it did, else why not. Both verdicts below read it. Every comparison is so written
that a value that is not a number takes the cautious side */
static inline enum motion_verdict_reason motion_verdict_root_guard(struct motion_verdict_object const *object)
{
	float change[3], change_squared;

	change[0] = object->root_step[0] - object->root_step_before[0];
	change[1] = object->root_step[1] - object->root_step_before[1];
	change[2] = object->root_step[2] - object->root_step_before[2];
	change_squared = change[0] * change[0] + change[1] * change[1] + change[2] * change[2];
	if (object->parent_changed)
		return _motion_verdict_reason_parent_changed;
	if (!object->has_step_before)
		return _motion_verdict_reason_no_step_before;
	if (!(change_squared <= MOTION_VERDICT_STEP_CHANGE * MOTION_VERDICT_STEP_CHANGE))
		return _motion_verdict_reason_step_changed;
	if (!(object->root_turn_cosine >= MOTION_VERDICT_TURN_COSINE))
		return _motion_verdict_reason_turned;
	return _motion_verdict_reason_none;
}

/* WHOLE_SNAP (debug.pose_snap_whole): a changed pose always draws the object whole at the latest tick, as every build
before did. Every comparison is so written that a value that is not a number takes the cautious side */
static inline struct motion_verdict motion_verdict_object(struct motion_verdict_object const *object, int whole_snap)
{
	struct motion_verdict verdict = { _motion_verdict_continuous, _motion_verdict_pose_continuous,
		_motion_verdict_draw_blend, _motion_verdict_reason_none };
	float const *step = object->root_step;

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
	verdict.reason = whole_snap ? _motion_verdict_reason_whole_snap_setting : motion_verdict_root_guard(object);
	if (verdict.reason == _motion_verdict_reason_none)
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
/* A client's copy that is put where the host has it steps unevenly (two ticks' worth, then none), so its step is not
judged against the one before but against the longest it took lately. Past this many times that, and past the floor, the
host put the object somewhere else: the relocation is noted only on the host. The floor is what six ticks without an
update make of an actor's run. The longest fades by the share a tick, so it stands over a gap of five ticks, and what
goes on at the new speed is motion again */
#define MOTION_FOLLOWED_STEP_TIMES 3.0f
#define MOTION_FOLLOWED_STEP_FLOOR 2.0f
#define MOTION_FOLLOWED_STEP_KEPT 0.8f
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
	float followed_step; /* the longest step it took lately, faded (MOTION_FOLLOWED_STEP_KEPT) */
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

/* how much a step may change from the step before it and still be the same movement going on: SHARE of the longer of
the two (squared), and never less than FLOOR (a step that small is no change worth a verdict). A value that is not a
number gives the floor, the cautious side */
static inline float motion_step_allowed(float step_squared, float before_squared, float share, float floor)
{
	float longer = step_squared >= before_squared ? step_squared : before_squared;
	float allowed = share * share * longer;

	return allowed >= floor * floor ? allowed : floor * floor;
}

/* how far the root went over the tick, in the frame it moves in */
static inline float motion_record_step_length(struct motion_record_root const *root)
{
	return sqrtf(root->step[0] * root->step[0] + root->step[1] * root->step[1] + root->step[2] * root->step[2]);
}

/* the longest step it took lately, with the latest tick's: what the next tick's followed_step is */
static inline float motion_record_followed_step(struct motion_record_root const *root)
{
	float step = motion_record_step_length(root);
	float kept = root->followed_step * MOTION_FOLLOWED_STEP_KEPT;

	return step > kept ? step : kept;
}

/* (every comparison so written that a value that is not a number is a jump) */
static inline struct motion_record_motion motion_record_root(struct motion_record_root const *root)
{
	struct motion_record_motion result = { _motion_verdict_jump, _motion_verdict_reason_none };
	float change[3], change_squared = 0.0f, before_squared = 0.0f, step_squared = 0.0f;
	int far_root = !(root->world_step_squared <= MOTION_VERDICT_ROOT_JUMP * MOTION_VERDICT_ROOT_JUMP);
	int flies = 0;

	if (root->has_step_before)
	{
		change[0] = root->step[0] - root->step_before[0];
		change[1] = root->step[1] - root->step_before[1];
		change[2] = root->step[2] - root->step_before[2];
		change_squared = change[0] * change[0] + change[1] * change[1] + change[2] * change[2];
		before_squared = root->step_before[0] * root->step_before[0] + root->step_before[1] * root->step_before[1] +
			root->step_before[2] * root->step_before[2];
		step_squared = root->step[0] * root->step[0] + root->step[1] * root->step[1] + root->step[2] * root->step[2];
		/* (past the distance it is a jump unless it flies on: a step before it and a step like it, up to the limit a
		camera follows one at, so that what a flying camera follows and the camera go on the same way) */
		flies = root->world_step_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT &&
			change_squared <= motion_step_allowed(step_squared, before_squared, MOTION_CAMERA_STEP_CONTINUES,
			MOTION_VERDICT_STEP_JUMP);
	}

	if (root->event != _motion_verdict_event_none && root->event != _motion_verdict_event_follows_host)
		result.reason = _motion_verdict_reason_event;
	else if (root->unwritten_on_carrier)
		result.motion = _motion_verdict_continuous;
	else if (root->unwritten_before)
		result.reason = _motion_verdict_reason_first_step;
	else if (far_root && !root->has_step_before && root->event != _motion_verdict_event_follows_host &&
		root->world_step_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT)
	{
		/* (a first step at a flight's speed is a jump like any first step, but it is a step: what goes on from it at
		that speed flies) */
		result.reason = _motion_verdict_reason_first_step;
	}
	else if (far_root && !(flies && root->event != _motion_verdict_event_follows_host))
		result.reason = _motion_verdict_reason_root_distance;
	else if (root->event == _motion_verdict_event_follows_host)
	{
		float step = motion_record_step_length(root);

		if (!(step <= MOTION_FOLLOWED_STEP_FLOOR || step <= MOTION_FOLLOWED_STEP_TIMES * root->followed_step))
			result.reason = _motion_verdict_reason_step_jump;
		else
			result.motion = _motion_verdict_continuous;
	}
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
	else if (far_root ? !flies : !(change_squared <= MOTION_VERDICT_STEP_JUMP * MOTION_VERDICT_STEP_JUMP))
		result.reason = _motion_verdict_reason_step_jump;
	else
		result.motion = _motion_verdict_continuous;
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

/* how the tick's frames draw an object the record judged. CARRIER_DRAWN: how what it rides is drawn where it rides it:
0 between the two ticks; 1 at the latest tick's place in the world (it jumped, or what it rides did, or its pose
changed on a root the guard would not carry it on); 2 at the latest tick's place on something drawn between the ticks
(it jumped on a steady carrier of its own, or the node ridden is one whose pose changed, drawn at the latest pose on
the blended root). ON_CARRIER: it rides something the tick has a record of. NODES_CHANGED: some node's pose changed.
OBJECT: the two snapshots' root, for the guard (node_move_squared is not read).
_motion_verdict_draw_pose_on_blended_root here draws the changed nodes at the latest pose on the root between the
ticks and blends the rest */
static inline struct motion_verdict motion_record_draw(struct motion_record_motion own, int carrier_drawn,
	int on_carrier, int nodes_changed, struct motion_verdict_object const *object)
{
	struct motion_verdict verdict = { _motion_verdict_continuous, _motion_verdict_pose_continuous,
		_motion_verdict_draw_blend, _motion_verdict_reason_none };

	if (own.motion == _motion_verdict_jump || carrier_drawn)
	{
		verdict.motion = _motion_verdict_jump;
		verdict.draw = _motion_verdict_draw_latest;
		verdict.reason = own.motion == _motion_verdict_jump ? own.reason : _motion_verdict_reason_carrier;
	}
	else if (nodes_changed)
	{
		verdict.pose = _motion_verdict_pose_changed;
		verdict.reason = motion_verdict_root_guard(object);
		verdict.draw = _motion_verdict_draw_latest;
		if (verdict.reason == _motion_verdict_reason_none)
		{
			verdict.draw = _motion_verdict_draw_pose_on_blended_root;
			verdict.reason = _motion_verdict_reason_node_step;
		}
	}
	/* whatever puts it whole at the latest tick: the latest tick's place is a
	place on the carrier, as this frame draws the carrier (a carrier drawn in
	the world at the latest tick has its riders there too, to the bit) */
	if (verdict.draw == _motion_verdict_draw_latest && on_carrier && carrier_drawn != 1)
		verdict.draw = _motion_verdict_draw_latest_on_carrier;
	return verdict;
}

/* ---------- the camera

The observer is posed once a frame, after the frame's ticks, so a camera is
kept on the first frame drawn after a tick and its two kept samples may lie
more than one tick apart (a frame that ran two ticks). The pair is judged
once, when the later sample is kept, and the answer holds for every frame
drawn between them: a cut is drawn as the live observer, anything else is
blended.

A camera rides what the game poses it from (render_interpolation.c's
camera_carrier: the player's unit, the body a dead camera watches, the object
a script set it beside). Both kept on one carrier, the pair is judged by the
camera's place from the carrier, so a carrier's speed is no cut of the
camera's and a cut made beside a steady carrier still is one; and the frames
draw it from the carrier as they draw the carrier. A carrier that jumped cuts
the camera, whatever the camera's own step.

The order of the rules: nothing kept, or kept too long ago; the carrier's
jump; the camera's own events, which the game notes where it means another
shot (motion_camera_note); and last the camera's step, the fallback for
whatever nobody noted. The step is judged as an object's root is: not by how
far it went alone, but against the step before it, so a camera flying fast
and steadily is motion and a break in its step is the cut. */

/* a camera cut: a move or a turn in one tick (33 ms) that no player's camera
makes, and no script's from rest */
#define MOTION_CAMERA_CUT_DISTANCE 3.0f
#define MOTION_CAMERA_CUT_COSINE 0.5f
/* A step past MOTION_CAMERA_CUT_DISTANCE is still motion when it goes on from
the step before it: a script's camera flies at 3 to 27 units a tick for
seconds on end (the ends of a10, c20 and d40), and each tick of that is no
cut. It goes on when the two steps (per tick, as vectors) differ by no more
than MOTION_CAMERA_CUT_DISTANCE, or by this share of the longer one. The
share is for the sampling: a script's camera moves every frame and is kept
on the first frame after a tick, a frame's time early or late, so at 21
units a tick consecutive steps were seen from 16 to 26 units (0.38 of the
longer, at 120 frames a second; at 60 a frame comes up to twice as late).

So the two steps are compared a second way as well, each divided by the game
time between the two frames that kept its samples (the ticks between them,
and how far into its tick each frame was): a camera that moves every frame
then makes the same step however unevenly it was kept. A flight goes on when
either comparison says so; the share is what is left for a camera that
really changes speed */
/* The least game time, in ticks, between the two frames that kept a pair for
its step to be divided by that time. A frame at the very end of one tick and
the next at the very start of the following one keep two samples no time
apart: the step divided by nothing is no speed (and stored, it would make
the next pair's comparison say yes to anything). A quarter of a tick is half
of the least a frame-rate of 60 leaves between such frames */
#define MOTION_CAMERA_KEPT_APART_MINIMUM 0.25f
/* ... and no camera flies this far in a tick, whatever went before. Between
the two things the cutscene census of every campaign map measured: the
fastest flight was 27 units a tick (the end of d40), and the shortest leaps
nobody noted were 60 to 82 units (d20) */
/* the share of the longer timed step the timed step may change by: kept at any time of a tick the steps divided by their
time are alike to within sampling noise, while a once-a-tick camera whose step tripled shows 0.37 */
#define MOTION_CAMERA_TIMED_STEP_CONTINUES 0.3f
/* the most ticks two kept samples may lie apart and still be read as one
motion: a frame that ran four ticks is a hitch of an eighth of a second, and
past three ticks the turn limit is half a circle and tests nothing. Farther
apart (the camera was not drawn for a while: a loading screen, a menu) the
earlier sample is no history */
#define MOTION_CAMERA_MAXIMUM_TICKS 4

enum motion_camera_draw
{
	_motion_camera_draw_blend = 0,
	/* nothing was kept before */
	_motion_camera_draw_first,
	/* what was kept before is too old to be this motion's start */
	_motion_camera_draw_no_history,
	_motion_camera_draw_cut_distance,
	_motion_camera_draw_cut_turn,
	/* what it rides jumped (the object's verdict) */
	_motion_camera_draw_cut_carrier,
	/* the game said this is another shot (motion_camera_note) */
	_motion_camera_draw_cut_event,
	NUMBER_OF_MOTION_CAMERA_DRAWS
};

static inline const char *motion_camera_draw_name(int draw)
{
	static const char *const names[NUMBER_OF_MOTION_CAMERA_DRAWS] =
		{ "blend", "first", "no-history", "cut-distance", "cut-turn", "cut-carrier", "cut-event" };

	return draw >= 0 && draw < NUMBER_OF_MOTION_CAMERA_DRAWS ? names[draw] : "?";
}

/* a cut, as against a camera with nothing kept to blend from */
static inline int motion_camera_draw_is_cut(int draw)
{
	return draw == _motion_camera_draw_cut_distance || draw == _motion_camera_draw_cut_turn ||
		draw == _motion_camera_draw_cut_carrier || draw == _motion_camera_draw_cut_event;
}

/* a cut the record was told of: the game's event, or the carrier's jump. The
camera kept after it is a shot's first, and its first step has nothing before
it to break from. (Not a camera with nothing kept or kept too long ago: that
is missing data, and says nothing of what the camera did) */
static inline int motion_camera_draw_is_noted_cut(int draw)
{
	return draw == _motion_camera_draw_cut_event || draw == _motion_camera_draw_cut_carrier;
}

/* the pair made a step that the next pair's may go on from: one camera's
move from one kept place to the next, blended or cut by the step itself. Not
the way from one shot to another, nor a pair with nothing before it */
static inline int motion_camera_draw_made_step(int draw)
{
	return draw == _motion_camera_draw_blend || draw == _motion_camera_draw_cut_distance ||
		draw == _motion_camera_draw_cut_turn;
}

static inline const char *motion_camera_event_name(int event)
{
	static const char *const names[NUMBER_OF_MOTION_CAMERA_EVENTS] =
	{
		"none", "script set", "script animation", "script first person", "script dead", "director", "loaded",
	};

	return (unsigned)event < NUMBER_OF_MOTION_CAMERA_EVENTS ? names[event] : "?";
}

/* two kept cameras */
struct motion_camera_pair
{
	int has_previous;
	/* game ticks from the earlier sample to the later (1 or more) */
	long ticks;
	/* what the later rides jumped in its latest tick, or is in its first */
	int carrier_jumped;
	/* the game noted a camera event since the earlier was kept (enum
	motion_camera_event; none is 0) */
	int event;
	/* the earlier to the later: the distance squared (between their places
	from the carrier, when one carrier has both), and the cosine of the
	turn between their facings (both holding the same head yaw) */
	float step_squared;
	float turn_cosine;
	/* one posed from the player's facing and the other not (a respawn, a
	seat taken or left, a cutscene's start or end) */
	int posing_changed;
	/* the pair kept before this one made a step in the same frame (the world,
	or the same carrier): its length per tick squared, and how far this
	pair's step per tick is from it, squared (as vectors) */
	int has_step_before;
	float step_before_squared;
	float step_change_squared;
	/* the same three with each step divided by the game time between the two
	frames that kept its samples, where both pairs have that time */
	int has_timed_steps;
	float timed_step_squared;
	float timed_step_before_squared;
	float timed_step_change_squared;
	/* the pair kept before this one was a cut the record was told of
	(motion_camera_draw_is_noted_cut): this pair's step is the first of a new
	shot */
	int new_shot;
};

/* which comparison said a step past MOTION_CAMERA_CUT_DISTANCE was a flight
(debug.frame_trace prints it) */
enum motion_camera_flight
{
	_motion_camera_flight_none = 0, /* no long step, or a cut */
	_motion_camera_flight_by_tick, /* it goes on from the step before, per tick */
	_motion_camera_flight_by_time, /* ... only by the game time between the keeping frames */
	_motion_camera_flight_by_both,
	_motion_camera_flight_new_shot, /* the first step of a shot the record was told of */
	NUMBER_OF_MOTION_CAMERA_FLIGHTS
};

static inline const char *motion_camera_flight_name(int flight)
{
	static const char *const names[NUMBER_OF_MOTION_CAMERA_FLIGHTS] = { "none", "tick", "time", "both", "new-shot" };

	return (unsigned)flight < NUMBER_OF_MOTION_CAMERA_FLIGHTS ? names[flight] : "?";
}

struct motion_camera_step
{
	enum motion_camera_draw draw;
	/* how far the earlier sample is moved toward the later before it is
	blended, so that the two lie one tick apart as every object's snapshots
	do: (ticks - 1) / ticks, 0 for a pair one tick apart */
	float previous_share;
	enum motion_camera_flight flight;
};

/* The step is judged per tick: samples two ticks apart may lie twice as far
apart and turn twice as far as samples one tick apart, so a frame that ran
two ticks neither cuts a camera moving 2 units a tick nor hides a jump.

A pair across a change of posing is two cameras, not one camera's motion: it
is held to one tick's limits however many ticks apart, and the earlier is
left where it was kept (a respawn on a frame that ran two ticks cuts, as on
any other frame).

(So written that a distance or a turn that is no number cuts.) */
static inline struct motion_camera_step motion_camera_pair(struct motion_camera_pair const *pair)
{
	struct motion_camera_step step = { _motion_camera_draw_blend, 0.0f, _motion_camera_flight_none };
	float ticks = 1.0f;
	float turn;

	if (!pair->has_previous)
	{
		step.draw = _motion_camera_draw_first;
		return step;
	}
	if (pair->ticks > MOTION_CAMERA_MAXIMUM_TICKS)
	{
		step.draw = _motion_camera_draw_no_history;
		return step;
	}
	if (pair->carrier_jumped)
	{
		step.draw = _motion_camera_draw_cut_carrier;
		return step;
	}
	/* the camera's own events next, before its step: a script's cut to a
	shot close by, or across a frame that ran several ticks, is a cut
	however small the step per tick */
	if (pair->event != _motion_camera_event_none)
	{
		step.draw = _motion_camera_draw_cut_event;
		return step;
	}
	if (pair->ticks > 1 && !pair->posing_changed)
		ticks = (float)pair->ticks;
	if (!(pair->step_squared <= MOTION_CAMERA_CUT_DISTANCE * MOTION_CAMERA_CUT_DISTANCE * ticks * ticks))
	{
		/* further than a camera goes from rest: a cut, unless it is a flight
		going on (the step before it was much the same step) or setting out
		(the first step of a shot the game said was new: there is nothing
		before it to break from). A pair across a change of posing is two
		cameras and goes on from nothing */
		float per_tick_squared = pair->step_squared / (ticks * ticks);
		float allowed = motion_step_allowed(per_tick_squared, pair->step_before_squared,
			MOTION_CAMERA_STEP_CONTINUES, MOTION_CAMERA_CUT_DISTANCE);
		float timed_allowed = motion_step_allowed(pair->timed_step_squared, pair->timed_step_before_squared,
			MOTION_CAMERA_TIMED_STEP_CONTINUES, MOTION_CAMERA_CUT_DISTANCE);
		/* (how fast it flies: by the time between the keeping frames where that is known, since a frame kept late
		makes the step as kept longer than the camera's speed) */
		float speed_squared = pair->has_timed_steps && pair->timed_step_squared < per_tick_squared ?
			pair->timed_step_squared : per_tick_squared;
		int by_tick, by_time, goes_on, flying;

		/* (by the ticks, or by the time between the frames that kept them) */
		by_tick = pair->step_change_squared <= allowed;
		by_time = pair->has_timed_steps && pair->timed_step_change_squared <= timed_allowed;
		goes_on = by_tick || by_time;
		flying = !pair->posing_changed &&
			speed_squared <= MOTION_CAMERA_FLIGHT_LIMIT * MOTION_CAMERA_FLIGHT_LIMIT &&
			(pair->has_step_before ? goes_on : pair->new_shot);
		if (!flying)
		{
			step.draw = _motion_camera_draw_cut_distance;
			return step;
		}
		step.flight = !pair->has_step_before ? _motion_camera_flight_new_shot :
			by_tick && by_time ? _motion_camera_flight_by_both :
			by_tick ? _motion_camera_flight_by_tick : _motion_camera_flight_by_time;
	}
	/* (an angle, so that it divides by the ticks; a cosine past 1 by rounding is no turn) */
	turn = acosf(pair->turn_cosine > 1.0f ? 1.0f : pair->turn_cosine < -1.0f ? -1.0f : pair->turn_cosine);
	if (!(turn <= acosf(MOTION_CAMERA_CUT_COSINE) * ticks))
	{
		step.draw = _motion_camera_draw_cut_turn;
		return step;
	}
	step.previous_share = (ticks - 1.0f) / ticks;
	return step;
}

#endif
