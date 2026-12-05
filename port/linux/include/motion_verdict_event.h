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

#endif
