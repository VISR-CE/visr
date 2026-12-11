/*
COMPARE.M

generic_compare: checks and times the generic shader library (port/ios/shaders) against the translators' source
(port/linux/src/nv2a_psh.c, nv2a_vsh.c), on the Mac it runs on. build.sh builds it; run.sh is a job.

  generic_compare check --library LIB --cases FILE --math safe|relaxed|fast --out JSON
      For every case (cases.py: a base pixel shader key and an exact border mask) make the pixel shader both ways,
      the translator's source compiled with the math mode and the generic function specialized from LIB, draw the
      same generated inputs through each into float targets, and compare every pixel's color and depth bit for bit.
      A case differs if any pixel of any input set does; its first differing pixel is reported.

  generic_compare time --library LIB --cases FILE --math MODE --salt N [--programs FILE] [--sets A,B] --out JSON
      Times making each shader, cold: source compile + pipeline against specialize + pipeline, one at a time, and
      all of a set's shaders at once. LIB is built with GENERIC_SALT and the source gets the same salted line, so
      no cache answers. With --programs (programs.py's file of vertex programs), the vertex programs too.

Exit status 0 when it ran; the result is in the JSON.
*/

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>

#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "generic_constants.h"
#include "generic_vertex_constants.h"
#include "gpu_uniforms.h"

/* ---------- the translators (libtranslator.a, translator_shim.sh): xgpu.h's declarations, restated because that
header wants the guest's platform.h */

struct nv2a_dialect
{
	unsigned char es;
	unsigned short version;
	unsigned char msl;
	unsigned char clip_y_flip;
	unsigned char clip_z_remap;
	unsigned char clip_capture;
	unsigned char shader_lod_bias;
	unsigned char sample_mask;
	const char *debug_expression;
	unsigned char debug_texture0;
	unsigned char debug_flat;
};
char *nv2a_pixel_shader_translate(const struct nv2a_dialect *dialect, const void *key);
char *nv2a_vertex_shader_translate(const struct nv2a_dialect *dialect, const uint32_t *instructions,
	unsigned long instruction_count, unsigned long packed_attribute_mask);
/* (the shim's own check that this struct is xgpu.h's: translator_check.c) */
extern const unsigned long translator_dialect_size, translator_key_size;

void platform_log(const char *format, ...)
{
	va_list arguments;

	va_start(arguments, format);
	vfprintf(stderr, format, arguments);
	va_end(arguments);
	fputc('\n', stderr);
}

/* the Metal backend's dialect (d3d8_device.c's shader_dialect_initialize with gpu_metal.m's capabilities) */
static const struct nv2a_dialect metal_dialect = { .version = 1, .msl = 1, .clip_capture = 1, .shader_lod_bias = 1,
	.sample_mask = 1 };

#define KEY_SIZE 252
#define KEY_FULL_SIZE 276

/* ---------- cases */

@interface Case : NSObject
{
@public
	NSString *name;
	uint8_t key[KEY_FULL_SIZE];
	unsigned exact;
	NSArray<NSString *> *sets;
}
@end
@implementation Case
@end

static NSArray<Case *> *cases_read(NSString *path)
{
	NSString *text = [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:nil];
	NSMutableArray *cases = [NSMutableArray array];

	if (!text)
	{
		fprintf(stderr, "cannot read %s\n", path.UTF8String);
		exit(2);
	}
	for (NSString *line in [text componentsSeparatedByString:@"\n"])
	{
		NSArray<NSString *> *fields = [line componentsSeparatedByString:@" "];
		Case *item;
		const char *hex;
		int index;

		if (fields.count != 4)
			continue;
		item = [Case new];
		item->name = fields[0];
		hex = fields[1].UTF8String;
		if (strlen(hex) != 2 * KEY_SIZE)
		{
			fprintf(stderr, "case %s: a key of %zu digits\n", fields[0].UTF8String, strlen(hex));
			exit(2);
		}
		memset(item->key, 0, sizeof(item->key));
		for (index = 0; index < KEY_SIZE; index++)
		{
			unsigned value = 0;

			sscanf(hex + 2 * index, "%2x", &value);
			item->key[index] = (uint8_t)value;
		}
		item->exact = (unsigned)fields[2].intValue;
		item->sets = [fields[3] componentsSeparatedByString:@","];
		[cases addObject:item];
	}
	return cases;
}

/* ---------- the two ways of making a pixel shader */

static id<MTLDevice> device;
static MTLCompileOptions *pixel_options, *vertex_options;

static void options_make(const char *math)
{
	vertex_options = [MTLCompileOptions new];
	vertex_options.mathMode = MTLMathModeSafe;
	vertex_options.preserveInvariance = YES;
	pixel_options = [vertex_options copy];
	if (!strcmp(math, "relaxed"))
		pixel_options.mathMode = MTLMathModeRelaxed;
	else if (!strcmp(math, "fast"))
		pixel_options.mathMode = MTLMathModeFast;
	else if (strcmp(math, "safe"))
	{
		fprintf(stderr, "--math is safe, relaxed or fast\n");
		exit(2);
	}
}

/* the translator's source for a key, as gpu_metal.m compiles it (pixel_function's EXACT_BORDERS variant); salted
for the timing runs with the line generic_fragment_body.h has under GENERIC_SALT, at the same place */
static NSString *translated_pixel_source(const uint8_t *key, unsigned exact, BOOL salted, uint32_t salt)
{
	char *source = nv2a_pixel_shader_translate(&metal_dialect, key);
	NSString *text;

	if (!source)
		return nil;
	text = @(source);
	free(source);
	if (salted)
	{
		NSString *anchor = @"\tfloat4 fragment_color;\n";
		NSRange where = [text rangeOfString:anchor];

		if (where.location == NSNotFound)
			return nil;
		text = [text stringByReplacingCharactersInRange:where withString:[NSString stringWithFormat:
			@"%@\tif (in.xFog > float(%uu) + 16.0)\n\t\tdiscard_fragment();\n", anchor, salt]];
	}
	if (exact)
		text = [NSString stringWithFormat:@"#define EXACT_BORDERS %u\n%@", exact, text];
	return text;
}

