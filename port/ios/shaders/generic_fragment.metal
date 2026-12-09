/*
GENERIC_FRAGMENT.METAL

The NV2A's pixel pipeline written once, with every word of the hardware state a
Metal function constant: four texture stages, up to eight general register
combiner stages, the final combiner, alpha kill, color sign, the alpha test and
the fog register. It is nv2a_psh.c's translation (port/linux/src) with the
state read from constants instead of printed into source text, and it follows
that file expression for expression: a shader made by specializing it must
draw exactly what the translator's source for the same key draws
(tools/generic_compare checks that).

Nothing here comes from a game. A game's pixel shader is the constants' values
(struct nv2a_pixel_shader_key's first 252 bytes, xgpu.h), which the app reads
from the player's copy at run time and hands to
newFunctionWithName:constantValues:.

Function constants. Indices 0-15 are the vertex functions' attribute kinds
(nv2a_msl.c), so these start at 32:
  32-88    ps_state0 to ps_state56: the D3DRS_PS* words (the key's combiner_state)
  89       ps_texture_modes: D3DRS_PSTEXTUREMODES, four 5-bit modes
  90       ps_sampler_kinds: the key's sampler_type, a byte a stage
  91       ps_alpha_kill: bit n set for stage n
  92       ps_color_sign: the key's color_sign, a byte a stage
  93       ps_alpha_function: D3DCMP_* or 0
  94       ps_fog: fog_enable | fog_table_mode << 8
  95       ps_coverage: the key's coverage_alpha
  96       ps_exact_borders: the pipeline's exact border mask (EXACT_BORDERS)
  97       ps_salt: only in a build with GENERIC_SALT (timing tools)
  100-111  ps_tex<stage>_<2d|3d|cube>: which texture argument a stage has
  112      ps_foveated: a stage's kind is 4, so the rate map's buffers exist
  113      ps_borders: ps_exact_borders is not 0, so the border colors exist
  114-117  ps_white<stage>: the stage's bit of ps_exact_borders

Entry points, one for each output shape (a function's outputs cannot be
optional): generic_fragment (color) and generic_fragment_depth (color and
depth, for a key with a DOT_ZW stage). Keys this file does not cover stay on
the translator: a multisampled alpha test (a sample mask output), soft
particle edges, per-pixel lighting, traced shadows and traced lights.

Bindings are nv2a_msl.c's: buffer 0 struct Uniforms, textures and samplers 0-3
the stages, buffer 1 the rate map's data and buffer 2 the stages' sizes for a
foveated stage, buffer 3 the border colors and samplers 4-7 the white borders.
*/

#include <metal_stdlib>
#include "generic_constant_indices.h"
using namespace metal;
#pragma clang diagnostic ignored "-Wunused-variable"
#pragma clang diagnostic ignored "-Wunused-function"

/* gpu_uniforms.h's rows but c, in its order (struct gpu_uniforms, gpu.h) */
struct Uniforms
{
	float4 viewport_scale[1];
	float4 viewport_offset[1];
	float4 point_size[1];
	float4 screen_offset[1];
	float4 screen_ui_transform[1];
	float4 ps_c0[8];
	float4 ps_c1[8];
	float4 ps_final_c0[1];
	float4 ps_final_c1[1];
	float4 fog_color[1];
	float4 fog_parameters[1];
	float4 alpha_reference[1];
	float4 bump_matrix[4];
	float4 bump_luminance[4];
	float4 texture_scale[4];
	float4 texture_lod_bias[1];
};

struct FragmentIn
{
	float4 xD0 [[user(xD0)]];
	float4 xD1 [[user(xD1)]];
	float4 xB0 [[user(xB0)]];
	float4 xB1 [[user(xB1)]];
	float4 xT0 [[user(xT0)]];
	float4 xT1 [[user(xT1)]];
	float4 xT2 [[user(xT2)]];
	float4 xT3 [[user(xT3)]];
	float xFog [[user(xFog)]];
};

struct Borders
{
	float4 tex0, tex1, tex2, tex3;
};

struct FragmentWithDepth
{
	float4 color [[color(0)]];
	float depth [[depth(any)]];
};

