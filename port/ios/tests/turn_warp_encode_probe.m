/* turn_warp_encode (port/ios/host/turn_warp_encode.h), the re-aim's passes, on the Mac's GPU offscreen: a target filled
with magenta first must come back holding the picture, for every path a frame can take with no turn and no move (the
plain copy, a menu's picture with no re-aim, the per-pixel re-aim, the searched move and the grid mesh), and holding the
picture's middle stretched over it with overscan. A final pass that draws nothing leaves the target cleared and nothing
else, which is what put a solid color on screen. Text and panels drawn after host_turn_warp_before_hud (in the finished
picture and the full copy, not in the bare one) must come out where they were drawn, over the re-aimed scene, including
on the top and bottom rows. Where a turn uncovers the gun's hole, the fill shows the world beside the gun (never the
gun or its unmasked glow) and reads from about the same place on neighboring rows. Skips itself where there is no Metal
device. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "turn_warp_encode.h"

enum { WIDTH = 96, HEIGHT = 64 };

/* what is drawn after host_turn_warp_before_hud: a strip of text on the top rows, one on the bottom rows and a line of
letters across the middle */
static int marked(int x, int y)
{
	return (y < 2 && x >= 10 && x < 40) || (y >= HEIGHT - 2 && x >= 50 && x < 80) ||
		(y >= 30 && y < 34 && x >= 20 && x < 70 && x % 3 != 0);
}

enum under { PATTERN, BLACK, GRAY };
enum mark { NO_MARKS, WHITE_MARKS, BLACK_MARKS };

/* the picture: red rises left to right and green top to bottom, one step a pixel, so a linear sample at any place
reads that place back; blue is a checker, which a stretched or garbled frame does not keep. UNDER BLACK or GRAY is a
plain color instead; MARKS draws white text or a black panel over it where marked() */
static id<MTLTexture> make_image(id<MTLDevice> device, enum under under, enum mark marks)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA32Float
		width:WIDTH height:HEIGHT mipmapped:NO];
	id<MTLTexture> picture;
	float *pixels = calloc(WIDTH * HEIGHT * 4, sizeof(float));
	int x, y;

	descriptor.usage = MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	picture = [device newTextureWithDescriptor:descriptor];
	for (y = 0; y < HEIGHT; y++)
		for (x = 0; x < WIDTH; x++)
		{
			float *p = pixels + (y * WIDTH + x) * 4;

			p[0] = (x + 0.5f) / WIDTH;
			p[1] = (y + 0.5f) / HEIGHT;
			p[2] = ((x / 8 + y / 8) & 1) ? 0.75f : 0.25f;
			if (under != PATTERN)
				p[0] = p[1] = p[2] = under == GRAY ? 0.5f : 0.0f;
			if (marks != NO_MARKS && marked(x, y))
				p[0] = p[1] = p[2] = marks == WHITE_MARKS ? 1.0f : 0.0f;
			p[3] = 1.0f;
		}
	[picture replaceRegion:MTLRegionMake2D(0, 0, WIDTH, HEIGHT) mipmapLevel:0 withBytes:pixels
		bytesPerRow:WIDTH * 4 * sizeof(float)];
	free(pixels);
	return picture;
}

/* the size of the frames make_target, make_stencil and the gun fill case use, and the width of the gun's glow in it */
static int frame_w = WIDTH, frame_h = HEIGHT, gun_glow = 2;

static id<MTLTexture> make_target(id<MTLDevice> device)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
		width:frame_w height:frame_h mipmapped:NO];
	id<MTLTexture> target;
	uint32_t *pixels = malloc(frame_w * frame_h * 4);
	int i;

	descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	target = [device newTextureWithDescriptor:descriptor];
	for (i = 0; i < frame_w * frame_h; i++)
		pixels[i] = 0xffff00ffu; /* magenta, BGRA */
	[target replaceRegion:MTLRegionMake2D(0, 0, frame_w, frame_h) mipmapLevel:0 withBytes:pixels bytesPerRow:frame_w * 4];
	free(pixels);
	return target;
}

/* a depth target cleared to STORED everywhere (no draw: the clear is the point) */
static id<MTLTexture> make_depth(id<MTLDevice> device, id<MTLCommandQueue> queue, double stored)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float
		width:frame_w height:frame_h mipmapped:NO];
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
	id<MTLCommandBuffer> commands = [queue commandBuffer];
	id<MTLTexture> depth;

	descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModePrivate;
	depth = [device newTextureWithDescriptor:descriptor];
	pass.depthAttachment.texture = depth;
	pass.depthAttachment.loadAction = MTLLoadActionClear;
	pass.depthAttachment.clearDepth = stored;
	pass.depthAttachment.storeAction = MTLStoreActionStore;
	[[commands renderCommandEncoderWithDescriptor:pass] endEncoding];
	[commands commit];
	[commands waitUntilCompleted];
	return depth;
}