static MTLFunctionConstantValues *generic_values(const uint8_t *key, unsigned exact, BOOL salted, uint32_t salt)
{
	MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
	struct generic_pixel_constants constants;
	int index;

	generic_pixel_constants_fill(&constants, key, exact);
	for (index = 0; index < constants.word_count; index++)
		[values setConstantValue:&constants.words[index].value type:MTLDataTypeUInt atIndex:constants.words[index].index];
	for (index = 0; index < constants.flag_count; index++)
		[values setConstantValue:&constants.flags[index].value type:MTLDataTypeBool atIndex:constants.flags[index].index];
	if (salted)
		[values setConstantValue:&salt type:MTLDataTypeUInt atIndex:GENERIC_PIXEL_SALT_INDEX];
	return values;
}

/* ---------- check: the drawing harness */

#define TARGET_SIZE 64
#define SEEDS 4

/* how many floats lie between a and b: their bit patterns on one ordered integer line (negative floats mirrored
below zero), so 1 is adjacent floats at any magnitude; NaN against anything else is the largest distance */
static uint64_t ulps_apart(float a, float b)
{
	int32_t bits_a, bits_b;
	int64_t ordered_a, ordered_b;

	if (a != a || b != b)
		return (a != a && b != b) ? 0 : UINT32_MAX;
	memcpy(&bits_a, &a, 4);
	memcpy(&bits_b, &b, 4);
	ordered_a = bits_a < 0 ? -(int64_t)(bits_a & 0x7fffffff) : bits_a;
	ordered_b = bits_b < 0 ? -(int64_t)(bits_b & 0x7fffffff) : bits_b;
	return (uint64_t)(ordered_a > ordered_b ? ordered_a - ordered_b : ordered_b - ordered_a);
}

static uint64_t random_state;
static void random_seed(uint64_t seed) { random_state = seed * 0x9e3779b97f4a7c15ull + 0x1234567; }
static uint32_t random_next(void)
{
	random_state = random_state * 6364136223846793005ull + 1442695040888963407ull;
	return (uint32_t)(random_state >> 33);
}
static float random_range(float low, float high)
{
	return low + (high - low) * (float)(random_next() & 0xffffff) / (float)0x1000000;
}

/* (probe.metal's struct Corner) */
struct corner
{
	float position[4];
	float varyings[8][4];
	float fog[4];
};

/* struct gpu_uniforms, from its table like generic_fragment.metal's struct Uniforms */
struct uniforms
{
	GPU_UNIFORMS(GPU_UNIFORM_FIELD)
};

static NSString *const probe_source =
	@"#include <metal_stdlib>\n"
	"using namespace metal;\n"
	"struct Corner { float4 position; float4 varyings[8]; float4 fog; };\n"
	"struct VertexOut\n"
	"{\n"
	"\tfloat4 position [[position]];\n"
	"\tfloat4 xD0 [[user(xD0)]]; float4 xD1 [[user(xD1)]]; float4 xB0 [[user(xB0)]]; float4 xB1 [[user(xB1)]];\n"
	"\tfloat4 xT0 [[user(xT0)]]; float4 xT1 [[user(xT1)]]; float4 xT2 [[user(xT2)]]; float4 xT3 [[user(xT3)]];\n"
	"\tfloat xFog [[user(xFog)]];\n"
	"};\n"
	"vertex VertexOut probe_vertex(uint vid [[vertex_id]], constant Corner *corners [[buffer(0)]])\n"
	"{\n"
	"\tVertexOut out;\n"
	"\tout.position = corners[vid].position;\n"
	"\tout.xD0 = corners[vid].varyings[0]; out.xD1 = corners[vid].varyings[1];\n"
	"\tout.xB0 = corners[vid].varyings[2]; out.xB1 = corners[vid].varyings[3];\n"
	"\tout.xT0 = corners[vid].varyings[4]; out.xT1 = corners[vid].varyings[5];\n"
	"\tout.xT2 = corners[vid].varyings[6]; out.xT3 = corners[vid].varyings[7];\n"
	"\tout.xFog = corners[vid].fog.x;\n"
	"\treturn out;\n"
	"}\n"
	"fragment float4 probe_fragment(float4 position [[position]])\n"
	"{\n"
	"\treturn float4(position.xy * 0.001, 0.0, 1.0);\n"
	"}\n";

static id<MTLTexture> texture_make(MTLTextureType type, NSUInteger size, uint64_t seed)
{
	MTLTextureDescriptor *descriptor = [MTLTextureDescriptor new];
	NSUInteger level, levels = 0, slice, slices = type == MTLTextureTypeCube ? 6 : 1;
	id<MTLTexture> texture;

	for (level = size; level; level >>= 1)
		levels++;
	descriptor.textureType = type;
	descriptor.pixelFormat = MTLPixelFormatRGBA8Unorm;
	descriptor.width = size;
	descriptor.height = size;
	descriptor.depth = type == MTLTextureType3D ? size : 1;
	descriptor.mipmapLevelCount = levels;
	descriptor.usage = MTLTextureUsageShaderRead;
	texture = [device newTextureWithDescriptor:descriptor];
	random_seed(seed);
	for (level = 0; level < levels; level++)
	{
		NSUInteger edge = size >> level, depth = type == MTLTextureType3D ? edge : 1;
		NSUInteger bytes = edge * edge * depth * 4, index;
		uint8_t *pixels = malloc(bytes);

		for (slice = 0; slice < slices; slice++)
		{
			for (index = 0; index < bytes; index++)
				pixels[index] = (uint8_t)(random_next() >> 8);
			/* (some texels with alpha exactly 0 or the low bit patterns the alpha kill and mux read) */
			for (index = 3; index < bytes; index += 4)
				if ((random_next() & 7) == 0)
					pixels[index] = 0;
			[texture replaceRegion:MTLRegionMake3D(0, 0, 0, edge, edge, depth) mipmapLevel:level slice:slice
				withBytes:pixels bytesPerRow:edge * 4 bytesPerImage:edge * edge * 4];
		}
		free(pixels);
	}
	return texture;
}

static id<MTLSamplerState> sampler_make(MTLSamplerAddressMode address, MTLSamplerBorderColor border, BOOL nearest)
{
	MTLSamplerDescriptor *descriptor = [MTLSamplerDescriptor new];

	descriptor.minFilter = nearest ? MTLSamplerMinMagFilterNearest : MTLSamplerMinMagFilterLinear;
	descriptor.magFilter = descriptor.minFilter;
	descriptor.mipFilter = nearest ? MTLSamplerMipFilterNearest : MTLSamplerMipFilterLinear;
	descriptor.sAddressMode = descriptor.tAddressMode = descriptor.rAddressMode = address;
	descriptor.borderColor = border;
	return [device newSamplerStateWithDescriptor:descriptor];
}

