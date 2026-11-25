/*
GPU_REPLAY.C

The replaying half of gpu_capture.h: reads a capture file and makes its
calls into a backend, with no game. The file's handles are the capturing
run's; each is mapped to the handle this run's backend gives for the same
object, and a draw's streamed ranges to where this run's gpu_stream put the
same bytes. A handle or range the file never made maps to none and is
counted (gpu_replay_result's unmapped): a whole file has none.

The file is read into memory before a call is made, so reading and
decompressing it are outside every frame a host times. The preload section
is played once. The frames section can be played several times (the host's
passes): before each pass after the first, what the window destroyed or
wrote of the preload's resources is put back from the preload's records.

Nothing in a file is trusted: every record's size is checked against what
its operation holds before a byte of it is used, a handle the file never
created maps to none, and a record that does not hold together stops the
replay (or, for the fuzzer, is skipped and counted). What the calls
themselves ask of the backend is the validator's to judge (gpu_validate.c).
*/

#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#include "gpu_capture.h"

#if HALO_RENDER_CAPTURE

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <zlib.h>


struct handle_map
{
	uint32_t *actual;
	uint32_t count;
};

struct replay
{
	const struct gpu_backend *backend;
	const struct gpu_replay_host *host;
	struct gpu_replay_result *result;
	struct handle_map textures, buffers, shaders;
	/* The validator reads vertex and index data where the caller keeps it,
	until the draw that uses it (gpu_validate.c): the game's memory, in the
	game. Here it is the replay's: each mirror segment's bytes, by the
	file's handle, and the frame's streamed ranges, kept until its present */
	uint8_t **segments;
	uint32_t *segment_sizes, segment_count;
	void **streamed;
	uint32_t streamed_count, streamed_capacity;
	/* each mapped texture's size, by the file's handle */
	uint32_t (*sizes)[2];
	uint32_t size_count;
	struct { uint32_t buffer, offset, size, actual_buffer, actual_offset; } ranges[GPU_CAPTURE_STREAM_RANGES];
	unsigned long range_next;
	struct gpu_constant_store constants;
	struct gpu_uniforms uniforms;
	uint32_t uniforms_serial;
	uint32_t frame;
	/* the frames section is being played, and how many times it has been */
	int in_frames;
	uint32_t pass;
	/* by the file's handle: nonzero for a texture or buffer the frames section wrote to (CHANGED) and for one a pass's
	start made again (REMADE), which get the preload's contents back before the next pass */
	struct handle_map texture_changed, buffer_changed;
	/* by the file's handle: nonzero for a texture the frames section made and has not destroyed */
	struct handle_map window_textures;
	struct gpu_replay_frame timed;
	uint64_t cpu_began;
	uint32_t draws_before;
};

enum { CHANGED = 1, REMADE = 2 };