#define PS_STATE(n) constant uint ps_state##n [[function_constant(GENERIC_PIXEL_STATE_INDEX + n)]];
PS_STATE(0) PS_STATE(1) PS_STATE(2) PS_STATE(3) PS_STATE(4) PS_STATE(5) PS_STATE(6) PS_STATE(7)
PS_STATE(8) PS_STATE(9)
PS_STATE(26) PS_STATE(27) PS_STATE(28) PS_STATE(29) PS_STATE(30) PS_STATE(31) PS_STATE(32) PS_STATE(33)
PS_STATE(34) PS_STATE(35) PS_STATE(36) PS_STATE(37) PS_STATE(38) PS_STATE(39) PS_STATE(40) PS_STATE(41)
PS_STATE(42)
PS_STATE(45) PS_STATE(46) PS_STATE(47) PS_STATE(48) PS_STATE(49) PS_STATE(50) PS_STATE(51) PS_STATE(52)
PS_STATE(53) PS_STATE(55) PS_STATE(56)
#undef PS_STATE
constant uint ps_texture_modes [[function_constant(GENERIC_PIXEL_TEXTURE_MODES_INDEX)]];
constant uint ps_sampler_kinds [[function_constant(GENERIC_PIXEL_SAMPLER_KINDS_INDEX)]];
constant uint ps_alpha_kill [[function_constant(GENERIC_PIXEL_ALPHA_KILL_INDEX)]];
constant uint ps_color_sign [[function_constant(GENERIC_PIXEL_COLOR_SIGN_INDEX)]];
constant uint ps_alpha_function [[function_constant(GENERIC_PIXEL_ALPHA_FUNCTION_INDEX)]];
constant uint ps_fog [[function_constant(GENERIC_PIXEL_FOG_INDEX)]];
constant uint ps_coverage [[function_constant(GENERIC_PIXEL_COVERAGE_INDEX)]];
constant uint ps_exact_borders [[function_constant(GENERIC_PIXEL_EXACT_BORDERS_INDEX)]];
#ifdef GENERIC_SALT
constant uint ps_salt [[function_constant(GENERIC_PIXEL_SALT_INDEX)]];
#endif
constant bool ps_tex0_2d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 0)]];
constant bool ps_tex0_3d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 1)]];
constant bool ps_tex0_cube [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 2)]];
constant bool ps_tex1_2d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 3)]];
constant bool ps_tex1_3d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 4)]];
constant bool ps_tex1_cube [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 5)]];
constant bool ps_tex2_2d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 6)]];
constant bool ps_tex2_3d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 7)]];
constant bool ps_tex2_cube [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 8)]];
constant bool ps_tex3_2d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 9)]];
constant bool ps_tex3_3d [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 10)]];
constant bool ps_tex3_cube [[function_constant(GENERIC_PIXEL_TEXTURE_INDEX + 11)]];
constant bool ps_foveated [[function_constant(GENERIC_PIXEL_FOVEATED_INDEX)]];
constant bool ps_borders [[function_constant(GENERIC_PIXEL_BORDERS_INDEX)]];
constant bool ps_white0 [[function_constant(GENERIC_PIXEL_WHITE_INDEX + 0)]];
constant bool ps_white1 [[function_constant(GENERIC_PIXEL_WHITE_INDEX + 1)]];
constant bool ps_white2 [[function_constant(GENERIC_PIXEL_WHITE_INDEX + 2)]];
constant bool ps_white3 [[function_constant(GENERIC_PIXEL_WHITE_INDEX + 3)]];

/* the names nv2a_psh.c gives its numbers */
enum
{
	REGISTER_C0 = 1, REGISTER_C1 = 2, REGISTER_FOG = 3, REGISTER_V0 = 4, REGISTER_V1 = 5,
	REGISTER_T0 = 8, REGISTER_T1 = 9, REGISTER_T2 = 10, REGISTER_T3 = 11, REGISTER_R0 = 12, REGISTER_R1 = 13,
	REGISTER_V1R0_SUM = 14, REGISTER_EF_PRODUCT = 15,
};
enum
{
	MODE_NONE = 0x00, MODE_PROJECT2D = 0x01, MODE_PROJECT3D = 0x02, MODE_CUBEMAP = 0x03, MODE_PASSTHRU = 0x04,
	MODE_CLIPPLANE = 0x05, MODE_BUMPENVMAP = 0x06, MODE_BUMPENVMAP_LUMINANCE = 0x07, MODE_BRDF = 0x08,
	MODE_DOT_ST = 0x09, MODE_DOT_ZW = 0x0a, MODE_DOT_REFLECT_DIFFUSE = 0x0b, MODE_DOT_REFLECT_SPECULAR = 0x0c,
	MODE_DOT_STR_3D = 0x0d, MODE_DOT_STR_CUBE = 0x0e, MODE_DEPENDENT_AR = 0x0f, MODE_DEPENDENT_GB = 0x10,
	MODE_DOT_PRODUCT = 0x11, MODE_DOT_REFLECT_SPECULAR_CONSTANT = 0x12,
};
/* xgpu.h's _xgpu_sampler_* */
enum { KIND_NONE = 0, KIND_2D = 1, KIND_3D = 2, KIND_CUBE = 3, KIND_2D_FOVEATED = 4, KIND_2D_CONTENT = 5 };