/* one input set: the quad's corners and the uniforms. Set 0 is tame (colors and coordinates in 0 to 1, as most
draws); the others reach outside it: negative and large interpolants, a w that crosses zero, constants past 1 */
static void inputs_fill(int seed, struct corner corners[4], struct uniforms *uniforms)
{
	static const float positions[4][2] = { { -1, -1 }, { 1, -1 }, { -1, 1 }, { 1, 1 } };
	BOOL tame = seed == 0;
	int corner, row, component;
	float *values = (float *)uniforms;

	random_seed(1000 + (uint64_t)seed);
	for (corner = 0; corner < 4; corner++)
	{
		corners[corner].position[0] = positions[corner][0];
		corners[corner].position[1] = positions[corner][1];
		corners[corner].position[2] = random_range(0.1f, 0.9f);
		corners[corner].position[3] = 1.0f;
		for (row = 0; row < 8; row++)
		{
			for (component = 0; component < 4; component++)
			{
				float value;

				if (row < 4)
					value = tame ? random_range(0.0f, 1.0f) : random_range(-0.25f, 1.25f);
				else if (component < 3)
					value = tame ? random_range(0.0f, 2.0f) : random_range(-2.0f, 2.0f);
				else
					value = tame ? 1.0f : seed == 3 ? random_range(-1.0f, 2.0f) : random_range(0.5f, 2.0f);
				corners[corner].varyings[row][component] = value;
			}
		}
		corners[corner].fog[0] = tame ? random_range(0.0f, 1.0f) : random_range(-0.5f, 1.5f);
		corners[corner].fog[1] = corners[corner].fog[2] = corners[corner].fog[3] = 0.0f;
	}
	for (row = 0; row < (int)(sizeof(*uniforms) / sizeof(float)); row++)
		values[row] = tame ? random_range(0.0f, 1.0f) : random_range(-1.0f, 2.0f);
	/* never the 1 the game has by default, nor a LOD bias: a library that reads a neighbor's slot shows */
	uniforms->hdr_gain[0][0] = random_range(1.5f, 3.0f);
	uniforms->alpha_reference[0][0] = tame ? 128.0f : (float)(random_next() % 256);
	for (row = 0; row < 4; row++)
	{
		uniforms->texture_scale[row][0] = tame ? 1.0f : random_range(0.5f, 1.5f);
		uniforms->texture_scale[row][1] = tame ? 1.0f : random_range(0.5f, 1.5f);
		uniforms->texture_scale[row][2] = random_range(0.3f, 0.9f);
		uniforms->texture_scale[row][3] = random_range(0.3f, 0.9f);
		uniforms->texture_lod_bias[0][row] = tame ? 0.0f : random_range(-1.0f, 1.0f);
		for (component = 0; component < 4; component++)
			uniforms->bump_matrix[row][component] = random_range(-0.2f, 0.2f);
	}
	/* fog_parameters: x the start, y the end, z the density (nv2a_psh.c's table modes) */
	uniforms->fog_parameters[0][0] = random_range(0.0f, 0.4f);
	uniforms->fog_parameters[0][1] = random_range(0.6f, 1.2f);
	uniforms->fog_parameters[0][2] = random_range(0.1f, 3.0f);
}

struct check_resources
{
	id<MTLCommandQueue> queue;
	id<MTLFunction> vertex;
	id<MTLTexture> color[2], depth[2];
	id<MTLBuffer> color_bytes[2], depth_bytes[2];
	id<MTLTexture> texture_2d, texture_3d, texture_cube;
	id<MTLSamplerState> repeat, nearest, black_border, white_border;
	id<MTLDepthStencilState> depth_state;
	id<MTLRasterizationRateMap> rate_map;
	id<MTLBuffer> rate_map_data;
	float foveation[8][4];
};

static void check_resources_make(struct check_resources *resources)
{
	NSError *error = nil;
	id<MTLLibrary> library = [device newLibraryWithSource:probe_source options:vertex_options error:&error];
	MTLTextureDescriptor *descriptor;
	MTLDepthStencilDescriptor *depth = [MTLDepthStencilDescriptor new];
	int which, stage;

	if (!library)
	{
		fprintf(stderr, "the probe's vertex shader does not compile: %s\n", error.localizedDescription.UTF8String);
		exit(2);
	}
	resources->queue = [device newCommandQueue];
	resources->vertex = [library newFunctionWithName:@"probe_vertex"];
	for (which = 0; which < 2; which++)
	{
		descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA32Float width:TARGET_SIZE
			height:TARGET_SIZE mipmapped:NO];
		descriptor.usage = MTLTextureUsageRenderTarget;
		descriptor.storageMode = MTLStorageModePrivate;
		resources->color[which] = [device newTextureWithDescriptor:descriptor];
		descriptor.pixelFormat = MTLPixelFormatDepth32Float;
		resources->depth[which] = [device newTextureWithDescriptor:descriptor];
		resources->color_bytes[which] = [device newBufferWithLength:TARGET_SIZE * TARGET_SIZE * 16
			options:MTLResourceStorageModeShared];
		resources->depth_bytes[which] = [device newBufferWithLength:TARGET_SIZE * TARGET_SIZE * 4
			options:MTLResourceStorageModeShared];
	}
	resources->texture_2d = texture_make(MTLTextureType2D, 64, 11);
	resources->texture_3d = texture_make(MTLTextureType3D, 16, 12);
	resources->texture_cube = texture_make(MTLTextureTypeCube, 32, 13);
	resources->repeat = sampler_make(MTLSamplerAddressModeRepeat, MTLSamplerBorderColorTransparentBlack, NO);
	resources->nearest = sampler_make(MTLSamplerAddressModeRepeat, MTLSamplerBorderColorTransparentBlack, YES);
	resources->black_border = sampler_make(MTLSamplerAddressModeClampToBorderColor, MTLSamplerBorderColorTransparentBlack, NO);
	resources->white_border = sampler_make(MTLSamplerAddressModeClampToBorderColor, MTLSamplerBorderColorOpaqueWhite, NO);
	depth.depthCompareFunction = MTLCompareFunctionAlways;
	depth.depthWriteEnabled = YES;
	resources->depth_state = [device newDepthStencilStateWithDescriptor:depth];
	/* a foveated stage (sampler kind 4): a rate map over a 64 by 64 screen, full rate in the middle */
	if ([device supportsRasterizationRateMapWithLayerCount:1])
	{
		static const float rates[3] = { 0.5f, 1.0f, 0.5f };
		MTLRasterizationRateLayerDescriptor *layer = [[MTLRasterizationRateLayerDescriptor alloc]
			initWithSampleCount:MTLSizeMake(3, 3, 0) horizontal:rates vertical:rates];
		MTLRasterizationRateMapDescriptor *map = [MTLRasterizationRateMapDescriptor
			rasterizationRateMapDescriptorWithScreenSize:MTLSizeMake(64, 64, 0) layer:layer];

		resources->rate_map = [device newRasterizationRateMapWithDescriptor:map];
		if (resources->rate_map)
		{
			MTLSizeAndAlign size = resources->rate_map.parameterBufferSizeAndAlign;
			MTLSize physical = [resources->rate_map physicalSizeForLayer:0];

			resources->rate_map_data = [device newBufferWithLength:size.size options:MTLResourceStorageModeShared];
			[resources->rate_map copyParameterDataToBuffer:resources->rate_map_data offset:0];
			for (stage = 0; stage < 4; stage++)
			{
				resources->foveation[stage * 2][0] = 64.0f;
				resources->foveation[stage * 2][1] = 64.0f;
				resources->foveation[stage * 2][2] = (float)physical.width;
				resources->foveation[stage * 2][3] = (float)physical.height;
				resources->foveation[stage * 2 + 1][0] = 64.0f;
				resources->foveation[stage * 2 + 1][1] = 64.0f;
			}
		}
	}
}