static id<MTLTexture> make_stencil(id<MTLDevice> device)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR8Uint
		width:frame_w height:frame_h mipmapped:NO];
	id<MTLTexture> stencil;
	uint8_t *zero = calloc(frame_w * frame_h, 1);

	descriptor.usage = MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	stencil = [device newTextureWithDescriptor:descriptor];
	[stencil replaceRegion:MTLRegionMake2D(0, 0, frame_w, frame_h) mipmapLevel:0 withBytes:zero bytesPerRow:frame_w];
	free(zero);
	return stencil;
}

/* the picture as read at shown pixel (X, Y) with OVERSCAN: the middle 1/OVERSCAN of its CONTENT part (the top left
CW x CH of the texture) stretched over the target */
static void expected(int x, int y, float overscan, float cw, float ch, float rgb[3])
{
	float u = (0.5f + ((x + 0.5f) / WIDTH - 0.5f) / overscan) * cw, v = (0.5f + ((y + 0.5f) / HEIGHT - 0.5f) / overscan) * ch;
	int cx = (int)floorf(u * WIDTH), cy = (int)floorf(v * HEIGHT);

	rgb[0] = fminf(fmaxf(u, 0.5f / WIDTH), 1.0f - 0.5f / WIDTH);
	rgb[1] = fminf(fmaxf(v, 0.5f / HEIGHT), 1.0f - 0.5f / HEIGHT);
	rgb[2] = ((cx / 8 + cy / 8) & 1) ? 0.75f : 0.25f;
}

static int check(const char *name, id<MTLTexture> target, float overscan, float cw, float ch, enum mark marks)
{
	uint8_t *pixels = malloc(WIDTH * HEIGHT * 4);
	int x, y, bad = 0, magenta = 0;
	float worst = 0.0f;

	[target getBytes:pixels bytesPerRow:WIDTH * 4 fromRegion:MTLRegionMake2D(0, 0, WIDTH, HEIGHT) mipmapLevel:0];
	for (y = 0; y < HEIGHT; y++)
		for (x = 0; x < WIDTH; x++)
		{
			uint8_t *p = pixels + (y * WIDTH + x) * 4; /* BGRA */
			float want[3], got[3] = { p[2] / 255.0f, p[1] / 255.0f, p[0] / 255.0f }, off;
			int c;

			if (p[0] == 255 && p[1] == 0 && p[2] == 255)
				magenta++;
			/* (what was drawn after before_hud is shown where it was drawn, whatever the scene under it does) */
			if (marks != NO_MARKS && marked(x, y))
			{
				float want_mark = marks == WHITE_MARKS ? 1.0f : 0.0f;

				for (c = 0; c < 3; c++)
				{
					off = fabsf(got[c] - want_mark);
					worst = fmaxf(worst, off);
					if (off > 3.0f / 255.0f)
						bad++;
				}
				if (p[3] != 255)
					bad++;
				continue;
			}
			expected(x, y, overscan, cw, ch, want);
			for (c = 0; c < 2; c++)
			{
				off = fabsf(got[c] - want[c]);
				worst = fmaxf(worst, off);
				if (off > 3.0f / 255.0f)
					bad++;
			}
			/* (the checker's edges blend under a linear sample: only its pixels away from an edge are held to it) */
			{
				float u = (0.5f + ((x + 0.5f) / WIDTH - 0.5f) / overscan) * cw;
				float v = (0.5f + ((y + 0.5f) / HEIGHT - 0.5f) / overscan) * ch;
				float fx = fmodf(u * WIDTH, 8.0f), fy = fmodf(v * HEIGHT, 8.0f);

				if (fx > 1.0f && fx < 7.0f && fy > 1.0f && fy < 7.0f && fabsf(got[2] - want[2]) > 3.0f / 255.0f)
					bad++;
			}
			if (p[3] != 255)
				bad++;
		}
	free(pixels);
	printf("turn-warp-encode-probe: %-24s %-12s overscan %.2f: %d bad, %d magenta, worst %.4f\n", name,
		marks == WHITE_MARKS ? "white text" : marks == BLACK_MARKS ? "black panel" : "", overscan, bad, magenta, worst);
	return bad == 0 && magenta == 0;
}

/* the gun-hole fill's class test: a gun drawn as a slanted band of foreground blue with a two-texel unmasked glow on each
side (the soft rim the stencil does not cover), re-aimed by small turns either way, on a frame that fills its picture and
on one with overscan and a part-height picture, through every path a moving frame can take (the per-pixel re-aim, the
searched move and the grid mesh). Where the turn brings the gun's hole into view, the fill must show the world beside the
gun, never the gun or its glow, and neighboring rows must read from about the same place (rows that each pick their own
side or their own edge show as a comb). Pixels whose source sits beside the band, where a filtered read rightly blends the
glow, are not judged. */
static int box_left, box_right, box_top; /* an upright box in place of the slanted band, when BOX_RIGHT is set */
static int gun_left(int y) { return box_right ? box_left : 40 * (frame_w / WIDTH) + y * (frame_w / WIDTH) / (8 * (frame_h / HEIGHT)); }
static int gun_right(int y) { return box_right ? box_right : 54 * (frame_w / WIDTH) + y * (frame_w / WIDTH) / (8 * (frame_h / HEIGHT)); }

