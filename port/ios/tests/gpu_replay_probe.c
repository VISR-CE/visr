/*
GPU_REPLAY_PROBE.C

Capture and replay (port/ios/host/gpu_capture.c, gpu_replay.c) without a GPU:
a scripted frame goes through the capture layer into a backend that only
notes its calls, the file is replayed into the same kind of backend, and the
two notes must agree; then the file is damaged in every way a file can be,
and the fuzzer's mutations are played through the validator
(gpu_validate.c), which must refuse each one. Built with
HALO_RENDER_VALIDATION=1 under the address sanitizer (tools/ios_test.py).
*/

#include <sys/wait.h>
#include "gpu_capture.h"
#include "gpu_replay_fuzz.h"
#include "gpu_validate.h"
#include "memory_watch_page.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <zlib.h>
#include "test_tmpdir.h"

/* ---------- a backend that notes each call: its name and a hash of what
it was given, with handles and stream offsets left out (a replay's differ) */

static char notes[1 << 16];
static uint32_t next_handle, stream_offset, call_count, stream_base;

static uint32_t hash_bytes(const void *bytes, size_t size)
{
	const unsigned char *at = bytes;
	uint32_t hash = 2166136261u;

	while (size--)
		hash = (hash ^ *at++) * 16777619u;
	return hash;
}

static void note(const char *name, uint32_t a, uint32_t b)
{
	size_t length = strlen(notes);

	call_count++;
	if (length + 64 < sizeof(notes))
		snprintf(notes + length, sizeof(notes) - length, "%s %08x %08x\n", name, a, b);
}

static gpu_texture mock_texture_create(const struct gpu_texture_description *d) { note("texture_create", hash_bytes(d, sizeof(*d)), 0); return next_handle += 3; }
static void mock_texture_upload(gpu_texture t, uint32_t f, uint32_t l, const void *d, uint32_t s) { (void)t; note("texture_upload", f << 8 | l, hash_bytes(d, s)); }
static void mock_texture_upload_rows(gpu_texture t, uint32_t l, uint32_t y, uint32_t r, const void *d, uint32_t s) { (void)t; note("texture_upload_rows", l << 16 | y, hash_bytes(d, s) ^ r); }
static void mock_texture_copy_level(gpu_texture s, gpu_texture d, uint32_t l) { (void)s; (void)d; note("copy_level", l, 0); }
static void mock_texture_copy_rects(gpu_texture s, const struct gpu_texture_copy *c, uint32_t n) { (void)s; note("copy_rects", n, hash_bytes(c, n * sizeof(*c))); }
static void mock_texture_generate_mipmaps(gpu_texture t, uint32_t b) { (void)t; note("mipmaps", b, 0); }
static void mock_texture_destroy(gpu_texture t) { (void)t; note("texture_destroy", 0, 0); }
static uint32_t mock_texture_read(gpu_texture t, void *p, uint32_t s) { (void)t; (void)p; (void)s; return 0; }
static void mock_texture_set_content(gpu_texture t, uint32_t w, uint32_t h) { (void)t; note("set_content", w, h); }
static void mock_texture_multisample(gpu_texture t, uint32_t s) { (void)t; note("multisample", s, 0); }
static gpu_buffer mock_buffer_create(uint32_t size) { note("buffer_create", size, 0); return next_handle += 3; }
static void mock_buffer_write(gpu_buffer b, uint32_t o, uint32_t s, const void *d, uint32_t f) { (void)b; (void)f; note("buffer_write", o, hash_bytes(d, s)); }
static void mock_stream_reserve(uint32_t v, uint32_t i) { note("stream_reserve", v, i); }
static uint32_t mock_stream(uint32_t kind, const void *data, uint32_t size, gpu_buffer *buffer)
{
	uint32_t offset = stream_base + stream_offset;

	note("stream", kind, hash_bytes(data, size));
	stream_offset += (size + 15) & ~15u;
	*buffer = 900000 + stream_base;
	return offset;
}
static gpu_shader mock_shader_create(uint32_t stage, const char *source) { note("shader_create", stage, hash_bytes(source, strlen(source))); return next_handle += 3; }
static void mock_clear(const struct gpu_clear *c, const struct gpu_rect *r, uint32_t n) { note("clear", c->flags, hash_bytes(r, n * sizeof(*r))); }
static uint32_t mock_draw(const struct gpu_draw *d, const struct gpu_constant_store *c, const struct gpu_uniforms *u)
{
	/* the state, the constants and the uniforms' values; not the handles */
	note("draw", hash_bytes(&d->viewport, offsetof(struct gpu_draw, stages) - offsetof(struct gpu_draw, viewport)) ^ d->count ^
		d->primitive << 8 ^ (uint32_t)d->base_vertex << 12, hash_bytes(c->c, sizeof(c->c)) ^
		hash_bytes(u, offsetof(struct gpu_uniforms, serial)));
	return 1;
}
static void mock_visibility_begin(void) { note("visibility_begin", 0, 0); }
static void mock_visibility_end(uint32_t slot) { note("visibility_end", slot, 0); }
static uint32_t mock_visibility_result(uint32_t slot, uint32_t *samples) { note("visibility_result", slot, 0); *samples = 1; return 1; }
static void mock_flush(void) { note("flush", 0, 0); }
static uint32_t mock_vertical_blank_wait(void) { return 0; }
static void mock_frame_start(void) { note("frame_start", 0, 0); }
static uint32_t mock_present(gpu_texture b) { (void)b; note("present", 0, 0); stream_offset = 0; return 0; }
static uint32_t mock_present_stereo(const struct gpu_stereo_present *p) { note("present_stereo", (uint32_t)p->mode, 0); stream_offset = 0; return 0; }
static uint32_t mock_call_count_take(void) { return 0; }
static uint32_t mock_warm_list_read(const char *n, char *t, uint32_t s) { (void)n; (void)t; (void)s; return 0; }
static void mock_warm_begin(void) {}
static void mock_pipeline_warm(const struct gpu_pipeline_description *d) { (void)d; }
static void mock_warm_end(void) {}
static uint32_t mock_pipeline_built_take(struct gpu_pipeline_description *d) { (void)d; return 0; }
static void mock_upscale(gpu_texture s, gpu_texture d, const struct gpu_rect *a, uint32_t aa) { (void)s; (void)d; note("upscale", aa, a ? hash_bytes(a, sizeof(*a)) : 0); }
static uint32_t mock_anti_alias_prepare(uint32_t m, const char *s, const void *a, const void *t)
{
	note("anti_alias_prepare", m, (s ? hash_bytes(s, strlen(s)) : 0) ^ (a ? hash_bytes(a, 160 * 560 * 2) : 0) ^ (t ? hash_bytes(t, 64 * 16) : 0));
	return 1;
}
static void mock_anti_alias(uint32_t m, gpu_texture t, const struct gpu_rect *r) { (void)t; note("anti_alias", m, r ? hash_bytes(r, sizeof(*r)) : 0); }
static void noted_hold(void *context, uint32_t blanks) { (void)context; note("hold", blanks, 0); }
static void mock_frame_context(uint32_t c, uint32_t r, const char *l) { note("frame_context", c << 16 | r, hash_bytes(l, strlen(l))); }
static uint32_t mock_companion_size(uint32_t *width, uint32_t *height) { *width = *height = 0; return 0; }
static void mock_companion_set(gpu_texture target) { note("companion_set", target != 0, 0); }
static void mock_compile_progress(uint32_t action, struct gpu_compile_progress *progress)
{
	(void)action;
	memset(progress, 0, sizeof(*progress));
	progress->sealed = 1;
}
static uint32_t mock_compiles_outstanding(void) { return 0; }
/* the host's own operations (gpu_backend.h) do nothing */
#define GPU_NOTHING_PREFIX mock_
GPU_DO_NOTHING(GPU_HOST_OPERATIONS)
#undef GPU_NOTHING_PREFIX
static uint8_t mock_astc;
static void mock_initialize(uint32_t flags, struct gpu_capabilities *capabilities)
{
	(void)flags;
	memset(capabilities, 0, sizeof(*capabilities));
	capabilities->vertex_bgra = capabilities->base_vertex = capabilities->border_clamp = capabilities->s3tc = 1;
	capabilities->shader_language = GPU_SHADER_LANGUAGE_MSL;
	capabilities->astc = mock_astc;
	capabilities->max_texture_size = 4096;
}

