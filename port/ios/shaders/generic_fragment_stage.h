/*
GENERIC_FRAGMENT_STAGE.H

One texture stage of generic_fragment.metal (nv2a_psh.c's texture_stage), included once a stage from
generic_fragment_body.h with GS the stage's number. No include guard: it is the stage's text.
*/

#define GS_CAT_(a, b) a##b
#define GS_CAT(a, b) GS_CAT_(a, b)
#define GS_CAT3_(a, b, c) a##b##c
#define GS_CAT3(a, b, c) GS_CAT3_(a, b, c)
#define GS_T GS_CAT(t, GS)
#define GS_X GS_CAT(xT, GS)
#define GS_DOT GS_CAT(dot, GS)
#define GS_SAMPLER GS_CAT3(tex, GS, _sampler)
#define GS_WHITE_SAMPLER GS_CAT3(tex, GS, _white)
#define GS_WHITE GS_CAT(ps_white, GS)
#define GS_BORDER GS_CAT(borders.tex, GS)
#define GS_TEX_2D GS_CAT3(tex, GS, _2d)
#define GS_TEX_3D GS_CAT3(tex, GS, _3d)
#define GS_TEX_CUBE GS_CAT3(tex, GS, _cube)
#define GS_HAS_2D GS_CAT3(ps_tex, GS, _2d)
#define GS_HAS_3D GS_CAT3(ps_tex, GS, _3d)
#define GS_HAS_CUBE GS_CAT3(ps_tex, GS, _cube)
/* the stage PSINPUTTEXTURE names (stage_input), read where it is used, and its texel through PSDotMapping */
#define GS_INPUT_TEXEL stage_texel(stage_input, t0, t1, t2, t3)
#define GS_DOT_INPUT dot_map(GS_INPUT_TEXEL.rgb, dot_mapping)
/* a lookup: with the stage's bit of the exact border mask, the sample rebuilt from a black and a white border
(nv2a_msl.c's border_sample) */
#define GS_SAMPLE(texture, where) \
	if (GS_WHITE) \
	{ \
		float4 plain = texture.sample(GS_SAMPLER, where, bias(lod_bias)); \
		GS_T = plain + GS_BORDER * (texture.sample(GS_WHITE_SAMPLER, where, bias(lod_bias)) - plain); \
	} \
	else \
	{ \
		GS_T = texture.sample(GS_SAMPLER, where, bias(lod_bias)); \
	}