static int on_gun(int x, int y)
{
	return y >= box_top && y < frame_h && x >= gun_left(y) && x < gun_right(y);
}

static id<MTLTexture> make_gun_picture(id<MTLDevice> device)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA32Float
		width:frame_w height:frame_h mipmapped:NO];
	float *pixels = calloc(frame_w * frame_h * 4, sizeof(float));
	id<MTLTexture> picture;
	int x, y;

	descriptor.usage = MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	picture = [device newTextureWithDescriptor:descriptor];
	for (y = 0; y < frame_h; y++)
		for (x = 0; x < frame_w; x++)
		{
			float *p = pixels + (y * frame_w + x) * 4;

			p[0] = (x + 0.5f) / frame_w;
			p[1] = (y + 0.5f) / frame_h;
			p[2] = ((x / 8 + y / 8) & 1) ? 0.75f : 0.25f;
			if (y >= box_top && x >= gun_left(y) - gun_glow && x < gun_right(y) + gun_glow)
				p[2] = 1.0f; /* the glow: the world's place, the gun's color */
			if (on_gun(x, y))
				p[0] = p[1] = 0.0f;
			p[3] = 1.0f;
		}
	[picture replaceRegion:MTLRegionMake2D(0, 0, frame_w, frame_h) mipmapLevel:0 withBytes:pixels
		bytesPerRow:frame_w * 4 * sizeof(float)];
	free(pixels);
	return picture;
}

static id<MTLTexture> make_gun_stencil(id<MTLDevice> device)
{
	id<MTLTexture> stencil = make_stencil(device);
	uint8_t *mask = calloc(frame_w * frame_h, 1);
	int x, y;

	for (y = 0; y < frame_h; y++)
		for (x = 0; x < frame_w; x++)
			mask[y * frame_w + x] = on_gun(x, y) ? 1 : 0;
	[stencil replaceRegion:MTLRegionMake2D(0, 0, frame_w, frame_h) mipmapLevel:0 withBytes:mask bytesPerRow:frame_w];
	free(mask);
	return stencil;
}

/* where the re-aim reads shown pixel (X, Y), in source texels, as the shader works it out without a move */
static void gun_source(int x, int y, float yaw, float overscan, float content, float tall, float *sx, float *sy, float *fx,
	float *fy)
{
	float nx = ((x + 0.5f) / frame_w * 2.0f - 1.0f) / overscan, ny = (1.0f - (y + 0.5f) / frame_h * 2.0f) / overscan;
	float vx = nx * 1.0f, vy = ny * 0.75f, vz = -1.0f;
	float rx = cosf(yaw) * vx + sinf(yaw) * vz, ry = vy, rz = -sinf(yaw) * vx + cosf(yaw) * vz;
	float dx = -rx / rz / 1.0f, dy = -ry / rz / 0.75f, limit_y = 0.998f * tall / overscan;

	*fx = (nx * 0.5f + 0.5f) * content * frame_w;
	*fy = (0.5f - ny * 0.5f) * content * frame_h;
	dx = fminf(fmaxf(dx, -0.998f), 0.998f);
	dy = fminf(fmaxf(dy, -limit_y), limit_y);
	*sx = (dx * 0.5f + 0.5f) * content * frame_w;
	*sy = (0.5f - dy * 0.5f) * content * frame_h;
}

/* the source texel holds the gun however the read rounds */
static int surely_on_gun(float sx, float sy)
{
	return on_gun((int)floorf(sx - 0.05f), (int)floorf(sy - 0.05f)) && on_gun((int)floorf(sx + 0.05f),
		(int)floorf(sy - 0.05f)) && on_gun((int)floorf(sx - 0.05f), (int)floorf(sy + 0.05f)) &&
		on_gun((int)floorf(sx + 0.05f), (int)floorf(sy + 0.05f));
}