static uint64_t thread_cpu_nanoseconds(void)
{
	struct timespec now;

	clock_gettime(CLOCK_THREAD_CPUTIME_ID, &now);
	return (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
}

static void replay_log(const struct gpu_replay_host *host, const char *format, ...) __attribute__((format(printf, 2, 3)));

static void replay_log(const struct gpu_replay_host *host, const char *format, ...)
{
	char line[512];
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(line, sizeof(line), format, arguments);
	va_end(arguments);
	if (host && host->log)
		host->log(line);
	else
		fprintf(stderr, "%s\n", line);
}

static int map_set(struct handle_map *map, uint32_t handle, uint32_t actual)
{
	if (!handle || handle >= GPU_CAPTURE_HANDLE_LIMIT)
		return 0;
	if (handle >= map->count)
	{
		uint32_t count = map->count ? map->count : 256, *grown;

		while (count <= handle)
			count *= 2;
		grown = realloc(map->actual, count * sizeof(*grown));
		if (!grown)
			return 0;
		memset(grown + map->count, 0, (count - map->count) * sizeof(*grown));
		map->actual = grown;
		map->count = count;
	}
	map->actual[handle] = actual;
	return 1;
}

/* this run's handle for the file's, 0 for one the file never created */
static uint32_t map_get(const struct handle_map *map, uint32_t handle)
{
	return handle && handle < map->count ? map->actual[handle] : 0;
}

/* this run's handle for the file's as a call uses it: one the file never made is counted */
static uint32_t mapped(struct replay *replay, const struct handle_map *map, uint32_t handle)
{
	uint32_t actual = map_get(map, handle);

	if (handle && !actual)
		replay->result->unmapped++;
	return actual;
}

/* the frames section wrote to a resource of the file's */
static void changed(struct replay *replay, struct handle_map *map, uint32_t handle)
{
	if (replay->in_frames)
		map_set(map, handle, map_get(map, handle) | CHANGED);
}

static void size_set(struct replay *replay, uint32_t handle, uint32_t width, uint32_t height)
{
	if (!handle || handle >= GPU_CAPTURE_HANDLE_LIMIT)
		return;
	if (handle >= replay->size_count)
	{
		uint32_t count = replay->size_count ? replay->size_count : 256;
		void *grown;

		while (count <= handle)
			count *= 2;
		grown = realloc(replay->sizes, count * sizeof(*replay->sizes));
		if (!grown)
			return;
		replay->sizes = grown;
		memset(replay->sizes + replay->size_count, 0, (count - replay->size_count) * sizeof(*replay->sizes));
		replay->size_count = count;
	}
	replay->sizes[handle][0] = width;
	replay->sizes[handle][1] = height;
}

static uint8_t *segment_make(struct replay *replay, uint32_t handle, uint32_t size)
{
	if (!handle || handle >= GPU_CAPTURE_HANDLE_LIMIT)
		return NULL;
	if (handle >= replay->segment_count)
	{
		uint32_t count = replay->segment_count ? replay->segment_count : 256;
		uint8_t **segments;
		uint32_t *sizes;

		while (count <= handle)
			count *= 2;
		segments = realloc(replay->segments, count * sizeof(*segments));
		if (!segments)
			return NULL;
		replay->segments = segments;
		memset(segments + replay->segment_count, 0, (count - replay->segment_count) * sizeof(*segments));
		sizes = realloc(replay->segment_sizes, count * sizeof(*sizes));
		if (!sizes)
			return NULL;
		replay->segment_sizes = sizes;
		memset(sizes + replay->segment_count, 0, (count - replay->segment_count) * sizeof(*sizes));
		replay->segment_count = count;
	}
	free(replay->segments[handle]);
	replay->segments[handle] = calloc(size ? size : 1, 1);
	replay->segment_sizes[handle] = replay->segments[handle] ? size : 0;
	return replay->segments[handle];
}

static void *streamed_keep(struct replay *replay, const void *bytes, uint32_t size)
{
	void *copy;

	if (replay->streamed_count == replay->streamed_capacity)
	{
		uint32_t capacity = replay->streamed_capacity ? replay->streamed_capacity * 2 : 1024;
		void **grown = realloc(replay->streamed, capacity * sizeof(*grown));

		if (!grown)
			return NULL;
		replay->streamed = grown;
		replay->streamed_capacity = capacity;
	}
	copy = malloc(size);
	if (copy)
	{
		memcpy(copy, bytes, size);
		replay->streamed[replay->streamed_count++] = copy;
	}
	return copy;
}

static void streamed_release(struct replay *replay)
{
	while (replay->streamed_count)
		free(replay->streamed[--replay->streamed_count]);
}

/* a buffer and offset of the file's as this run's: a mirror segment's
handle, or the streamed range that starts there */
static void map_range(struct replay *replay, uint32_t *buffer, uint32_t *offset)
{
	uint32_t actual = map_get(&replay->buffers, *buffer);
	unsigned long back;

	if (!*buffer)
		return;
	if (actual)
	{
		*buffer = actual;
		return;
	}
	for (back = 1; back <= GPU_CAPTURE_STREAM_RANGES && back <= replay->range_next; back++)
	{
		unsigned long slot = (replay->range_next - back) % GPU_CAPTURE_STREAM_RANGES;

		if (replay->ranges[slot].buffer == *buffer && *offset >= replay->ranges[slot].offset &&
			*offset - replay->ranges[slot].offset < (replay->ranges[slot].size ? replay->ranges[slot].size : 1))
		{
			*offset = replay->ranges[slot].actual_offset + (*offset - replay->ranges[slot].offset);
			*buffer = replay->ranges[slot].actual_buffer;
			return;
		}
	}
	replay->result->unmapped++;
	*buffer = 0;
}

/* a frame's present: the host's look at its pictures, the present, and the frame's times for the host */
static void frame_presented(struct replay *replay, uint64_t cpu_ended, uint64_t present_called)
{
	replay->timed.frame = replay->frame;
	replay->timed.draws = replay->result->draws - replay->draws_before;
	replay->timed.present_called = present_called;
	replay->timed.ended = gpu_capture_uptime_nanoseconds();
	replay->timed.cpu_nanoseconds = cpu_ended - replay->cpu_began;
	if (replay->host->frame_end)
		replay->host->frame_end(replay->host->context, replay->pass, &replay->timed);
	streamed_release(replay);
	replay->frame++;
	replay->result->frames++;
	/* (a file without frame records: the next frame starts here) */
	replay->timed.began = gpu_capture_uptime_nanoseconds();
	replay->cpu_began = thread_cpu_nanoseconds();
	replay->draws_before = replay->result->draws;
}

/* gpu_capture.h's simple records: how many words each holds, from its replayed arguments */
#define T(index) 0
#define W(index) 0
#define REPLAY_STRIP(...) __VA_ARGS__
#define SIMPLE_COUNT(name, parameters, arguments, textures, kind, replayed) \
	{ sizeof((uint32_t[]){ 0, REPLAY_STRIP replayed }) / sizeof(uint32_t) - 1, kind },
static const struct { uint8_t count, kind; } simple_records[] = { GPU_CAPTURE_SIMPLE_RECORDS(SIMPLE_COUNT) };
#undef SIMPLE_COUNT
/* by record number: what stream_restore does with a hand-written record, and the payload word that holds its handle */
#define HAND_RESTORE(number, name, restore, word) [GPU_CAPTURE_##number] = { GPU_CAPTURE_RESTORE_##restore, word },
static const struct { uint8_t restore, word; } hand_records[GPU_CAPTURE_SIMPLE_FIRST] = { GPU_CAPTURE_HAND_RECORDS(HAND_RESTORE) };
#undef HAND_RESTORE
#undef T
#undef W

static void present_frame(struct replay *replay, const uint32_t *file_handles, uint32_t count)
{
	gpu_texture pictures[2];
	uint32_t sizes[2][2], index;

	for (index = 0; index < count && index < 2; index++)
	{
		pictures[index] = map_get(&replay->textures, file_handles[index]);
		sizes[index][0] = file_handles[index] < replay->size_count ? replay->sizes[file_handles[index]][0] : 0;
		sizes[index][1] = file_handles[index] < replay->size_count ? replay->sizes[file_handles[index]][1] : 0;
	}
	if (replay->host->frame)
		replay->host->frame(replay->host->context, replay->frame, pictures, (const uint32_t (*)[2])sizes, count < 2 ? count : 2);
}

/* plays one record; 0 if it does not hold together */
static int play(struct replay *replay, uint32_t operation, uint32_t *words, uint32_t size)
{
	const struct gpu_backend *backend = replay->backend;
	const uint8_t *bytes = (const uint8_t *)words;

#define NEED(count) do { if (size < (count)) return 0; } while (0)
	switch (operation)
	{
	case GPU_CAPTURE_TEXTURE_CREATE:
	{
		struct gpu_texture_description description;

		NEED(4 + sizeof(description));
		memcpy(&description, bytes + 4, sizeof(description));
		if (!map_set(&replay->textures, words[0], backend->texture_create(&description)))
			return 0;
		if (replay->in_frames)
			map_set(&replay->window_textures, words[0], 1);
		size_set(replay, words[0], description.width, description.height);
		return 1;
	}
	case GPU_CAPTURE_TEXTURE_UPLOAD:
		NEED(16);
		if (words[3] > size - 16)
			return 0;
		changed(replay, &replay->texture_changed, words[0]);
		backend->texture_upload(mapped(replay, &replay->textures, words[0]), words[1], words[2], bytes + 16, words[3]);
		return 1;
	case GPU_CAPTURE_TEXTURE_COPY_LEVEL:
		NEED(12);
		changed(replay, &replay->texture_changed, words[1]);
		backend->texture_copy_level(mapped(replay, &replay->textures, words[0]), mapped(replay, &replay->textures, words[1]),
			words[2]);
		return 1;
	case GPU_CAPTURE_TEXTURE_COPY_RECTS:
	{
		struct gpu_texture_copy copies[256];
		uint32_t index;

		NEED(8);
		if (words[1] > 256 || size - 8 < words[1] * sizeof(copies[0]))
			return 0;
		memcpy(copies, bytes + 8, words[1] * sizeof(copies[0]));
		for (index = 0; index < words[1]; index++)
		{
			changed(replay, &replay->texture_changed, copies[index].destination);
			copies[index].destination = mapped(replay, &replay->textures, copies[index].destination);
		}
		backend->texture_copy_rects(mapped(replay, &replay->textures, words[0]), copies, words[1]);
		return 1;
	}
	case GPU_CAPTURE_TEXTURE_MIPMAPS:
		NEED(8);
		changed(replay, &replay->texture_changed, words[0]);
		backend->texture_generate_mipmaps(mapped(replay, &replay->textures, words[0]), words[1]);
		return 1;
	case GPU_CAPTURE_TEXTURE_DESTROY:
		NEED(4);
		backend->texture_destroy(map_get(&replay->textures, words[0]));
		map_set(&replay->textures, words[0], 0);
		map_set(&replay->window_textures, words[0], 0);
		return 1;
	case GPU_CAPTURE_BUFFER_CREATE:
		NEED(8);
		/* (a mirror segment is 4 MB; nothing of the game's is near this) */
		/* a pass after the first: the buffer the window made is still there */
		if (replay->in_frames && replay->pass && map_get(&replay->buffers, words[0]))
			return 1;
		if (!words[1] || words[1] > (1u << 28) || !segment_make(replay, words[0], words[1]))
			return 0;
		return map_set(&replay->buffers, words[0], backend->buffer_create(words[1]));
	case GPU_CAPTURE_BUFFER_WRITE:
		NEED(16);
		if (words[2] > size - 16)
			return 0;
		changed(replay, &replay->buffer_changed, words[0]);
		/* into the replay's copy of the segment first, when the write fits
		it; one that does not is the validator's to refuse */
		if (words[0] < replay->segment_count && replay->segments[words[0]] && words[1] <= replay->segment_sizes[words[0]] &&
			words[2] <= replay->segment_sizes[words[0]] - words[1])
		{
			memcpy(replay->segments[words[0]] + words[1], bytes + 16, words[2]);
			backend->buffer_write(mapped(replay, &replay->buffers, words[0]), words[1], words[2],
				replay->segments[words[0]] + words[1], words[3]);
		}
		else
		{
			backend->buffer_write(mapped(replay, &replay->buffers, words[0]), words[1], words[2], bytes + 16, words[3]);
		}
		return 1;
	case GPU_CAPTURE_STREAM_RESERVE:
		NEED(8);
		backend->stream_reserve(words[0], words[1]);
		return 1;
	case GPU_CAPTURE_STREAM:
	{
		unsigned long slot = replay->range_next % GPU_CAPTURE_STREAM_RANGES;
		gpu_buffer buffer = 0;
		void *kept;

		NEED(16);
		if (!words[1] || words[1] > size - 16 || !(kept = streamed_keep(replay, bytes + 16, words[1])))
			return 0;
		replay->ranges[slot].actual_offset = backend->stream(words[0], kept, words[1], &buffer);
		replay->ranges[slot].actual_buffer = buffer;
		replay->ranges[slot].size = words[1];
		replay->ranges[slot].buffer = words[2];
		replay->ranges[slot].offset = words[3];
		replay->range_next++;
		return 1;
	}
	case GPU_CAPTURE_SHADER_CREATE:
	{
		char *text;
		int mapped;

		NEED(12);
		if (words[2] > size - 12 || memchr(bytes + 12, 0, words[2]))
			return 0;
		/* a pass after the first: the shader the window made is still there, with the pipelines compiled from it */
		if (replay->in_frames && replay->pass && map_get(&replay->shaders, words[0]))
			return 1;
		text = malloc((size_t)words[2] + 1);
		if (!text)
			return 0;
		memcpy(text, bytes + 12, words[2]);
		text[words[2]] = 0;
		mapped = map_set(&replay->shaders, words[0], backend->shader_create(words[1], text));
		free(text);
		return mapped;
	}
	case GPU_CAPTURE_CONSTANTS:
	{
		uint32_t index;

		NEED(4);
		if (words[0] > GPU_CONSTANT_COUNT || size - 4 < words[0] * 20)
			return 0;
		for (index = 0; index < words[0]; index++)
			if (words[1 + index * 5] >= GPU_CONSTANT_COUNT)
				return 0;
		/* as the front end stores them (d3d8_device.c's constants_store) */
		for (index = 0; index < words[0]; index++)
		{
			uint32_t reg = words[1 + index * 5];

			memcpy(replay->constants.c[reg], &words[2 + index * 5], 16);
			replay->constants.serial++;
			replay->constants.serials[reg] = replay->constants.serial;
			replay->constants.log[replay->constants.serial % GPU_CONSTANT_LOG_SIZE] = (uint8_t)reg;
		}
		return 1;
	}
	case GPU_CAPTURE_UNIFORMS:
		NEED(sizeof(replay->uniforms));
		memcpy(&replay->uniforms, bytes, sizeof(replay->uniforms));
		replay->uniforms.serial = ++replay->uniforms_serial;
		return 1;
	case GPU_CAPTURE_CLEAR:
	{
		struct gpu_clear clear;

		NEED(4 + sizeof(clear));
		if (words[0] >= GPU_CAPTURE_CLEAR_RECTS || size - 4 - sizeof(clear) < words[0] * sizeof(struct gpu_rect))
			return 0;
		memcpy(&clear, bytes + 4, sizeof(clear));
		clear.color_target = mapped(replay, &replay->textures, clear.color_target);
		clear.depth_target = mapped(replay, &replay->textures, clear.depth_target);
		backend->clear(&clear, (const struct gpu_rect *)(const void *)(bytes + 4 + sizeof(clear)), words[0]);
		return 1;
	}
	case GPU_CAPTURE_DRAW:
	{
		static struct gpu_draw draw;
		int index;

		NEED(4 + sizeof(draw));
		memcpy(&draw, bytes + 4, sizeof(draw));
		draw.color_target = mapped(replay, &replay->textures, draw.color_target);
		draw.depth_target = mapped(replay, &replay->textures, draw.depth_target);
		draw.vertex_shader = mapped(replay, &replay->shaders, draw.vertex_shader);
		draw.pixel_shader = mapped(replay, &replay->shaders, draw.pixel_shader);
		for (index = 0; index < GPU_STAGE_COUNT; index++)
			if (draw.stages[index].type)
				draw.stages[index].texture = mapped(replay, &replay->textures, draw.stages[index].texture);
			else
				draw.stages[index].texture = map_get(&replay->textures, draw.stages[index].texture);
		for (index = 0; index < 16; index++)
			map_range(replay, &draw.streams[index].buffer, &draw.streams[index].offset);
		map_range(replay, &draw.index_buffer, &draw.index_offset);
		replay->result->draws++;
		{
			uint32_t drawn = backend->draw(&draw, &replay->constants, &replay->uniforms);

			if (!drawn)
				replay->result->draws_skipped++;
			/* (the recording run's answer; a mutated record's is the fuzzer's) */
			if (!drawn != !words[0] && !replay->host->mutate)
				replay->result->draw_results_differ++;
		}
		return 1;
	}
	case GPU_CAPTURE_VISIBILITY_BEGIN:
		backend->visibility_begin();
		return 1;
	case GPU_CAPTURE_VISIBILITY_END:
		NEED(4);
		backend->visibility_end(words[0]);
		return 1;
	case GPU_CAPTURE_VISIBILITY_RESULT:
	{
		uint32_t samples = 0;

		NEED(4);
		/* (the backends index their slots with it) */
		if (words[0] >= GPU_VISIBILITY_SLOTS)
			return 0;
		backend->visibility_result(words[0], &samples);
		return 1;
	}
	case GPU_CAPTURE_FLUSH:
		backend->flush();
		return 1;
	case GPU_CAPTURE_PRESENT:
	{
		uint64_t cpu_ended = thread_cpu_nanoseconds(), present_called;

		NEED(4);
		present_frame(replay, &words[0], 1);
		present_called = gpu_capture_uptime_nanoseconds();
		backend->present(mapped(replay, &replay->textures, words[0]));
		frame_presented(replay, cpu_ended, present_called);
		return 1;
	}
	case GPU_CAPTURE_PRESENT_STEREO:
	{
		static struct gpu_stereo_present present;
		uint64_t cpu_ended = thread_cpu_nanoseconds(), present_called;
		uint32_t pictures[2];
		int index;

		NEED(sizeof(present));
		memcpy(&present, bytes, sizeof(present));
		pictures[0] = present.zoom ? present.zoom : present.eye_color[0];
		pictures[1] = present.zoom ? present.zoom : present.eye_color[1];
		present_frame(replay, pictures, present.zoom ? 1 : 2);
		for (index = 0; index < 2; index++)
		{
			present.eye_color[index] = mapped(replay, &replay->textures, present.eye_color[index]);
			present.eye_depth[index] = map_get(&replay->textures, present.eye_depth[index]);
		}
		present.hud = map_get(&replay->textures, present.hud);
		present.zoom = map_get(&replay->textures, present.zoom);
		present.reticle_layer = map_get(&replay->textures, present.reticle_layer);
		present.ui = map_get(&replay->textures, present.ui);
		for (index = 0; index < HALO_HUD_GROUP_COUNT; index++)
			present.hud_group[index] = map_get(&replay->textures, present.hud_group[index]);
		present_called = gpu_capture_uptime_nanoseconds();
		backend->present_stereo(&present);
		frame_presented(replay, cpu_ended, present_called);
		return 1;
	}
	case GPU_CAPTURE_FRAMES_BEGIN:
		return 1;
	case GPU_CAPTURE_FRAME:
		NEED(12);
		replay->frame = words[0];
		if (replay->host->frame_begin)
			replay->host->frame_begin(replay->host->context, replay->pass, words[0]);
		replay->timed.began = gpu_capture_uptime_nanoseconds();
		replay->cpu_began = thread_cpu_nanoseconds();
		replay->draws_before = replay->result->draws;
		return 1;
	case GPU_CAPTURE_ANTI_ALIAS_PREPARE:
	{
		uint32_t text = 0, answer;
		char *shader = NULL;

		NEED(20);
		text = (words[2] + 3) & ~3u;
		if (words[2] > size - 20 || text > size - 20 || words[3] > size - 20 - text || words[4] > size - 20 - text - words[3] ||
			(words[3] && words[3] != GPU_CAPTURE_AREA_BYTES) || (words[4] && words[4] != GPU_CAPTURE_SEARCH_BYTES) || memchr(bytes + 20, 0, words[2]))
			return 0;
		if (words[2])
		{
			shader = malloc((size_t)words[2] + 1);
			if (!shader)
				return 0;
			memcpy(shader, bytes + 20, words[2]);
			shader[words[2]] = 0;
		}
		answer = backend->anti_alias_prepare(words[0], shader, words[3] ? bytes + 20 + text : NULL,
			words[4] ? bytes + 20 + text + words[3] : NULL);
		free(shader);
		if (!answer != !words[1] && !replay->host->mutate)
			replay->result->answers_differ++;
		return 1;
	}
	case GPU_CAPTURE_UPSCALE:
	{
		struct gpu_rect area;

		NEED(16 + (words[3] ? sizeof(area) : 0));
		if (words[3])
			memcpy(&area, bytes + 16, sizeof(area));
		backend->upscale(mapped(replay, &replay->textures, words[0]), mapped(replay, &replay->textures, words[1]),
			words[3] ? &area : NULL, words[2]);
		return 1;
	}
	case GPU_CAPTURE_ANTI_ALIAS:
	{
		struct gpu_rect rect;

		NEED(12 + (words[2] ? sizeof(rect) : 0));
		if (words[2])
			memcpy(&rect, bytes + 12, sizeof(rect));
		backend->anti_alias(words[0], mapped(replay, &replay->textures, words[1]), words[2] ? &rect : NULL);
		return 1;
	}
	case GPU_CAPTURE_SOFT_DEPTH_PREPARE:
	{
		uint32_t answer;

		NEED(12);
		if (words[2] > GPU_CAPTURE_VALUES || size - 12 < words[2] * sizeof(float))
			return 0;
		answer = backend->soft_depth_prepare(mapped(replay, &replay->textures, words[0]),
			words[2] ? (const float *)(const void *)(bytes + 12) : NULL, words[2]);
		if (!answer != !words[1] && !replay->host->mutate)
			replay->result->answers_differ++;
		return 1;
	}
	case GPU_CAPTURE_SSAO_APPLY:
		NEED(12);
		if (words[2] > GPU_CAPTURE_VALUES || size - 12 < words[2] * sizeof(float))
			return 0;
		backend->ssao_apply(mapped(replay, &replay->textures, words[0]), mapped(replay, &replay->textures, words[1]),
			words[2] ? (const float *)(const void *)(bytes + 12) : NULL, words[2]);
		return 1;
	case GPU_CAPTURE_LIGHT_MAP_BIND:
		NEED(8);
		if (words[1] > GPU_CAPTURE_VALUES || size - 8 < words[1] * sizeof(float))
			return 0;
		backend->light_map_bind(words[0] ? mapped(replay, &replay->textures, words[0]) : 0,
			words[1] ? (const float *)(const void *)(bytes + 8) : NULL, words[1]);
		return 1;
	case GPU_CAPTURE_FRAME_CONTEXT:
	{
		char level[GPU_CAPTURE_LEVEL_NAME];

		NEED(12);
		if (words[2] >= sizeof(level) || words[2] > size - 12 || memchr(bytes + 12, 0, words[2]))
			return 0;
		memcpy(level, bytes + 12, words[2]);
		level[words[2]] = 0;
		backend->frame_context(words[0], words[1], level);
		return 1;
	}
	case GPU_CAPTURE_HOLD:
		NEED(4);
		if (replay->host->hold)
			replay->host->hold(replay->host->context, words[0]);
		return 1;
	case GPU_CAPTURE_SOFT_DEPTH_WARM:
		NEED(4);
		if (!backend->soft_depth_warm() != !words[0] && !replay->host->mutate)
			replay->result->answers_differ++;
		return 1;
	default:
		break;
	}
	/* the simple records: the operation's arguments as words */
	if (operation < GPU_CAPTURE_SIMPLE_FIRST || operation >= GPU_CAPTURE_OPERATION_COUNT)
		return 0;
	NEED(simple_records[operation - GPU_CAPTURE_SIMPLE_FIRST].count * 4u);
	if (simple_records[operation - GPU_CAPTURE_SIMPLE_FIRST].kind == GPU_CAPTURE_TEXTURE)
		changed(replay, &replay->texture_changed, words[0]);
	switch (operation)
	{
#define T(index) mapped(replay, &replay->textures, words[index])
#define W(index) words[index]
#define REPLAY_SIMPLE(name, parameters, arguments, textures, kind, replayed) \
	case GPU_CAPTURE_SIMPLE_##name: \
		backend->name replayed; \
		return 1;
	GPU_CAPTURE_SIMPLE_RECORDS(REPLAY_SIMPLE)
#undef REPLAY_SIMPLE
#undef T
#undef W
	default:
		return 0;
	}
#undef NEED
}

static int header_read(gzFile file, struct gpu_capture_header *header, char *text, size_t text_size, char *error, size_t size)
{
	uint32_t left;

	if (gzread(file, header, sizeof(*header)) != (int)sizeof(*header) || memcmp(header->magic, GPU_CAPTURE_MAGIC, sizeof(GPU_CAPTURE_MAGIC)))
	{
		snprintf(error, size, "not a render capture");
		return -1;
	}
	header->guest_sha256[sizeof(header->guest_sha256) - 1] = 0;
	header->label[sizeof(header->label) - 1] = 0;
	if (header->format != GPU_CAPTURE_FORMAT)
	{
		snprintf(error, size, "capture format %u; this build reads format %u", header->format, GPU_CAPTURE_FORMAT);
		return -1;
	}
	if (header->text_size > (1u << 20) || (header->text_size & 3))
	{
		snprintf(error, size, "the capture's header text is malformed (%u bytes)", header->text_size);
		return -1;
	}
	if (text && text_size)
		text[0] = 0;
	for (left = header->text_size; left;)
	{
		char block[4096];
		uint32_t count = left < sizeof(block) ? left : (uint32_t)sizeof(block);

		if (gzread(file, block, count) != (int)count)
		{
			snprintf(error, size, "the capture's header text is cut short");
			return -1;
		}
		if (text && text_size)
		{
			size_t used = strlen(text);

			snprintf(text + used, text_size - used, "%.*s", (int)count, block);
		}
		left -= count;
	}
	return 0;
}

int gpu_replay_header(const char *path, struct gpu_capture_header *header, char *text, size_t text_size, char *error,
	size_t size)
{
	gzFile file = gzopen(path, "rb");
	int status;

	if (!file)
	{
		snprintf(error, size, "cannot read %s", path);
		return -1;
	}
	status = header_read(file, header, text, text_size, error, size);
	gzclose(file);
	return status;
}

/* the file's records, read whole: each a struct gpu_capture_record and its payload, one after another */
struct stream
{
	uint8_t *bytes;
	size_t size, capacity;
	/* each record's offset in bytes */
	size_t *records;
	uint32_t count, records_capacity;
	/* the index of GPU_CAPTURE_FRAMES_BEGIN (the preload section is every record before it), and whether the file
	ended with its end record */
	uint32_t frames_begin;
	int has_frames_begin, ended;
};

static int stream_read(gzFile file, struct stream *stream, struct gpu_replay_result *result)
{
	for (;;)
	{
		struct gpu_capture_record record;

		if (gzread(file, &record, sizeof(record)) != (int)sizeof(record))
		{
			snprintf(result->error, sizeof(result->error), "the capture ends without its end record, after %u records", stream->count);
			return 0;
		}
		if (record.size > GPU_CAPTURE_RECORD_LIMIT || (record.size & 3) || !record.operation ||
			record.operation >= GPU_CAPTURE_OPERATION_COUNT)
		{
			snprintf(result->error, sizeof(result->error), "record %u is malformed: operation %u, %u bytes", stream->count,
				record.operation, record.size);
			return 0;
		}
		if (stream->size + sizeof(record) + record.size > stream->capacity)
		{
			size_t capacity = stream->capacity ? stream->capacity : (size_t)1 << 20;
			uint8_t *grown;

			while (capacity < stream->size + sizeof(record) + record.size)
				capacity *= 2;
			grown = realloc(stream->bytes, capacity);
			if (!grown)
			{
				snprintf(result->error, sizeof(result->error), "no memory for record %u (%u bytes)", stream->count, record.size);
				return 0;
			}
			stream->bytes = grown;
			stream->capacity = capacity;
		}
		if (stream->count == stream->records_capacity)
		{
			uint32_t capacity = stream->records_capacity ? stream->records_capacity * 2 : 4096;
			size_t *grown = realloc(stream->records, capacity * sizeof(*grown));

			if (!grown)
			{
				snprintf(result->error, sizeof(result->error), "no memory for %u records", capacity);
				return 0;
			}
			stream->records = grown;
			stream->records_capacity = capacity;
		}
		memcpy(stream->bytes + stream->size, &record, sizeof(record));
		if (record.size && gzread(file, stream->bytes + stream->size + sizeof(record), record.size) != (int)record.size)
		{
			snprintf(result->error, sizeof(result->error), "record %u is cut short", stream->count);
			return 0;
		}
		if (record.operation == GPU_CAPTURE_END)
		{
			if (record.size != sizeof(result->end))
			{
				snprintf(result->error, sizeof(result->error), "the end record is %u bytes and this build's is %zu: the capture "
					"was made with another list of incomplete reasons", record.size, sizeof(result->end));
				return 0;
			}
			memcpy(&result->end, stream->bytes + stream->size + sizeof(record), sizeof(result->end));
			stream->ended = 1;
			return 1;
		}
		if (record.operation == GPU_CAPTURE_FRAMES_BEGIN && !stream->has_frames_begin)
		{
			stream->has_frames_begin = 1;
			stream->frames_begin = stream->count;
		}
		stream->records[stream->count++] = stream->size;
		stream->size += sizeof(record) + record.size;
	}
}

/* plays record index; 0 (with result->error) when the replay must stop */
static int stream_play(struct replay *replay, struct stream *stream, uint32_t index)
{
	const struct gpu_replay_host *host = replay->host;
	struct gpu_replay_result *result = replay->result;
	struct gpu_capture_record record;
	uint32_t *payload;

	memcpy(&record, stream->bytes + stream->records[index], sizeof(record));
	payload = (uint32_t *)(void *)(stream->bytes + stream->records[index] + sizeof(record));
	if (host->mutate && host->mutate(host->context, record.operation, payload, record.size))
	{
		int refused;

		result->mutated++;
		/* a mutated record that no longer holds together is refused
		here, which is a pass */
		refused = !play(replay, record.operation, payload, record.size);
		if (host->mutated)
			host->mutated(host->context, record.operation, refused);
	}
	else if (!play(replay, record.operation, payload, record.size))
	{
		snprintf(result->error, sizeof(result->error), "record %u (operation %u, %u bytes) does not hold together; the replay "
			"stops before it", index, record.operation, record.size);
		return 0;
	}
	result->records++;
	return 1;
}

/* before a pass after the first: the preload's resources as they were when the first pass started. A texture the
window made and left is destroyed (the pass makes it again); a texture or buffer of the preload's that the window
destroyed is made again; one it wrote to, or that was made again, gets its preload contents; the state that holds
until set again is set again. (A buffer or shader the window made stays and is used again; render targets of the
preload keep what the last pass drew.) Which preload record does which is each record's restore property
(gpu_capture.h). */
static int stream_restore(struct replay *replay, struct stream *stream)
{
	uint32_t index;

	replay->in_frames = 0;
	for (index = 1; index < replay->window_textures.count; index++)
		if (replay->window_textures.actual[index])
		{
			replay->backend->texture_destroy(map_get(&replay->textures, index));
			map_set(&replay->textures, index, 0);
			replay->window_textures.actual[index] = 0;
		}
	for (index = 0; index < stream->frames_begin; index++)
	{
		struct gpu_capture_record record;
		const uint32_t *words = (const uint32_t *)(const void *)(stream->bytes + stream->records[index] + sizeof(record));
		uint32_t handle;
		int wanted = 0;

		memcpy(&record, stream->bytes + stream->records[index], sizeof(record));
		if (record.operation < GPU_CAPTURE_SIMPLE_FIRST)
		{
			unsigned property = record.operation < sizeof(hand_records) / sizeof(hand_records[0]) ?
				hand_records[record.operation].restore : GPU_CAPTURE_RESTORE_NEVER;

			handle = property != GPU_CAPTURE_RESTORE_NEVER && record.size >= 4 * (hand_records[record.operation].word + 1u) ?
				words[hand_records[record.operation].word] : 0;
			switch (property)
			{
			case GPU_CAPTURE_RESTORE_TEXTURE_MAKE:
				if ((wanted = !map_get(&replay->textures, handle)))
					map_set(&replay->texture_changed, handle, REMADE);
				break;
			case GPU_CAPTURE_RESTORE_TEXTURE_FILL:
				wanted = map_get(&replay->texture_changed, handle) != 0;
				break;
			case GPU_CAPTURE_RESTORE_BUFFER_MAKE:
				if ((wanted = !map_get(&replay->buffers, handle)))
					map_set(&replay->buffer_changed, handle, REMADE);
				break;
			case GPU_CAPTURE_RESTORE_BUFFER_FILL:
				wanted = map_get(&replay->buffer_changed, handle) != 0;
				break;
			case GPU_CAPTURE_RESTORE_ALWAYS:
				wanted = 1;
				break;
			default:
				break;
			}
		}
		else
		{
			int kind = simple_records[record.operation - GPU_CAPTURE_SIMPLE_FIRST].kind;

			handle = record.size >= 4 ? words[0] : 0;
			wanted = kind == GPU_CAPTURE_GLOBAL || (kind == GPU_CAPTURE_TEXTURE && map_get(&replay->texture_changed, handle));
		}
		if (wanted && !stream_play(replay, stream, index))
			return 0;
	}
	memset(replay->texture_changed.actual, 0, replay->texture_changed.count * sizeof(*replay->texture_changed.actual));
	memset(replay->buffer_changed.actual, 0, replay->buffer_changed.count * sizeof(*replay->buffer_changed.actual));
	return 1;
}

int gpu_replay_run(const char *path, const struct gpu_backend *backend, const struct gpu_replay_host *host,
	struct gpu_replay_result *result)
{
	static struct replay replay;
	static struct stream stream;
	struct gpu_capture_header header;
	struct gpu_capabilities capabilities;
	uint32_t index, passes = host->passes ? host->passes : 1;
	gzFile file = gzopen(path, "rb");
	int status = -1;

	memset(result, 0, sizeof(*result));
	memset(&replay, 0, sizeof(replay));
	memset(&stream, 0, sizeof(stream));
	if (!file)
	{
		snprintf(result->error, sizeof(result->error), "cannot read %s", path);
		return -1;
	}
	if (header_read(file, &header, NULL, 0, result->error, sizeof(result->error)))
		goto done;
	/* stale: gpu.h is not what the capture was made against */
	if (header.interface_hash != host->interface_hash || header.draw_size != sizeof(struct gpu_draw) ||
		header.uniforms_size != sizeof(struct gpu_uniforms) || header.stereo_size != sizeof(struct gpu_stereo_present) ||
		header.description_size != sizeof(struct gpu_texture_description) || header.clear_size != sizeof(struct gpu_clear) ||
		header.capabilities_size != sizeof(struct gpu_capabilities))
	{
		snprintf(result->error, sizeof(result->error), "the capture is stale: it was made against gpu.h %08x (a draw of %u bytes), "
			"and this build has %08x (%zu bytes); record it again", header.interface_hash, header.draw_size, host->interface_hash,
			sizeof(struct gpu_draw));
		if (!host->force || header.draw_size != sizeof(struct gpu_draw) || header.uniforms_size != sizeof(struct gpu_uniforms) ||
			header.stereo_size != sizeof(struct gpu_stereo_present) || header.description_size != sizeof(struct gpu_texture_description) ||
			header.clear_size != sizeof(struct gpu_clear) || header.capabilities_size != sizeof(struct gpu_capabilities))
			goto done;
		replay_log(host, "render replay: %s; played anyway, as asked", result->error);
		result->error[0] = 0;
	}
	if (header.front_end_hash != host->front_end_hash)
	{
		result->stale_front_end = 1;
		replay_log(host, "render replay: the front end has changed since this capture was made (%08x then, %08x now): the replay "
			"tests the backend against the old front end's calls; record again to cover the front end's change",
			header.front_end_hash, host->front_end_hash);
	}
	/* a record of any operation may follow, so the table has every one: a missing one would be a call through NULL */
#define REPLAY_NEEDS_F(type, name, parameters, arguments) REPLAY_NEEDS_P(name, parameters, arguments)
#define REPLAY_NEEDS_P(name, parameters, arguments) \
	if (!backend->name && !result->error[0]) \
		snprintf(result->error, sizeof(result->error), "the replay's backend table has no %s", #name);
	GPU_OPERATIONS(REPLAY_NEEDS_F, REPLAY_NEEDS_P)
	GPU_HOST_SIDE_OPERATIONS(REPLAY_NEEDS_F, REPLAY_NEEDS_P)
	REPLAY_NEEDS_P(initialize, (), ())
#undef REPLAY_NEEDS_F
#undef REPLAY_NEEDS_P
	if (result->error[0])
		goto done;
	/* the whole file, before any call: nothing of it is read inside a frame */
	if (!stream_read(file, &stream, result))
		goto done;
	replay.backend = backend;
	replay.host = host;
	replay.result = result;
	replay.frame = header.first_frame;
	backend->initialize(host->initialize_flags ? host->initialize_flags(host->context, header.initialize_flags) :
		header.initialize_flags, &capabilities);
	/* the capabilities the front end built the calls for */
	if (capabilities.vertex_bgra != header.capabilities.vertex_bgra || capabilities.base_vertex != header.capabilities.base_vertex ||
		capabilities.triangle_fans != header.capabilities.triangle_fans || capabilities.line_loops != header.capabilities.line_loops ||
		capabilities.sampler_lod_bias != header.capabilities.sampler_lod_bias ||
		capabilities.occlusion_mode != header.capabilities.occlusion_mode || capabilities.s3tc != header.capabilities.s3tc ||
		capabilities.astc != header.capabilities.astc || capabilities.border_clamp != header.capabilities.border_clamp ||
		capabilities.shader_language != header.capabilities.shader_language || capabilities.shader_es != header.capabilities.shader_es ||
		capabilities.clip_y_flip != header.capabilities.clip_y_flip || capabilities.clip_z_remap != header.capabilities.clip_z_remap)
	{
		snprintf(result->error, sizeof(result->error), "the capture was made for another backend: shader language %u (this one %u), "
			"vertex BGRA %u (%u), base vertex %u (%u), fans %u (%u), S3TC %u (%u), ASTC %u (%u), border clamp %u (%u), occlusion %u (%u)",
			header.capabilities.shader_language, capabilities.shader_language, header.capabilities.vertex_bgra,
			capabilities.vertex_bgra, header.capabilities.base_vertex, capabilities.base_vertex, header.capabilities.triangle_fans,
			capabilities.triangle_fans, header.capabilities.s3tc, capabilities.s3tc, header.capabilities.astc, capabilities.astc,
			header.capabilities.border_clamp,
			capabilities.border_clamp, header.capabilities.occlusion_mode, capabilities.occlusion_mode);
		goto done;
	}
	replay_log(host, "render replay: %s: frames %u to %u%s%s", path, header.first_frame, header.first_frame + header.frame_count - 1,
		header.label[0] ? ", " : "", header.label);
	if (!stream.has_frames_begin)
		stream.frames_begin = 0;
	for (index = 0; index < stream.frames_begin; index++)
		if (!stream_play(&replay, &stream, index))
			goto done;
	for (replay.pass = 0; replay.pass < passes; replay.pass++)
	{
		if (replay.pass && !stream_restore(&replay, &stream))
			goto done;
		replay.in_frames = 1;
		replay.frame = header.first_frame;
		replay.timed.began = gpu_capture_uptime_nanoseconds();
		replay.cpu_began = thread_cpu_nanoseconds();
		replay.draws_before = result->draws;
		for (index = stream.frames_begin; index < stream.count; index++)
			if (!stream_play(&replay, &stream, index))
				goto done;
	}
	status = 0;
done:
	gzclose(file);
	free(stream.bytes);
	free(stream.records);
	free(replay.textures.actual);
	free(replay.buffers.actual);
	free(replay.shaders.actual);
	free(replay.texture_changed.actual);
	free(replay.buffer_changed.actual);
	free(replay.window_textures.actual);
	free(replay.sizes);
	streamed_release(&replay);
	free(replay.streamed);
	{
		uint32_t handle;

		for (handle = 0; handle < replay.segment_count; handle++)
			free(replay.segments[handle]);
	}
	free(replay.segments);
	free(replay.segment_sizes);
	return status;
}

#endif