/* the host's operations a capture records, noted like the rest (set over the do-nothing ones in main) */
static void noted_set_upscaler(int on) { note("set_upscaler", (uint32_t)on, 0); }
static uint32_t noted_soft_depth_warm(void) { note("soft_depth_warm", 0, 0); return 1; }
static void noted_ssao_warm(void) { note("ssao_warm", 0, 0); }
static uint32_t noted_soft_depth_prepare(gpu_texture d, const float *v, uint32_t c) { (void)d; note("soft_depth_prepare", c, hash_bytes(v, c * sizeof(*v))); return 1; }
static void noted_soft_depth_finish(void) { note("soft_depth_finish", 0, 0); }
static void noted_ssao_apply(gpu_texture c, gpu_texture d, const float *v, uint32_t n) { (void)c; (void)d; note("ssao_apply", n, hash_bytes(v, n * sizeof(*v))); }

#define MOCK_FUNCTION(type, name, parameters, arguments) .name = mock_##name,
#define MOCK_PROCEDURE(name, parameters, arguments) .name = mock_##name,
static struct gpu_backend mock = { GPU_BACKEND_FUNCTIONS(MOCK_FUNCTION, MOCK_PROCEDURE) };

/* ---------- the probe */

static int failures;
static char log_text[1 << 16];

static void log_line(const char *line)
{
	if (strlen(log_text) + strlen(line) + 2 < sizeof(log_text))
	{
		strcat(log_text, line);
		strcat(log_text, "\n");
	}
}

#define EXPECT(condition, what) \
	do { if (!(condition)) { failures++; printf("FAILED %s:%d: %s\n", __FILE__, __LINE__, what); } } while (0)

static const char vertex_source[] = "void main()\n{\n\tvec4 v0 = v0_in;\n\tR0 = v0.xyzw * c[4];\n}\n";
static const char pixel_source[] = "uniform sampler2D tex0;\nvoid main()\n{\n\tt0 = texture(tex0, (xT0).xy * texture_scale[0].xy, texture_lod_bias[0]);\n}\n";
static const char late_pixel_source[] = "uniform sampler2D tex0;\nvoid main()\n{\n\tt0 = texture(tex0, (xT0).yx * texture_scale[0].xy, texture_lod_bias[0]);\n}\n";

/* the "game": a frame of three draws (streamed, mirrored and indexed, and a
depth-only one) with a clear and a visibility test, drawn frames times */
static struct gpu_constant_store constants;
static struct gpu_uniforms uniforms;
/* three of the write tracker's pages (memory_watch_page.h) */
static float game_memory[3 * MEMORY_WATCH_PAGE_SIZE / sizeof(float)];