static inline float signed_byte(float x)
{
	float b = floor(x * 255.0 + 0.5);
	return (b >= 128.0 ? b - 256.0 : b) / 127.0;
}
static inline float3 signed_bytes(float3 x)
{
	return float3(signed_byte(x.r), signed_byte(x.g), signed_byte(x.b));
}

/* (nv2a_msl.c's foveated_coordinates) */
static inline float2 foveated_coordinates(float2 coordinates, constant rasterization_rate_map_data &map,
	float4 screen_physical, float4 allocated)
{
	rasterization_rate_map_decoder decoder(map);
	float2 screen = clamp(coordinates * screen_physical.xy, float2(0.0), screen_physical.xy - 1.0 / 256.0);
	float2 physical = clamp(decoder.map_screen_to_physical_coordinates(screen), float2(0.5),
		screen_physical.zw - 0.5);
	return physical / allocated.xy;
}

/* the registers a combiner reads and writes. c0 and c1 are the stage's own (or the final combiner's); the V1R0
sum and the E*F product read as zero until the final combiner sets them */
struct Registers
{
	float4 c0, c1, fog, v0, v1, t0, t1, t2, t3, r0, r1, v1r0_sum, ef_product;
};

static inline float4 register_read(thread const Registers &g, uint reg)
{
	switch (reg)
	{
	case REGISTER_C0: return g.c0;
	case REGISTER_C1: return g.c1;
	case REGISTER_FOG: return g.fog;
	case REGISTER_V0: return g.v0;
	case REGISTER_V1: return g.v1;
	case REGISTER_T0: return g.t0;
	case REGISTER_T1: return g.t1;
	case REGISTER_T2: return g.t2;
	case REGISTER_T3: return g.t3;
	case REGISTER_R0: return g.r0;
	case REGISTER_R1: return g.r1;
	case REGISTER_V1R0_SUM: return g.v1r0_sum;
	case REGISTER_EF_PRODUCT: return g.ef_product;
	default: return float4(0.0);
	}
}

/* (destination_name: the registers a combiner may write) */
#define REGISTER_WRITE(g, reg, component, value) \
	switch (reg) \
	{ \
	case REGISTER_V0: g.v0.component = value; break; \
	case REGISTER_V1: g.v1.component = value; break; \
	case REGISTER_T0: g.t0.component = value; break; \
	case REGISTER_T1: g.t1.component = value; break; \
	case REGISTER_T2: g.t2.component = value; break; \
	case REGISTER_T3: g.t3.component = value; break; \
	case REGISTER_R0: g.r0.component = value; break; \
	case REGISTER_R1: g.r1.component = value; break; \
	default: break; \
	}

/* (combiner_input's mappings) */
template <typename T> static inline T input_map(T value, uint input)
{
	switch (input & 0xe0u)
	{
	case 0x00u: return max(value, 0.0);
	case 0x20u: return (1.0 - clamp(value, 0.0, 1.0));
	case 0x40u: return (2.0 * max(value, 0.0) - 1.0);
	case 0x60u: return (1.0 - 2.0 * max(value, 0.0));
	case 0x80u: return (max(value, 0.0) - 0.5);
	case 0xa0u: return (0.5 - max(value, 0.0));
	case 0xc0u: return (value);
	default: return (-value);
	}
}
static inline float3 rgb_input(thread const Registers &g, uint input)
{
	float4 source = register_read(g, input & 0x0fu);

	if ((input & 0x10u) != 0u)
		return input_map(float3(source.a), input);
	return input_map(source.rgb, input);
}
static inline float alpha_input(thread const Registers &g, uint input)
{
	float4 source = register_read(g, input & 0x0fu);

	if ((input & 0x10u) != 0u)
		return input_map(source.a, input);
	return input_map(source.b, input);
}
/* (final_input: the unsigned identity and invert mappings only) */
static inline float3 final_rgb_input(thread const Registers &g, uint input)
{
	float4 source = register_read(g, input & 0x0fu);
	float3 value = (input & 0x10u) != 0u ? float3(source.a) : source.rgb;

	if ((input & 0x20u) != 0u)
		return (1.0 - clamp(value, 0.0, 1.0));
	return max(value, 0.0);
}
static inline float final_alpha_input(thread const Registers &g, uint input)
{
	float4 source = register_read(g, input & 0x0fu);
	float value = (input & 0x10u) != 0u ? source.a : source.b;

	if ((input & 0x20u) != 0u)
		return (1.0 - clamp(value, 0.0, 1.0));
	return max(value, 0.0);
}
template <typename T> static inline T output_map(T value, uint flags)
{
	switch (flags & 0x38u)
	{
	case 0x08u: return (value - 0.5);
	case 0x10u: return (value * 2.0);
	case 0x18u: return ((value - 0.5) * 2.0);
	case 0x20u: return (value * 4.0);
	case 0x30u: return (value * 0.5);
	default: return (value);
	}
}

