/* The re-aim's GPU work (host_turn_warp.m), kept apart from the presenter so a test can run it offscreen
(tests/turn_warp_encode_probe.m): the shader, its parameters, and the passes that draw a frame into a target.
Apache-2.0. */
#pragma once
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <math.h>
#include <simd/simd.h>
#include "depth_decode.h"

static NSString *const turn_warp_shader_source = @
"#include <metal_stdlib>\n"
"using namespace metal;\n"
"struct Parameters { float3x3 turn; float2 tangents; float2 content; float overscan; int scene; int reaim; int stencil; int moved; float4 offset; float p22; float p32; int mesh; float bars; float2 drawn; int fill_marker; };\n"
"struct Corner { float4 position [[position]]; float2 ndc; };\n"
"vertex Corner warp_vertex(uint id [[vertex_id]]) {\n"
"  float2 p = float2(id == 1 ? 3.0 : -1.0, id == 2 ? 3.0 : -1.0); Corner c; c.position = float4(p, 0, 1); c.ndc = p; return c; }\n"
"static float2 uv_of(float2 ndc, float2 content) { return float2(ndc.x * 0.5 + 0.5, 0.5 - ndc.y * 0.5) * content; }\n"
"static bool gun_at(texture2d<uint> stencil, float2 uv, int on) { if (!on) return false;\n"
"  float2 size = float2(stencil.get_width(), stencil.get_height());\n"
"  return (stencil.read(uint2(clamp(uv, 0.0, 0.9999) * size)).r & 1u) != 0u; }\n"
DEPTH_VIEW_DISTANCE_MSL
"constant float NEAREST = 0.2;\n"
/* the shader's loops run at most these many steps, whatever the frame: the moved-view search and the gun-hole fill */
"constant int MOVED_STEPS_MAX = 28;\n"
"constant int GUN_FILL_STEPS = 80;\n"
/* where the shown ray meets the drawn frame's surfaces. The ray starts at the shown camera, OFFSET from the drawn one; its
points are OFFSET * w + ray (w one over the distance), which the drawn frame projects without dividing by w; w = 0 is the
direction alone. A pixel along that line answers if its own surface's w puts it where it is: how far off, in pixels, is
what its surface's place misses it by. From near to far the first that does, and again from there; and otherwise (what the
drawn frame never saw) the least far off of what is behind the nearest surface met */
/* (functions, not lambdas: Metal before 3.2, iPadOS 17 on the A10X, has none) */
"static float2 moved_uv_at(float w, float3 ray, constant Parameters &p) {\n"
"  float3 q = p.offset.xyz * w + ray; float2 ndc = q.z < -1e-4 ? -q.xy / q.z / p.tangents : float2(9.0);\n"
"  return uv_of(clamp(ndc, -p.drawn, p.drawn), p.content); }\n"
/* (the surface's w along the ray: its distance along the drawn view, as a multiple of the ray) */
"static float moved_seen_at(float2 uv, float w, float3 ray, constant Parameters &p, depth2d<float> depth) {\n"
"  constexpr sampler nearest(filter::nearest, address::clamp_to_edge);\n"
"  float z = depth_view_distance(depth.sample(nearest, uv), p.p22, p.p32);\n"
"  return clamp(-(p.offset.z * w + ray.z) / max(z, 0.01), 0.0, 20.0); }\n"
"#define uv_at(w) moved_uv_at((w), ray, p)\n"
"#define seen_at(uv, w) moved_seen_at((uv), (w), ray, p, depth)\n"
"static float2 moved_uv(float3 ray, constant Parameters &p, texture2d<uint> stencil, depth2d<float> depth) {\n"
"  float most = 1.0 / NEAREST;\n"
"  float2 size = float2(depth.get_width(), depth.get_height());\n"
"  float2 far_uv = uv_at(0.0);\n"
"  float pixels = length((uv_at(most) - far_uv) * size);\n"
"  int steps = clamp(int(pixels / 3.0), 4, MOVED_STEPS_MAX);\n"
"  float per_w = pixels / most, nearest_seen = 0.0, off_behind = 1e9, off_any = 1e9;\n"
"  float2 any = far_uv, behind = far_uv; bool have_behind = false;\n"
"  for (int i = 0; i <= MOVED_STEPS_MAX; i++) { if (i > steps) break;\n"
"    float t = 1.0 - float(i) / float(steps), w = t * t * most, t2 = t + 1.0 / float(steps);\n"
"    float2 uv = uv_at(w);\n"
"    if (gun_at(stencil, uv, p.stencil)) continue;\n"
"    float s = seen_at(uv, w), off = abs(s - w) * per_w;\n"
"    if (off < (t2 * t2 * most - w) * per_w + 1.5) {\n"
"      float2 u1 = uv_at(s); float s1 = seen_at(u1, s);\n"
"      float2 u2 = uv_at(s1); float s2 = seen_at(u2, s1);\n"
"      if (!gun_at(stencil, u2, p.stencil) && abs(s2 - s1) * per_w < 1.5) return uv_at(s2); }\n"
"    nearest_seen = max(nearest_seen, s);\n"
"    if (off < off_any) { off_any = off; any = uv; }\n"
"    if (s < nearest_seen * 0.8 && off < off_behind) { off_behind = off; behind = uv; have_behind = true; } }\n"
"  return have_behind ? behind : any; }\n"
"#undef uv_at\n"
"#undef seen_at\n"
/* the grid mesh: the drawn frame's depth every GRID.z pixels, each point moved to where the shown camera sees it
and the cells between drawn as flat pieces, nearest in front; what each shown pixel gets is the drawn frame's place, which
the re-aim then reads in place of moved_uv's search. A cell across a depth edge is stretched across the gap */
"struct MeshPoint { float4 position [[position]]; float2 uv; float gun; };\n"
"vertex MeshPoint mesh_vertex(uint id [[vertex_id]], constant Parameters &p [[buffer(0)]], constant uint4 &grid [[buffer(1)]],\n"
"  depth2d<float> depth [[texture(0)]], texture2d<uint> stencil [[texture(1)]]) {\n"
"  const uint2 corners[6] = { uint2(0, 0), uint2(1, 0), uint2(0, 1), uint2(1, 0), uint2(1, 1), uint2(0, 1) };\n"
"  uint cell = id / 6u; uint2 g = uint2(cell % grid.x, cell / grid.x) + corners[id % 6u];\n"
"  float2 size = float2(depth.get_width(), depth.get_height());\n"
"  float2 uv = min(float2(g) * float(grid.z) / size, p.content);\n"
"  float z = max(depth_view_distance(depth.read(uint2(min(uv * size, size - 1.0))), p.p22, p.p32), NEAREST);\n"
"  float2 ndc = float2(uv.x / p.content.x * 2.0 - 1.0, 1.0 - uv.y / p.content.y * 2.0);\n"
"  float3 s = transpose(p.turn) * (float3(ndc * p.tangents, -1.0) * z - p.offset.xyz);\n"
/* (a point on the gun is not the world's: every cell it is a corner of is left out, for the gap to be filled as without a
mesh, never stretched to the gun's depth) */
"  MeshPoint o; o.uv = uv; o.gun = gun_at(stencil, uv, p.stencil) ? 1.0 : 0.0;\n"
"  o.position = s.z < -1e-3 ? float4(-s.xy / s.z / p.tangents * p.overscan, -s.z / (1.0 - s.z), 1.0) : float4(0.0, 0.0, 2.0, 1.0);\n"
"  return o; }\n"
"fragment float4 mesh_fragment(MeshPoint in [[stage_in]], constant Parameters &p [[buffer(0)]], texture2d<uint> stencil [[texture(1)]]) {\n"
"  if (in.gun > 0.0 || gun_at(stencil, in.uv, p.stencil)) discard_fragment();\n"
"  return float4(in.uv, 0.0, 1.0); }\n"
"fragment float4 warp_fragment(Corner in [[stage_in]], constant Parameters &p [[buffer(0)]],\n"
"  texture2d<float> picture [[texture(0)]], texture2d<float> scene [[texture(1)]], texture2d<uint> stencil [[texture(2)]],\n"
"  texture2d<float> bare [[texture(3)]], depth2d<float> depth [[texture(4)]],\n"
"  texture2d<float> full [[texture(5)]], texture2d<float> mesh [[texture(6)]]) {\n"
"  constexpr sampler linear(filter::linear, address::clamp_to_edge);\n"
"#define scene_at(uv) (scene.sample(linear, (uv)).rgb)\n"
"  float4 shown = picture.sample(linear, uv_of(in.ndc, 1.0));\n"
"  if (!p.scene) return float4(shown.rgb, 1.0);\n"
/* (a cinematic bar, and what is drawn on it, is shown as drawn) */
"  { float y = uv_of(in.ndc, 1.0).y; if (y < p.bars || y > 1.0 - p.bars) return float4(shown.rgb, 1.0); }\n"
"  float2 fixed_ndc = in.ndc / p.overscan, fixed_uv = uv_of(fixed_ndc, p.content);\n"
"  if (!p.reaim) return float4(shown.rgb, 1.0);\n"
/* the HUD is what the finished picture has that the scene under it has not, and stays where it is: exact for what it
adds; where it darkens (an opaque part, a menu) the finished picture is shown as it is, its scene unturned */
"  float3 hud = full.sample(linear, uv_of(in.ndc, 1.0)).rgb - bare.sample(linear, uv_of(in.ndc, 1.0)).rgb;\n"
"  float darkened = smoothstep(0.02, 0.08, -min(min(hud.r, hud.g), hud.b));\n"
"  float3 color;\n"
"  if (gun_at(stencil, fixed_uv, p.stencil)) color = scene_at(fixed_uv);\n"
"  else {\n"
"    float3 ray = p.turn * float3(fixed_ndc * p.tangents, -1.0);\n"
"    float2 ndc = ray.z < 0.0 ? -ray.xy / ray.z / p.tangents : float2(9.0);\n"
/* (past what the frame drew, its edge is drawn out) */
"    { float2 uv = uv_of(clamp(ndc, -p.drawn, p.drawn), p.content);\n"
"      if (p.moved && p.mesh) { constexpr sampler nearest(filter::nearest, address::clamp_to_edge);\n"
"        float2 m = mesh.sample(nearest, uv_of(in.ndc, 1.0)).rg; if (m.x >= 0.0) uv = m; }\n"
"      else if (p.moved) uv = moved_uv(ray, p, stencil, depth);\n"
/* a hole the gun covered in the frame: the nearest world beside it, across */
"      int filled = 0;\n"
"      if (gun_at(stencil, uv, p.stencil)) { float step = 4.0 / float(stencil.get_width()); float2 best = uv; filled = 2;\n"
"        for (int i = 1; i <= GUN_FILL_STEPS; i++) { float2 a = uv + float2(step * i, 0), b = uv - float2(step * i, 0);\n"
"          if (a.x < p.content.x && !gun_at(stencil, a, 1)) { best = a; filled = 1; break; }\n"
"          if (b.x > 0.0 && !gun_at(stencil, b, 1)) { best = b; filled = 1; break; } } uv = best; }\n"
"      color = scene_at(uv);\n"
"      /* (debug.turn_warp_fill_marker: a filled pixel is flat magenta, one whose search ran out flat cyan) */\n"
"      if (p.fill_marker && filled) color = filled == 1 ? float3(1.0, 0.0, 1.0) : float3(0.0, 1.0, 1.0); } }\n"
"  return float4(saturate(mix(color + hud, shown.rgb, darkened)), 1.0); }\n"
"#undef scene_at\n";

