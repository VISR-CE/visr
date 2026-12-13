/*
GENERIC_FRAGMENT_BODY.H

The body every entry point of generic_fragment.metal shares (nv2a_pixel_shader_translate's, in its order): it leaves
the pixel's color in fragment_color and a DOT_ZW stage's depth in replaced_depth. Included inside each entry point
because the optional texture arguments are the entry point's own. No include guard: it is the body's text.
*/

	float4 xD0 = in.xD0;
	float4 xD1 = in.xD1;
	float4 xB0 = in.xB0;
	float4 xB1 = in.xB1;
	float4 xT0 = in.xT0;
	float4 xT1 = in.xT1;
	float4 xT2 = in.xT2;
	float4 xT3 = in.xT3;
	float xFog = in.xFog;
	constant float4 *ps_c0 = u.ps_c0;
	constant float4 *ps_c1 = u.ps_c1;
	float4 ps_final_c0 = u.ps_final_c0[0];
	float4 ps_final_c1 = u.ps_final_c1[0];
	float4 fog_color = u.fog_color[0];
	float4 fog_parameters = u.fog_parameters[0];
	float alpha_reference = u.alpha_reference[0].x;
	constant float4 *bump_matrix = u.bump_matrix;
	constant float4 *bump_luminance = u.bump_luminance;
	constant float4 *texture_scale = u.texture_scale;
	float4 texture_lod_bias = u.texture_lod_bias[0];
	float4 fragment_color;
	float4 t0 = float4(0.0), t1 = float4(0.0), t2 = float4(0.0), t3 = float4(0.0);
	float dot0 = 0.0, dot1 = 0.0, dot2 = 0.0, dot3 = 0.0;
	float replaced_depth = 1.0;
	float4 result;
	Registers g;

#ifdef GENERIC_SALT
	/* (timing tools: a constant that changes the code, so that no cache holds the function) */
	if (in.xFog > float(ps_salt) + 16.0)
		discard_fragment();
#endif