static int gun_fill(id<MTLDevice> device, id<MTLCommandQueue> queue, struct turn_warp_gpu *gpu, id<MTLTexture> depth)
{
	static const float yaws[] = { -0.15f, -0.05f, 0.05f, 0.15f };
	static const struct { const char *name; float content, overscan, tall; } frames[] = {
		{ "full frame", 1.0f, 1.0f, 1.0f },
		{ "overscan", 0.75f, 1.5f, 1.15f },
	};
	static const struct { const char *name; int moved, mesh; } paths[] = {
		{ "re-aim", 0, 0 },
		{ "moved", 1, 0 },
		{ "mesh", 1, 1 },
	};
	id<MTLTexture> picture = make_gun_picture(device), stencil = make_gun_stencil(device);
	uint8_t *pixels = malloc(frame_w * frame_h * 4);
	float *source = malloc(frame_w * frame_h * sizeof(float));
	int *hole = malloc(frame_w * frame_h * sizeof(int));
	int ok = 1;
	size_t a, f, w;

	for (a = 0; a < sizeof(yaws) / sizeof(yaws[0]); a++)
		for (f = 0; f < sizeof(frames) / sizeof(frames[0]); f++)
			for (w = 0; w < sizeof(paths) / sizeof(paths[0]); w++)
			{
				struct turn_warp_parameters parameters = { 0 };
				id<MTLTexture> target = make_target(device);
				id<MTLCommandBuffer> commands = [queue commandBuffer];
				float c = sinf(yaws[a]), k = cosf(yaws[a]);
				int x, y, holes = 0, foreground = 0, jumps = 0;

				parameters.turn = simd_matrix(simd_make_float3(k, 0.0f, -c), simd_make_float3(0.0f, 1.0f, 0.0f),
					simd_make_float3(c, 0.0f, k));
				parameters.tangents = simd_make_float2(1.0f, 0.75f);
				parameters.content = simd_make_float2(frames[f].content, frames[f].content);
				parameters.drawn = simd_make_float2(0.998f, 0.998f * frames[f].tall / frames[f].overscan);
				parameters.overscan = frames[f].overscan;
				parameters.scene = 1;
				parameters.reaim = 1;
				parameters.stencil = 1;
				parameters.moved = paths[w].moved;
				parameters.mesh = paths[w].mesh;
				parameters.p22 = 0.0f;
				parameters.p32 = 1.0f;
				/* (one picture as the finished frame, the scene and both HUD copies: no HUD, so what shows is the re-aim) */
				turn_warp_encode(gpu, commands, target, parameters, picture, picture, stencil, picture, depth, picture);
				[commands commit];
				[commands waitUntilCompleted];
				assert(commands.status == MTLCommandBufferStatusCompleted);
				[target getBytes:pixels bytesPerRow:frame_w * 4 fromRegion:MTLRegionMake2D(0, 0, frame_w, frame_h)
					mipmapLevel:0];
				for (y = 0; y < frame_h; y++)
					for (x = 0; x < frame_w; x++)
					{
						const uint8_t *p = pixels + (y * frame_w + x) * 4; /* b, g, r, a */
						float sx, sy, fx, fy;
						int near, i = y * frame_w + x;

						hole[i] = 0;
						source[i] = (p[2] + 0.5f) / 255.0f * frame_w;
						gun_source(x, y, yaws[a], frames[f].overscan, frames[f].content, frames[f].tall, &sx, &sy, &fx,
							&fy);
						/* the gun itself, drawn where it was, or a pixel at the gun's edge in the unturned frame */
						if (on_gun((int)floorf(fx), (int)floorf(fy)) || on_gun((int)floorf(fx) - 1, (int)floorf(fy)) ||
							on_gun((int)floorf(fx) + 1, (int)floorf(fy)))
							continue;
						near = sx >= gun_left((int)sy) - 3.0f * gun_glow && sx < gun_right((int)sy) + 3.0f * gun_glow;
						if (surely_on_gun(sx, sy))
						{
							hole[i] = 1;
							holes++;
						}
						else if (near)
							continue;
						if (p[0] > 217)
						{
							if (foreground < 4)
								fprintf(stderr, "turn-warp-encode-probe: gun fill %s %s yaw %.2f: (%d, %d) %s shows the "
									"gun's color (b %d, source %.1f, %.1f)\n", frames[f].name, paths[w].name, yaws[a], x,
									y, hole[i] ? "in the hole" : "beside it", p[0], sx, sy);
							foreground++;
						}
					}
				/* filled rows one above the other read from about the same place */
				for (y = 1; y < frame_h; y++)
					for (x = 0; x < frame_w; x++)
						if (hole[y * frame_w + x] && hole[(y - 1) * frame_w + x] &&
							fabsf(source[y * frame_w + x] - source[(y - 1) * frame_w + x]) > 3.0f)
						{
							if (jumps < 4)
								fprintf(stderr, "turn-warp-encode-probe: gun fill %s %s yaw %.2f: rows %d and %d at "
									"column %d read %.1f and %.1f\n", frames[f].name, paths[w].name, yaws[a], y - 1, y,
									x, source[(y - 1) * frame_w + x], source[y * frame_w + x]);
							jumps++;
						}
				if (holes == 0)
				{
					fprintf(stderr, "turn-warp-encode-probe: gun fill %s %s yaw %.2f: the turn shows no hole\n",
						frames[f].name, paths[w].name, yaws[a]);
					ok = 0;
				}
				if (foreground || jumps)
					ok = 0;
				printf("turn-warp-encode-probe: gun fill %s %s yaw %+.2f: %d hole pixels, %d gun-colored, %d row jumps\n",
					frames[f].name, paths[w].name, yaws[a], holes, foreground, jumps);
			}
	free(pixels);
	free(source);
	free(hole);
	return ok;
}

