/* turn_warp_encode (port/ios/host/turn_warp_encode.h), the re-aim's passes, on the Mac's GPU offscreen: a target filled
with magenta first must come back holding the picture, for every path a frame can take with no turn and no move (the
plain copy, a menu's picture with no re-aim, the per-pixel re-aim, the searched move and the grid mesh), and holding the
picture's middle stretched over it with overscan. A final pass that draws nothing leaves the target cleared and nothing
else, which is what put a solid color on screen. Skips itself where there is no Metal device. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "turn_warp_encode.h"

enum { WIDTH = 96, HEIGHT = 64 };

/* the picture: red rises left to right and green top to bottom, one step a pixel, so a linear sample at any place
reads that place back; blue is a checker, which a stretched or garbled frame does not keep */
static id<MTLTexture> make_picture(id<MTLDevice> device)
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
			p[3] = 1.0f;
		}
	[picture replaceRegion:MTLRegionMake2D(0, 0, WIDTH, HEIGHT) mipmapLevel:0 withBytes:pixels
		bytesPerRow:WIDTH * 4 * sizeof(float)];
	free(pixels);
	return picture;
}

static id<MTLTexture> make_target(id<MTLDevice> device)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
		width:WIDTH height:HEIGHT mipmapped:NO];
	id<MTLTexture> target;
	uint32_t *pixels = malloc(WIDTH * HEIGHT * 4);
	int i;

	descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	target = [device newTextureWithDescriptor:descriptor];
	for (i = 0; i < WIDTH * HEIGHT; i++)
		pixels[i] = 0xffff00ffu; /* magenta, BGRA */
	[target replaceRegion:MTLRegionMake2D(0, 0, WIDTH, HEIGHT) mipmapLevel:0 withBytes:pixels bytesPerRow:WIDTH * 4];
	free(pixels);
	return target;
}

/* a depth target cleared to STORED everywhere (no draw: the clear is the point) */
static id<MTLTexture> make_depth(id<MTLDevice> device, id<MTLCommandQueue> queue, double stored)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float
		width:WIDTH height:HEIGHT mipmapped:NO];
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
		width:WIDTH height:HEIGHT mipmapped:NO];
	id<MTLTexture> stencil;
	uint8_t *zero = calloc(WIDTH * HEIGHT, 1);

	descriptor.usage = MTLTextureUsageShaderRead;
	descriptor.storageMode = MTLStorageModeShared;
	stencil = [device newTextureWithDescriptor:descriptor];
	[stencil replaceRegion:MTLRegionMake2D(0, 0, WIDTH, HEIGHT) mipmapLevel:0 withBytes:zero bytesPerRow:WIDTH];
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

static int check(const char *name, id<MTLTexture> target, float overscan, float cw, float ch)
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
	printf("turn-warp-encode-probe: %-24s overscan %.2f: %d bad, %d magenta, worst %.4f\n", name, overscan, bad,
		magenta, worst);
	return bad == 0 && magenta == 0;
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

		picture = make_picture(device);
		stencil = make_stencil(device);
		/* stored 0.5 with p22 0, p32 1: every surface 2 units away */
		depth = make_depth(device, queue, 0.5);
		for (i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
		{
			struct turn_warp_parameters parameters = { 0 };
			id<MTLTexture> target = make_target(device);
			id<MTLCommandBuffer> commands = [queue commandBuffer];

			parameters.turn = matrix_identity_float3x3;
			parameters.tangents = simd_make_float2(1.0f, 0.75f);
			parameters.content = simd_make_float2(cases[i].content, cases[i].content);
			/* (as the presenter sets it: the drawn rows, as a part of the drawn height) */
			parameters.drawn = simd_make_float2(0.998f, 0.998f * cases[i].tall / cases[i].overscan);
			parameters.overscan = cases[i].overscan;
			parameters.scene = cases[i].scene;
			parameters.reaim = cases[i].reaim;
			parameters.moved = cases[i].moved;
			parameters.mesh = cases[i].mesh;
			parameters.p22 = 0.0f;
			parameters.p32 = 1.0f;
			/* the plain copy shows the whole picture; only the re-aim crops the overscan */
			turn_warp_encode(&gpu, commands, target, parameters, picture, picture, stencil, picture, depth, picture);
			[commands commit];
			[commands waitUntilCompleted];
			assert(commands.status == MTLCommandBufferStatusCompleted);
			ok &= cases[i].reaim ? check(cases[i].name, target, cases[i].overscan, cases[i].content, cases[i].content) :
				check(cases[i].name, target, 1.0f, 1.0f, 1.0f);
		}
		if (!ok)
		{
			fprintf(stderr, "turn-warp-encode-probe: FAILED\n");
			return 1;
		}
		printf("turn-warp-encode-probe: ok\n");
	}
	return 0;
}
