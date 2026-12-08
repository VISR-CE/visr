/* SPDX-License-Identifier: Apache-2.0 */
#ifndef MOTION_VERDICT_EVENT_H
#define MOTION_VERDICT_EVENT_H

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

/* the game did EVENT to the object during this tick (port/linux/game/render_interpolation.c) */
void motion_verdict_note(long object_index, int event);

/* what the game says it did to a camera (motion_camera_note): the callers that mean "this is another shot now", never
the ones that move a camera in the ordinary way (a script's camera with a transition time glides, and so does the
director's change between first person and a seat's camera). A script's are noted only while the camera is the
script's (camera_control) */
enum motion_camera_event
{
	_motion_camera_event_none,
	/* camera_set or camera_set_relative with no transition time: a script's cut. (Not the camera point given by
	value, scripted_camera_set_camera_point_relative: no script calls it, and its callers move one camera with it
	every tick) */
	_motion_camera_event_script_set,
	_motion_camera_event_script_animation, /* camera_set_animation: a new animated shot */
	_motion_camera_event_script_first_person, /* camera_set_first_person: a script puts the camera in a unit's head */
	_motion_camera_event_script_dead, /* camera_set_dead: a script puts the camera about a unit's body */
	/* the director gave a player another camera without a glide: camera_control taking the camera or handing it
	back, a level's first camera, a perspective forced after a dead camera. The same camera set again is no event */
	_motion_camera_event_director,
	/* a saved game was loaded (a checkpoint reverted to, a saved game opened): every camera is where the save has
	it, though the director runs the same camera as before and the save may be a step away */
	_motion_camera_event_loaded,
	NUMBER_OF_MOTION_CAMERA_EVENTS
};

/* the game did EVENT to the local player's camera (NONE: to every local player's), in a tick or between two: the
camera kept after it is not blended from the one kept before (port/linux/game/render_interpolation.c) */
void motion_camera_note(short local_player_index, int event);

#endif