struct turn_warp_parameters { simd_float3x3 turn; simd_float2 tangents, content; float overscan; int scene, reaim, stencil, moved; simd_float4 offset; float p22, p32; int mesh; float bars; simd_float2 drawn; int fill_marker; };

/* the pipelines the passes draw with, and the grid mesh's own targets, which turn_warp_encode sizes to the target */
struct turn_warp_gpu
{
	id<MTLRenderPipelineState> pipeline, mesh_pipeline;
	id<MTLDepthStencilState> mesh_nearest;
	id<MTLTexture> mesh_map, mesh_depth;
	/* the grid mesh's cell in pixels; 0: the per-pixel re-aim */
	unsigned mesh_cell;
};

/* HAVE if it already has this format and size, else a new private texture */
static inline id<MTLTexture> turn_warp_texture_like(id<MTLTexture> have, id<MTLDevice> device, MTLPixelFormat format,
	NSUInteger width, NSUInteger height, MTLTextureUsage usage)
{
	MTLTextureDescriptor *descriptor;

	if (have && have.pixelFormat == format && have.width == width && have.height == height)
		return have;
	descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format width:width height:height mipmapped:NO];
	descriptor.usage = usage;
	descriptor.storageMode = MTLStorageModePrivate;
	return [device newTextureWithDescriptor:descriptor];
}