/* One upright gun box, re-aimed by yaw or by pitch at the drawn size, and what the shader makes of each pixel: split screen
(no scene camera, so no re-aim: the frame goes through untouched), no stencil, a gun against either frame edge, a search
that runs out of steps, pitch alone, and a turn each way. A hole is a pixel the turned view reads from the gun but where
the gun was not drawn. */
static int gun_edges(id<MTLDevice> device, id<MTLCommandQueue> queue, struct turn_warp_gpu *gpu, id<MTLTexture> depth)
{
	enum { SPLIT, NO_STENCIL, FILLED, EXHAUSTED };
	static const struct
	{
		const char *name;
		int kind, left, right, top; /* the box, in 96ths of the width and 64ths of the height */
		float yaw, pitch;
		int from; /* which side of the box the fill comes from: -1 left, 1 right, 0 either */
	} cases[] = {
		{ "split screen", SPLIT, 40, 56, 0, 0.15f, 0.0f, 0 },
		{ "no stencil", NO_STENCIL, 40, 56, 0, 0.15f, 0.0f, 0 },
		{ "right edge, turning one way", FILLED, 76, 96, 0, 0.15f, 0.0f, -1 },
		{ "right edge, turning back", FILLED, 76, 96, 0, -0.15f, 0.0f, -1 },
		{ "left edge, turning one way", FILLED, 0, 20, 0, 0.15f, 0.0f, 1 },
		{ "left edge, turning back", FILLED, 0, 20, 0, -0.15f, 0.0f, 1 },
		{ "middle, turning one way", FILLED, 40, 56, 0, 0.15f, 0.0f, 0 },
		{ "middle, turning back", FILLED, 40, 56, 0, -0.15f, 0.0f, 0 },
		{ "pitch up", FILLED, 40, 56, 32, 0.0f, 0.15f, 0 },
		{ "pitch down", FILLED, 40, 56, 32, 0.0f, -0.15f, 0 },
		{ "search runs out", EXHAUSTED, 18, 96, 0, -1.2f, 0.0f, 0 },
		{ "search runs out, turning back", EXHAUSTED, 18, 96, 0, 1.2f, 0.0f, 0 },
	};
	int w = frame_w, h = frame_h, glow = gun_glow, ok = 1, exhausted_total = 0, middle_side = 0;
	uint8_t *pixels;
	size_t n;

	frame_w = 4 * WIDTH;
	frame_h = 4 * HEIGHT;
	gun_glow = 0;
	pixels = malloc(frame_w * frame_h * 4);
	for (n = 0; n < sizeof(cases) / sizeof(cases[0]); n++)
	{
		struct turn_warp_parameters parameters = { 0 };
		id<MTLTexture> target, picture, stencil;
		id<MTLCommandBuffer> commands = [queue commandBuffer];
		float cy = cosf(cases[n].yaw), sy_ = sinf(cases[n].yaw), cp = cosf(cases[n].pitch), sp = sinf(cases[n].pitch);
		int kind = cases[n].kind, x, y, holes = 0, wrong = 0, exhausted = 0, from_left = 0, from_right = 0;

		box_left = cases[n].left * frame_w / WIDTH;
		box_right = cases[n].right * frame_w / WIDTH;
		box_top = cases[n].top * frame_h / HEIGHT;
		picture = make_gun_picture(device);
		stencil = make_gun_stencil(device);
		target = make_target(device);
		parameters.turn = cases[n].pitch != 0.0f ?
			simd_matrix(simd_make_float3(1.0f, 0.0f, 0.0f), simd_make_float3(0.0f, cp, sp), simd_make_float3(0.0f, -sp, cp)) :
			simd_matrix(simd_make_float3(cy, 0.0f, -sy_), simd_make_float3(0.0f, 1.0f, 0.0f), simd_make_float3(sy_, 0.0f, cy));
		parameters.tangents = simd_make_float2(1.0f, 0.75f);
		parameters.content = simd_make_float2(1.0f, 1.0f);
		parameters.drawn = simd_make_float2(0.998f, 0.998f);
		parameters.overscan = 1.0f;
		/* (split screen has no one camera to re-aim from, and the presenter leaves both of these off) */
		parameters.scene = parameters.reaim = kind != SPLIT;
		parameters.stencil = kind != NO_STENCIL;
		parameters.fill_marker = 1;
		parameters.p22 = 0.0f;
		parameters.p32 = 1.0f;
		turn_warp_encode(gpu, commands, target, parameters, picture, picture, stencil, picture, depth, picture);
		[commands commit];
		[commands waitUntilCompleted];
		assert(commands.status == MTLCommandBufferStatusCompleted);
		[target getBytes:pixels bytesPerRow:frame_w * 4 fromRegion:MTLRegionMake2D(0, 0, frame_w, frame_h) mipmapLevel:0];
		for (y = 0; y < frame_h; y++)
			for (x = 0; x < frame_w; x++)
			{
				const uint8_t *p = pixels + (y * frame_w + x) * 4; /* b, g, r, a */
				float nx = (x + 0.5f) / frame_w * 2.0f - 1.0f, ny = 1.0f - (y + 0.5f) / frame_h * 2.0f;
				float vx = nx, vy = ny * 0.75f, vz = -1.0f, rx, ry, rz, dx, dy, sx, sy;
				int magenta = p[2] > 250 && p[1] < 5 && p[0] > 250, cyan = p[2] < 5 && p[1] > 250 && p[0] > 250;
				int own = fabsf(p[2] - (x + 0.5f) / frame_w * 255.0f) <= 1.5f &&
					fabsf(p[1] - (y + 0.5f) / frame_h * 255.0f) <= 1.5f;

				if (kind == SPLIT)
				{
					/* the finished frame, every pixel in its own place (the gun's own pixels carry no place) */
					if (on_gun(x, y) ? p[2] > 1 || p[1] > 1 : !own)
						wrong++;
					continue;
				}
				rx = cases[n].pitch != 0.0f ? vx : cy * vx + sy_ * vz;
				ry = cases[n].pitch != 0.0f ? cp * vy - sp * vz : vy;
				rz = cases[n].pitch != 0.0f ? sp * vy + cp * vz : -sy_ * vx + cy * vz;
				dx = fminf(fmaxf(-rx / rz, -0.998f), 0.998f);
				dy = fminf(fmaxf(-ry / rz / 0.75f, -0.998f), 0.998f);
				sx = (dx * 0.5f + 0.5f) * frame_w;
				sy = (0.5f - dy * 0.5f) * frame_h;
				/* only holes well inside the gun, with the gun not drawn here or in the next pixel */
				if (on_gun(x - 1, y) || on_gun(x, y) || on_gun(x + 1, y) || !surely_on_gun(sx, sy))
					continue;
				holes++;
				if (kind == NO_STENCIL)
				{
					/* nothing to find the gun by: the plain re-aim, gun and all, and no fill */
					/* (a pixel and a half in from the box's sides, where the picture is not filtered into its surroundings) */
					if (magenta || cyan || (sx > box_left + 1.5f && sx < box_right - 1.5f && (p[2] > 1 || p[1] > 1)))
						wrong++;
				}
				else if (kind == EXHAUSTED && sx - box_left > 0.65f * frame_w)
				{
					/* farther from the gun's open side than the search reaches, and the other side is the frame's edge */
					exhausted++;
					if (!cyan)
						wrong++;
				}
				else if (kind == EXHAUSTED && sx - box_left > 0.55f * frame_w)
					continue; /* (about as far as the search reaches) */
				else if (!magenta)
					wrong++;
			}
		if (kind == FILLED)
		{
			/* again without the marker: what a filled pixel shows, and from which side of the gun */
			id<MTLCommandBuffer> again = [queue commandBuffer];

			parameters.fill_marker = 0;
			turn_warp_encode(gpu, again, target, parameters, picture, picture, stencil, picture, depth, picture);
			[again commit];
			[again waitUntilCompleted];
			assert(again.status == MTLCommandBufferStatusCompleted);
			[target getBytes:pixels bytesPerRow:frame_w * 4 fromRegion:MTLRegionMake2D(0, 0, frame_w, frame_h)
				mipmapLevel:0];
			for (y = 0; y < frame_h; y++)
			{
				for (x = 0; x < frame_w; x++)
				{
					const uint8_t *p = pixels + (y * frame_w + x) * 4;
					float nx = (x + 0.5f) / frame_w * 2.0f - 1.0f, ny = 1.0f - (y + 0.5f) / frame_h * 2.0f;
					float vx = nx, vy = ny * 0.75f, vz = -1.0f;
					float rx = cases[n].pitch != 0.0f ? vx : cy * vx + sy_ * vz;
					float ry = cases[n].pitch != 0.0f ? cp * vy - sp * vz : vy;
					float rz = cases[n].pitch != 0.0f ? sp * vy + cp * vz : -sy_ * vx + cy * vz;
					float sx = (fminf(fmaxf(-rx / rz, -0.998f), 0.998f) * 0.5f + 0.5f) * frame_w;
					float sy = (0.5f - fminf(fmaxf(-ry / rz / 0.75f, -0.998f), 0.998f) * 0.5f) * frame_h;
					float source = p[2] / 255.0f * frame_w;

					if (on_gun(x - 1, y) || on_gun(x, y) || on_gun(x + 1, y) || !surely_on_gun(sx, sy))
						continue;
					if (p[2] <= 1 && p[1] <= 1)
						wrong++; /* the hole still shows the gun */
					if (y < box_top)
						continue; /* (above the box there is nothing to step past) */
					from_left += source < box_left;
					from_right += source >= box_right - 1;
				}
			}
			if ((cases[n].from < 0 && from_right) || (cases[n].from > 0 && from_left))
				wrong++;
			if (cases[n].from == 0 && cases[n].pitch == 0.0f)
			{
				/* a gun with room on both sides: the turn picks the side, so the two ways pick opposite ones */
				int side = from_left > from_right ? -1 : 1;

				if ((from_left && from_right) || side == middle_side)
					wrong++;
				middle_side = side;
			}
		}
		/* A turn that samples away from the gun's side of the frame opens no hole. */
		int none = cases[n].from != 0 && (cases[n].from < 0 ? cases[n].yaw > 0.0f : cases[n].yaw < 0.0f);

		if (kind != SPLIT && (holes == 0) != none)
			wrong++;
		exhausted_total += kind == EXHAUSTED ? exhausted : 0;
		if (kind == EXHAUSTED && exhausted == 0)
			wrong++;
		printf("turn-warp-encode-probe: gun edge %s: %d hole pixels, %d past the search, %d from the left, %d from the right, "
			"%d wrong\n", cases[n].name, holes, exhausted, from_left, from_right, wrong);
		if (wrong)
			ok = 0;
	}
	free(pixels);
	box_left = box_right = box_top = 0;
	frame_w = w;
	frame_h = h;
	gun_glow = glow;
	return ok;
}

