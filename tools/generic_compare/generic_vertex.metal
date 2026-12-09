/*
GENERIC_VERTEX.METAL

The NV2A's vertex program unit written once, with a program's instructions as Metal function constants: it is
nv2a_vsh.c's translation (port/linux/src) with each instruction's fields read from constants instead of printed
into source text, inside nv2a_msl.c's frame (the 16 attribute streams and their kinds, the uniforms, the outputs).
What the translator works out by reading a program is worked out by the same rules in C (generic_vertex_constants.h) and
handed over as each slot's flags: where the clip position is captured and which instructions' operands the reversed
depth is rebuilt from.

SPIKE STATE: this unit exists to measure what specializing it costs against compiling the translator's source. It
has not been checked against the translator's output and must not draw a frame.

Nothing here comes from a game: a vertex program is the constants' values.

Function constants. 0-15 are the attribute kinds, as in the translator's source (nv2a_msl.c):
  16       vs_count: the instructions that run (through the one with the end bit)
  17       vs_packed_mask: the attributes fed as NORMPACKED3 words
  18       vs_reversed_op: the dot product (5 dp3, 6 dph, 7 dp4) the clip position's z and w were both made with
           at its capture, or 0
  19       vs_salt: only in a build with GENERIC_SALT (timing tools)
  32 + 4 * slot + word: an instruction's words 1 to 3, and in place of word 0 (which the hardware leaves 0) the
           slot's flags: 1 the clip position is captured before its writes, 2 its operands are the depth's z row,
           4 the w row

Entry points by program length, so that a short program specializes a short function: generic_vertex_32, _64, _96
and _136 (the NV2A's limit).
*/

#include <metal_stdlib>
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

/* ---------- the attribute fetch: nv2a_msl.c's msl_vertex_fetch, as it is there */
struct AttributeEntry
{
	uint format;
	uint stream;
	uint offset;
	uint stride;
};
struct AttributeTable
{
	AttributeEntry entries[16];
	float4 constants[16];
};
#define ATTRIBUTE_KIND(n) \
	constant uint attribute_kind_in##n [[function_constant(n)]]; \
	constant uint attribute_kind##n = is_function_constant_defined(attribute_kind_in##n) ? attribute_kind_in##n : 0xffffffffu;
