/*
GENERIC_VERTEX_BODY.H

The body every entry point of generic_vertex.metal shares (nv2a_vertex_shader_translate_lit's, in its order), with
VS_SLOTS the entry point's instruction slots. No include guard: it is the body's text.
*/

	float4 viewport_scale = u.viewport_scale[0];
	float4 viewport_offset = u.viewport_offset[0];
	float point_size = u.point_size[0].x;
	float screen_offset = u.screen_offset[0].x;
	float4 screen_ui_transform = u.screen_ui_transform[0];
	Program p;
	VertexOut out;

#define VS_FETCH(n) \
	p.v[n] = (vs_packed_mask & (1u << n)) != 0u ? unpack_normpacked3(fetch_packed(n, vid, table, stream##n, attribute_kind##n)) : \
		fetch_attribute(n, vid, table, stream##n, attribute_kind##n);
	VS_FETCH(0) VS_FETCH(1) VS_FETCH(2) VS_FETCH(3) VS_FETCH(4) VS_FETCH(5) VS_FETCH(6) VS_FETCH(7)
	VS_FETCH(8) VS_FETCH(9) VS_FETCH(10) VS_FETCH(11) VS_FETCH(12) VS_FETCH(13) VS_FETCH(14) VS_FETCH(15)
#undef VS_FETCH
	for (uint index = 0u; index < 12u; index++)
		p.r[index] = float4(0.0);
	p.r[12] = float4(0.0, 0.0, 0.0, 1.0);
	for (uint index = 0u; index < 13u; index++)
		p.o[index] = float4(0.0, 0.0, 0.0, 1.0);
	p.o[1] = float4(0.0);
	p.o[5] = float4(1.0);
	p.o[6] = float4(point_size);
	p.a0 = 0;
	p.clip_position = float4(0.0);
	p.clip_captured = false;
	p.depth_za = float4(0.0);
	p.depth_zb = float4(0.0);
	p.depth_wa = float4(0.0);
	p.depth_wb = float4(0.0);
	p.clip_reversed = 0.0;
	p.clip_reversed_kept = false;

	VS_SLOTS(VS_RUN)

	{
		float4 oPos = p.r[12];
		float4 gl_Position;
		/* undo the screen-space conversion done with c[-38] and c[-37] */
		float3 scale = float3(viewport_scale.x != 0.0 ? viewport_scale.x : 1.0,
			viewport_scale.y != 0.0 ? viewport_scale.y : 1.0,
			viewport_scale.z != 0.0 ? viewport_scale.z : 1.0);
		float4 position;

		if (p.clip_captured)
			position = float4((p.clip_position.xyz * c[58].xyz + (c[59].xyz + float3(0.5 + screen_offset, 0.5, 0.0)
				- viewport_offset.xyz) * p.clip_position.w) / scale, p.clip_position.w);
		else
			position = float4((float3(oPos.xy + float2(0.5 + screen_offset, 0.5), oPos.z) - viewport_offset.xyz) / scale * oPos.w, oPos.w);
		if (screen_ui_transform.x != 1.0)
			position.xy = position.xy * screen_ui_transform.x + ((screen_ui_transform.x - 1.0) * viewport_offset.xy
				+ float2(0.0, screen_ui_transform.y)) * position.w / scale.xy;
		if (!(abs(position.w) > 0.0))
			position = float4(0.0, 0.0, 0.0, -1.0);
		gl_Position = position;
		/* reversed depth: 1 at the near plane */
		if (vs_reversed_op != 0u && p.clip_captured && p.clip_reversed_kept && abs(p.clip_position.w) > 0.0)
			gl_Position.z = (p.clip_reversed * c[58].z + p.clip_position.w * ((scale.z - c[58].z)
				- (c[59].z - viewport_offset.z))) / scale.z;
		else
			gl_Position.z = gl_Position.w - gl_Position.z;
#ifdef GENERIC_SALT
		/* (timing tools: a constant that changes the code, so that no cache holds the function) */
		if (c[0].x > float(vs_salt) + 16.0)
			gl_Position.x = 0.0;
#endif
		out.gl_Position = gl_Position;
	}
	out.gl_PointSize = p.o[6].x;
	out.xD0 = clamp(p.o[3], 0.0, 1.0);
	out.xD1 = clamp(p.o[4], 0.0, 1.0);
	out.xB0 = clamp(p.o[7], 0.0, 1.0);
	out.xB1 = clamp(p.o[8], 0.0, 1.0);
	out.xT0 = p.o[9];
	out.xT1 = p.o[10];
	out.xT2 = p.o[11];
	out.xT3 = p.o[12];
	out.xFog = p.o[5].x;
	return out;