{
	const uint programmed = (ps_texture_modes >> (5u * GS)) & 0x1fu;
	const uint kind = (ps_sampler_kinds >> (8u * GS)) & 0xffu;
	const uint mode = kind == KIND_NONE && programmed != MODE_PASSTHRU && programmed != MODE_CLIPPLANE &&
		programmed != MODE_DOT_PRODUCT && programmed != MODE_DOT_ZW ? uint(MODE_NONE) : programmed;
#if GS == 2
	const uint stage_input = (ps_state56 >> 16u) & 1u;
#elif GS == 3
	const uint stage_input = (ps_state56 >> 20u) & 3u;
#else
	const uint stage_input = 0u;
#endif
#if GS == 0
	const uint dot_mapping = 0u;
#else
	const uint dot_mapping = (ps_state55 >> ((GS - 1) * 4)) & 7u;
#endif
	const float lod_bias = texture_lod_bias[GS];
	float4 coordinates = float4(0.0);
	bool lookup = false;

	switch (mode)
	{
	case MODE_PROJECT2D:
	case MODE_PROJECT3D:
		coordinates = float4(GS_X.xyz / (GS_X.w != 0.0 ? GS_X.w : 1.0), 1.0);
		lookup = true;
		break;
	case MODE_CUBEMAP:
		coordinates = GS_X;
		lookup = true;
		break;
	case MODE_PASSTHRU:
		GS_T = clamp(GS_X, 0.0, 1.0);
		break;
	case MODE_CLIPPLANE:
	{
		const uint compare = (ps_state42 >> (4u * GS)) & 0xfu;

		if ((compare & 1u) != 0u) { if (GS_X.x >= 0.0) discard_fragment(); } else { if (GS_X.x < 0.0) discard_fragment(); }
		if ((compare & 2u) != 0u) { if (GS_X.y >= 0.0) discard_fragment(); } else { if (GS_X.y < 0.0) discard_fragment(); }
		if ((compare & 4u) != 0u) { if (GS_X.z >= 0.0) discard_fragment(); } else { if (GS_X.z < 0.0) discard_fragment(); }
		if ((compare & 8u) != 0u) { if (GS_X.w >= 0.0) discard_fragment(); } else { if (GS_X.w < 0.0) discard_fragment(); }
		GS_T = float4(0.0);
		break;
	}
	case MODE_BUMPENVMAP:
	case MODE_BUMPENVMAP_LUMINANCE:
	{
		float2 d = signed_bytes(GS_INPUT_TEXEL.rgb).rg;
		float2 bumped = GS_X.xy + float2(bump_matrix[GS].x * d.x + bump_matrix[GS].z * d.y,
			bump_matrix[GS].y * d.x + bump_matrix[GS].w * d.y);

		coordinates = float4(bumped, 0.0, 1.0);
		lookup = true;
		break;
	}
	case MODE_DOT_PRODUCT:
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		GS_T = float4(0.0);
		break;
#if GS >= 1
	case MODE_DOT_ST:
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		coordinates = float4(GS_CAT(dot, GS_PREVIOUS), GS_DOT, 0.0, 1.0);
		lookup = true;
		break;
	case MODE_DOT_ZW:
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		GS_T = float4(0.0);
		/* the stage expresses depth in units of the Xbox's 24-bit buffer */
		replaced_depth = GS_DOT > 0.0 ? clamp(GS_CAT(dot, GS_PREVIOUS) / GS_DOT / 16777215.0, 0.0, 1.0) : 1.0;
		break;
#endif
	case MODE_DOT_REFLECT_DIFFUSE:
		/* the normal takes its third component from stage 3's dot product */
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		dot3 = dot(xT3.xyz, dot_map(stage_texel((ps_state56 >> 20u) & 3u, t0, t1, t2, t3).rgb, (ps_state55 >> 8u) & 7u));
		coordinates = float4(dot1, dot2, dot3, 1.0);
		lookup = true;
		break;
	case MODE_DOT_REFLECT_SPECULAR:
	case MODE_DOT_REFLECT_SPECULAR_CONSTANT:
	{
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		float3 n = float3(dot1, dot2, dot3);
		float3 e = mode == MODE_DOT_REFLECT_SPECULAR ? float3(xT1.w, xT2.w, xT3.w) : ps_c0[0].xyz;
		float3 r = 2.0 * n * dot(n, e) / max(dot(n, n), 1.0e-20) - e;

		coordinates = float4(r, 1.0);
		lookup = true;
		break;
	}
	case MODE_DOT_STR_3D:
	case MODE_DOT_STR_CUBE:
		GS_DOT = dot(GS_X.xyz, GS_DOT_INPUT);
		coordinates = float4(dot1, dot2, dot3, 1.0);
		lookup = true;
		break;
	case MODE_DEPENDENT_AR:
		coordinates = float4(GS_INPUT_TEXEL.a, GS_INPUT_TEXEL.r, 0.0, 1.0);
		lookup = true;
		break;
	case MODE_DEPENDENT_GB:
		coordinates = float4(GS_INPUT_TEXEL.g, GS_INPUT_TEXEL.b, 0.0, 1.0);
		lookup = true;
		break;
	default:
		/* a NONE stage reads as (0, 0, 0, 1); a sampling stage without a texture stays 0 */
		GS_T = programmed == MODE_NONE ? float4(0.0, 0.0, 0.0, 1.0) : float4(0.0);
		break;
	}
	if (lookup)
	{
		if (kind == KIND_3D)
		{
			if (GS_HAS_3D)
			{
				GS_SAMPLE(GS_TEX_3D, (coordinates).xyz)
			}
		}
		else if (kind == KIND_CUBE)
		{
			if (GS_HAS_CUBE)
			{
				GS_SAMPLE(GS_TEX_CUBE, (coordinates).xyz)
			}
		}
		else if (GS_HAS_2D)
		{
			if (kind == KIND_2D_FOVEATED)
			{
				if (ps_foveated)
					GS_T = GS_TEX_2D.sample(GS_SAMPLER, foveated_coordinates((coordinates).xy * texture_scale[GS].xy,
						rate_map, foveation[GS * 2], foveation[GS * 2 + 1]), bias(lod_bias));
			}
			else if (kind == KIND_2D_CONTENT)
			{
				GS_SAMPLE(GS_TEX_2D, min((coordinates).xy * texture_scale[GS].xy, texture_scale[GS].zw))
			}
			else
			{
				GS_SAMPLE(GS_TEX_2D, (coordinates).xy * texture_scale[GS].xy)
			}
		}
		if (mode == MODE_BUMPENVMAP_LUMINANCE)
			GS_T *= bump_luminance[GS].x * GS_INPUT_TEXEL.r + bump_luminance[GS].y;
#if GS == 0
		/* a high-res HUD meter's discrete thresholds, read at level zero without filtering (hud_hires.h) */
		if ((mode == MODE_PROJECT2D || mode == MODE_PROJECT3D) && (ps_coverage & 2u) != 0u && kind == KIND_2D && ps_tex0_2d)
		{
			float2 uv = (coordinates).xy * texture_scale[0].xy;
			int2 size = int2(tex0_2d.get_width(0), tex0_2d.get_height(0));
			int2 pixel = clamp(int2(floor(uv * float2(size))), int2(0), size - 1);
			float threshold = tex0_2d.read(uint2(pixel), 0).r;

			if (threshold > 0.0)
				t0.rb = float2(threshold);
		}
#endif
	}
	/* channels the application marked signed (D3DTSS_COLORSIGN), then alpha kill */
	if (mode_samples(mode))
	{
		const uint sign = (ps_color_sign >> (8u * GS)) & 0xffu;

		if ((sign & 1u) != 0u) GS_T.a = signed_byte(GS_T.a);
		if ((sign & 2u) != 0u) GS_T.r = signed_byte(GS_T.r);
		if ((sign & 4u) != 0u) GS_T.g = signed_byte(GS_T.g);
		if ((sign & 8u) != 0u) GS_T.b = signed_byte(GS_T.b);
		if (((ps_alpha_kill >> GS) & 1u) != 0u)
		{
			if (GS_T.a == 0.0)
				discard_fragment();
		}
	}
}

#undef GS_CAT_
#undef GS_CAT
#undef GS_CAT3_
#undef GS_CAT3
#undef GS_T
#undef GS_X
#undef GS_DOT
#undef GS_SAMPLER
#undef GS_WHITE_SAMPLER
#undef GS_WHITE
#undef GS_BORDER
#undef GS_TEX_2D
#undef GS_TEX_3D
#undef GS_TEX_CUBE
#undef GS_HAS_2D
#undef GS_HAS_3D
#undef GS_HAS_CUBE
#undef GS_INPUT_TEXEL
#undef GS_DOT_INPUT
#undef GS_SAMPLE
