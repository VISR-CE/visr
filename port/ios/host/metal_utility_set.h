/*
METAL_UTILITY_SET.H

Which of the backend's own pipelines a frame can ask for under the formats in force (gpu_metal.m,
utility_pipelines_warm): a full-screen pass is made for every color format, a clear for the game's two kinds of
color target with every channel mask, with the depth buffer and without, and with the samples in force. Plain C,
formats as numbers, so tools/test_utility_pipelines.py runs it by itself.
*/
#ifndef METAL_UTILITY_SET_H
#define METAL_UTILITY_SET_H

#include <stdint.h>

#define METAL_UTILITY_COLORS 5

/* the distinct formats among candidates (0 is no format), in their order; returns how many */
static inline unsigned metal_utility_colors(const uint32_t candidates[METAL_UTILITY_COLORS],
	uint32_t colors[METAL_UTILITY_COLORS])
{
	unsigned count = 0, index, earlier;

	for (index = 0; index < METAL_UTILITY_COLORS; index++)
	{
		for (earlier = 0; earlier < count && colors[earlier] != candidates[index]; earlier++)
			;
		if (earlier == count && candidates[index])
			colors[count++] = candidates[index];
	}
	return count;
}

typedef void metal_utility_clear(void *context, uint32_t color, int depth, uint32_t mask, uint32_t samples);

/* every clear pipeline for the plain and the scene's color format (one when they are the same): each of the 16
channel masks, without and with the depth buffer, at 1 sample and, when multisampling is in force (samples above
1), at its count. Returns how many */
static inline unsigned metal_utility_clears(uint32_t plain, uint32_t scene, uint32_t samples, metal_utility_clear *each,
	void *context)
{
	uint32_t colors[2] = { plain, scene != plain ? scene : 0 }, counts[2] = { 1, samples > 1 ? samples : 0 };
	unsigned made = 0, color, count, mask;
	int depth;

	for (color = 0; color < 2 && colors[color]; color++)
		for (count = 0; count < 2 && counts[count]; count++)
			for (depth = 0; depth < 2; depth++)
				for (mask = 0; mask < 16; mask++, made++)
					each(context, colors[color], depth, mask, counts[count]);
	return made;
}

#endif