static void frames_draw(struct gpu_backend *gpu, int frames)
{
	static unsigned char texels[32 * 32 * 4];
	struct gpu_texture_description color_description = { GPU_TEXTURE_2D, GPU_FORMAT_BGRA8, GPU_USAGE_RENDER_TARGET, 0, 320, 240, 1, 1 };
	struct gpu_texture_description depth_description = { GPU_TEXTURE_2D, GPU_FORMAT_DEPTH_STENCIL, GPU_USAGE_RENDER_TARGET, 0, 320, 240, 1, 1 };
	/* one level uploaded, the rest generated, before the window: the file must generate them too */
	struct gpu_texture_description texture_description = { GPU_TEXTURE_2D, GPU_FORMAT_BGRA8, GPU_USAGE_UPLOAD, 0, 32, 32, 1, 6 };
	gpu_texture color, depth, texture, unused;
	gpu_shader vertex, pixel;
	gpu_buffer mirror;
	struct gpu_draw draw;
	int frame, index;

	for (index = 0; index < (int)sizeof(texels); index++)
		texels[index] = (unsigned char)(index * 7);
	for (index = 0; index < (int)(sizeof(game_memory) / sizeof(float)); index++)
		game_memory[index] = (float)index * 0.5f;
	if (mock_astc)
		texture_description.format = GPU_FORMAT_ASTC4X4;
	color = gpu->texture_create(&color_description);
	depth = gpu->texture_create(&depth_description);
	texture = gpu->texture_create(&texture_description);
	if (mock_astc)
	{
		for (index = 0; index < 6; index++)
		{
			unsigned width = 32u >> index;
			unsigned size = ((width + 3) / 4) * ((width + 3) / 4) * 16;

			gpu->texture_upload(texture, 0, index, texels, size);
		}
	}
	else
	{
		gpu->texture_upload(texture, 0, 0, texels, sizeof(texels));
		gpu->texture_generate_mipmaps(texture, 0);
	}
	/* a texture no draw uses: it must not reach the file */
	unused = gpu->texture_create(&texture_description);
	gpu->texture_upload(unused, 0, 0, texels, sizeof(texels));
	vertex = gpu->shader_create(GPU_SHADER_VERTEX, vertex_source);
	pixel = gpu->shader_create(GPU_SHADER_PIXEL, pixel_source);
	mirror = gpu->buffer_create(0x10000);
	gpu->buffer_write(mirror, 0, sizeof(game_memory), game_memory, GPU_WRITE_UNUSED);
	constants.serial = 1;
	uniforms.serial = 1;
	uniforms.point_size[0][0] = 1.0f;
	for (frame = 0; frame < frames; frame++)
	{
		struct gpu_clear clear = { color, depth, GPU_CLEAR_COLOR | GPU_CLEAR_DEPTH, 15, 0xff102030, 1.0f, 0 };
		struct gpu_rect whole = { 0, 0, 320, 240 };
		float quad[4][4] = { { 0, 0, 0, 1 }, { 1, 0, 0, 1 }, { 0, 1, (float)frame, 1 }, { 1, 1, 0, 1 } };
		uint16_t indices[6] = { 0, 1, 2, 2, 1, 3 };

		gpu->clear(&clear, &whole, 1);
		memset(&draw, 0, sizeof(draw));
		draw.color_target = color;
		draw.depth_target = depth;
		draw.vertex_shader = vertex;
		draw.pixel_shader = pixel;
		draw.viewport = (struct gpu_viewport){ 0, 0, 320, 240, 0.0f, 1.0f };
		draw.scissor = whole;
		draw.blend.color_write_mask = 15;
		draw.stages[0].texture = texture;
		draw.stages[0].type = GPU_TEXTURE_2D;
		draw.stages[0].sampler.min_filter = draw.stages[0].sampler.mag_filter = draw.stages[0].sampler.mip_filter = GPU_FILTER_LINEAR;
		for (index = 0; index < GPU_ATTRIBUTE_COUNT; index++)
		{
			draw.attributes[index].format = GPU_ATTRIBUTE_FLOAT4;
			draw.attributes[index].stream = GPU_STREAM_CONSTANT;
		}
		draw.attributes[0].stream = 0;
		draw.primitive = GPU_PRIMITIVE_TRIANGLES;
		draw.count = 6;
		draw.streams[0].stride = 16;
		/* streamed vertices and indices */
		constants.c[4][0] = (float)frame;
		constants.serials[4] = ++constants.serial;
		constants.log[constants.serial % GPU_CONSTANT_LOG_SIZE] = 4;
		gpu->stream_reserve(sizeof(quad), 0);
		draw.streams[0].offset = gpu->stream(GPU_STREAM_KIND_VERTEX, quad, sizeof(quad), &draw.streams[0].buffer);
		draw.index_offset = gpu->stream(GPU_STREAM_KIND_INDEX, indices, sizeof(indices), &draw.index_buffer);
		gpu->visibility_begin();
		gpu->draw(&draw, &constants, &uniforms);
		gpu->visibility_end(7);
		/* mirrored vertices on the segment's second page, streamed indices, a base vertex */
		uniforms.fog_color[0][1] = (float)frame * 0.25f;
		uniforms.serial++;
		draw.streams[0].buffer = mirror;
		draw.streams[0].offset = MEMORY_WATCH_PAGE_SIZE + 64;
		draw.index_offset = gpu->stream(GPU_STREAM_KIND_INDEX, indices, sizeof(indices), &draw.index_buffer);
		draw.base_vertex = 2;
		gpu->draw(&draw, &constants, &uniforms);
		draw.base_vertex = 0;
		/* depth only, not indexed */
		draw.color_target = 0;
		draw.index_buffer = 0;
		draw.count = 3;
		gpu->draw(&draw, &constants, &uniforms);
		{
			uint32_t samples;

			gpu->visibility_result(7, &samples);
		}
		gpu->flush();
		gpu->present(color);
	}
}

