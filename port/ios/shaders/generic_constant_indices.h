/*
GENERIC_CONSTANT_INDICES.H

The function constant indices of the generic shader library: the one list that generic_fragment.metal declares its
constants at and that generic_constants.h fills (gpu_metal.m, tools/generic_compare). Plain defines, so that both
the Metal and the C compilers read it.
*/

#ifndef GENERIC_CONSTANT_INDICES_H
#define GENERIC_CONSTANT_INDICES_H

/* combiner word n of the key's state block is constant GENERIC_PIXEL_STATE_INDEX + n */
#define GENERIC_PIXEL_STATE_INDEX 32
#define GENERIC_PIXEL_TEXTURE_MODES_INDEX 89
#define GENERIC_PIXEL_SAMPLER_KINDS_INDEX 90
#define GENERIC_PIXEL_ALPHA_KILL_INDEX 91
#define GENERIC_PIXEL_COLOR_SIGN_INDEX 92
#define GENERIC_PIXEL_ALPHA_FUNCTION_INDEX 93
#define GENERIC_PIXEL_FOG_INDEX 94
#define GENERIC_PIXEL_COVERAGE_INDEX 95
#define GENERIC_PIXEL_EXACT_BORDERS_INDEX 96
#define GENERIC_PIXEL_SALT_INDEX 97
/* stage s's texture is constant GENERIC_PIXEL_TEXTURE_INDEX + 3 * s + (0 2D, 1 3D, 2 cube) */
#define GENERIC_PIXEL_TEXTURE_INDEX 100
#define GENERIC_PIXEL_FOVEATED_INDEX 112
#define GENERIC_PIXEL_BORDERS_INDEX 113
/* stage s's white texture is constant GENERIC_PIXEL_WHITE_INDEX + s */
#define GENERIC_PIXEL_WHITE_INDEX 114

#endif