static id<MTLRenderPipelineState> check_pipeline(struct check_resources *resources, id<MTLFunction> fragment, NSError **error)
{
	MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];

	descriptor.vertexFunction = resources->vertex;
	descriptor.fragmentFunction = fragment;
	descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA32Float;
	descriptor.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
	return [device newRenderPipelineStateWithDescriptor:descriptor error:error];
}

/* draws one input set through a pipeline into target which, and copies the target out */
static void check_draw(struct check_resources *resources, id<MTLCommandBuffer> commands, int which,
	id<MTLRenderPipelineState> pipeline, const Case *item, id<MTLBuffer> corners, id<MTLBuffer> uniforms,
	id<MTLBuffer> borders)
{
	MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor new];
	id<MTLRenderCommandEncoder> encoder;
	id<MTLBlitCommandEncoder> blit;
	int stage;

	pass.colorAttachments[0].texture = resources->color[which];
	pass.colorAttachments[0].loadAction = MTLLoadActionClear;
	pass.colorAttachments[0].storeAction = MTLStoreActionStore;
	/* (a color no shader leaves: a discarded pixel keeps it) */
	pass.colorAttachments[0].clearColor = MTLClearColorMake(-7.0, 0.5, 0.75, 0.125);
	pass.depthAttachment.texture = resources->depth[which];
	pass.depthAttachment.loadAction = MTLLoadActionClear;
	pass.depthAttachment.storeAction = MTLStoreActionStore;
	pass.depthAttachment.clearDepth = 0.5;
	encoder = [commands renderCommandEncoderWithDescriptor:pass];
	[encoder setRenderPipelineState:pipeline];
	[encoder setDepthStencilState:resources->depth_state];
	[encoder setVertexBuffer:corners offset:0 atIndex:0];
	[encoder setFragmentBuffer:uniforms offset:0 atIndex:0];
	if (resources->rate_map_data)
	{
		[encoder setFragmentBuffer:resources->rate_map_data offset:0 atIndex:1];
		[encoder setFragmentBytes:resources->foveation length:sizeof(resources->foveation) atIndex:2];
	}
	[encoder setFragmentBuffer:borders offset:0 atIndex:3];
	for (stage = 0; stage < 4; stage++)
	{
		unsigned kind = item->key[232 + stage];
		BOOL border = (item->exact >> stage) & 1;

		[encoder setFragmentTexture:kind == 2 ? resources->texture_3d : kind == 3 ? resources->texture_cube :
			resources->texture_2d atIndex:stage];
		/* (a stage of a different filter, so that a stage reading another's sampler would show) */
		[encoder setFragmentSamplerState:border ? resources->black_border : stage == 2 ? resources->nearest :
			resources->repeat atIndex:stage];
		[encoder setFragmentSamplerState:resources->white_border atIndex:4 + stage];
	}
	[encoder drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
	[encoder endEncoding];
	blit = [commands blitCommandEncoder];
	[blit copyFromTexture:resources->color[which] sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
		sourceSize:MTLSizeMake(TARGET_SIZE, TARGET_SIZE, 1) toBuffer:resources->color_bytes[which] destinationOffset:0
		destinationBytesPerRow:TARGET_SIZE * 16 destinationBytesPerImage:TARGET_SIZE * TARGET_SIZE * 16];
	[blit copyFromTexture:resources->depth[which] sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
		sourceSize:MTLSizeMake(TARGET_SIZE, TARGET_SIZE, 1) toBuffer:resources->depth_bytes[which] destinationOffset:0
		destinationBytesPerRow:TARGET_SIZE * 4 destinationBytesPerImage:TARGET_SIZE * TARGET_SIZE * 4];
	[blit endEncoding];
}

