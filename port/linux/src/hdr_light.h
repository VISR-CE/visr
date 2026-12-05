/*
HDR_LIGHT.H

HDR light sources' constants and arithmetic, shared by the game's port side (d3d8_device.c, nv2a_psh.c) and the Metal
host (gpu_metal.m). With HDR in force the scene is float (GPU_FORMAT_SCENE_HDR) and nothing clamps it at white before
the present pass. The scene holds display-encoded (sRGB) values, as the game's colors are, not linear light: the
present pass limits each channel to the encoded present limit, hdr_srgb_encode(min(the display's current headroom,
HDR_CEILING)). HDR_CEILING, the headroom and the limit are multiples of SDR white in linear light; HDR_GAIN multiplies
an additive draw's encoded color after the level's geometry.
*/

#ifndef HDR_LIGHT_H
#define HDR_LIGHT_H

/* the brightest the picture may be: 3x SDR white (the Nov 28 session on the Duo) */
#define HDR_CEILING 3.0f
/* the gain on additive draws after the level's geometry until the HUD (the same session) */
#define HDR_GAIN 1.5f
/* a HUD screen effect runs on the scene scaled into [0, 1] by this factor (the zoom fix): it must exceed the ceiling */
#define HDR_RANGE 4.0f
/* the output gate: a screen whose potential headroom is below this gains too little to turn HDR on */
#define HDR_GATE_POTENTIAL 1.5f

/* a value in linear light, sRGB encoded: the one encode the present limit and the caps use. 1.0 encodes to exactly
1.0, so a limit of 1.0 is today's clamp. (__builtin_powf: this header does not include math.h, whose macros collide
with names in some files that include it) */
static inline float hdr_srgb_encode(float linear)
{
	if (linear == 1.0f)
		return 1.0f;
	return linear <= 0.0031308f ? linear * 12.92f : 1.055f * __builtin_powf(linear, 1.0f / 2.4f) - 0.055f;
}

/* the gain an additive draw takes under a present limit: the gain, but never more than the limit leaves room for,
and none at a limit of 1.0, so a gate opened while the display has no headroom changes nothing */
static inline float hdr_gain_in_room(float gain, float limit)
{
	return limit <= 1.0f ? 1.0f : limit < gain ? limit : gain;
}

#if defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
_Static_assert(HDR_RANGE > HDR_CEILING, "the HUD screen effects' range must hold the ceiling");
#endif

#endif