/* a second "game", for what a window reaches back for and what it changes: state set before the window (the
upscaler, the frame context, a target's content size, the anti-aliasing setup, the warm calls), and inside it an
upload to a texture made before it, a write to the mirror segment, a texture made before it destroyed, a texture
made, used and left, and the host's passes. Five frames, each begun with frame_start. */
static void frames_change(struct gpu_backend *gpu, int unsupported)
{
	static unsigned char texels[32 * 32 * 4], other[32 * 32 * 4];
	struct gpu_texture_description color_description = { GPU_TEXTURE_2D, GPU_FORMAT_BGRA8, GPU_USAGE_RENDER_TARGET, 0, 320, 240, 1, 1 };
	struct gpu_texture_description depth_description = { GPU_TEXTURE_2D, GPU_FORMAT_DEPTH_STENCIL, GPU_USAGE_RENDER_TARGET, 0, 320, 240, 1, 1 };
	struct gpu_texture_description texture_description = { GPU_TEXTURE_2D, GPU_FORMAT_BGRA8, GPU_USAGE_UPLOAD, 0, 32, 32, 1, 1 };
	gpu_texture color, large, depth, first, second, third = 0;
	gpu_shader vertex, pixel;
	gpu_buffer mirror;
	struct gpu_draw draw;
	float values[4] = { 1.0f, 2.0f, 3.0f, 4.0f };
	int frame, index;

	for (index = 0; index < (int)sizeof(texels); index++)
	{
		texels[index] = (unsigned char)(index * 3);
		other[index] = (unsigned char)(index * 5 + 1);
	}
	for (index = 0; index < (int)(sizeof(game_memory) / sizeof(float)); index++)
		game_memory[index] = (float)index * 0.25f;
	color = gpu->texture_create(&color_description);
	large = gpu->texture_create(&color_description);
	depth = gpu->texture_create(&depth_description);
	first = gpu->texture_create(&texture_description);
	gpu->texture_upload(first, 0, 0, texels, sizeof(texels));
	second = gpu->texture_create(&texture_description);
	gpu->texture_upload(second, 0, 0, texels, sizeof(texels));
	vertex = gpu->shader_create(GPU_SHADER_VERTEX, vertex_source);
	pixel = gpu->shader_create(GPU_SHADER_PIXEL, pixel_source);
	mirror = gpu->buffer_create(0x10000);
	gpu->buffer_write(mirror, 0, sizeof(game_memory), game_memory, GPU_WRITE_UNUSED);
	gpu->set_upscaler(1);
	gpu->frame_context(2, 60, "a10");
	gpu->texture_set_content(color, 160, 120);
	gpu->anti_alias_prepare(GPU_ANTI_ALIAS_FXAA, NULL, NULL, NULL);
	gpu->soft_depth_warm();
	gpu->ssao_warm();
	constants.serial = 1;
	uniforms.serial = 1;
	for (frame = 0; frame < 5; frame++)
	{
		struct gpu_clear clear = { color, depth, GPU_CLEAR_COLOR | GPU_CLEAR_DEPTH, 15, 0xff102030, 1.0f, 0 };
		struct gpu_rect whole = { 0, 0, 320, 240 };

		gpu->frame_start();
		gpu->clear(&clear, &whole, 1);
		memset(&draw, 0, sizeof(draw));
		draw.color_target = color;
		draw.depth_target = depth;
		draw.vertex_shader = vertex;
		draw.pixel_shader = pixel;
		draw.viewport = (struct gpu_viewport){ 0, 0, 320, 240, 0.0f, 1.0f };
		draw.scissor = whole;
		draw.blend.color_write_mask = 15;
		draw.stages[0].texture = first;
		draw.stages[0].type = GPU_TEXTURE_2D;
		draw.stages[0].sampler.min_filter = draw.stages[0].sampler.mag_filter = draw.stages[0].sampler.mip_filter = GPU_FILTER_LINEAR;
		for (index = 0; index < GPU_ATTRIBUTE_COUNT; index++)
		{
			draw.attributes[index].format = GPU_ATTRIBUTE_FLOAT4;
			draw.attributes[index].stream = GPU_STREAM_CONSTANT;
		}
		draw.attributes[0].stream = 0;
		draw.primitive = GPU_PRIMITIVE_TRIANGLES;
		draw.count = 3;
		draw.streams[0].stride = 16;
		draw.streams[0].buffer = mirror;
		draw.streams[0].offset = MEMORY_WATCH_PAGE_SIZE + 64;
		gpu->draw(&draw, &constants, &uniforms);
		if (frame == 1)
		{
			draw.stages[0].texture = second;
			gpu->draw(&draw, &constants, &uniforms);
		}
		if (frame == 2)
		{
			/* the window changes what it reached back for */
			gpu->texture_upload(first, 0, 0, other, sizeof(other));
			game_memory[MEMORY_WATCH_PAGE_SIZE / sizeof(float) + 20] = -7.0f;
			gpu->buffer_write(mirror, MEMORY_WATCH_PAGE_SIZE + 64, 64, (const char *)game_memory + MEMORY_WATCH_PAGE_SIZE + 64, 0);
			gpu->texture_destroy(second);
			third = gpu->texture_create(&texture_description);
			gpu->texture_upload(third, 0, 0, other, sizeof(other));
			draw.stages[0].texture = third;
			gpu->draw(&draw, &constants, &uniforms);
			/* and makes a shader and a buffer of its own */
			draw.pixel_shader = gpu->shader_create(GPU_SHADER_PIXEL, late_pixel_source);
			draw.streams[0].buffer = gpu->buffer_create(256);
			draw.streams[0].offset = 0;
			gpu->buffer_write(draw.streams[0].buffer, 0, 64, game_memory, 0);
			gpu->draw(&draw, &constants, &uniforms);
			gpu->set_upscaler(0);
		}
		if (frame == 3)
		{
			struct gpu_rect area = { 8, 8, 300, 200 };

			gpu->soft_depth_prepare(depth, values, 4);
			gpu->soft_depth_finish();
			gpu->ssao_apply(color, depth, values, 3);
			gpu->anti_alias(GPU_ANTI_ALIAS_FXAA, color, &area);
			gpu->upscale(color, large, &area, 0);
			if (unsupported)
			{
				gpu->traced_shadows_data(1, 2, values, sizeof(values));
				gpu->texture_set_content(color, 80, 60);
			}
		}
		/* the game's hold for its frame rate, before the present: a replay is told the same blanks at the same place */
		note("hold", 2 + (uint32_t)frame, 0);
		gpu_capture_hold(2 + (uint32_t)frame);
		gpu->present(frame == 3 ? large : color);
	}
	(void)third;
}