/* one general combiner stage (combiner_stage) */
static inline void combiner_stage(thread Registers &g, uint alpha_inputs, uint alpha_outputs, uint rgb_inputs,
	uint rgb_outputs, bool mux_msb)
{
	uint rgb_flags = rgb_outputs >> 12u, alpha_flags = alpha_outputs >> 12u;
	float3 cA = rgb_input(g, (rgb_inputs >> 24u) & 0xffu);
	float3 cB = rgb_input(g, (rgb_inputs >> 16u) & 0xffu);
	float3 cC = rgb_input(g, (rgb_inputs >> 8u) & 0xffu);
	float3 cD = rgb_input(g, rgb_inputs & 0xffu);
	float3 cAB, cCD, cSUM;
	float aA, aB, aC, aD, aAB, aCD, aSUM;

	if ((rgb_flags & 0x02u) != 0u)
		cAB = float3(dot(cA, cB));
	else
		cAB = cA * cB;
	if ((rgb_flags & 0x01u) != 0u)
		cCD = float3(dot(cC, cD));
	else
		cCD = cC * cD;
	if ((rgb_flags & 0x04u) != 0u)
	{
		if (mux_msb)
			cSUM = g.r0.a >= 0.5 ? cCD : cAB;
		else
			cSUM = (int(g.r0.a * 255.0) & 1) != 0 ? cCD : cAB;
	}
	else
	{
		cSUM = cAB + cCD;
	}
	cAB = clamp(output_map(cAB, rgb_flags), -1.0, 1.0);
	cCD = clamp(output_map(cCD, rgb_flags), -1.0, 1.0);
	cSUM = clamp(output_map(cSUM, rgb_flags), -1.0, 1.0);

	aA = alpha_input(g, (alpha_inputs >> 24u) & 0xffu);
	aB = alpha_input(g, (alpha_inputs >> 16u) & 0xffu);
	aC = alpha_input(g, (alpha_inputs >> 8u) & 0xffu);
	aD = alpha_input(g, alpha_inputs & 0xffu);
	aAB = aA * aB;
	aCD = aC * aD;
	if ((alpha_flags & 0x04u) != 0u)
	{
		if (mux_msb)
			aSUM = g.r0.a >= 0.5 ? aCD : aAB;
		else
			aSUM = (int(g.r0.a * 255.0) & 1) != 0 ? aCD : aAB;
	}
	else
	{
		aSUM = aAB + aCD;
	}
	aAB = clamp(output_map(aAB, alpha_flags), -1.0, 1.0);
	aCD = clamp(output_map(aCD, alpha_flags), -1.0, 1.0);
	aSUM = clamp(output_map(aSUM, alpha_flags), -1.0, 1.0);

	/* written back only after both portions have read their inputs, in the translator's order */
	REGISTER_WRITE(g, (rgb_outputs >> 4u) & 0x0fu, rgb, cAB)
	if ((rgb_flags & 0x80u) != 0u)
		REGISTER_WRITE(g, (rgb_outputs >> 4u) & 0x0fu, a, cAB.b)
	REGISTER_WRITE(g, rgb_outputs & 0x0fu, rgb, cCD)
	if ((rgb_flags & 0x40u) != 0u)
		REGISTER_WRITE(g, rgb_outputs & 0x0fu, a, cCD.b)
	REGISTER_WRITE(g, (rgb_outputs >> 8u) & 0x0fu, rgb, cSUM)
	REGISTER_WRITE(g, (alpha_outputs >> 4u) & 0x0fu, a, aAB)
	REGISTER_WRITE(g, alpha_outputs & 0x0fu, a, aCD)
	REGISTER_WRITE(g, (alpha_outputs >> 8u) & 0x0fu, a, aSUM)
}