/* the grid mesh's map and depth are kept between frames: the same format and size reuse the texture, a new size or
format makes a new one */
static int texture_reuse(id<MTLDevice> device)
{
	static const MTLPixelFormat formats[] = { MTLPixelFormatRG32Float, MTLPixelFormatDepth32Float };
	int ok = 1;

	for (unsigned f = 0; f < sizeof(formats) / sizeof(formats[0]); f++)
	{
		MTLTextureUsage usage = formats[f] == MTLPixelFormatDepth32Float ? MTLTextureUsageRenderTarget :
			MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
		id<MTLTexture> first = turn_warp_texture_like(nil, device, formats[f], 64, 32, usage);
		id<MTLTexture> again = turn_warp_texture_like(first, device, formats[f], 64, 32, usage);
		id<MTLTexture> resized = turn_warp_texture_like(again, device, formats[f], 80, 32, usage);
		id<MTLTexture> other = turn_warp_texture_like(resized, device, MTLPixelFormatRGBA8Unorm, 80, 32,
			MTLTextureUsageShaderRead);

		if (!first || first.width != 64 || first.height != 32 || first.pixelFormat != formats[f] ||
			first.storageMode != MTLStorageModePrivate)
		{
			fprintf(stderr, "turn-warp-encode-probe: texture reuse %u: the first texture is wrong\n", f);
			ok = 0;
		}
		if (again != first)
		{
			fprintf(stderr, "turn-warp-encode-probe: texture reuse %u: the same size made a new texture\n", f);
			ok = 0;
		}
		if (resized == first || resized.width != 80 || resized.height != 32)
		{
			fprintf(stderr, "turn-warp-encode-probe: texture reuse %u: a new size kept the old texture\n", f);
			ok = 0;
		}
		if (other == resized || other.pixelFormat != MTLPixelFormatRGBA8Unorm)
		{
			fprintf(stderr, "turn-warp-encode-probe: texture reuse %u: a new format kept the old texture\n", f);
			ok = 0;
		}
	}
	return ok;
}