static int command_check(NSString *library_path, NSString *cases_path, const char *math, NSString *out_path)
{
	NSError *error = nil;
	id<MTLLibrary> generic = [device newLibraryWithURL:[NSURL fileURLWithPath:library_path] error:&error];
	NSArray<Case *> *cases = cases_read(cases_path);
	NSMutableArray *results = [NSMutableArray array];
	NSMutableDictionary *summary = [NSMutableDictionary dictionary];
	struct check_resources resources = { 0 };
	id<MTLBuffer> corner_buffer = [device newBufferWithLength:4 * sizeof(struct corner) options:MTLResourceStorageModeShared];
	id<MTLBuffer> uniform_buffer = [device newBufferWithLength:sizeof(struct uniforms) options:MTLResourceStorageModeShared];
	id<MTLBuffer> border_buffer = [device newBufferWithLength:64 options:MTLResourceStorageModeShared];
	unsigned long count = 0;

	if (!generic)
	{
		fprintf(stderr, "cannot load %s: %s\n", library_path.UTF8String, error.localizedDescription.UTF8String);
		return 2;
	}
	check_resources_make(&resources);
	for (Case *item in cases)
	{
		@autoreleasepool
		{
			NSMutableDictionary *result = [NSMutableDictionary dictionary];
			struct generic_pixel_constants constants;
			NSString *status = @"exact", *detail = nil, *source;
			id<MTLLibrary> translated;
			id<MTLFunction> old_function = nil, new_function = nil;
			id<MTLRenderPipelineState> old_pipeline = nil, new_pipeline = nil;
			unsigned long differing = 0, discarded = 0, drawn = 0, differing_levels = 0, differing_depth = 0;
			double largest = 0.0;
			uint64_t largest_ulp = 0;
			long largest_level = 0;
			int seed, foveated = 0, stage;

			generic_pixel_constants_fill(&constants, item->key, item->exact);
			result[@"name"] = item->name;
			result[@"exact_borders"] = @(item->exact);
			result[@"sets"] = item->sets;
			result[@"entry"] = @(constants.entry);
			for (stage = 0; stage < 4; stage++)
				foveated |= item->key[232 + stage] == 4;
			source = translated_pixel_source(item->key, item->exact, NO, 0);
			error = nil;
			translated = source ? [device newLibraryWithSource:source options:pixel_options error:&error] : nil;
			old_function = [translated newFunctionWithName:@"fragment_main"];
			if (!generic_pixel_covers(item->key, KEY_SIZE))
			{
				status = @"old_path";
				detail = @"the generic function does not cover this key";
			}
			else if (!old_function)
			{
				status = @"translator_failed";
				detail = error.localizedDescription ?: @"no source";
			}
			else if (foveated && !resources.rate_map_data)
			{
				status = @"not_run";
				detail = @"this GPU has no rasterization rate maps";
			}
			else
			{
				error = nil;
				new_function = [generic newFunctionWithName:@(constants.entry) constantValues:generic_values(item->key,
					item->exact, NO, 0) error:&error];
				if (new_function)
					new_pipeline = check_pipeline(&resources, new_function, &error);
				if (!new_pipeline)
				{
					status = @"generic_failed";
					detail = error.localizedDescription ?: @"no function";
				}
				else if (!(old_pipeline = check_pipeline(&resources, old_function, &error)))
				{
					status = @"translator_failed";
					detail = error.localizedDescription;
				}
			}
			for (seed = 0; seed < SEEDS && old_pipeline && new_pipeline; seed++)
			{
				id<MTLCommandBuffer> commands = [resources.queue commandBuffer];
				const uint32_t *old_color, *new_color, *old_depth, *new_depth;
				float *borders = border_buffer.contents;
				int pixel, component;

				inputs_fill(seed, corner_buffer.contents, uniform_buffer.contents);
				for (component = 0; component < 16; component++)
					borders[component] = random_range(0.0f, 1.0f);
				check_draw(&resources, commands, 0, old_pipeline, item, corner_buffer, uniform_buffer, border_buffer);
				check_draw(&resources, commands, 1, new_pipeline, item, corner_buffer, uniform_buffer, border_buffer);
				[commands commit];
				[commands waitUntilCompleted];
				if (commands.error)
				{
					status = @"draw_failed";
					detail = commands.error.localizedDescription;
					break;
				}
				old_color = resources.color_bytes[0].contents;
				new_color = resources.color_bytes[1].contents;
				old_depth = resources.depth_bytes[0].contents;
				new_depth = resources.depth_bytes[1].contents;
				for (pixel = 0; pixel < TARGET_SIZE * TARGET_SIZE; pixel++)
				{
					BOOL same = !memcmp(old_color + pixel * 4, new_color + pixel * 4, 16) && old_depth[pixel] == new_depth[pixel];
					float first;

					memcpy(&first, old_color + pixel * 4, 4);
					drawn++;
					if (first == -7.0f)
						discarded++;
					if (same)
						continue;
					if (!differing)
					{
						const float *a = (const float *)(old_color + pixel * 4), *b = (const float *)(new_color + pixel * 4);
						float depth_a, depth_b;

						memcpy(&depth_a, old_depth + pixel, 4);
						memcpy(&depth_b, new_depth + pixel, 4);
						result[@"first_difference"] = @{ @"inputs": @(seed), @"x": @(pixel % TARGET_SIZE), @"y": @(pixel / TARGET_SIZE),
							@"translator": [NSString stringWithFormat:@"%.9g %.9g %.9g %.9g depth %.9g", a[0], a[1], a[2], a[3], depth_a],
							@"generic": [NSString stringWithFormat:@"%.9g %.9g %.9g %.9g depth %.9g", b[0], b[1], b[2], b[3], depth_b],
							@"translator_bits": [NSString stringWithFormat:@"%08x %08x %08x %08x depth %08x", old_color[pixel * 4],
								old_color[pixel * 4 + 1], old_color[pixel * 4 + 2], old_color[pixel * 4 + 3], old_depth[pixel]],
							@"generic_bits": [NSString stringWithFormat:@"%08x %08x %08x %08x depth %08x", new_color[pixel * 4],
								new_color[pixel * 4 + 1], new_color[pixel * 4 + 2], new_color[pixel * 4 + 3], new_depth[pixel]] };
					}
					differing++;
					/* how far apart: the largest difference of a color component, and whether the pixel would
					differ in an 8-bit target (a level, or one side discarded where the other drew) or in depth */
					{
						const float *a = (const float *)(old_color + pixel * 4), *b = (const float *)(new_color + pixel * 4);
						BOOL levels = (a[0] == -7.0f) != (b[0] == -7.0f);
						int channel;

						for (channel = 0; channel < 4 && a[0] != -7.0f && b[0] != -7.0f; channel++)
						{
							double apart = fabs((double)a[channel] - (double)b[channel]);

							if (!(apart <= largest))
								largest = apart;
							largest_ulp = MAX(largest_ulp, ulps_apart(a[channel], b[channel]));
							{
								long level_a = lround(fmin(fmax(a[channel], 0.0f), 1.0f) * 255.0);
								long level_b = lround(fmin(fmax(b[channel], 0.0f), 1.0f) * 255.0);

								levels |= level_a != level_b;
								largest_level = MAX(largest_level, labs(level_a - level_b));
							}
						}
						/* one side discarded where the other drew: the whole pixel changes */
						if ((a[0] == -7.0f) != (b[0] == -7.0f))
							largest_level = 255;
						differing_levels += levels;
						differing_depth += old_depth[pixel] != new_depth[pixel];
						/* one side discarded where the other drew is as far apart as two pixels get */
						if ((a[0] == -7.0f) != (b[0] == -7.0f))
							largest_ulp = UINT32_MAX;
						else
						{
							float depth_a, depth_b;

							memcpy(&depth_a, old_depth + pixel, 4);
							memcpy(&depth_b, new_depth + pixel, 4);
							largest_ulp = MAX(largest_ulp, ulps_apart(depth_a, depth_b));
						}
					}
				}
			}
			result[@"largest_difference"] = @(largest);
			result[@"largest_ulp"] = @(largest_ulp);
			result[@"largest_8bit_levels"] = @(largest_level);
			result[@"pixels_differing_8bit"] = @(differing_levels);
			result[@"pixels_differing_depth"] = @(differing_depth);
			if (differing)
				status = @"differs";
			result[@"status"] = status;
			if (detail)
				result[@"detail"] = detail;
			result[@"pixels"] = @(drawn);
			result[@"pixels_differing"] = @(differing);
			result[@"pixels_discarded"] = @(discarded);
			[results addObject:result];
			summary[status] = @([summary[status] unsignedLongValue] + 1);
			if (![status isEqualToString:@"exact"])
				fprintf(stderr, "%s exact_borders %u: %s%s%s\n", item->name.UTF8String, item->exact, status.UTF8String,
					detail ? ": " : "", detail ? [detail substringToIndex:MIN(detail.length, (NSUInteger)300)].UTF8String : "");
			if (++count % 50 == 0)
				fprintf(stderr, "%lu of %lu cases\n", count, (unsigned long)cases.count);
		}
	}
	{
		NSDictionary *report = @{ @"device": device.name, @"math": @(math), @"library": library_path.lastPathComponent,
			@"target": @(TARGET_SIZE), @"input_sets": @(SEEDS), @"summary": summary, @"cases": results };
		NSData *data = [NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys
			error:nil];

		[data writeToFile:out_path atomically:YES];
		printf("check (%s math, %s): %s\n", math, device.name.UTF8String, summary.description.UTF8String);
	}
	return 0;
}