/* the notes from the count'th frame_start (from 1) through the presents'th present after it */
static void frames_notes(const char *all, int count, int presents, char *out, size_t size)
{
	const char *line = all;
	int starts = 0, presented = 0;

	out[0] = 0;
	while (*line)
	{
		const char *end = strchr(line, '\n');
		size_t length = (size_t)(end - line) + 1;

		if (!strncmp(line, "frame_start", 11))
			starts++;
		if (starts >= count && presented < presents && strlen(out) + length < size)
			strncat(out, line, length);
		if (starts >= count && !strncmp(line, "present", 7))
			presented++;
		line = end + 1;
	}
}

/* all without the lines that start with either name */
static void without_lines(const char *all, const char *first, const char *second, char *out, size_t size)
{
	const char *line = all;

	out[0] = 0;
	while (*line)
	{
		const char *end = strchr(line, '\n');
		size_t length = (size_t)(end - line) + 1;

		if (strncmp(line, first, strlen(first)) && strncmp(line, second, strlen(second)) && strlen(out) + length < size)
			strncat(out, line, length);
		line = end + 1;
	}
}

static void reset_mock(uint32_t handle_start, uint32_t base)
{
	notes[0] = 0;
	next_handle = handle_start;
	stream_offset = call_count = 0;
	stream_base = base;
}

/* the notes from the first present on (the calls of frames 1 and later),
without the resources' own lines, which a capture writes when first used */
static void drawing_calls(const char *all, char *out, size_t size)
{
	const char *line = all;
	int presents = 0;

	out[0] = 0;
	while (*line)
	{
		const char *end = strchr(line, '\n');
		size_t length = (size_t)(end - line) + 1;
		int resource = !strncmp(line, "texture_create", 14) || !strncmp(line, "texture_upload", 14) ||
			!strncmp(line, "buffer_", 7) || !strncmp(line, "shader_create", 13);

		if (presents >= 1 && presents < 3 && !resource && strlen(out) + length < size)
			strncat(out, line, length);
		if (!strncmp(line, "present", 7))
			presents++;
		line = end + 1;
	}
}

static uint32_t same_flags(void *context, uint32_t captured) { (void)context; return captured; }

static struct gpu_replay_fuzz fuzz;

static void describe(char *text, size_t size)
{
	snprintf(text, size, "validation=1\nset.debug.scene_format=\n");
}
static unsigned long holes, mutated_records, reader_refusals, failures_before;

static int fuzz_mutate(void *context, uint32_t operation, uint32_t *payload, uint32_t size)
{
	failures_before = gpu_validation_failures();
	return gpu_replay_fuzz_mutate(context, operation, payload, size);
}

static void fuzz_mutated(void *context, uint32_t operation, int refused)
{
	struct gpu_replay_fuzz *state = context;

	mutated_records++;
	if (refused)
		reader_refusals++;
	else if (gpu_validation_failures() == failures_before)
	{
		holes++;
		printf("  not refused: %s (operation %u)\n", state->last, operation);
	}
}

/* bug class: a way of measuring a run that changes the run. Timing a live run's frames (gpu_capture_host's times)
wraps the two presents and nothing else, so every other call goes straight to the backend, as in a run without it.
In a process of its own: a process installs the capture once. 0 when it holds. */
static int times_wrap_presents_alone(const char *folder)
{
	struct gpu_capture_host host = { .log = log_line, .frames = "1+2" };
	struct gpu_backend table = mock, before = mock, wrapped;
	char times[PATH_MAX], row[128] = "";
	int rows = 0, frame;
	FILE *file;

	snprintf(times, sizeof(times), "%s/times.csv", folder);
	host.times = times;
	gpu_capture_install(&table, &host);
	if (table.present == before.present || table.present_stereo == before.present_stereo)
		return 1;
	wrapped = table;
	table.present = before.present;
	table.present_stereo = before.present_stereo;
	if (memcmp(&table, &before, sizeof(table)))
		return 2;
	for (frame = 0; frame < 4; frame++)
		wrapped.present(1);
	file = fopen(times, "r");
	while (file && fgets(row, sizeof(row), file))
		rows++;
	if (file)
		fclose(file);
	unlink(times);
	return rows == 2 ? 0 : 3;
}

