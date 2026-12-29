/* Where a sound's obstruction is judged from in head-tracked stereo
(source/sound/game_sound.c, compute_sound_obstruction). HEAD mode's eyes sit
on either side of the head, which leans and stands apart from the game's
camera (the character's eye); the ray, the cluster distance and the PVS lookup
start from the head, the midpoint of the eyes, unless the head is outside the
level or the line from the game's eye to it is blocked (a head poked through a
wall, a door or a crate), where they start from the game's eye as in flat play.
Plain C, so a host-side test can check it (port/ios/tests/sound_obstruction_head_probe.c). */
#ifndef SOUND_HEAD_H
#define SOUND_HEAD_H

#include "halo_stereo.h"

/* 1 while the frame's eyes are a head's (HEAD mode, stereo this frame) */
static inline int sound_head_active(const struct halo_stereo_frame *frame)
{
	return frame->mode == HALO_STEREO_HEAD && frame->eye_count == 2;
}

/* the head's world position: the camera's, moved by the midpoint of the eyes'
offsets (right, up and back in the camera's frame; forward is unit, up need only be
off it, as the render's eye cameras take theirs) */
static inline void sound_head_position(const struct halo_stereo_frame *frame, const float camera_position[3],
	const float forward[3], const float up[3], float head_position[3])
{
	float right[3], true_up[3], length, offset[3];
	int axis;

	right[0] = forward[1] * up[2] - forward[2] * up[1];
	right[1] = forward[2] * up[0] - forward[0] * up[2];
	right[2] = forward[0] * up[1] - forward[1] * up[0];
	length = right[0] * right[0] + right[1] * right[1] + right[2] * right[2];
	if (length > 0.0f)
	{
		float scale = 1.0f / __builtin_sqrtf(length);

		for (axis = 0; axis < 3; axis++)
			right[axis] *= scale;
	}
	true_up[0] = right[1] * forward[2] - right[2] * forward[1];
	true_up[1] = right[2] * forward[0] - right[0] * forward[2];
	true_up[2] = right[0] * forward[1] - right[1] * forward[0];
	for (axis = 0; axis < 3; axis++)
		offset[axis] = 0.5f * (frame->eyes[0].offset[axis] + frame->eyes[1].offset[axis]);
	for (axis = 0; axis < 3; axis++)
		head_position[axis] = camera_position[axis] + right[axis] * offset[0] + true_up[axis] * offset[1] -
			forward[axis] * offset[2];
}

/* 1 if the obstruction starts from the head: it is the listener, in the level
(a cluster), and the game's eye sees it */
static inline int sound_obstruction_from_head(int head_active, int head_in_level, int eye_to_head_blocked)
{
	return head_active && head_in_level && !eye_to_head_blocked;
}

#endif