int main(void)
{
	@autoreleasepool
	{
		id<MTLDevice> device = MTLCreateSystemDefaultDevice();
		id<MTLCommandQueue> queue;
		id<MTLLibrary> library;
		MTLRenderPipelineDescriptor *descriptor;
		MTLDepthStencilDescriptor *nearest;
		NSError *error = nil;
		struct turn_warp_gpu gpu = { 0 };
		id<MTLTexture> picture, stencil, depth;
		/* per kind of mark: the finished picture, the bare copy (before_hud) and the full copy (after the HUD) */
		id<MTLTexture> finished[3], bare[3], full[3];
		struct
		{
			const char *name;
			int scene, reaim, moved, mesh;
			float overscan, tall, content;
		} cases[] = {
			{ "copy", 0, 0, 0, 0, 1.0f, 1.0f, 1.0f },
			{ "no re-aim", 1, 0, 0, 0, 1.0f, 1.0f, 1.0f },
			{ "re-aim", 1, 1, 0, 0, 1.0f, 1.0f, 1.0f },
			{ "re-aim, moved", 1, 1, 1, 0, 1.0f, 1.0f, 1.0f },
			{ "re-aim, grid mesh", 1, 1, 1, 1, 1.0f, 1.0f, 1.0f },
			{ "re-aim, overscan", 1, 1, 0, 0, 1.25f, 1.25f, 1.0f },
			{ "grid mesh, overscan", 1, 1, 1, 1, 1.25f, 1.25f, 1.0f },
			/* the default on a Mac: 1.5 times as wide and as tall, of which 1.15 of the shown height is drawn, in the top
			left part of a bigger scene texture (resolution scaling) */
			{ "re-aim, 1.5 x 1.15", 1, 1, 0, 0, 1.5f, 1.15f, 0.75f },
			{ "moved, 1.5 x 1.15", 1, 1, 1, 0, 1.5f, 1.15f, 0.75f },
			{ "grid mesh, 1.5 x 1.15", 1, 1, 1, 1, 1.5f, 1.15f, 0.75f },
		};
		size_t i;
		int ok = 1;

		if (!device)
		{
			printf("turn-warp-encode-probe: no Metal device, skipped\n");
			return 0;
		}
		queue = [device newCommandQueue];
		library = [device newLibraryWithSource:turn_warp_shader_source options:nil error:&error];
		if (!library)
		{
			fprintf(stderr, "turn-warp-encode-probe: shader: %s\n", error.description.UTF8String);
			return 1;
		}
		/* the pipelines as the presenter's build() makes them */
		descriptor = [MTLRenderPipelineDescriptor new];
		descriptor.vertexFunction = [library newFunctionWithName:@"warp_vertex"];
		descriptor.fragmentFunction = [library newFunctionWithName:@"warp_fragment"];
		descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
		gpu.pipeline = [device newRenderPipelineStateWithDescriptor:descriptor error:&error];
		descriptor = [MTLRenderPipelineDescriptor new];
		descriptor.vertexFunction = [library newFunctionWithName:@"mesh_vertex"];
		descriptor.fragmentFunction = [library newFunctionWithName:@"mesh_fragment"];
		descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatRG32Float;
		descriptor.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
		gpu.mesh_pipeline = [device newRenderPipelineStateWithDescriptor:descriptor error:&error];
		nearest = [MTLDepthStencilDescriptor new];
		nearest.depthCompareFunction = MTLCompareFunctionLess;
		nearest.depthWriteEnabled = YES;
		gpu.mesh_nearest = [device newDepthStencilStateWithDescriptor:nearest];
		gpu.mesh_cell = 8;
		assert(gpu.pipeline && gpu.mesh_pipeline && gpu.mesh_nearest);

		picture = make_image(device, PATTERN, NO_MARKS);
		finished[NO_MARKS] = bare[NO_MARKS] = full[NO_MARKS] = picture;
		/* text adds light: the bare copy black, the full copy black with the text */
		finished[WHITE_MARKS] = make_image(device, PATTERN, WHITE_MARKS);
		bare[WHITE_MARKS] = make_image(device, BLACK, NO_MARKS);
		full[WHITE_MARKS] = make_image(device, BLACK, WHITE_MARKS);
		/* a panel darkens: the full copy darker than the bare one where it is drawn */
		finished[BLACK_MARKS] = make_image(device, PATTERN, BLACK_MARKS);
		bare[BLACK_MARKS] = make_image(device, GRAY, NO_MARKS);
		full[BLACK_MARKS] = make_image(device, GRAY, BLACK_MARKS);
		stencil = make_stencil(device);
		/* stored 0.5 with p22 0, p32 1: every surface 2 units away */
		depth = make_depth(device, queue, 0.5);
		for (i = 0; i < 3 * sizeof(cases) / sizeof(cases[0]); i++)
		{
			enum mark marks = (enum mark)(i / (sizeof(cases) / sizeof(cases[0])));
			size_t k = i % (sizeof(cases) / sizeof(cases[0]));
			struct turn_warp_parameters parameters = { 0 };
			id<MTLTexture> target = make_target(device);
			id<MTLCommandBuffer> commands = [queue commandBuffer];

			parameters.turn = matrix_identity_float3x3;
			parameters.tangents = simd_make_float2(1.0f, 0.75f);
			parameters.content = simd_make_float2(cases[k].content, cases[k].content);
			/* (as the presenter sets it: the drawn rows, as a part of the drawn height) */
			parameters.drawn = simd_make_float2(0.998f, 0.998f * cases[k].tall / cases[k].overscan);
			parameters.overscan = cases[k].overscan;
			parameters.scene = cases[k].scene;
			parameters.reaim = cases[k].reaim;
			parameters.moved = cases[k].moved;
			parameters.mesh = cases[k].mesh;
			parameters.p22 = 0.0f;
			parameters.p32 = 1.0f;
			/* the plain copy shows the whole picture; only the re-aim crops the overscan */
			turn_warp_encode(&gpu, commands, target, parameters, finished[marks], picture, stencil, bare[marks], depth,
				full[marks]);
			[commands commit];
			[commands waitUntilCompleted];
			assert(commands.status == MTLCommandBufferStatusCompleted);
			ok &= cases[k].reaim ?
				check(cases[k].name, target, cases[k].overscan, cases[k].content, cases[k].content, marks) :
				check(cases[k].name, target, 1.0f, 1.0f, 1.0f, marks);
		}
		ok &= gun_fill(device, queue, &gpu, depth);
		/* again past the rows the shader's margin grows from, with the glow the wider for it */
		frame_w = 4 * WIDTH, frame_h = 34 * HEIGHT, gun_glow = 5;
		ok &= gun_fill(device, queue, &gpu, depth);
		frame_w = WIDTH, frame_h = HEIGHT, gun_glow = 2;
		ok &= gun_edges(device, queue, &gpu, depth);
	ok &= texture_reuse(device);
		if (!ok)
		{
			fprintf(stderr, "turn-warp-encode-probe: FAILED\n");
			return 1;
		}
		printf("turn-warp-encode-probe: ok\n");
	}
	return 0;
}
