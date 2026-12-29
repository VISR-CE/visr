/* Where a sound's obstruction starts in head-tracked stereo (port/linux/src/sound_head.h):
the head, the midpoint of the eyes, unless it is outside the level or the game's eye
cannot see it. Flat play and the other stereo modes keep the game's eye. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "sound_head.h"

static int failures;

static void check(int ok, const char *what)
{
	if (!ok)
	{
		printf("FAIL: %s\n", what);
		failures++;
	}
}

static int near(float a, float b)
{
	return fabsf(a - b) < 1e-5f;
}

int main(void)
{
	struct halo_stereo_frame frame;
	float camera[3] = { 10.0f, 20.0f, 30.0f };
	float forward[3] = { 1.0f, 0.0f, 0.0f };
	float up[3] = { 0.0f, 0.0f, 1.0f };
	float head[3];

	memset(&frame, 0, sizeof(frame));
	check(!sound_head_active(&frame), "no eyes: flat play");
	frame.mode = HALO_STEREO_HEAD;
	check(!sound_head_active(&frame), "HEAD mode without eyes this frame (split screen) is flat");
	frame.eye_count = 2;
	check(sound_head_active(&frame), "HEAD mode with eyes");
	frame.mode = HALO_STEREO_SCREEN;
	check(!sound_head_active(&frame), "SCREEN mode keeps the game's eye");
	frame.mode = HALO_STEREO_HEAD;

	/* the head 0.4 right of the eye, 0.1 up, 0.2 back; eyes 0.06 either side of it */
	frame.eyes[0].offset[0] = 0.4f - 0.06f;
	frame.eyes[1].offset[0] = 0.4f + 0.06f;
	frame.eyes[0].offset[1] = frame.eyes[1].offset[1] = 0.1f;
	frame.eyes[0].offset[2] = frame.eyes[1].offset[2] = 0.2f;

	/* looking along +x with up +z: right = forward x up = (0,-1,0) */
	sound_head_position(&frame, camera, forward, up, head);
	check(near(head[0], 10.0f - 0.2f), "back is behind the look");
	check(near(head[1], 20.0f - 0.4f), "right is -y when facing +x");
	check(near(head[2], 30.0f + 0.1f), "up is up");

	/* turned to +y with a tilted up: right = (1,0,0), and the up the offset uses is the
	perpendicular to forward, not the tilted vector */
	{
		float forward2[3] = { 0.0f, 1.0f, 0.0f };
		float up2[3] = { 0.0f, 0.447213595f, 0.894427191f };

		sound_head_position(&frame, camera, forward2, up2, head);
		check(near(head[0], 10.0f + 0.4f), "turned: right is +x");
		check(near(head[1], 20.0f - 0.2f), "turned: back is -y");
		check(near(head[2], 30.0f + 0.1f), "tilted up gives the perpendicular up");
	}

	/* eyes at the camera: the head is the camera, so the ray is unchanged */
	memset(frame.eyes, 0, sizeof(frame.eyes));
	sound_head_position(&frame, camera, forward, up, head);
	check(near(head[0], 10.0f) && near(head[1], 20.0f) && near(head[2], 30.0f), "head at the eye");

	check(sound_obstruction_from_head(1, 1, 0), "head in the level, in sight: from the head");
	check(!sound_obstruction_from_head(1, 1, 1), "eye to head blocked: the game's eye");
	check(!sound_obstruction_from_head(1, 0, 0), "head outside the level: the game's eye");
	check(!sound_obstruction_from_head(0, 1, 0), "flat play: the game's eye");

	if (failures)
		return 1;
	puts("sound obstruction head probe ok");
	return 0;
}