int main(void)
{
	pid_t child;
	int child_status = -1;

	char folder[PATH_MAX], path[256], damaged[256], expected[1 << 15], replayed[1 << 15];
	struct gpu_capture_host capture_host = { log_line, folder, "1+2,5+2,9+3,14+3", 0x1234abcd, 0x5678, "guest", "probe", describe, NULL };
	struct gpu_replay_host replay_host = { .log = log_line, .initialize_flags = same_flags, .interface_hash = 0x1234abcd,
		.front_end_hash = 0x5678, .hold = noted_hold };
	static char text[4096];
	struct gpu_replay_result result;
	struct gpu_backend gpu = mock, player;
	struct gpu_capabilities capabilities;
	struct gpu_capture_header header;
	unsigned char *file_bytes;
	long file_size;
	char error[256];

	if (!test_mkdtemp(folder, sizeof(folder), "gpu-replay-probe"))
		return 2;
	snprintf(path, sizeof(path), "%s/frames-00001.capture", folder);
	snprintf(damaged, sizeof(damaged), "%s/damaged.capture", folder);
	mock.set_upscaler = noted_set_upscaler;
	mock.soft_depth_warm = noted_soft_depth_warm;
	mock.ssao_warm = noted_ssao_warm;
	mock.soft_depth_prepare = noted_soft_depth_prepare;
	mock.soft_depth_finish = noted_soft_depth_finish;
	mock.ssao_apply = noted_ssao_apply;
	gpu = mock;

	child = fork();
	if (!child)
		_exit(times_wrap_presents_alone(folder));
	waitpid(child, &child_status, 0);
	EXPECT(WIFEXITED(child_status) && !WEXITSTATUS(child_status), "timing a live run's frames wraps the two presents alone, and "
		"writes a row for each frame of the window");
	if (child_status)
		printf("  the timing check's status: %d\n", WIFEXITED(child_status) ? WEXITSTATUS(child_status) : -1);

	/* capture frames 1 and 2 of four */
	reset_mock(100, 0);
	gpu_capture_install(&gpu, &capture_host);
	gpu.initialize(0, &capabilities);
	frames_draw(&gpu, 4);
	drawing_calls(notes, expected, sizeof(expected));
	EXPECT(strstr(log_text, "wrote") && !strstr(log_text, "FAILED"), "the window's file is written");
	EXPECT(gpu_replay_header(path, &header, text, sizeof(text), error, sizeof(error)) == 0 && header.first_frame == 1 &&
		header.frame_count == 2 && header.interface_hash == 0x1234abcd && !strcmp(header.label, "probe"),
		"the file's header says what it holds");
	EXPECT(strstr(text, "validation=1\n") && strstr(text, "records=end,texture_create,") && strstr(text, ",benchmark_realtime\n") &&
		strstr(text, "incomplete=unsupported-call,"), "the header's text has the host's lines and the record kinds' names");

	/* replay it into a backend whose handles and stream offsets are others */
	reset_mock(5000, 4096);
	player = mock;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && result.frames == 2 && result.draws == 6, "the file replays");
	/* a table without one of the operations (a host's that left the side operations out) is refused before any call */
	player.set_crt = NULL;
	call_count = 0;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == -1 && strstr(result.error, "no set_crt") && call_count == 0,
		"a backend table with a missing operation is refused");
	reset_mock(5000, 4096);
	player = mock;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && result.frames == 2 && result.draws == 6, "and replays whole");
	EXPECT(result.end.frames == 2 && result.end.draws == 6 && result.end.stream && result.end.records[0] && result.end.records[1],
		"the end record counts what the window held");
	{
		unsigned reason, incomplete = 0;

		for (reason = 0; reason < GPU_CAPTURE_INCOMPLETE_REASONS; reason++)
			incomplete += result.end.incomplete[reason];
		EXPECT(!incomplete && !result.unmapped && !result.draw_results_differ && !result.answers_differ,
			"a whole window: nothing left out, every handle mapped, every draw answered as recorded");
	}
	drawing_calls(notes, replayed, sizeof(replayed));
	{
		/* the replay's notes begin at its first call, the capture's at frame 1: compare the replay's calls
		from its start, resources left out, with the capture's frames 1 and 2 */
		char all[1 << 15];
		const char *line = notes;

		all[0] = 0;
		while (*line)
		{
			const char *end = strchr(line, '\n');
			size_t length = (size_t)(end - line) + 1;

			if (strncmp(line, "texture_create", 14) && strncmp(line, "texture_upload", 14) && strncmp(line, "buffer_", 7) &&
				strncmp(line, "shader_create", 13) && strncmp(line, "mipmaps", 7))
				strncat(all, line, length);
			line = end + 1;
		}
		EXPECT(!strcmp(all, expected), "the replayed calls are the captured frames' calls, with the same data");
		if (strcmp(all, expected))
			printf("--- captured\n%s--- replayed\n%s", expected, all);
	}
	/* what the file holds of the resources: the two targets, the one texture a draw used (not the unused
	one), both shaders, and of the segment only the page a draw read */
	{
		int creates = 0, uploads = 0, writes = 0, shaders = 0;
		const char *line;

		for (line = notes; (line = strstr(line, "texture_create")) != NULL; line++) creates++;
		for (line = notes; (line = strstr(line, "texture_upload")) != NULL; line++) uploads++;
		for (line = notes; (line = strstr(line, "buffer_write")) != NULL; line++) writes++;
		for (line = notes; (line = strstr(line, "shader_create")) != NULL; line++) shaders++;
		EXPECT(creates == 3 && uploads == 1 && shaders == 2 && writes == 1, "the file holds only what its frames use");
		EXPECT(strstr(notes, "mipmaps 00000000") != NULL, "mipmaps generated before the window are generated in the replay");
		{
			char wanted[64];

			snprintf(wanted, sizeof(wanted), "buffer_write %08x %08x", (unsigned)MEMORY_WATCH_PAGE_SIZE,
				hash_bytes((const char *)game_memory + MEMORY_WATCH_PAGE_SIZE, MEMORY_WATCH_PAGE_SIZE));
			EXPECT(strstr(notes, wanted) != NULL, "the mirrored page is the game's memory, read where it lies");
		}
	}

	/* ASTC changes the front end's uploads, so captures require the same capability. */
	mock_astc = 1;
	reset_mock(1, 0);
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == -1 && strstr(result.error, "ASTC"),
		"a capture from a backend with another ASTC capability is refused");
	mock_astc = 0;

	/* stale and foreign captures */
	replay_host.interface_hash = 0x999;
	reset_mock(1, 0);
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == -1 && strstr(result.error, "stale") && call_count == 0,
		"a capture made against another gpu.h is refused before any call");
	replay_host.force = 1;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && result.frames == 2, "unless the replay is forced");
	replay_host.force = 0;
	replay_host.interface_hash = 0x1234abcd;
	replay_host.front_end_hash = 0x1;
	log_text[0] = 0;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && result.stale_front_end && strstr(log_text, "front end has changed"),
		"a capture from another front end plays, with a warning");
	replay_host.front_end_hash = 0x5678;

	/* damage: every prefix of the file, and bytes flipped all through it, must be refused or played without a
	fault, through the validator in REJECT mode (the address sanitizer watches) */
	{
		gzFile whole = gzopen(path, "rb");
		static unsigned char raw[1 << 20];
		struct gpu_validation_host validation_host = { log_line, NULL, GPU_VALIDATION_REJECT, NULL };
		int raw_size = gzread(whole, raw, sizeof(raw)), trial;
		uint64_t state = 88172645463325252ull;

		gzclose(whole);
		EXPECT(raw_size > (int)sizeof(struct gpu_capture_header) && raw_size < (int)sizeof(raw), "the file's bytes");
		file_bytes = raw;
		file_size = raw_size;
		for (trial = 0; trial < 600; trial++)
		{
			static unsigned char copy[1 << 20];
			long size = file_size;
			gzFile out;
			int flips, flip;

			memcpy(copy, file_bytes, (size_t)file_size);
			if (trial < 200)
				size = (long)(sizeof(struct gpu_capture_header) / 2 + (unsigned long)trial * (unsigned long)file_size / 200);
			else
			{
				flips = 1 + trial % 7;
				for (flip = 0; flip < flips; flip++)
				{
					state = state * 6364136223846793005ull + 1442695040888963407ull;
					/* (past the header's hashes and sizes, which have their own tests) */
					copy[sizeof(struct gpu_capture_header) + (state >> 33) % ((unsigned long)file_size - sizeof(struct gpu_capture_header))] ^=
						(unsigned char)(1u << ((state >> 20) & 7));
				}
			}
			if (size > file_size)
				size = file_size;
			out = gzopen(damaged, "wb1");
			gzwrite(out, copy, (unsigned)size);
			gzclose(out);
			reset_mock(1, 0);
			player = mock;
			gpu_validation_install(&player, &validation_host);
			gpu_replay_run(damaged, &player, &replay_host, &result);
		}
		EXPECT(1, "600 damaged files were read");
	}

	/* the fuzzer: every mutation it makes is refused, by the reader or by the validator */
	{
		struct gpu_validation_host validation_host = { log_line, NULL, GPU_VALIDATION_REJECT, NULL };
		int seed;

		replay_host.mutate = fuzz_mutate;
		replay_host.mutated = fuzz_mutated;
		replay_host.context = &fuzz;
		for (seed = 1; seed <= 400; seed++)
		{
			memset(&fuzz, 0, sizeof(fuzz));
			fuzz.state = (uint64_t)seed * 2654435761u;
			fuzz.every = 3;
			reset_mock(1, 0);
			player = mock;
			gpu_validation_install(&player, &validation_host);
			EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0, "a mutated capture plays to its end");
		}
		EXPECT(mutated_records > 1000 && holes == 0, "every mutation is refused");
		printf("fuzz: %lu mutated records, %lu refused by the reader, %lu not refused\n", mutated_records, reader_refusals, holes);
		/* and without mutations the validator has nothing to say about the capture */
		replay_host.mutate = NULL;
		replay_host.mutated = NULL;
		reset_mock(1, 0);
		player = mock;
		gpu_validation_install(&player, &validation_host);
		EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && gpu_validation_failures() == 0 &&
			gpu_validation_rejected() == 0, "the unmutated capture has no failures");
	}
	/* Keep ASTC's full blocks in captures, including the 2x2 and 1x1 mips. */
	mock_astc = 1;
	reset_mock(100, 0);
	gpu.initialize(0, &capabilities);
	frames_draw(&gpu, 4);
	snprintf(path, sizeof(path), "%s/frames-00005.capture", folder);
	reset_mock(5000, 4096);
	player = mock;
	EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0, "ASTC uploads replay");
	{
		unsigned char block[16];
		char wanted[64];
		unsigned index;

		for (index = 0; index < sizeof(block); index++)
			block[index] = (unsigned char)(index * 7);
		snprintf(wanted, sizeof(wanted), "texture_upload 00000005 %08x", hash_bytes(block, sizeof(block)));
		EXPECT(strstr(notes, wanted) != NULL, "the 1x1 ASTC capture keeps all 16 bytes");
	}
	unlink(path);
	mock_astc = 0;

	/* state from before the window, the window's own changes, and passes */
	{
		static char live[1 << 15], live_kept[1 << 15], first_pass[1 << 15], second_pass[1 << 15], between[1 << 15];
		char wanted[64];
		const char *restore, *line;
		int creates = 0;

		reset_mock(100, 0);
		gpu.initialize(0, &capabilities);
		log_text[0] = 0;
		frames_change(&gpu, 0);
		/* frames 8 to 12: the window is the second, third and fourth */
		frames_notes(notes, 2, 3, live, sizeof(live));
		snprintf(path, sizeof(path), "%s/frames-00009.capture", folder);
		EXPECT(strstr(log_text, "wrote") && !strstr(log_text, "INCOMPLETE"), "the window with state and changes is whole");
		reset_mock(5000, 4096);
		player = mock;
		replay_host.passes = 2;
		EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0 && result.frames == 6 && !result.unmapped &&
			!result.draw_results_differ && !result.answers_differ, "the window replays twice over");
		frames_notes(notes, 1, 3, first_pass, sizeof(first_pass));
		frames_notes(notes, 4, 3, second_pass, sizeof(second_pass));
		EXPECT(!strcmp(first_pass, live), "a replayed pass makes the window's calls, its own creates and uploads where they were");
		/* bug class: a pass that makes again what the pass before it made and left, so each pass leaves more behind.
		The shader and the buffer the window made are used again (no call destroys one); its texture is destroyed
		between the passes and made once a pass. */
		EXPECT(strstr(live, "shader_create") && strstr(live, "buffer_create"), "the window makes a shader and a buffer of its own");
		/* bug class: a resource made in the window given contents in the preload, before it exists (a write of part
		of a page to the window's buffer): the replay would count an unmapped handle above */
		without_lines(live, "shader_create", "buffer_create", live_kept, sizeof(live_kept));
		EXPECT(!strcmp(second_pass, live_kept), "the pass after it makes the same calls, without the window's shader and buffer again");
		if (strcmp(first_pass, live) || strcmp(second_pass, live_kept))
			printf("--- live\n%s--- first pass\n%s--- second pass\n%s", live, first_pass, second_pass);
		/* the preload, before the first frame: the state set before the window */
		restore = strstr(notes, "frame_start");
		snprintf(between, sizeof(between), "%.*s", restore ? (int)(restore - notes) : 0, notes);
		EXPECT(strstr(between, "set_upscaler 00000001") && strstr(between, "frame_context") && strstr(between, "set_content 000000a0 00000078") &&
			strstr(between, "anti_alias_prepare 00000001") && strstr(between, "soft_depth_warm") && strstr(between, "ssao_warm"),
			"the state set before the window is in its preload");
		/* between the passes: what the window changed is put back */
		between[0] = 0;
		restore = strstr(notes, live);
		line = restore ? strstr(restore + strlen(live), live_kept) : NULL;
		if (line)
			snprintf(between, sizeof(between), "%.*s", (int)(line - restore - strlen(live)), restore + strlen(live));
		for (line = between; (line = strstr(line, "texture_create")) != NULL; line++) creates++;
		{
			static unsigned char texels[32 * 32 * 4];
			int index;

			for (index = 0; index < (int)sizeof(texels); index++)
				texels[index] = (unsigned char)(index * 3);
			snprintf(wanted, sizeof(wanted), "texture_upload 00000000 %08x", hash_bytes(texels, sizeof(texels)));
		}
		EXPECT(creates == 1 && strstr(between, wanted) && strstr(between, "buffer_write") && strstr(between, "set_upscaler 00000001"),
			"before the second pass the destroyed texture is made again, the written ones get their first contents and the "
			"state is set again");
		EXPECT(strstr(between, "texture_destroy") && strstr(between, "anti_alias_prepare 00000001") && strstr(between, "soft_depth_warm") &&
			strstr(between, "frame_context"), "and the texture the window made is destroyed, and every record marked as state "
			"that holds is played again");
		replay_host.passes = 0;
		unlink(path);

		/* a window with calls the file cannot hold says so */
		reset_mock(100, 0);
		gpu.initialize(0, &capabilities);
		log_text[0] = 0;
		frames_change(&gpu, 1);
		snprintf(path, sizeof(path), "%s/frames-00014.capture", folder);
		reset_mock(5000, 4096);
		player = mock;
		EXPECT(gpu_replay_run(path, &player, &replay_host, &result) == 0, "an incomplete window still replays");
		EXPECT(strstr(log_text, "INCOMPLETE") && result.end.incomplete[GPU_CAPTURE_INCOMPLETE_UNSUPPORTED] == 1 &&
			result.end.incomplete[GPU_CAPTURE_INCOMPLETE_CONTENT_CHANGED] == 1 && result.end.incomplete_operation,
			"a call with no record and a content size that changed are counted in the end record");
		unlink(path);
	}
	snprintf(path, sizeof(path), "%s/frames-00001.capture", folder);
	unlink(path);
	unlink(damaged);
	rmdir(folder);
	if (failures)
	{
		printf("gpu replay probe: %d checks failed\n", failures);
		return 1;
	}
	printf("gpu replay probe: all checks passed\n");
	return 0;
}
