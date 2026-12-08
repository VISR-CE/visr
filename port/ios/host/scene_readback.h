/*
SCENE_READBACK.H

A scene target that is not BGRA8, read back as the BGRA8 bytes screenshots, photo mode and benchmark shots take
(gpu_metal.m, scene_read_converted). Every channel is pinned to [0, 1] before rounding to nearest: a float scene's
values above white (HDR light sources) read as white, and a negative or non-finite value as 0, so the game's own
screenshots are SDR. Formats by code: 1 RGBA16Float, 2 RGBA16Unorm, 3 RGB10A2Unorm, 4 BGRA10_XR.
*/

#ifndef SCENE_READBACK_H
#define SCENE_READBACK_H

#include <stdint.h>

static inline unsigned char scene_readback_channel(float value)
{
	value = value != value || value < 0.0f ? 0.0f : value > 1.0f ? 1.0f : value;
	return (unsigned char)(value * 255.0f + 0.5f);
}

/* count pixels of format code at source into BGRA8 bytes at out */
static inline void scene_readback_to_bgra8(uint32_t code, const void *source, unsigned char *out, unsigned long count)
{
	unsigned long index;

	for (index = 0; index < count; index++)
	{
		float rgba[4];
		int channel;

		if (code == 1)
		{
			const _Float16 *half = (const _Float16 *)source + index * 4;

			for (channel = 0; channel < 4; channel++)
				rgba[channel] = (float)half[channel];
		}
		else if (code == 2)
		{
			const uint16_t *word = (const uint16_t *)source + index * 4;

			for (channel = 0; channel < 4; channel++)
				rgba[channel] = (float)word[channel] / 65535.0f;
		}
		else if (code == 3)
		{
			uint32_t word = ((const uint32_t *)source)[index];

			rgba[0] = (float)(word & 0x3ff) / 1023.0f;
			rgba[1] = (float)((word >> 10) & 0x3ff) / 1023.0f;
			rgba[2] = (float)((word >> 20) & 0x3ff) / 1023.0f;
			rgba[3] = (float)(word >> 30) / 3.0f;
		}
		else
		{
			/* BGRA10_XR: each 16-bit word holds 10 bits in its top bits, (value - 384) / 510 */
			const uint16_t *word = (const uint16_t *)source + index * 4;

			rgba[2] = ((float)(word[0] >> 6) - 384.0f) / 510.0f;
			rgba[1] = ((float)(word[1] >> 6) - 384.0f) / 510.0f;
			rgba[0] = ((float)(word[2] >> 6) - 384.0f) / 510.0f;
			rgba[3] = ((float)(word[3] >> 6) - 384.0f) / 510.0f;
		}
		/* BGRA order out */
		for (channel = 0; channel < 4; channel++)
			out[index * 4 + (channel == 0 ? 2 : channel == 2 ? 0 : channel)] = scene_readback_channel(rgba[channel]);
	}
}

#endif