ATTRIBUTE_KIND(0) ATTRIBUTE_KIND(1) ATTRIBUTE_KIND(2) ATTRIBUTE_KIND(3)
ATTRIBUTE_KIND(4) ATTRIBUTE_KIND(5) ATTRIBUTE_KIND(6) ATTRIBUTE_KIND(7)
ATTRIBUTE_KIND(8) ATTRIBUTE_KIND(9) ATTRIBUTE_KIND(10) ATTRIBUTE_KIND(11)
ATTRIBUTE_KIND(12) ATTRIBUTE_KIND(13) ATTRIBUTE_KIND(14) ATTRIBUTE_KIND(15)
static inline uint read_u16(device const uchar *p) { return uint(p[0]) | (uint(p[1]) << 8); }
static inline uint read_u32(device const uchar *p) { return read_u16(p) | (read_u16(p + 2) << 16); }
static inline float read_f32(device const uchar *p) { return as_type<float>(read_u32(p)); }
static inline float read_s16(device const uchar *p) { return float(short(ushort(read_u16(p)))); }
static inline float read_n16(device const uchar *p) { return max(read_s16(p) / 32767.0, -1.0); }
static inline float4 fetch_attribute(uint index, uint vid, constant AttributeTable &table, device const uchar *stream,
	uint kind)
{
	AttributeEntry e = table.entries[index];
	if (kind == 0xffffffffu ? e.stream >= 16 : kind == 0u)
		return table.constants[index];
	device const uchar *p = stream + e.offset + vid * e.stride;
	float4 v = float4(0.0, 0.0, 0.0, 1.0);
	switch (kind == 0xffffffffu ? e.format : kind)
	{
	case 1: v.x = read_f32(p); break;
	case 2: v.xy = float2(read_f32(p), read_f32(p + 4)); break;
	case 3: v.xyz = float3(read_f32(p), read_f32(p + 4), read_f32(p + 8)); break;
	case 4: v = float4(read_f32(p), read_f32(p + 4), read_f32(p + 8), read_f32(p + 12)); break;
	case 5: v = float4(p[2], p[1], p[0], p[3]) / 255.0; break;
	case 6: v = float4(p[0], p[1], p[2], p[3]) / 255.0; break;
	case 7: v.x = read_s16(p); break;
	case 8: v.xy = float2(read_s16(p), read_s16(p + 2)); break;
	case 9: v.xyz = float3(read_s16(p), read_s16(p + 2), read_s16(p + 4)); break;
	case 10: v = float4(read_s16(p), read_s16(p + 2), read_s16(p + 4), read_s16(p + 6)); break;
	case 11: v.x = read_n16(p); break;
	case 12: v.xy = float2(read_n16(p), read_n16(p + 2)); break;
	case 13: v.xyz = float3(read_n16(p), read_n16(p + 2), read_n16(p + 4)); break;
	case 14: v = float4(read_n16(p), read_n16(p + 2), read_n16(p + 4), read_n16(p + 6)); break;
	case 15: v.x = p[0] / 255.0; break;
	case 16: v.xy = float2(p[0], p[1]) / 255.0; break;
	case 17: v.xyz = float3(p[0], p[1], p[2]) / 255.0; break;
	case 18: v = float4(p[0], p[1], p[2], p[3]) / 255.0; break;
	default: break;
	}
	return v;
}
static inline uint fetch_packed(uint index, uint vid, constant AttributeTable &table, device const uchar *stream,
	uint kind)
{
	AttributeEntry e = table.entries[index];
	if (kind == 0xffffffffu ? e.stream >= 16 : kind == 0u)
		return 0u;
	return read_u32(stream + e.offset + vid * e.stride);
}