/* ---------- time */

static NSDictionary *statistics(NSArray<NSNumber *> *values)
{
	NSArray<NSNumber *> *sorted = [values sortedArrayUsingSelector:@selector(compare:)];
	double sum = 0;

	if (!sorted.count)
		return @{ @"count": @0 };
	for (NSNumber *value in sorted)
		sum += value.doubleValue;
	return @{ @"count": @(sorted.count), @"mean_ms": @(sum / sorted.count * 1000.0),
		@"median_ms": @(sorted[sorted.count / 2].doubleValue * 1000.0),
		@"p95_ms": @(sorted[MIN(sorted.count - 1, (NSUInteger)(sorted.count * 0.95))].doubleValue * 1000.0),
		@"max_ms": @(sorted.lastObject.doubleValue * 1000.0), @"sum_ms": @(sum * 1000.0) };
}

/* a pipeline as the app makes one for the scene: the game's color and depth formats, the function under test and a
small stand-in for the other stage */
static id<MTLRenderPipelineState> time_pipeline(id<MTLFunction> vertex, id<MTLFunction> fragment, NSError **error)
{
	MTLRenderPipelineDescriptor *descriptor = [MTLRenderPipelineDescriptor new];

	descriptor.vertexFunction = vertex;
	descriptor.fragmentFunction = fragment;
	descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
	descriptor.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	descriptor.stencilAttachmentPixelFormat = MTLPixelFormatDepth32Float_Stencil8;
	return [device newRenderPipelineStateWithDescriptor:descriptor error:error];
}

struct shader_times
{
	double front, pipeline;   /* source compile (with its function) or specialization; then the pipeline */
	BOOL failed;
};

static struct shader_times time_pixel_translated(Case *item, id<MTLFunction> probe_vertex, uint32_t salt)
{
	struct shader_times times = { 0 };
	NSString *source = translated_pixel_source(item->key, 0, YES, salt);
	CFTimeInterval started = CACurrentMediaTime(), made;
	id<MTLLibrary> library = source ? [device newLibraryWithSource:source options:pixel_options error:nil] : nil;
	id<MTLFunction> function = [library newFunctionWithName:@"fragment_main"];

	made = CACurrentMediaTime();
	times.failed = !function || !time_pipeline(probe_vertex, function, nil);
	times.front = made - started;
	times.pipeline = CACurrentMediaTime() - made;
	return times;
}

static struct shader_times time_pixel_generic(Case *item, id<MTLLibrary> generic, id<MTLFunction> probe_vertex, uint32_t salt)
{
	struct shader_times times = { 0 };
	struct generic_pixel_constants constants;
	MTLFunctionConstantValues *values = generic_values(item->key, 0, YES, salt);
	CFTimeInterval started, made;
	id<MTLFunction> function;

	generic_pixel_constants_fill(&constants, item->key, 0);
	started = CACurrentMediaTime();
	function = [generic newFunctionWithName:@(constants.entry) constantValues:values error:nil];
	made = CACurrentMediaTime();
	times.failed = !function || !time_pipeline(probe_vertex, function, nil);
	times.front = made - started;
	times.pipeline = CACurrentMediaTime() - made;
	return times;
}

/* ---------- time: vertex programs (programs.py: a name, the packed attribute mask and the instruction words) */

@interface Program : NSObject
{
@public
	NSString *name;
	NSData *words;
	unsigned long count;
	uint32_t mask;
}
@end
@implementation Program
@end

static NSArray<Program *> *programs_read(NSString *path)
{
	NSString *text = [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:nil];
	NSMutableArray *programs = [NSMutableArray array];

	/* programs.py's lines: NAME PACKED_MASK WORDS, the mask and the instruction words in hex */
	for (NSString *line in [text componentsSeparatedByString:@"\n"])
	{
		NSArray<NSString *> *fields = [line componentsSeparatedByString:@" "];
		NSMutableData *words;
		const char *hex;
		Program *program;
		NSUInteger index;

		if (fields.count != 3 || fields[2].length % 32)
			continue;
		program = [Program new];
		program->name = fields[0];
		program->mask = (uint32_t)strtoul(fields[1].UTF8String, NULL, 16);
		hex = fields[2].UTF8String;
		words = [NSMutableData dataWithLength:fields[2].length / 2];
		for (index = 0; index < words.length; index++)
		{
			unsigned value = 0;

			sscanf(hex + 2 * index, "%2x", &value);
			((uint8_t *)words.mutableBytes)[index] = (uint8_t)value;
		}
		program->words = words;
		program->count = words.length / 16;
		[programs addObject:program];
	}
	return programs;
}

/* the attribute kinds a pipeline specializes its vertex function with (gpu_metal.m's vertex_function): the same for
both paths, a typical draw's (position, normal and two more float3s, a color, a float2) */
static void attribute_kinds_set(MTLFunctionConstantValues *values)
{
	static const uint32_t kinds[16] = { 3, 0, 3, 5, 0, 0, 0, 0, 0, 2, 2, 0, 0, 3, 3, 0 };
	int index;

	for (index = 0; index < 16; index++)
		[values setConstantValue:&kinds[index] type:MTLDataTypeUInt atIndex:(NSUInteger)index];
}

