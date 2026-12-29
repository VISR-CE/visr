/*
BITMAPS_INLINES.H

file has inline function assertions.
*/

#ifndef __BITMAPS_INLINES_H
#define __BITMAPS_INLINES_H
#pragma once

/* ---------- headers */

#include "cseries/cseries.h"
#include "bitmaps/bitmaps.h"
#include "alpha_pin.h" /* port */
#include "math/integer_math.h"
#include "math/real_math.h"
#include "effects/particles.h"

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

/* ---------- prototypes/EXAMPLE.C */

/* ---------- globals */

/* ---------- public code */

__inline pixel32 real_argb_color_to_pixel32(
	real_argb_color const *color)
{
	real scale = 255.0f;
	pixel32 result;
	/* port: a map supplies the color; it asserted that each component is 0 to 1 */
	real_argb_color pinned;

	pinned.alpha = alpha_pin(color->alpha);
	pinned.red = alpha_pin(color->red);
	pinned.green = alpha_pin(color->green);
	pinned.blue = alpha_pin(color->blue);
	color = &pinned;

	{
		long alpha;
		long red;
		long green;
		long blue;

		result = (pixel32)(
			(long)__builtin_rint((double)color->blue * scale) |
			((long)__builtin_rint((double)color->green * scale) << 8) |
			((long)__builtin_rint((double)color->red * scale) << 16) |
			((long)__builtin_rint((double)color->alpha * scale) << 24));
	}

	{
		pixel32 verify;

		verify = (pixel32)(
			((long)__builtin_rint((double)color->blue * scale) & 0xff) |
			(((long)__builtin_rint((double)color->green * scale) & 0xff) << 8) |
			(((long)__builtin_rint((double)color->red * scale) & 0xff) << 16) |
			((long)__builtin_rint((double)color->alpha * scale) << 24));

		match_assert(
			"..\\bitmaps\\bitmaps_inlines.h",
			188,
			verify == result);
	}

	return result;
}

__inline pixel32 real_rgb_color_to_pixel32(
	real_rgb_color const *color)
{
	pixel32 result;
	real scale = (real)UNSIGNED_CHAR_MAX;
	/* port: pinned as above */
	real_rgb_color pinned;

	pinned.red = alpha_pin(color->red);
	pinned.green = alpha_pin(color->green);
	pinned.blue = alpha_pin(color->blue);
	color = &pinned;

	result = (pixel32)(
		((long)__builtin_rint((double)color->blue * scale) & 0xff) |
		(((long)__builtin_rint((double)color->green * scale) & 0xff) << 8) |
		(((long)__builtin_rint((double)color->red * scale) & 0xff) << 16));

	return result;
}

/* January retains an out-of-line copy of this inline in
 * rasterizer_xbox_active_camouflage.obj. Its assertion records this header
 * and line 291. The stack-local scale, 32-bit FISTP, and in-memory shift are
 * the characteristic packet of the original small x87 helper. */
__inline pixel32 real_alpha_to_pixel32(
	real alpha)
{
	real scale = 255.0f;
	pixel32 result;

	match_assert(
		"..\\bitmaps\\bitmaps_inlines.h",
		291,
		alpha>=0.0f && alpha<=1.0f);

	result = (pixel32)((long)__builtin_rint((double)alpha * scale) << 24);

	return result;
}

/* port: for a value that comes from a tag or a division, which can leave 0 to 1 (alpha_pin.h) */
__inline pixel32 real_alpha_to_pixel32_pinned(
	real alpha)
{
	return real_alpha_to_pixel32(alpha_pin(alpha));
}
#endif // __BITMAPS_INLINES_H