#define GS 0
#include "generic_fragment_stage.h"
#undef GS
#define GS 1
#define GS_PREVIOUS 0
#include "generic_fragment_stage.h"
#undef GS
#undef GS_PREVIOUS
#define GS 2
#define GS_PREVIOUS 1
#include "generic_fragment_stage.h"
#undef GS
#undef GS_PREVIOUS
#define GS 3
#define GS_PREVIOUS 2
#include "generic_fragment_stage.h"
#undef GS
#undef GS_PREVIOUS

	/* the fog register: rgb is the fog color, alpha the fog factor */
	{
		float fog_factor;

		if ((ps_fog & 0xffu) != 0u)
		{
			switch ((ps_fog >> 8u) & 0xffu)
			{
			case 1u: fog_factor = exp(-fog_parameters.z * xFog); break;
			case 2u: fog_factor = exp(-(fog_parameters.z * xFog) * (fog_parameters.z * xFog)); break;
			case 3u: fog_factor = (fog_parameters.y - xFog) / max(fog_parameters.y - fog_parameters.x, 1.0e-6); break;
			default: fog_factor = xFog; break;
			}
		}
		else
		{
			fog_factor = 1.0;
		}
		g.fog = float4(fog_color.rgb, clamp(fog_factor, 0.0, 1.0));
	}
	g.v0 = xD0;
	g.v1 = xD1;
	g.t0 = t0;
	g.t1 = t1;
	g.t2 = t2;
	g.t3 = t3;
	g.r0 = float4(0.0, 0.0, 0.0, t0.a);
	g.r1 = float4(0.0);
	g.v1r0_sum = float4(0.0);
	g.ef_product = float4(0.0);

	{
		const uint combiner_count = min(ps_state53 & 0xffu, 8u);
		const bool unique_c0 = (ps_state53 & 0x1000u) != 0u, unique_c1 = (ps_state53 & 0x10000u) != 0u;
		const bool mux_msb = (ps_state53 & 0x100u) != 0u;

#define GENERIC_COMBINER(stage, alpha_inputs, alpha_outputs, rgb_inputs, rgb_outputs) \
		if (combiner_count > stage) \
		{ \
			g.c0 = ps_c0[unique_c0 ? stage : 0]; \
			g.c1 = ps_c1[unique_c1 ? stage : 0]; \
			combiner_stage(g, alpha_inputs, alpha_outputs, rgb_inputs, rgb_outputs, mux_msb); \
		}
		GENERIC_COMBINER(0u, ps_state0, ps_state26, ps_state34, ps_state45)
		GENERIC_COMBINER(1u, ps_state1, ps_state27, ps_state35, ps_state46)
		GENERIC_COMBINER(2u, ps_state2, ps_state28, ps_state36, ps_state47)
		GENERIC_COMBINER(3u, ps_state3, ps_state29, ps_state37, ps_state48)
		GENERIC_COMBINER(4u, ps_state4, ps_state30, ps_state38, ps_state49)
		GENERIC_COMBINER(5u, ps_state5, ps_state31, ps_state39, ps_state50)
		GENERIC_COMBINER(6u, ps_state6, ps_state32, ps_state40, ps_state51)
		GENERIC_COMBINER(7u, ps_state7, ps_state33, ps_state41, ps_state52)
#undef GENERIC_COMBINER
	}

	/* the final combiner: rgb = A * B + (1 - A) * C + D, alpha = G */
	if (ps_state8 == 0u && ps_state9 == 0u)
	{
		result = g.r0;
	}
	else
	{
		const uint final_abcd = ps_state8, final_efg = ps_state9;
		const uint settings = final_efg & 0xffu;

		g.c0 = ps_final_c0;
		g.c1 = ps_final_c1;
		/* (the translator's order: the product is made before the sum exists, so an E or F that names the sum is
		not a shader it can make; here it would read zero) */
		g.ef_product = float4(final_rgb_input(g, (final_efg >> 24u) & 0xffu) * final_rgb_input(g, (final_efg >> 16u) & 0xffu), 0.0);
		{
			float3 v1_term, r0_term;

			if ((settings & 0x40u) != 0u)
				v1_term = (1.0 - g.v1.rgb);
			else
				v1_term = g.v1.rgb;
			if ((settings & 0x20u) != 0u)
				r0_term = (1.0 - g.r0.rgb);
			else
				r0_term = g.r0.rgb;
			g.v1r0_sum = float4(v1_term + r0_term, 0.0);
		}
		if ((settings & 0x80u) != 0u)
			g.v1r0_sum = clamp(g.v1r0_sum, 0.0, 1.0);
		{
			float3 fA = final_rgb_input(g, (final_abcd >> 24u) & 0xffu);
			float3 fB = final_rgb_input(g, (final_abcd >> 16u) & 0xffu);
			float3 fC = final_rgb_input(g, (final_abcd >> 8u) & 0xffu);
			float3 fD = final_rgb_input(g, final_abcd & 0xffu);
			float fG = final_alpha_input(g, (final_efg >> 8u) & 0xffu);

			result = float4(fA * fB + (1.0 - fA) * fC + fD, fG);
		}
	}

	/* a high-res HUD meter's coverage (the key's coverage_alpha): the alpha test reads the eased alpha */
	if (ps_coverage != 0u)
		result.a = mix(1.0, result.a, g.t0.g);
	switch (ps_alpha_function)
	{
	case 0x200u: discard_fragment(); break;
	case 0x201u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) < alpha_reference)) discard_fragment(); break;
	case 0x202u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) == alpha_reference)) discard_fragment(); break;
	case 0x203u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) <= alpha_reference)) discard_fragment(); break;
	case 0x204u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) > alpha_reference)) discard_fragment(); break;
	case 0x205u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) != alpha_reference)) discard_fragment(); break;
	case 0x206u: if (!(floor(clamp(result.a, 0.0, 1.0) * 255.0 + 0.5) >= alpha_reference)) discard_fragment(); break;
	default: break;
	}
	fragment_color = clamp(result, 0.0, 1.0);