static struct shader_times time_vertex_translated(Program *program, id<MTLFunction> probe_fragment, uint32_t salt)
{
	struct shader_times times = { 0 };
	char *translated = nv2a_vertex_shader_translate(&metal_dialect, program->words.bytes, program->count, program->mask);
	NSString *source = translated ? @(translated) : nil;
	MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
	CFTimeInterval started, made;
	id<MTLLibrary> library;
	id<MTLFunction> function;

	free(translated);
	if (source)
	{
		/* the salted line generic_vertex.metal has under GENERIC_SALT, before the return */
		NSString *anchor = @"\tVertexOut out;\n";
		NSRange where = [source rangeOfString:anchor options:NSBackwardsSearch];

		if (where.location == NSNotFound)
			source = nil;
		else
			source = [source stringByReplacingCharactersInRange:where withString:[NSString stringWithFormat:
				@"\tif (c[0].x > float(%uu) + 16.0)\n\t\tgl_Position.x = 0.0;\n%@", salt, anchor]];
	}
	attribute_kinds_set(values);
	started = CACurrentMediaTime();
	/* as the app: the source compiled, the unspecialized function made (shader_finish), then the pipeline's own
	specialization by attribute kinds (vertex_function) */
	library = source ? [device newLibraryWithSource:source options:vertex_options error:nil] : nil;
	[library newFunctionWithName:@"vertex_main" constantValues:[MTLFunctionConstantValues new] error:nil];
	function = [library newFunctionWithName:@"vertex_main" constantValues:values error:nil];
	made = CACurrentMediaTime();
	times.failed = !function || !time_pipeline(function, probe_fragment, nil);
	times.front = made - started;
	times.pipeline = CACurrentMediaTime() - made;
	return times;
}

static struct shader_times time_vertex_generic(Program *program, id<MTLLibrary> generic, id<MTLFunction> probe_fragment,
	uint32_t salt)
{
	struct shader_times times = { 0 };
	MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
	struct generic_vertex_constants *constants = malloc(sizeof(*constants));
	CFTimeInterval started, made;
	id<MTLFunction> function = nil;
	int index;

	attribute_kinds_set(values);
	if (generic_vertex_constants_fill(constants, program->words.bytes, program->count, program->mask))
	{
		for (index = 0; index < constants->word_count; index++)
			[values setConstantValue:&constants->words[index].value type:MTLDataTypeUInt atIndex:constants->words[index].index];
		[values setConstantValue:&salt type:MTLDataTypeUInt atIndex:GENERIC_VERTEX_SALT_INDEX];
		started = CACurrentMediaTime();
		function = [generic newFunctionWithName:@(constants->entry) constantValues:values error:nil];
	}
	else
	{
		started = CACurrentMediaTime();
	}
	free(constants);
	made = CACurrentMediaTime();
	times.failed = !function || !time_pipeline(function, probe_fragment, nil);
	times.front = made - started;
	times.pipeline = CACurrentMediaTime() - made;
	return times;
}

static NSDictionary *times_report(const struct shader_times *times, NSUInteger count)
{
	NSMutableArray *front = [NSMutableArray array], *pipeline = [NSMutableArray array], *total = [NSMutableArray array];
	NSUInteger index, failed = 0;

	for (index = 0; index < count; index++)
	{
		if (times[index].failed)
		{
			failed++;
			continue;
		}
		[front addObject:@(times[index].front)];
		[pipeline addObject:@(times[index].pipeline)];
		[total addObject:@(times[index].front + times[index].pipeline)];
	}
	return @{ @"failed": @(failed), @"front": statistics(front), @"pipeline": statistics(pipeline), @"total": statistics(total) };
}