/* the re-aim of PICTURE (with its scene, gun stencil, HUD-less copy, depth and HUD copy) into TARGET: with the grid mesh,
its map first. The last pass clears TARGET to black and draws the full-screen triangle over it. */
static inline void turn_warp_encode(struct turn_warp_gpu *gpu, id<MTLCommandBuffer> commands, id<MTLTexture> target,
	struct turn_warp_parameters parameters, id<MTLTexture> picture, id<MTLTexture> scene, id<MTLTexture> stencil,
	id<MTLTexture> bare, id<MTLTexture> depth, id<MTLTexture> full)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLRenderCommandEncoder> encoder;
	id<MTLDevice> device = picture.device;

	parameters.mesh = parameters.mesh && parameters.moved && depth;
	parameters.mesh = parameters.mesh && gpu->mesh_pipeline;
	if (parameters.mesh)
	{
		unsigned cell = gpu->mesh_cell;
		simd_uint4 grid = { (unsigned)ceil(depth.width * parameters.content.x / cell),
			(unsigned)ceil(depth.height * parameters.content.y / cell), cell, 0 };

		gpu->mesh_map = turn_warp_texture_like(gpu->mesh_map, device, MTLPixelFormatRG32Float, target.width, target.height,
			MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead);
		gpu->mesh_depth = turn_warp_texture_like(gpu->mesh_depth, device, MTLPixelFormatDepth32Float, target.width, target.height, MTLTextureUsageRenderTarget);
		pass.colorAttachments[0].texture = gpu->mesh_map;
		pass.colorAttachments[0].loadAction = MTLLoadActionClear;
		pass.colorAttachments[0].clearColor = MTLClearColorMake(-1.0, -1.0, 0.0, 0.0);
		pass.colorAttachments[0].storeAction = MTLStoreActionStore;
		pass.depthAttachment.texture = gpu->mesh_depth;
		pass.depthAttachment.loadAction = MTLLoadActionClear;
		pass.depthAttachment.clearDepth = 1.0;
		pass.depthAttachment.storeAction = MTLStoreActionDontCare;
		encoder = [commands renderCommandEncoderWithDescriptor:pass];
		encoder.label = @"turn warp mesh";
		[encoder setRenderPipelineState:gpu->mesh_pipeline];
		[encoder setDepthStencilState:gpu->mesh_nearest];
		[encoder setVertexBytes:&parameters length:sizeof(parameters) atIndex:0];
		[encoder setVertexBytes:&grid length:sizeof(grid) atIndex:1];
		[encoder setVertexTexture:depth atIndex:0];
		[encoder setVertexTexture:stencil atIndex:1];
		[encoder setFragmentBytes:&parameters length:sizeof(parameters) atIndex:0];
		[encoder setFragmentTexture:stencil atIndex:1];
		[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:(NSUInteger)grid.x * grid.y * 6];
		[encoder endEncoding];
		pass = [MTLRenderPassDescriptor renderPassDescriptor];
	}
	pass.colorAttachments[0].texture = target;
	pass.colorAttachments[0].loadAction = MTLLoadActionClear;
	pass.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 1.0);
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	encoder = [commands renderCommandEncoderWithDescriptor:pass];
	encoder.label = @"turn warp";
	[encoder setRenderPipelineState:gpu->pipeline];
	[encoder setFragmentBytes:&parameters length:sizeof(parameters) atIndex:0];
	[encoder setFragmentTexture:picture atIndex:0];
	[encoder setFragmentTexture:scene ?: picture atIndex:1];
	[encoder setFragmentTexture:stencil atIndex:2];
	[encoder setFragmentTexture:bare ?: picture atIndex:3];
	[encoder setFragmentTexture:depth atIndex:4];
	[encoder setFragmentTexture:full ?: picture atIndex:5];
	[encoder setFragmentTexture:parameters.mesh ? gpu->mesh_map : picture atIndex:6];
	/* the full-screen triangle (warp_vertex): without it the pass leaves the drawable cleared and nothing else */
	[encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
	[encoder endEncoding];
}