/* the input texel of a dot product stage, mapped per PSDotMapping (dot_input) */
static inline float3 dot_map(float3 texel, uint mapping)
{
	switch (mapping)
	{
	case 0u: return texel;
	case 1u: return ((texel * 255.0 - 128.0) / 127.0);
	case 2u: return mix((texel * 255.0 + 0.5) / 127.5, (texel * 255.0 - 255.5) / 127.5, step(float3(128.0), texel * 255.0));
	case 3u: return signed_bytes(texel);
	default: return (texel * 2.0 - 1.0);
	}
}

static inline float4 stage_texel(uint stage, float4 t0, float4 t1, float4 t2, float4 t3)
{
	switch (stage)
	{
	case 0u: return t0;
	case 1u: return t1;
	case 2u: return t2;
	default: return t3;
	}
}

/* whether a texture stage mode reads its texture (mode_samples) */
static inline bool mode_samples(uint mode)
{
	switch (mode)
	{
	case MODE_NONE:
	case MODE_PASSTHRU:
	case MODE_CLIPPLANE:
	case MODE_BRDF:
	case MODE_DOT_ZW:
	case MODE_DOT_PRODUCT:
		return false;
	default:
		return true;
	}
}

/* whether the key writes a depth of its own (writes_replaced_depth) */
constant bool ps_writes_depth = ((ps_texture_modes >> 5u) & 0x1fu) == MODE_DOT_ZW ||
	((ps_texture_modes >> 10u) & 0x1fu) == MODE_DOT_ZW || ((ps_texture_modes >> 15u) & 0x1fu) == MODE_DOT_ZW;

#define GENERIC_ARGUMENTS \
	FragmentIn in [[stage_in]], constant Uniforms &u [[buffer(0)]], \
	texture2d<float> tex0_2d [[texture(0), function_constant(ps_tex0_2d)]], \
	texture3d<float> tex0_3d [[texture(0), function_constant(ps_tex0_3d)]], \
	texturecube<float> tex0_cube [[texture(0), function_constant(ps_tex0_cube)]], \
	sampler tex0_sampler [[sampler(0)]], \
	texture2d<float> tex1_2d [[texture(1), function_constant(ps_tex1_2d)]], \
	texture3d<float> tex1_3d [[texture(1), function_constant(ps_tex1_3d)]], \
	texturecube<float> tex1_cube [[texture(1), function_constant(ps_tex1_cube)]], \
	sampler tex1_sampler [[sampler(1)]], \
	texture2d<float> tex2_2d [[texture(2), function_constant(ps_tex2_2d)]], \
	texture3d<float> tex2_3d [[texture(2), function_constant(ps_tex2_3d)]], \
	texturecube<float> tex2_cube [[texture(2), function_constant(ps_tex2_cube)]], \
	sampler tex2_sampler [[sampler(2)]], \
	texture2d<float> tex3_2d [[texture(3), function_constant(ps_tex3_2d)]], \
	texture3d<float> tex3_3d [[texture(3), function_constant(ps_tex3_3d)]], \
	texturecube<float> tex3_cube [[texture(3), function_constant(ps_tex3_cube)]], \
	sampler tex3_sampler [[sampler(3)]], \
	constant rasterization_rate_map_data &rate_map [[buffer(1), function_constant(ps_foveated)]], \
	constant float4 *foveation [[buffer(2), function_constant(ps_foveated)]], \
	constant Borders &borders [[buffer(3), function_constant(ps_borders)]], \
	sampler tex0_white [[sampler(4), function_constant(ps_white0)]], \
	sampler tex1_white [[sampler(5), function_constant(ps_white1)]], \
	sampler tex2_white [[sampler(6), function_constant(ps_white2)]], \
	sampler tex3_white [[sampler(7), function_constant(ps_white3)]]

fragment float4 generic_fragment(GENERIC_ARGUMENTS)
{
#include "generic_fragment_body.h"
	return fragment_color;
}

fragment FragmentWithDepth generic_fragment_depth(GENERIC_ARGUMENTS)
{
#include "generic_fragment_body.h"
	FragmentWithDepth output;
	output.color = fragment_color;
	/* (a depth that is not finite, from a NaN interpolant, is the far plane's) */
	output.depth = (as_type<uint>(replaced_depth) & 0x7f800000u) != 0x7f800000u ?
		1.0 - replaced_depth : 0.0;
	return output;
}