static int command_time(NSString *library_path, NSString *cases_path, const char *math, uint32_t salt,
	NSString *programs_path, NSString *set_names, NSString *out_path)
{
	NSError *error = nil;
	id<MTLLibrary> generic = [device newLibraryWithURL:[NSURL fileURLWithPath:library_path] error:&error];
	id<MTLLibrary> probe = [device newLibraryWithSource:probe_source options:vertex_options error:nil];
	id<MTLFunction> probe_vertex = [probe newFunctionWithName:@"probe_vertex"];
	id<MTLFunction> probe_fragment = [probe newFunctionWithName:@"probe_fragment"];
	NSMutableDictionary *report = [NSMutableDictionary dictionary];
	NSMutableArray<Case *> *cases = [NSMutableArray array];
	NSMutableSet *seen = [NSMutableSet set];
	NSArray<Program *> *programs = programs_path ? programs_read(programs_path) : @[];

	if (!generic || !probe_vertex)
	{
		fprintf(stderr, "cannot load %s: %s\n", library_path.UTF8String, error.localizedDescription.UTF8String);
		return 2;
	}
	/* the keys the generic function covers and lists or dumps hold (not the synthetic ones), once each */
	for (Case *item in cases_read(cases_path))
	{
		BOOL real = NO;

		for (NSString *set in item->sets)
			real |= [set hasPrefix:@"list:"] || [set isEqualToString:@"corpus"];
		if (!real || item->exact || [seen containsObject:item->name] || !generic_pixel_covers(item->key, KEY_SIZE))
			continue;
		[seen addObject:item->name];
		[cases addObject:item];
	}
	report[@"device"] = device.name;
	report[@"math"] = @(math);
	report[@"salt"] = @(salt);
	/* (the compiler service started, and both paths' first use paid for, before anything is timed) */
	if (cases.count)
	{
		time_pixel_translated(cases[0], probe_vertex, salt + 1000000);
		time_pixel_generic(cases[0], generic, probe_vertex, salt + 1000000);
	}
	if (programs.count)
	{
		time_vertex_translated(programs[0], probe_fragment, salt + 1000000);
		time_vertex_generic(programs[0], generic, probe_fragment, salt + 1000000);
	}
	/* one at a time, the two paths alternating shader by shader so that neither has the quieter machine */
	{
		struct shader_times *translated = calloc(cases.count + 1, sizeof(*translated));
		struct shader_times *specialized = calloc(cases.count + 1, sizeof(*specialized));
		NSUInteger index;

		for (index = 0; index < cases.count; index++)
		{
			@autoreleasepool
			{
				if (index & 1)
				{
					specialized[index] = time_pixel_generic(cases[index], generic, probe_vertex, salt);
					translated[index] = time_pixel_translated(cases[index], probe_vertex, salt);
				}
				else
				{
					translated[index] = time_pixel_translated(cases[index], probe_vertex, salt);
					specialized[index] = time_pixel_generic(cases[index], generic, probe_vertex, salt);
				}
			}
		}
		report[@"pixel_one_at_a_time"] = @{ @"translator": times_report(translated, cases.count),
			@"generic": times_report(specialized, cases.count) };
		free(translated);
		free(specialized);
	}
	{
		struct shader_times *translated = calloc(programs.count + 1, sizeof(*translated));
		struct shader_times *specialized = calloc(programs.count + 1, sizeof(*specialized));
		NSMutableArray *lengths = [NSMutableArray array];
		NSUInteger index;

		for (index = 0; index < programs.count; index++)
		{
			@autoreleasepool
			{
				[lengths addObject:@(programs[index]->count)];
				if (index & 1)
				{
					specialized[index] = time_vertex_generic(programs[index], generic, probe_fragment, salt);
					translated[index] = time_vertex_translated(programs[index], probe_fragment, salt);
				}
				else
				{
					translated[index] = time_vertex_translated(programs[index], probe_fragment, salt);
					specialized[index] = time_vertex_generic(programs[index], generic, probe_fragment, salt);
				}
			}
		}
		if (programs.count)
			report[@"vertex_one_at_a_time"] = @{ @"translator": times_report(translated, programs.count),
				@"generic": times_report(specialized, programs.count), @"instruction_counts": lengths };
		free(translated);
		free(specialized);
	}
	/* all of a set's shaders at once, on every core, as a map load makes them: wall time */
	{
		NSMutableDictionary *at_once = [NSMutableDictionary dictionary];
		NSMutableArray<NSString *> *names = [NSMutableArray arrayWithObject:@"all"];
		uint32_t round = 0;

		if (set_names.length)
			[names addObjectsFromArray:[set_names componentsSeparatedByString:@","]];
		for (NSString *set in names)
		{
			NSMutableArray<Case *> *members = [NSMutableArray array];
			__block unsigned long failures = 0;
			CFTimeInterval started, translated_wall, generic_wall;
			uint32_t set_salt = salt + 2000000 + 1000 * round++;

			for (Case *item in cases)
				if ([set isEqualToString:@"all"] || [item->sets containsObject:set])
					[members addObject:item];
			if (!members.count)
				continue;
			started = CACurrentMediaTime();
			dispatch_apply(members.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t index)
			{
				@autoreleasepool
				{
					if (time_pixel_translated(members[index], probe_vertex, set_salt).failed)
						__sync_fetch_and_add(&failures, 1);
				}
			});
			translated_wall = CACurrentMediaTime() - started;
			started = CACurrentMediaTime();
			dispatch_apply(members.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t index)
			{
				@autoreleasepool
				{
					if (time_pixel_generic(members[index], generic, probe_vertex, set_salt).failed)
						__sync_fetch_and_add(&failures, 1);
				}
			});
			generic_wall = CACurrentMediaTime() - started;
			at_once[set] = @{ @"shaders": @(members.count), @"translator_wall_ms": @(translated_wall * 1000.0),
				@"generic_wall_ms": @(generic_wall * 1000.0), @"failed": @(failures) };
		}
		report[@"pixel_at_once"] = at_once;
		if (programs.count)
		{
			__block unsigned long failures = 0;
			CFTimeInterval started = CACurrentMediaTime(), translated_wall, generic_wall;

			dispatch_apply(programs.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t index)
			{
				@autoreleasepool
				{
					if (time_vertex_translated(programs[index], probe_fragment, salt + 3000000).failed)
						__sync_fetch_and_add(&failures, 1);
				}
			});
			translated_wall = CACurrentMediaTime() - started;
			started = CACurrentMediaTime();
			dispatch_apply(programs.count, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t index)
			{
				@autoreleasepool
				{
					if (time_vertex_generic(programs[index], generic, probe_fragment, salt + 3000000).failed)
						__sync_fetch_and_add(&failures, 1);
				}
			});
			generic_wall = CACurrentMediaTime() - started;
			report[@"vertex_at_once"] = @{ @"programs": @(programs.count), @"translator_wall_ms": @(translated_wall * 1000.0),
				@"generic_wall_ms": @(generic_wall * 1000.0), @"failed": @(failures) };
		}
	}
	{
		NSData *data = [NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys
			error:nil];

		[data writeToFile:out_path atomically:YES];
		printf("%s\n", [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding].UTF8String);
	}
	return 0;
}

/* ---------- */

static NSString *argument(NSArray<NSString *> *arguments, NSString *name)
{
	NSUInteger index = [arguments indexOfObject:name];

	return index == NSNotFound || index + 1 >= arguments.count ? nil : arguments[index + 1];
}

int main(int argc, const char **argv)
{
	@autoreleasepool
	{
		NSMutableArray<NSString *> *arguments = [NSMutableArray array];
		NSString *command, *library, *cases, *math, *out;
		int index;

		for (index = 1; index < argc; index++)
			[arguments addObject:@(argv[index])];
		command = arguments.count ? arguments[0] : @"";
		library = argument(arguments, @"--library");
		cases = argument(arguments, @"--cases");
		math = argument(arguments, @"--math") ?: @"safe";
		out = argument(arguments, @"--out");
		if (!library || !cases || !out || (![command isEqualToString:@"check"] && ![command isEqualToString:@"time"]))
		{
			fprintf(stderr, "generic_compare check|time --library LIB --cases FILE --math MODE --out JSON "
				"[--salt N] [--programs FILE] [--sets A,B]\n");
			return 2;
		}
		if (translator_dialect_size != sizeof(struct nv2a_dialect) || translator_key_size != KEY_FULL_SIZE)
		{
			fprintf(stderr, "compare.m's copy of xgpu.h's structs is stale\n");
			return 2;
		}
		device = MTLCreateSystemDefaultDevice();
		if (!device)
		{
			fprintf(stderr, "no Metal device\n");
			return 2;
		}
		options_make(math.UTF8String);
		if ([command isEqualToString:@"check"])
			return command_check(library, cases, math.UTF8String, out);
		return command_time(library, cases, math.UTF8String, (uint32_t)(argument(arguments, @"--salt") ?: @"1").intValue,
			argument(arguments, @"--programs"), argument(arguments, @"--sets"), out);
	}
}