struct VertexOut
{
	float4 gl_Position [[position, invariant]];
	float gl_PointSize [[point_size]];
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

/* ---------- nv2a_vsh.c's helpers */
static inline float4 unpack_normpacked3(uint p)
{
	int x = int(p << 21) >> 21;
	int y = int(p << 10) >> 21;
	int z = int(p) >> 22;
	return float4(float(x) / 1023.0, float(y) / 1023.0, float(z) / 511.0, 1.0);
}
static inline float4 nv2a_rcc(float x)
{
	float r = 1.0 / x;
	if (r > 0.0) r = clamp(r, 5.42101e-20, 1.884467e+19);
	else r = clamp(r, -1.884467e+19, -5.42101e-20);
	return float4(r);
}
static inline float4 nv2a_exp(float x)
{
	return float4(exp2(floor(x)), fract(x), exp2(x), 1.0);
}
static inline float4 nv2a_log(float x)
{
	x = abs(x);
	if (x == 0.0) return float4(-1.0e30, 1.0, -1.0e30, 1.0);
	float e = floor(log2(x));
	return float4(e, x / exp2(e), log2(x), 1.0);
}
static inline float4 nv2a_lit(float4 s)
{
	float specular = s.x > 0.0 ? pow(max(s.y, 0.0), clamp(s.w, -127.9961, 127.9961)) : 0.0;
	return float4(1.0, max(s.x, 0.0), specular, 1.0);
}

constant uint vs_count [[function_constant(16)]];
constant uint vs_packed_mask [[function_constant(17)]];
constant uint vs_reversed_op [[function_constant(18)]];
#ifdef GENERIC_SALT
constant uint vs_salt [[function_constant(19)]];
#endif

/* the slots, named by two hex digits: X(high, low) */
#define VS_ROW(X, h) X(h, 0) X(h, 1) X(h, 2) X(h, 3) X(h, 4) X(h, 5) X(h, 6) X(h, 7) \
	X(h, 8) X(h, 9) X(h, a) X(h, b) X(h, c) X(h, d) X(h, e) X(h, f)
#define VS_SLOTS_32(X) VS_ROW(X, 0) VS_ROW(X, 1)
#define VS_SLOTS_64(X) VS_SLOTS_32(X) VS_ROW(X, 2) VS_ROW(X, 3)
#define VS_SLOTS_96(X) VS_SLOTS_64(X) VS_ROW(X, 4) VS_ROW(X, 5)
#define VS_SLOTS_136(X) VS_SLOTS_96(X) VS_ROW(X, 6) VS_ROW(X, 7) \
	X(8, 0) X(8, 1) X(8, 2) X(8, 3) X(8, 4) X(8, 5) X(8, 6) X(8, 7)
#define VS_DECLARE(h, l) \
	constant uint vs_##h##l##_flags [[function_constant(32 + 4 * 0x##h##l)]]; \
	constant uint vs_##h##l##_1 [[function_constant(33 + 4 * 0x##h##l)]]; \
	constant uint vs_##h##l##_2 [[function_constant(34 + 4 * 0x##h##l)]]; \
	constant uint vs_##h##l##_3 [[function_constant(35 + 4 * 0x##h##l)]];
VS_SLOTS_136(VS_DECLARE)
#undef VS_DECLARE

/* the program's registers: r[12] is the position output read back (oPos); o[] by output address, with the
addresses the hardware does not have landing in o[1] */
struct Program
{
	float4 r[13];
	float4 o[13];
	float4 v[16];
	int a0;
	float4 clip_position;
	bool clip_captured;
	float4 depth_za, depth_zb, depth_wa, depth_wb;
	float clip_reversed;
	bool clip_reversed_kept;
};

enum { MAC_NOP, MAC_MOV, MAC_MUL, MAC_ADD, MAC_MAD, MAC_DP3, MAC_DPH, MAC_DP4, MAC_DST, MAC_MIN, MAC_MAX, MAC_SLT, MAC_SGE, MAC_ARL };
enum { ILU_NOP, ILU_MOV, ILU_RCP, ILU_RCC, ILU_RSQ, ILU_EXP, ILU_LOG, ILU_LIT };
enum { MUX_UNKNOWN, MUX_TEMPORARY, MUX_INPUT, MUX_CONSTANT };

static inline float4 operand(thread const Program &p, constant float4 *c, uint w1, bool relative, uint negate,
	uint swizzle, uint index, uint mux)
{
	float4 value;

	switch (mux)
	{
	case MUX_TEMPORARY: value = p.r[min(index, 12u)]; break;
	case MUX_INPUT: value = p.v[(w1 >> 9u) & 15u]; break;
	case MUX_CONSTANT:
		if (relative)
			value = c[clamp(p.a0 + int((w1 >> 13u) & 255u), 0, 191)];
		else
			value = c[(w1 >> 13u) & 255u];
		break;
	default: value = float4(0.0); break;
	}
	value = float4(value[(swizzle >> 6u) & 3u], value[(swizzle >> 4u) & 3u], value[(swizzle >> 2u) & 3u], value[swizzle & 3u]);
	if (negate != 0u)
		return -value;
	return value;
}
static inline void masked(thread float4 &to, float4 from, uint mask)
{
	/* bit 3 is x */
	if ((mask & 8u) != 0u) to.x = from.x;
	if ((mask & 4u) != 0u) to.y = from.y;
	if ((mask & 2u) != 0u) to.z = from.z;
	if ((mask & 1u) != 0u) to.w = from.w;
}
static inline uint output_slot(uint address)
{
	switch (address)
	{
	case 0u: case 3u: case 4u: case 5u: case 6u: case 7u: case 8u: case 9u: case 10u: case 11u: case 12u: return address;
	default: return 1u;
	}
}

static inline void instruction(thread Program &p, constant float4 *c, uint flags, uint w1, uint w2, uint w3)
{
	const uint mac_op = (w1 >> 21u) & 15u, ilu_op = (w1 >> 25u) & 7u;
	const bool relative = ((w3 >> 1u) & 1u) != 0u;
	float4 A = operand(p, c, w1, relative, (w1 >> 8u) & 1u, w1 & 0xffu, (w2 >> 28u) & 15u, (w2 >> 26u) & 3u);
	float4 B = operand(p, c, w1, relative, (w2 >> 25u) & 1u, (w2 >> 17u) & 0xffu, (w2 >> 13u) & 15u, (w2 >> 11u) & 3u);
	float4 C = operand(p, c, w1, relative, (w2 >> 10u) & 1u, (w2 >> 2u) & 0xffu, ((w2 & 3u) << 2u) | ((w3 >> 30u) & 3u),
		(w3 >> 28u) & 3u);
	float4 mac = float4(0.0), ilu = float4(0.0);

	switch (mac_op)
	{
	case MAC_NOP: break;
	case MAC_MOV: mac = A; break;
	case MAC_MUL: mac = A * B; break;
	case MAC_ADD: mac = A + C; break;
	case MAC_MAD: mac = A * B + C; break;
	case MAC_DP3: mac = float4(dot(A.xyz, B.xyz)); break;
	case MAC_DPH: mac = float4(dot(A.xyz, B.xyz) + B.w); break;
	case MAC_DP4: mac = float4(dot(A, B)); break;
	case MAC_DST: mac = float4(1.0, A.y * B.y, A.z, B.w); break;
	case MAC_MIN: mac = min(A, B); break;
	case MAC_MAX: mac = max(A, B); break;
	case MAC_SLT: mac = float4(A < B); break;
	case MAC_SGE: mac = float4(A >= B); break;
	case MAC_ARL: mac = A; break;
	default: mac = float4(0.0); break;
	}
	switch (ilu_op)
	{
	case ILU_NOP: break;
	case ILU_MOV: ilu = C; break;
	case ILU_RCP: ilu = float4(1.0 / C.x); break;
	case ILU_RCC: ilu = nv2a_rcc(C.x); break;
	case ILU_RSQ: ilu = float4(rsqrt(abs(C.x))); break;
	case ILU_EXP: ilu = nv2a_exp(C.x); break;
	case ILU_LOG: ilu = nv2a_log(C.x); break;
	default: ilu = nv2a_lit(C); break;
	}
	/* the screen-space conversion takes the reciprocal of the clip position's w: keep the position it converts,
	and its w - z made without the cancellation (reversed_depth_operands) */
	if ((flags & 1u) != 0u)
	{
		p.clip_position = p.r[12];
		p.clip_captured = true;
		if (vs_reversed_op == 0u)
		{
			p.clip_reversed_kept = false;
		}
		else
		{
			p.clip_reversed_kept = true;
			if (all(p.depth_za == p.depth_wa))
			{
				if (vs_reversed_op == MAC_DPH)
					p.clip_reversed = dot(p.depth_wa.xyz, (p.depth_wb - p.depth_zb).xyz) + (p.depth_wb.w - p.depth_zb.w);
				else if (vs_reversed_op == MAC_DP4)
					p.clip_reversed = dot(p.depth_wa, p.depth_wb - p.depth_zb);
				else
					p.clip_reversed = dot((p.depth_wa).xyz, (p.depth_wb - p.depth_zb).xyz);
			}
			else if (all(p.depth_zb == p.depth_wb))
			{
				if (vs_reversed_op == MAC_DP4)
					p.clip_reversed = dot(p.depth_wa - p.depth_za, p.depth_wb);
				else
					p.clip_reversed = dot((p.depth_wa - p.depth_za).xyz, (p.depth_wb).xyz);
			}
			else
			{
				p.clip_reversed_kept = false;
			}
		}
	}
	if ((flags & 2u) != 0u)
	{
		p.depth_za = A;
		p.depth_zb = B;
	}
	if ((flags & 4u) != 0u)
	{
		p.depth_wa = A;
		p.depth_wb = B;
	}
	/* results are written only after both units have read their inputs */
	{
		const uint mac_mask = (w3 >> 24u) & 15u, temporary = (w3 >> 20u) & 15u, ilu_mask = (w3 >> 16u) & 15u;
		const uint output_mask = (w3 >> 12u) & 15u, output_address = (w3 >> 3u) & 255u;
		const bool output_is_register = ((w3 >> 11u) & 1u) != 0u, output_from_ilu = ((w3 >> 2u) & 1u) != 0u;

		if (mac_op == MAC_ARL)
			p.a0 = int(floor(mac.x + 0.001));
		else if (mac_op != MAC_NOP && mac_mask != 0u)
			masked(p.r[min(temporary, 12u)], mac, mac_mask);
		if (ilu_op != ILU_NOP && ilu_mask != 0u)
			masked(p.r[min(mac_op != MAC_NOP ? 1u : temporary, 12u)], ilu, ilu_mask);
		if (output_mask != 0u && (output_from_ilu ? ilu_op : mac_op) != 0u && output_is_register)
		{
			/* (address 0 is the position, the register r12 reads back) */
			if (output_address == 0u)
				masked(p.r[12], output_from_ilu ? ilu : mac, output_mask);
			else
				masked(p.o[output_slot(output_address)], output_from_ilu ? ilu : mac, output_mask);
		}
	}
}

#define GENERIC_VERTEX_ARGUMENTS \
	uint vid [[vertex_id]], constant float4 *c [[buffer(0)]], constant Uniforms &u [[buffer(1)]], \
	constant AttributeTable &table [[buffer(2)]], \
	device const uchar *stream0 [[buffer(10)]], device const uchar *stream1 [[buffer(11)]], \
	device const uchar *stream2 [[buffer(12)]], device const uchar *stream3 [[buffer(13)]], \
	device const uchar *stream4 [[buffer(14)]], device const uchar *stream5 [[buffer(15)]], \
	device const uchar *stream6 [[buffer(16)]], device const uchar *stream7 [[buffer(17)]], \
	device const uchar *stream8 [[buffer(18)]], device const uchar *stream9 [[buffer(19)]], \
	device const uchar *stream10 [[buffer(20)]], device const uchar *stream11 [[buffer(21)]], \
	device const uchar *stream12 [[buffer(22)]], device const uchar *stream13 [[buffer(23)]], \
	device const uchar *stream14 [[buffer(24)]], device const uchar *stream15 [[buffer(25)]]

#define VS_RUN(h, l) \
	if (vs_count > 0x##h##l##u) \
		instruction(p, c, vs_##h##l##_flags, vs_##h##l##_1, vs_##h##l##_2, vs_##h##l##_3);

vertex VertexOut generic_vertex_32(GENERIC_VERTEX_ARGUMENTS)
{
#define VS_SLOTS VS_SLOTS_32
#include "generic_vertex_body.h"
#undef VS_SLOTS
}
vertex VertexOut generic_vertex_64(GENERIC_VERTEX_ARGUMENTS)
{
#define VS_SLOTS VS_SLOTS_64
#include "generic_vertex_body.h"
#undef VS_SLOTS
}
vertex VertexOut generic_vertex_96(GENERIC_VERTEX_ARGUMENTS)
{
#define VS_SLOTS VS_SLOTS_96
#include "generic_vertex_body.h"
#undef VS_SLOTS
}
vertex VertexOut generic_vertex_136(GENERIC_VERTEX_ARGUMENTS)
{
#define VS_SLOTS VS_SLOTS_136
#include "generic_vertex_body.h"
#undef VS_SLOTS
}
