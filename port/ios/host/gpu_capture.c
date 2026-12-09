/*
GPU_CAPTURE.C

The capturing half of gpu_capture.h: a struct gpu_backend whose functions
record the front end's calls while a window of frames is open.

Outside a window it only keeps track: each texture's description and a copy
of its latest uploads (a capture build's cost in memory, about what the GPU
holds in textures; freed when the last window closes), each shader's text,
where each mirror segment's bytes come from (gpu_buffer_write's data
pointer less its offset is the segment's base in the game's memory, as
gpu_validate.c reads it), and the state that holds until it is set again.
Inside a window, the first call that uses a texture, a shader or a page of a
segment made before the window writes it into the preload section; the
window's own calls go to the frames section. Each section is a file of its
own while the window is open, and the two are joined behind the header when
it closes.

Each operation's function follows its class in gpu_operation.h: the ones
that change nothing in the backend (QUERY, THREAD_SAFE, OTHER_THREAD) are
made here from the table and pass through, and every RECORDED, AT_ONCE and
PRODUCER operation needs a capture_<name> below, or gpu_capture_install does
not compile.
*/

#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#include "gpu_capture.h"
#include "gpu_operation.h"
#include "memory_watch_page.h"

#if HALO_RENDER_CAPTURE

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#define PAGE_SHIFT MEMORY_WATCH_PAGE_SHIFT
#define PAGE_SIZE (1u << PAGE_SHIFT)
enum { LEVELS = 16, WINDOWS = 16 };

struct texture_entry
{
	uint8_t live;
	uint32_t epoch;
	struct gpu_texture_description description;
	uint8_t *data[6][LEVELS];
	uint32_t size[6][LEVELS];
	/* the level its mipmaps were last generated from, plus one; 0 for never
	(the high-res HUD and text upload one level and generate the rest) */
	uint32_t mipmaps_from;
	/* gpu_texture_set_content's and gpu_texture_multisample's last arguments, once either was called */
	uint8_t content_set, samples_set;
	uint32_t content[2], samples;
};

struct buffer_entry
{
	uint8_t live, source_unknown;
	uint32_t epoch, size;
	const uint8_t *source;
	/* per page: written at all, and the window it was last written into */
	uint8_t *written;
	uint32_t *page_epoch;
};

struct shader_entry
{
	uint8_t live;
	uint32_t stage; /* with its GPU_SHADER_* flags, so a replay creates the same shader */
	uint32_t epoch;
	char *text;
};

struct table
{
	void *entries;
	uint32_t count;
	size_t size;
};

struct stream_range
{
	gpu_buffer buffer;
	uint32_t offset, size;
	const uint8_t *data;
};

static struct
{
	struct gpu_backend backend;
	struct gpu_capture_host host;
	char folder[1024];
	struct { uint32_t first, count; } windows[WINDOWS];
	unsigned window_count, windows_done;
	struct table textures, buffers, shaders;
	struct stream_range ranges[GPU_CAPTURE_STREAM_RANGES];
	unsigned long range_next;
	uint32_t initialize_flags;
	struct gpu_capabilities capabilities;
	uint32_t frame;
	/* the open window: file is its frames section and preload its preload section, each a file of its own until the
	window closes; out is the one records go to now (the preload while preloading is nonzero) */
	gzFile file, preload, out;
	int preloading;
	char path[1280];
	uint32_t epoch, window_end;
	int failed;
	struct gpu_capture_end end;
	uint32_t crc[2];
	pthread_t thread;
	uint64_t opened;
	/* state that holds until it is set again, from the run's start: each GLOBAL simple record's last arguments, the
	anti-aliasing setups, the frame context and the warm calls */
	struct { uint8_t seen, count, textures; uint32_t words[4]; } globals[GPU_CAPTURE_OPERATION_COUNT - GPU_CAPTURE_SIMPLE_FIRST];
	struct { uint8_t seen; uint32_t answer; char *text; uint8_t *area, *search; } anti_alias[3];
	struct { uint8_t seen; uint32_t scene_class, frame_rate; char level[64]; } context;
	struct { uint8_t seen; uint32_t answer; } soft_depth_warm;
	/* the host's times: a window's frames are timed and nothing is captured (timing: its file while a window is open) */
	FILE *timing;
	uint64_t frame_began;
	/* what the open window's file has of the constants and uniforms */
	int constants_sent, uniforms_sent;
	uint64_t constants_serial;
	float constants[GPU_CONSTANT_COUNT][4];
	struct gpu_uniforms uniforms;
	int installed;
} capture;

static void capture_log(const char *format, ...) __attribute__((format(printf, 1, 2)));

/* an operation's argument list without its parentheses */
#define CAPTURE_STRIP(...) __VA_ARGS__

#include <stdarg.h>

static void capture_log(const char *format, ...)
{
	char line[1536];
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(line, sizeof(line), format, arguments);
	va_end(arguments);
	if (capture.host.log)
		capture.host.log(line);
	else
		fprintf(stderr, "%s\n", line);
}

/* ---------- tables by handle */

static void *table_entry(struct table *table, uint32_t handle, int create)
{
	if (!handle || handle >= GPU_CAPTURE_HANDLE_LIMIT)
		return NULL;
	if (handle >= table->count)
	{
		uint32_t count = table->count ? table->count : 256;
		void *entries;

		if (!create)
			return NULL;
		while (count <= handle)
			count *= 2;
		entries = realloc(table->entries, count * table->size);
		if (!entries)
			return NULL;
		memset((char *)entries + table->count * table->size, 0, (count - table->count) * table->size);
		table->entries = entries;
		table->count = count;
	}
	return (char *)table->entries + handle * table->size;
}

static struct texture_entry *texture_entry(gpu_texture handle)
{
	struct texture_entry *entry = table_entry(&capture.textures, handle, 0);

	return entry && entry->live ? entry : NULL;
}

static struct buffer_entry *buffer_entry(gpu_buffer handle)
{
	struct buffer_entry *entry = table_entry(&capture.buffers, handle, 0);

	return entry && entry->live ? entry : NULL;
}

static struct shader_entry *shader_entry(gpu_shader handle)
{
	struct shader_entry *entry = table_entry(&capture.shaders, handle, 0);

	return entry && entry->live ? entry : NULL;
}

/* whether windows are still to come or one is open: the uploads are kept */
static int armed(void)
{
	return !capture.host.times && (capture.file != NULL || capture.windows_done < capture.window_count);
}

/* ---------- writing */

/* the window cannot hold something: counted by reason for its end record, and logged the first time */
static void incomplete(unsigned reason, const char *what)
{
	static const char *const names[] = { "a call the file has no record for", "a call a replay cannot follow",
		"a mirror segment written from two places", "a clear left out", "a call from a second thread",
		"a render target's content size changed", "the file could not be written", "the run ended inside the window" };

	if (!capture.file)
		return;
	if (!capture.end.incomplete[reason]++)
		capture_log("render capture: INCOMPLETE: %s (%s); this window's file is not for benchmarks or picture checks",
			names[reason], what);
}

/* a call that can only be recorded from the window's thread */
static void owner(const char *call)
{
	if (capture.file && !pthread_equal(pthread_self(), capture.thread))
		incomplete(GPU_CAPTURE_INCOMPLETE_SECOND_THREAD, call);
}

static void put_bytes(const void *bytes, uint32_t size)
{
	static const char padding[4];
	int section = capture.out == capture.file;

	if (!size || capture.failed)
		return;
	if (gzwrite(capture.out, bytes, size) != (int)size || ((size & 3) && gzwrite(capture.out, padding, 4 - (size & 3)) <= 0))
		capture.failed = 1;
	capture.crc[section] = (uint32_t)crc32(capture.crc[section], bytes, size);
	capture.end.bytes[section] += (size + 3) & ~3u;
}

/* one record: words, then a struct, then bytes, each padded to four */
static void put(uint32_t operation, const uint32_t *words, uint32_t word_count, const void *structure, uint32_t structure_size,
	const void *bytes, uint32_t byte_count)
{
	struct gpu_capture_record record = { operation, word_count * 4 + ((structure_size + 3) & ~3u) + ((byte_count + 3) & ~3u) };

	if (!capture.file || capture.failed)
		return;
	put_bytes(&record, sizeof(record));
	put_bytes(words, word_count * 4);
	put_bytes(structure, structure_size);
	put_bytes(bytes, byte_count);
	capture.end.records[capture.out == capture.file]++;
}

/* what a call reaches back for goes to the preload section (these nest) */
static void preload_begin(void)
{
	if (!capture.preloading++)
		capture.out = capture.preload;
}

static void preload_end(void)
{
	if (!--capture.preloading)
		capture.out = capture.file;
}


/* a frame starts */
static void put_frame(void)
{
	uint64_t elapsed = gpu_capture_uptime_nanoseconds() - capture.opened;
	uint32_t words[3] = { capture.frame, (uint32_t)elapsed, (uint32_t)(elapsed >> 32) };

	put(GPU_CAPTURE_FRAME, words, 3, NULL, 0, NULL, 0);
}

/* src's bytes onto the end of the open file to; 0 if any could not be copied */
static int append_file(FILE *to, const char *source)
{
	static char block[1 << 16];
	FILE *from = fopen(source, "rb");
	size_t count;
	int whole = from != NULL;

	while (from && (count = fread(block, 1, sizeof(block), from)) > 0)
		if (fwrite(block, 1, count, to) != count)
			whole = 0;
	if (from)
	{
		if (ferror(from))
			whole = 0;
		fclose(from);
	}
	unlink(source);
	return whole;
}

static void window_close(void)
{
	char part[1300];
	FILE *whole;
	unsigned reason, reasons = 0;

	if (!capture.file)
		return;
	if (capture.failed)
		capture.end.incomplete[GPU_CAPTURE_INCOMPLETE_WRITE]++;
	capture.end.stream = (uint64_t)capture.crc[0] << 32 | capture.crc[1];
	/* (the end record is not in its own counts or the stream's identity) */
	{
		struct gpu_capture_record record = { GPU_CAPTURE_END, sizeof(capture.end) };

		if (gzwrite(capture.file, &record, sizeof(record)) != (int)sizeof(record) ||
			gzwrite(capture.file, &capture.end, sizeof(capture.end)) != (int)sizeof(capture.end))
			capture.failed = 1;
	}
	if (gzclose(capture.preload) != Z_OK)
		capture.failed = 1;
	if (gzclose(capture.file) != Z_OK)
		capture.failed = 1;
	capture.file = capture.preload = capture.out = NULL;
	capture.windows_done++;
	/* the sections behind the header */
	whole = fopen(capture.path, "ab");
	snprintf(part, sizeof(part), "%s.preload", capture.path);
	if (!whole || !append_file(whole, part))
		capture.failed = 1;
	snprintf(part, sizeof(part), "%s.frames", capture.path);
	if (!whole || !append_file(whole, part))
		capture.failed = 1;
	for (reason = 0; reason < GPU_CAPTURE_INCOMPLETE_REASONS; reason++)
		reasons += capture.end.incomplete[reason] != 0;
	{
		long size = whole ? ftell(whole) : 0;

		if (whole && fclose(whole))
			capture.failed = 1;
		capture_log("render capture: %s %s: %u frames, %u draws, %u preload and %u frame records, %.1f MB, stream %016llx%s",
			capture.failed ? "FAILED writing" : "wrote", capture.path, capture.end.frames, capture.end.draws,
			capture.end.records[0], capture.end.records[1], (double)size / 1048576.0, (unsigned long long)capture.end.stream,
			reasons || capture.failed ? ", INCOMPLETE" : "");
	}
	/* nothing more to capture: the kept uploads go */
	if (!armed())
	{
		uint32_t handle;

		for (handle = 0; handle < capture.textures.count; handle++)
		{
			struct texture_entry *entry = &((struct texture_entry *)capture.textures.entries)[handle];
			int face, level;

			for (face = 0; face < 6; face++)
				for (level = 0; level < LEVELS; level++)
				{
					free(entry->data[face][level]);
					entry->data[face][level] = NULL;
				}
		}
	}
}

void gpu_capture_finish(void)
{
	if (capture.file)
	{
		capture_log("render capture: the run ended inside a window, at frame %u of %u", capture.frame, capture.window_end);
		incomplete(GPU_CAPTURE_INCOMPLETE_CUT_SHORT, "the run ended");
		window_close();
	}
}

static void ensure_texture(gpu_texture handle);
static void put_anti_alias_prepare(unsigned method);
static void put_frame_context(void);

/* the state set before the window that still holds, into its preload */
static void put_state(void)
{
	unsigned index, method;

	preload_begin();
	for (index = 0; index < sizeof(capture.globals) / sizeof(capture.globals[0]); index++)
		if (capture.globals[index].seen)
		{
			unsigned argument;

			for (argument = 0; argument < capture.globals[index].count; argument++)
				if (capture.globals[index].textures & (1u << argument))
					ensure_texture(capture.globals[index].words[argument]);
			put(GPU_CAPTURE_SIMPLE_FIRST + index, capture.globals[index].words, capture.globals[index].count, NULL, 0, NULL, 0);
		}
	for (method = 1; method < 3; method++)
		if (capture.anti_alias[method].seen)
			put_anti_alias_prepare(method);
	if (capture.soft_depth_warm.seen)
		put(GPU_CAPTURE_SOFT_DEPTH_WARM, &capture.soft_depth_warm.answer, 1, NULL, 0, NULL, 0);
	if (capture.context.seen)
		put_frame_context();
	preload_end();
}

static void window_open_if_due(void)
{
	static char text[16384];
	struct gpu_capture_header header;
	unsigned index;
	char part[1300];
	gzFile head;

	if (capture.file)
		return;
	for (index = 0; index < capture.window_count; index++)
		if (capture.windows[index].first == capture.frame)
			break;
	if (index == capture.window_count)
		return;
	/* times alone: the window's frames are timed as they are presented */
	if (capture.host.times)
	{
		if (!capture.timing)
		{
			capture.timing = fopen(capture.host.times, "a");
			capture.window_end = capture.frame + capture.windows[index].count;
			capture.frame_began = gpu_capture_uptime_nanoseconds();
			if (capture.timing)
				capture_log("render capture: timing frames %u to %u into %s (nothing is captured)", capture.frame,
					capture.window_end - 1, capture.host.times);
			else
				capture.windows_done++;
		}
		return;
	}
	snprintf(capture.path, sizeof(capture.path), "%s/frames-%05u.capture", capture.folder, capture.frame);
	head = gzopen(capture.path, "wb1");
	snprintf(part, sizeof(part), "%s.preload", capture.path);
	capture.preload = gzopen(part, "wb1");
	snprintf(part, sizeof(part), "%s.frames", capture.path);
	capture.file = gzopen(part, "wb1");
	if (!head || !capture.preload || !capture.file)
	{
		capture_log("render capture: cannot write %s", capture.path);
		if (head)
			gzclose(head);
		if (capture.preload)
			gzclose(capture.preload);
		if (capture.file)
			gzclose(capture.file);
		capture.file = capture.preload = NULL;
		capture.windows_done++;
		return;
	}
	capture.out = capture.file;
	capture.preloading = 0;
	capture.epoch++;
	capture.window_end = capture.frame + capture.windows[index].count;
	capture.failed = 0;
	memset(&capture.end, 0, sizeof(capture.end));
	capture.crc[0] = capture.crc[1] = 0;
	capture.thread = pthread_self();
	capture.opened = gpu_capture_uptime_nanoseconds();
	capture.constants_sent = capture.uniforms_sent = 0;
	text[0] = 0;
	if (capture.host.describe)
		capture.host.describe(text, sizeof(text) - 2048);
	snprintf(text + strlen(text), sizeof(text) - strlen(text), "records=%s\nincomplete=%s\n", &GPU_CAPTURE_RECORD_NAMES[1],
		&GPU_CAPTURE_INCOMPLETE_NAMES[1]);
	memset(&header, 0, sizeof(header));
	memcpy(header.magic, GPU_CAPTURE_MAGIC, sizeof(GPU_CAPTURE_MAGIC));
	header.format = GPU_CAPTURE_FORMAT;
	header.interface_hash = capture.host.interface_hash;
	header.front_end_hash = capture.host.front_end_hash;
	header.draw_size = sizeof(struct gpu_draw);
	header.uniforms_size = sizeof(struct gpu_uniforms);
	header.stereo_size = sizeof(struct gpu_stereo_present);
	header.description_size = sizeof(struct gpu_texture_description);
	header.clear_size = sizeof(struct gpu_clear);
	header.capabilities_size = sizeof(struct gpu_capabilities);
	header.initialize_flags = capture.initialize_flags;
	header.capabilities = capture.capabilities;
	header.first_frame = capture.frame;
	header.frame_count = capture.windows[index].count;
	snprintf(header.guest_sha256, sizeof(header.guest_sha256), "%s", capture.host.guest_sha256 ? capture.host.guest_sha256 : "");
	snprintf(header.label, sizeof(header.label), "%s", capture.host.label ? capture.host.label : "");
	header.text_size = ((uint32_t)strlen(text) + 3) & ~3u;
	memset(text + strlen(text), 0, 4);
	if (gzwrite(head, &header, sizeof(header)) != (int)sizeof(header) ||
		gzwrite(head, text, header.text_size) != (int)header.text_size)
		capture.failed = 1;
	if (gzclose(head) != Z_OK)
		capture.failed = 1;
	capture_log("render capture: frames %u to %u go to %s", capture.frame, capture.window_end - 1, capture.path);
	put(GPU_CAPTURE_FRAMES_BEGIN, NULL, 0, NULL, 0, NULL, 0);
	put_state();
	put_frame();
}

/* ---------- what a call uses, written before the call */

static uint32_t level_dimension(uint32_t size, uint32_t level)
{
	return size >> level ? size >> level : 1;
}

static uint64_t level_bytes(const struct gpu_texture_description *description, uint32_t level)
{
	uint64_t width = level_dimension(description->width, level), height = level_dimension(description->height, level);
	uint64_t depth = description->type == GPU_TEXTURE_3D ? level_dimension(description->depth, level) : 1;

	if (description->format == GPU_FORMAT_BC1)
		return ((width + 3) / 4) * ((height + 3) / 4) * 8 * depth;
	if (description->format == GPU_FORMAT_BC2 || description->format == GPU_FORMAT_BC3 ||
		description->format == GPU_FORMAT_ASTC4X4)
		return ((width + 3) / 4) * ((height + 3) / 4) * 16 * depth;
	return width * height * 4 * depth;
}

static void put_upload(gpu_texture handle, uint32_t face, uint32_t level, const void *data, uint32_t size)
{
	uint32_t words[4] = { handle, face, level, size };

	put(GPU_CAPTURE_TEXTURE_UPLOAD, words, 4, NULL, 0, data, size);
}

static void ensure_texture(gpu_texture handle)
{
	struct texture_entry *entry = texture_entry(handle);
	uint32_t face, level;

	if (!entry || entry->epoch == capture.epoch)
		return;
	entry->epoch = capture.epoch;
	preload_begin();
	put(GPU_CAPTURE_TEXTURE_CREATE, &handle, 1, &entry->description, sizeof(entry->description), NULL, 0);
	for (face = 0; face < 6; face++)
		for (level = 0; level < LEVELS; level++)
			if (entry->data[face][level])
				put_upload(handle, face, level, entry->data[face][level], entry->size[face][level]);
	if (entry->mipmaps_from && entry->description.usage == GPU_USAGE_UPLOAD)
	{
		uint32_t words[2] = { handle, entry->mipmaps_from - 1 };

		put(GPU_CAPTURE_TEXTURE_MIPMAPS, words, 2, NULL, 0, NULL, 0);
	}
	if (entry->samples_set)
	{
		uint32_t words[2] = { handle, entry->samples };

		put(GPU_CAPTURE_SIMPLE_texture_multisample, words, 2, NULL, 0, NULL, 0);
	}
	if (entry->content_set)
	{
		uint32_t words[3] = { handle, entry->content[0], entry->content[1] };

		put(GPU_CAPTURE_SIMPLE_texture_set_content, words, 3, NULL, 0, NULL, 0);
	}
	preload_end();
}

static void ensure_shader(gpu_shader handle)
{
	struct shader_entry *entry = shader_entry(handle);
	uint32_t words[3];

	if (!entry || entry->epoch == capture.epoch || !entry->text)
		return;
	entry->epoch = capture.epoch;
	words[0] = handle;
	words[1] = entry->stage;
	words[2] = (uint32_t)strlen(entry->text);
	preload_begin();
	put(GPU_CAPTURE_SHADER_CREATE, words, 3, NULL, 0, entry->text, words[2]);
	preload_end();
}

/* the pages of a mirror segment that hold [offset, offset + size), from the
game's memory as it is now: the front end has just made them current for the
draw that reads them (mirror_range) */
static void ensure_range(gpu_buffer handle, uint64_t offset, uint64_t size)
{
	struct buffer_entry *entry = buffer_entry(handle);
	uint64_t page, first, last;

	if (!entry || !size || offset >= entry->size)
		return;
	if (entry->epoch != capture.epoch)
	{
		uint32_t words[2] = { handle, entry->size };

		entry->epoch = capture.epoch;
		preload_begin();
		put(GPU_CAPTURE_BUFFER_CREATE, words, 2, NULL, 0, NULL, 0);
		preload_end();
	}
	if (entry->source_unknown)
		incomplete(GPU_CAPTURE_INCOMPLETE_SOURCE_UNKNOWN, "gpu_buffer_write");
	if (!entry->source || entry->source_unknown)
		return;
	if (offset + size > entry->size)
		size = entry->size - offset;
	first = offset >> PAGE_SHIFT;
	last = (offset + size - 1) >> PAGE_SHIFT;
	for (page = first; page <= last; page++)
	{
		uint64_t run = page;
		uint32_t words[4];

		if (!entry->written[page] || entry->page_epoch[page] == capture.epoch)
			continue;
		/* a run of pages in one record */
		while (run <= last && entry->written[run] && entry->page_epoch[run] != capture.epoch)
			entry->page_epoch[run++] = capture.epoch;
		words[0] = handle;
		words[1] = (uint32_t)(page << PAGE_SHIFT);
		words[2] = (uint32_t)((run << PAGE_SHIFT) > entry->size ? entry->size - (page << PAGE_SHIFT) : (run - page) << PAGE_SHIFT);
		words[3] = GPU_WRITE_UNUSED;
		preload_begin();
		put(GPU_CAPTURE_BUFFER_WRITE, words, 4, NULL, 0, entry->source + words[1], words[2]);
		preload_end();
		page = run - 1;
	}
}

/* the bytes at offset of a buffer, when they can be read: a streamed
range's, or a mirror segment's (which are written first) */
static const uint8_t *buffer_bytes(gpu_buffer handle, uint64_t offset, uint64_t size)
{
	struct buffer_entry *entry = buffer_entry(handle);
	unsigned long back;

	if (entry)
	{
		ensure_range(handle, offset, size);
		return entry->source && !entry->source_unknown && offset + size <= entry->size ? entry->source + offset : NULL;
	}
	for (back = 1; back <= GPU_CAPTURE_STREAM_RANGES && back <= capture.range_next; back++)
	{
		const struct stream_range *range = &capture.ranges[(capture.range_next - back) % GPU_CAPTURE_STREAM_RANGES];

		if (range->buffer == handle && offset >= range->offset && offset + size <= (uint64_t)range->offset + range->size)
			return range->data + (offset - range->offset);
	}
	return NULL;
}

static void ensure_draw(const struct gpu_draw *draw, const struct gpu_constant_store *constants, const struct gpu_uniforms *uniforms)
{
	int64_t first = 0, last = (int64_t)draw->count - 1;
	int stage, stream;
	uint16_t streams_used = 0;

	ensure_texture(draw->color_target);
	ensure_texture(draw->depth_target);
	ensure_shader(draw->vertex_shader);
	ensure_shader(draw->pixel_shader);
	for (stage = 0; stage < GPU_STAGE_COUNT; stage++)
		if (draw->stages[stage].type)
			ensure_texture(draw->stages[stage].texture);
	if (draw->index_buffer && draw->count)
	{
		const uint8_t *indices = buffer_bytes(draw->index_buffer, draw->index_offset, (uint64_t)draw->count * 2);

		/* without the indices, every vertex they could name */
		first = 0;
		last = 0xffff;
		if (indices)
		{
			uint32_t index, low = 0xffff, high = 0;

			for (index = 0; index < draw->count; index++)
			{
				uint16_t value;

				memcpy(&value, indices + index * 2u, sizeof(value));
				if (value < low)
					low = value;
				if (value > high)
					high = value;
			}
			first = low;
			last = high;
		}
		first += draw->base_vertex;
		last += draw->base_vertex;
		if (first < 0)
			first = 0;
	}
	for (stage = 0; stage < GPU_ATTRIBUTE_COUNT; stage++)
		if (draw->attributes[stage].stream < 16)
			streams_used |= (uint16_t)(1u << draw->attributes[stage].stream);
	for (stream = 0; stream < 16 && last >= first; stream++)
	{
		const struct gpu_vertex_stream *packet = &draw->streams[stream];
		uint32_t stride = packet->stride ? packet->stride : 64;

		if ((streams_used & (1u << stream)) && packet->buffer && buffer_entry(packet->buffer))
			ensure_range(packet->buffer, packet->offset + (uint64_t)first * stride, (uint64_t)(last - first + 1) * stride);
	}
	/* the constants that changed since the last draw in the file; all of
	them the first time */
	if (!capture.constants_sent || capture.constants_serial != constants->serial)
	{
		static uint32_t changes[GPU_CONSTANT_COUNT * 5];
		uint32_t count = 0, reg;

		for (reg = 0; reg < GPU_CONSTANT_COUNT; reg++)
		{
			if (capture.constants_sent && !memcmp(capture.constants[reg], constants->c[reg], sizeof(capture.constants[reg])))
				continue;
			memcpy(capture.constants[reg], constants->c[reg], sizeof(capture.constants[reg]));
			changes[count * 5] = reg;
			memcpy(&changes[count * 5 + 1], constants->c[reg], 16);
			count++;
		}
		capture.constants_sent = 1;
		capture.constants_serial = constants->serial;
		if (count)
			put(GPU_CAPTURE_CONSTANTS, &count, 1, NULL, 0, changes, count * 20);
	}
	if (!capture.uniforms_sent || memcmp(&capture.uniforms, uniforms, sizeof(*uniforms)))
	{
		capture.uniforms_sent = 1;
		capture.uniforms = *uniforms;
		put(GPU_CAPTURE_UNIFORMS, NULL, 0, uniforms, sizeof(*uniforms), NULL, 0);
	}
}

/* ---------- the backend's functions */

static gpu_texture capture_texture_create(const struct gpu_texture_description *description)
{
	gpu_texture handle = capture.backend.texture_create(description);
	struct texture_entry *entry = description ? table_entry(&capture.textures, handle, 1) : NULL;

	if (entry)
	{
		int face, level;

		for (face = 0; face < 6; face++)
			for (level = 0; level < LEVELS; level++)
				free(entry->data[face][level]);
		memset(entry, 0, sizeof(*entry));
		entry->live = 1;
		entry->description = *description;
		/* made inside a window: its create stays where it happened */
		if (capture.file)
		{
			owner("gpu_texture_create");
			entry->epoch = capture.epoch;
			put(GPU_CAPTURE_TEXTURE_CREATE, &handle, 1, description, sizeof(*description), NULL, 0);
		}
	}
	return handle;
}

static void capture_texture_upload(gpu_texture texture, uint32_t face, uint32_t level, const void *data, uint32_t size)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry && data && face < 6 && level < LEVELS && armed())
	{
		uint64_t wanted = level_bytes(&entry->description, level);
		uint32_t kept = size < wanted ? size : (uint32_t)wanted;

		free(entry->data[face][level]);
		entry->data[face][level] = malloc(kept ? kept : 1);
		entry->size[face][level] = entry->data[face][level] ? kept : 0;
		if (entry->data[face][level])
			memcpy(entry->data[face][level], data, kept);
		if (capture.file && entry->epoch == capture.epoch)
		{
			owner("gpu_texture_upload");
			put_upload(texture, face, level, data, kept);
		}
	}
	capture.backend.texture_upload(texture, face, level, data, size);
}

/* rows patch the kept copy of the level, and a capture records the whole
patched level as an ordinary upload, so the capture format and its readers
stay as they are */
static void capture_texture_upload_rows(gpu_texture texture, uint32_t level, uint32_t y, uint32_t rows, const void *data,
	uint32_t size)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry && data && level < LEVELS && entry->description.format == GPU_FORMAT_BGRA8 && armed())
	{
		uint32_t width = entry->description.width >> level ? entry->description.width >> level : 1;
		uint32_t height = entry->description.height >> level ? entry->description.height >> level : 1;
		uint64_t wanted = level_bytes(&entry->description, level), offset = (uint64_t)y * width * 4;

		if (!entry->data[0][level] || entry->size[0][level] < wanted)
		{
			unsigned char *whole = calloc(1, wanted ? wanted : 1);

			if (whole && entry->data[0][level])
				memcpy(whole, entry->data[0][level], entry->size[0][level]);
			free(entry->data[0][level]);
			entry->data[0][level] = whole;
			entry->size[0][level] = whole ? (uint32_t)wanted : 0;
		}
		if (entry->data[0][level] && y < height && offset + size <= wanted)
		{
			memcpy((unsigned char *)entry->data[0][level] + offset, data, size);
			if (capture.file && entry->epoch == capture.epoch)
			{
				owner("gpu_texture_upload_rows");
				put_upload(texture, 0, level, entry->data[0][level], entry->size[0][level]);
			}
		}
	}
	capture.backend.texture_upload_rows(texture, level, y, rows, data, size);
}

static void capture_texture_copy_level(gpu_texture source, gpu_texture destination, uint32_t level)
{
	if (capture.file)
	{
		uint32_t words[3] = { source, destination, level };

		ensure_texture(source);
		ensure_texture(destination);
		put(GPU_CAPTURE_TEXTURE_COPY_LEVEL, words, 3, NULL, 0, NULL, 0);
	}
	capture.backend.texture_copy_level(source, destination, level);
}

static void capture_texture_copy_rects(gpu_texture source, const struct gpu_texture_copy *copies, uint32_t count)
{
	if (capture.file)
	{
		uint32_t words[2] = { source, count }, index;

		ensure_texture(source);
		for (index = 0; index < count; index++)
			ensure_texture(copies[index].destination);
		put(GPU_CAPTURE_TEXTURE_COPY_RECTS, words, 2, NULL, 0, copies, count * (uint32_t)sizeof(*copies));
	}
	capture.backend.texture_copy_rects(source, copies, count);
}

static void capture_texture_generate_mipmaps(gpu_texture texture, uint32_t base_level)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry)
		entry->mipmaps_from = base_level + 1;
	if (capture.file)
	{
		uint32_t words[2] = { texture, base_level };

		ensure_texture(texture);
		put(GPU_CAPTURE_TEXTURE_MIPMAPS, words, 2, NULL, 0, NULL, 0);
	}
	capture.backend.texture_generate_mipmaps(texture, base_level);
}

static void capture_texture_destroy(gpu_texture texture)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry)
	{
		int face, level;

		if (capture.file && entry->epoch == capture.epoch)
			put(GPU_CAPTURE_TEXTURE_DESTROY, &texture, 1, NULL, 0, NULL, 0);
		for (face = 0; face < 6; face++)
			for (level = 0; level < LEVELS; level++)
			{
				free(entry->data[face][level]);
				entry->data[face][level] = NULL;
			}
		entry->live = 0;
	}
	capture.backend.texture_destroy(texture);
}

/* a render target's content size (dynamic resolution) and its sample count are the texture's state: kept with it,
written after its create, and as they come once the file has the texture. A content size that changes inside a
window is dynamic resolution planning from the capturing run's own timing, which no other run repeats. */
static void capture_texture_set_content(gpu_texture texture, uint32_t width, uint32_t height)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry)
	{
		if (capture.file && entry->epoch == capture.epoch)
		{
			uint32_t words[3] = { texture, width, height };

			owner("gpu_texture_set_content");
			if (entry->content_set ? entry->content[0] != width || entry->content[1] != height : width || height)
				incomplete(GPU_CAPTURE_INCOMPLETE_CONTENT_CHANGED, "gpu_texture_set_content");
			put(GPU_CAPTURE_SIMPLE_texture_set_content, words, 3, NULL, 0, NULL, 0);
		}
		entry->content_set = 1;
		entry->content[0] = width;
		entry->content[1] = height;
	}
	capture.backend.texture_set_content(texture, width, height);
}

static void capture_texture_multisample(gpu_texture texture, uint32_t samples)
{
	struct texture_entry *entry = texture_entry(texture);

	if (entry)
	{
		if (capture.file && entry->epoch == capture.epoch)
		{
			uint32_t words[2] = { texture, samples };

			owner("gpu_texture_multisample");
			put(GPU_CAPTURE_SIMPLE_texture_multisample, words, 2, NULL, 0, NULL, 0);
		}
		entry->samples_set = 1;
		entry->samples = samples;
	}
	capture.backend.texture_multisample(texture, samples);
}

static gpu_buffer capture_buffer_create(uint32_t size)
{
	gpu_buffer handle = capture.backend.buffer_create(size);
	struct buffer_entry *entry = table_entry(&capture.buffers, handle, 1);

	if (entry)
	{
		free(entry->written);
		free(entry->page_epoch);
		memset(entry, 0, sizeof(*entry));
		entry->live = 1;
		entry->size = size;
		entry->written = calloc((size >> PAGE_SHIFT) + 1, 1);
		entry->page_epoch = calloc((size >> PAGE_SHIFT) + 1, sizeof(*entry->page_epoch));
		if (!entry->written || !entry->page_epoch)
			entry->live = 0;
		/* made inside a window: its create stays where it happened */
		else if (capture.file)
		{
			uint32_t words[2] = { handle, size };

			uint32_t page;

			owner("gpu_buffer_create");
			entry->epoch = capture.epoch;
			/* nothing of it is from before the window: every write to it is a record where it happened, so a draw
			has no page to reach back for (a write of part of a page would otherwise put the page in the preload,
			before the buffer is made) */
			for (page = 0; page <= size >> PAGE_SHIFT; page++)
				entry->page_epoch[page] = capture.epoch;
			put(GPU_CAPTURE_BUFFER_CREATE, words, 2, NULL, 0, NULL, 0);
		}
	}
	return handle;
}

static void capture_buffer_write(gpu_buffer buffer, uint32_t offset, uint32_t size, const void *data, uint32_t flags)
{
	struct buffer_entry *entry = buffer_entry(buffer);

	if (entry && data && size && offset <= entry->size && size <= entry->size - offset)
	{
		const uint8_t *source = (const uint8_t *)data - offset;
		uint32_t page;

		if (entry->source && entry->source != source)
			entry->source_unknown = 1;
		entry->source = source;
		for (page = offset >> PAGE_SHIFT; page <= (offset + size - 1) >> PAGE_SHIFT; page++)
			entry->written[page] = 1;
		/* a segment the file already has takes the write as it comes; one
		it does not have yet is read from the game's memory when a draw
		first uses it */
		if (capture.file && entry->epoch == capture.epoch)
		{
			uint32_t words[4] = { buffer, offset, size, flags };

			owner("gpu_buffer_write");
			put(GPU_CAPTURE_BUFFER_WRITE, words, 4, NULL, 0, data, size);
			for (page = offset >> PAGE_SHIFT; page <= (offset + size - 1) >> PAGE_SHIFT; page++)
				if ((page << PAGE_SHIFT) >= offset && ((uint64_t)(page + 1) << PAGE_SHIFT) <= (uint64_t)offset + size)
					entry->page_epoch[page] = capture.epoch;
		}
	}
	capture.backend.buffer_write(buffer, offset, size, data, flags);
}

static void capture_stream_reserve(uint32_t vertex_bytes, uint32_t index_bytes)
{
	if (capture.file)
	{
		uint32_t words[2] = { vertex_bytes, index_bytes };

		put(GPU_CAPTURE_STREAM_RESERVE, words, 2, NULL, 0, NULL, 0);
	}
	capture.backend.stream_reserve(vertex_bytes, index_bytes);
}

static uint32_t capture_stream(uint32_t kind, const void *data, uint32_t size, gpu_buffer *buffer)
{
	uint32_t offset = capture.backend.stream(kind, data, size, buffer);

	if (buffer && data)
	{
		struct stream_range *range = &capture.ranges[capture.range_next++ % GPU_CAPTURE_STREAM_RANGES];

		range->buffer = *buffer;
		range->offset = offset;
		range->size = size;
		range->data = data;
		if (capture.file)
		{
			uint32_t words[4] = { kind, size, *buffer, offset };

			owner("gpu_stream");
			put(GPU_CAPTURE_STREAM, words, 4, NULL, 0, data, size);
		}
	}
	return offset;
}

static gpu_shader capture_shader_create(uint32_t stage, const char *source)
{
	gpu_shader handle = capture.backend.shader_create(stage, source);
	struct shader_entry *entry = source ? table_entry(&capture.shaders, handle, 1) : NULL;

	if (entry)
	{
		free(entry->text);
		memset(entry, 0, sizeof(*entry));
		entry->live = 1;
		entry->stage = stage;
		entry->text = strdup(source);
		/* made inside a window: its create stays where it happened */
		if (capture.file && entry->text)
		{
			uint32_t words[3] = { handle, stage, (uint32_t)strlen(source) };

			owner("gpu_shader_create");
			entry->epoch = capture.epoch;
			put(GPU_CAPTURE_SHADER_CREATE, words, 3, NULL, 0, source, words[2]);
		}
	}
	return handle;
}

static void capture_clear(const struct gpu_clear *clear, const struct gpu_rect *rectangles, uint32_t count)
{
	if (capture.file && !(clear && (rectangles || !count) && count < GPU_CAPTURE_CLEAR_RECTS))
		incomplete(GPU_CAPTURE_INCOMPLETE_CLEAR, "gpu_clear");
	if (capture.file && clear && (rectangles || !count) && count < GPU_CAPTURE_CLEAR_RECTS)
	{
		owner("gpu_clear");
		ensure_texture(clear->color_target);
		ensure_texture(clear->depth_target);
		put(GPU_CAPTURE_CLEAR, &count, 1, clear, sizeof(*clear), rectangles, count * (uint32_t)sizeof(*rectangles));
	}
	capture.backend.clear(clear, rectangles, count);
}

static uint32_t capture_draw(const struct gpu_draw *draw, const struct gpu_constant_store *constants,
	const struct gpu_uniforms *uniforms)
{
	uint32_t drawn;

	if (capture.file && draw && constants && uniforms)
	{
		owner("gpu_draw");
		ensure_draw(draw, constants, uniforms);
	}
	drawn = capture.backend.draw(draw, constants, uniforms);
	if (capture.file && draw && constants && uniforms)
	{
		put(GPU_CAPTURE_DRAW, &drawn, 1, draw, sizeof(*draw), NULL, 0);
		capture.end.draws++;
	}
	return drawn;
}

static void capture_visibility_begin(void)
{
	owner("gpu_visibility_begin");
	put(GPU_CAPTURE_VISIBILITY_BEGIN, NULL, 0, NULL, 0, NULL, 0);
	capture.backend.visibility_begin();
}

static void capture_visibility_end(uint32_t slot)
{
	put(GPU_CAPTURE_VISIBILITY_END, &slot, 1, NULL, 0, NULL, 0);
	capture.backend.visibility_end(slot);
}

static uint32_t capture_visibility_result(uint32_t slot, uint32_t *samples)
{
	put(GPU_CAPTURE_VISIBILITY_RESULT, &slot, 1, NULL, 0, NULL, 0);
	return capture.backend.visibility_result(slot, samples);
}

static void capture_flush(void)
{
	put(GPU_CAPTURE_FLUSH, NULL, 0, NULL, 0, NULL, 0);
	capture.backend.flush();
}

/* a present in a timed window: the frame's row (its number, when it began, when its present was called and when the
present returned, on the uptime clock in nanoseconds), as host_render_replay.c writes a replayed frame's */
static void frame_timed(uint64_t present_called)
{
	uint64_t now = gpu_capture_uptime_nanoseconds();

	if (!capture.timing)
		return;
	fprintf(capture.timing, "0,%u,%llu,%llu,%llu,0,0\n", capture.frame, (unsigned long long)capture.frame_began,
		(unsigned long long)present_called, (unsigned long long)now);
	capture.frame_began = now;
	if (capture.frame + 1 >= capture.window_end)
	{
		fclose(capture.timing);
		capture.timing = NULL;
		capture.windows_done++;
	}
}

static void frame_end(void)
{
	capture.frame++;
	if (capture.file)
		capture.end.frames++;
	if (capture.file && capture.frame >= capture.window_end)
		window_close();
	else if (capture.file)
		put_frame();
	window_open_if_due();
}

static uint32_t capture_present(gpu_texture back_buffer)
{
	uint64_t called = capture.timing ? gpu_capture_uptime_nanoseconds() : 0;
	uint32_t due;

	if (capture.file)
	{
		owner("gpu_present");
		ensure_texture(back_buffer);
		put(GPU_CAPTURE_PRESENT, &back_buffer, 1, NULL, 0, NULL, 0);
	}
	due = capture.backend.present(back_buffer);
	frame_timed(called);
	frame_end();
	return due;
}

static uint32_t capture_present_stereo(const struct gpu_stereo_present *present)
{
	uint64_t called = capture.timing ? gpu_capture_uptime_nanoseconds() : 0;
	uint32_t due;

	if (capture.file && present)
	{
		int index;

		for (index = 0; index < 2; index++)
		{
			ensure_texture(present->eye_color[index]);
			ensure_texture(present->eye_depth[index]);
		}
		ensure_texture(present->hud);
		ensure_texture(present->zoom);
		ensure_texture(present->reticle_layer);
		ensure_texture(present->ui);
		for (index = 0; index < HALO_HUD_GROUP_COUNT; index++)
			ensure_texture(present->hud_group[index]);
		put(GPU_CAPTURE_PRESENT_STEREO, NULL, 0, present, sizeof(*present), NULL, 0);
	}
	due = capture.backend.present_stereo(present);
	frame_timed(called);
	frame_end();
	return due;
}

/* ---------- the map load's warm-up: outside any window (a level's loading), so nothing of it is in a file yet */

static void capture_warm_begin(void)
{
	capture.backend.warm_begin();
}

static void capture_pipeline_warm(const struct gpu_pipeline_description *description)
{
	capture.backend.pipeline_warm(description);
}

static void capture_warm_end(void)
{
	capture.backend.warm_end();
}

/* (between frames, before a frame's input is read; the loading screen's accounting, which draws nothing itself) */
static void capture_compile_progress(uint32_t action, struct gpu_compile_progress *progress)
{
	capture.backend.compile_progress(action, progress);
}

/* ---------- the simple records (gpu_capture.h's GPU_CAPTURE_SIMPLE_RECORDS): a call's arguments as words */

static void simple(uint32_t record, const uint32_t *words, uint32_t count, uint32_t textures, int kind, const char *call)
{
	uint32_t argument;

	if (kind == GPU_CAPTURE_GLOBAL)
	{
		capture.globals[record - GPU_CAPTURE_SIMPLE_FIRST].seen = 1;
		capture.globals[record - GPU_CAPTURE_SIMPLE_FIRST].count = (uint8_t)count;
		capture.globals[record - GPU_CAPTURE_SIMPLE_FIRST].textures = (uint8_t)textures;
		memcpy(capture.globals[record - GPU_CAPTURE_SIMPLE_FIRST].words, words, count * sizeof(*words));
	}
	if (!capture.file)
		return;
	owner(call);
	for (argument = 0; argument < count; argument++)
		if (textures & (1u << argument))
			ensure_texture(words[argument]);
	put(record, words, count, NULL, 0, NULL, 0);
}

#define CAPTURE_SIMPLE_MAKE(name, parameters, arguments, textures, kind) \
	static void capture_##name parameters \
	{ \
		uint32_t words[] = { 0, CAPTURE_STRIP arguments }; \
		_Static_assert(sizeof(words) / sizeof(words[0]) - 1 <= 4, "a simple record holds four arguments"); \
		simple(GPU_CAPTURE_SIMPLE_##name, words + 1, sizeof(words) / sizeof(words[0]) - 1, textures, kind, "gpu_" #name); \
		capture.backend.name arguments; \
	}
/* (a TEXTURE one has its function above, with the texture's entry) */
#define CAPTURE_SIMPLE_GPU_CAPTURE_TEXTURE(name, parameters, arguments, textures)
#define CAPTURE_SIMPLE_GPU_CAPTURE_PLAIN(name, parameters, arguments, textures) \
	CAPTURE_SIMPLE_MAKE(name, parameters, arguments, textures, GPU_CAPTURE_PLAIN)
#define CAPTURE_SIMPLE_GPU_CAPTURE_GLOBAL(name, parameters, arguments, textures) \
	CAPTURE_SIMPLE_MAKE(name, parameters, arguments, textures, GPU_CAPTURE_GLOBAL)
#define CAPTURE_SIMPLE_PASTE_(a, b) a##b
#define CAPTURE_SIMPLE_PASTE(a, b) CAPTURE_SIMPLE_PASTE_(a, b)
#define CAPTURE_SIMPLE(name, parameters, arguments, textures, kind, replayed) \
	CAPTURE_SIMPLE_PASTE(CAPTURE_SIMPLE_, kind)(name, parameters, arguments, textures)
GPU_CAPTURE_SIMPLE_RECORDS(CAPTURE_SIMPLE)

/* ---------- the calls with bytes or answers of their own */

static void put_anti_alias_prepare(unsigned method)
{
	/* gpu.h: the area texture's 160x560 texels of two bytes and the search texture's 64x16 of one */
	uint32_t words[5] = { method, capture.anti_alias[method].answer, 0, 0, 0 };
	static uint8_t bytes[1 << 20];
	const char *text = capture.anti_alias[method].text;
	uint32_t at = 0;

	if (text && strlen(text) < sizeof(bytes) / 2)
	{
		words[2] = (uint32_t)strlen(text);
		memcpy(bytes, text, words[2]);
		at = (words[2] + 3) & ~3u;
		memset(bytes + words[2], 0, at - words[2]);
	}
	if (capture.anti_alias[method].area)
	{
		words[3] = GPU_CAPTURE_AREA_BYTES;
		memcpy(bytes + at, capture.anti_alias[method].area, words[3]);
		at += words[3];
	}
	if (capture.anti_alias[method].search)
	{
		words[4] = GPU_CAPTURE_SEARCH_BYTES;
		memcpy(bytes + at, capture.anti_alias[method].search, words[4]);
		at += words[4];
	}
	put(GPU_CAPTURE_ANTI_ALIAS_PREPARE, words, 5, NULL, 0, bytes, at);
}

static uint32_t capture_anti_alias_prepare(uint32_t method, const char *smaa_shader, const void *area_texels,
	const void *search_texels)
{
	uint32_t answer = capture.backend.anti_alias_prepare(method, smaa_shader, area_texels, search_texels);

	if (method < 3)
	{
		free(capture.anti_alias[method].text);
		free(capture.anti_alias[method].area);
		free(capture.anti_alias[method].search);
		capture.anti_alias[method].seen = 1;
		capture.anti_alias[method].answer = answer;
		capture.anti_alias[method].text = smaa_shader ? strdup(smaa_shader) : NULL;
		capture.anti_alias[method].area = area_texels ? malloc(GPU_CAPTURE_AREA_BYTES) : NULL;
		capture.anti_alias[method].search = search_texels ? malloc(GPU_CAPTURE_SEARCH_BYTES) : NULL;
		if (capture.anti_alias[method].area)
			memcpy(capture.anti_alias[method].area, area_texels, GPU_CAPTURE_AREA_BYTES);
		if (capture.anti_alias[method].search)
			memcpy(capture.anti_alias[method].search, search_texels, GPU_CAPTURE_SEARCH_BYTES);
		if (capture.file)
		{
			owner("gpu_anti_alias_prepare");
			put_anti_alias_prepare(method);
		}
	}
	return answer;
}

static void capture_upscale(gpu_texture source, gpu_texture destination, const struct gpu_rect *area, uint32_t anti_alias)
{
	if (capture.file)
	{
		uint32_t words[4] = { source, destination, anti_alias, area != NULL };

		owner("gpu_upscale");
		ensure_texture(source);
		ensure_texture(destination);
		put(GPU_CAPTURE_UPSCALE, words, 4, area, area ? sizeof(*area) : 0, NULL, 0);
	}
	capture.backend.upscale(source, destination, area, anti_alias);
}

static void capture_anti_alias(uint32_t method, gpu_texture target, const struct gpu_rect *rect)
{
	if (capture.file)
	{
		uint32_t words[3] = { method, target, rect != NULL };

		owner("gpu_anti_alias");
		ensure_texture(target);
		put(GPU_CAPTURE_ANTI_ALIAS, words, 3, rect, rect ? sizeof(*rect) : 0, NULL, 0);
	}
	capture.backend.anti_alias(method, target, rect);
}

static void put_frame_context(void)
{
	uint32_t words[3] = { capture.context.scene_class, capture.context.frame_rate, (uint32_t)strlen(capture.context.level) };

	put(GPU_CAPTURE_FRAME_CONTEXT, words, 3, NULL, 0, capture.context.level, words[2]);
}

static void capture_frame_context(uint32_t scene_class, uint32_t frame_rate, const char *level)
{
	capture.context.seen = 1;
	capture.context.scene_class = scene_class;
	capture.context.frame_rate = frame_rate;
	snprintf(capture.context.level, sizeof(capture.context.level), "%s", level ? level : "");
	if (capture.file)
	{
		owner("gpu_frame_context");
		put_frame_context();
	}
	capture.backend.frame_context(scene_class, frame_rate, level);
}

/* (only the window's thread calls it, between calls into the backend, so never inside a preload span, which opens
and closes within one of those calls: the record goes to the frames section) */
void gpu_capture_hold(uint32_t blanks)
{
	if (!capture.file)
		return;
	owner("gpu_capture_hold");
	put(GPU_CAPTURE_HOLD, &blanks, 1, NULL, 0, NULL, 0);
}

static uint32_t capture_soft_depth_warm(void)
{
	uint32_t answer = capture.backend.soft_depth_warm();

	capture.soft_depth_warm.seen = 1;
	capture.soft_depth_warm.answer = answer;
	if (capture.file)
	{
		owner("soft_depth_warm");
		put(GPU_CAPTURE_SOFT_DEPTH_WARM, &answer, 1, NULL, 0, NULL, 0);
	}
	return answer;
}

static uint32_t capture_soft_depth_prepare(gpu_texture depth, const float *values, uint32_t count)
{
	uint32_t answer;

	if (capture.file)
	{
		owner("soft_depth_prepare");
		ensure_texture(depth);
	}
	answer = capture.backend.soft_depth_prepare(depth, values, count);
	if (capture.file)
	{
		uint32_t words[3] = { depth, answer, values ? count : 0 };

		put(GPU_CAPTURE_SOFT_DEPTH_PREPARE, words, 3, NULL, 0, values, words[2] * (uint32_t)sizeof(*values));
	}
	return answer;
}

static void capture_ssao_apply(gpu_texture color, gpu_texture depth, const float *values, uint32_t count)
{
	if (capture.file)
	{
		uint32_t words[3] = { color, depth, values ? count : 0 };

		owner("ssao_apply");
		ensure_texture(color);
		ensure_texture(depth);
		put(GPU_CAPTURE_SSAO_APPLY, words, 3, NULL, 0, values, words[2] * (uint32_t)sizeof(*values));
	}
	capture.backend.ssao_apply(color, depth, values, count);
}

/* a flashlight shadow map for the light draws that follow (0 values end it): the map is a render target the frame
draws first */
static void capture_light_map_bind(gpu_texture map, const float *values, uint32_t count)
{
	if (capture.file)
	{
		uint32_t words[2] = { map, values ? count : 0 };

		owner("light_map_bind");
		if (map)
			ensure_texture(map);
		put(GPU_CAPTURE_LIGHT_MAP_BIND, words, 2, NULL, 0, values, words[1] * (uint32_t)sizeof(*values));
	}
	capture.backend.light_map_bind(map, values, count);
}

/* (a present ends the frame's streams, which a replay's present does too) */
static void capture_stream_frame_end(void)
{
	capture.backend.stream_frame_end();
}

/* ---------- the calls a file cannot hold: one made inside a window is counted, and the window's end record says so */

static void uncaptured(unsigned reason, uint32_t operation, const char *call)
{
	if (!capture.file)
		return;
	if (!capture.end.incomplete_operation)
		capture.end.incomplete_operation = operation + 1;
	incomplete(reason, call);
}

/* traced shadows: their data is sent from the map's load on, which a window would have to reach back for */
static void capture_traced_shadows_data(uint32_t kind, uint32_t id, const void *bytes, uint32_t size)
{
	uncaptured(GPU_CAPTURE_INCOMPLETE_UNSUPPORTED, GPU_OPERATION_traced_shadows_data, "traced_shadows_data");
	capture.backend.traced_shadows_data(kind, id, bytes, size);
}

static void capture_traced_shadows_resolve(gpu_texture color, gpu_texture depth, gpu_texture term, const float *values,
	uint32_t count)
{
	uncaptured(GPU_CAPTURE_INCOMPLETE_UNSUPPORTED, GPU_OPERATION_traced_shadows_resolve, "traced_shadows_resolve");
	capture.backend.traced_shadows_resolve(color, depth, term, values, count);
}

/* the output's layer and size: a replay has the output it was started with */
static int capture_output(void *layer, void *screen, int width, int height)
{
	uncaptured(GPU_CAPTURE_INCOMPLETE_FAILS_WINDOW, GPU_OPERATION_output, "output");
	return capture.backend.output(layer, screen, width, height);
}

static void capture_request_output_cap(int cap)
{
	uncaptured(GPU_CAPTURE_INCOMPLETE_FAILS_WINDOW, GPU_OPERATION_request_output_cap, "request_output_cap");
	capture.backend.request_output_cap(cap);
}

static void capture_output_cap_commit(void)
{
	uncaptured(GPU_CAPTURE_INCOMPLETE_FAILS_WINDOW, GPU_OPERATION_output_cap_commit, "output_cap_commit");
	capture.backend.output_cap_commit();
}

/* ---------- the operations that change nothing in the backend, by their class (gpu_operation.h): each passes
through. visibility_result alone has a function of its own above (a replay asks for the answer where the game did,
which with visibility answers waited for is where the backend commits) */

#define CAPTURE_PASS_F(type, name, parameters, arguments) \
	__attribute__((unused)) static type capture_passed_##name parameters { return capture.backend.name arguments; }
#define CAPTURE_PASS_P(name, parameters, arguments) \
	__attribute__((unused)) static void capture_passed_##name parameters { capture.backend.name arguments; }
#define CAPTURE_PASS_NOT_F(type, name, parameters, arguments)
#define CAPTURE_PASS_NOT_P(name, parameters, arguments)
#define CAPTURE_F_RECORDED CAPTURE_PASS_NOT_F
#define CAPTURE_F_AT_ONCE CAPTURE_PASS_NOT_F
#define CAPTURE_F_PRODUCER CAPTURE_PASS_NOT_F
#define CAPTURE_F_QUERY CAPTURE_PASS_F
#define CAPTURE_F_THREAD_SAFE CAPTURE_PASS_F
#define CAPTURE_F_OTHER_THREAD CAPTURE_PASS_F
#define CAPTURE_P_RECORDED CAPTURE_PASS_NOT_P
#define CAPTURE_P_AT_ONCE CAPTURE_PASS_NOT_P
#define CAPTURE_P_PRODUCER CAPTURE_PASS_NOT_P
#define CAPTURE_P_QUERY CAPTURE_PASS_P
#define CAPTURE_P_THREAD_SAFE CAPTURE_PASS_P
#define CAPTURE_P_OTHER_THREAD CAPTURE_PASS_P
#define CAPTURE_BY_CLASS_F(type, name, parameters, arguments) \
	GPU_OPERATION_BY_CLASS(CAPTURE_F_, name)(type, name, parameters, arguments)
#define CAPTURE_BY_CLASS_P(name, parameters, arguments) GPU_OPERATION_BY_CLASS(CAPTURE_P_, name)(name, parameters, arguments)
GPU_BACKEND_OPERATIONS(CAPTURE_BY_CLASS_F, CAPTURE_BY_CLASS_P)

static void capture_initialize(uint32_t flags, struct gpu_capabilities *capabilities)
{
	capture.backend.initialize(flags, capabilities);
	capture.initialize_flags = flags;
	if (capabilities)
		capture.capabilities = *capabilities;
	window_open_if_due();
}

/* ---------- installing */

void gpu_capture_install(struct gpu_backend *table, const struct gpu_capture_host *host)
{
	const char *at;

	if (!table || !host || !host->frames || capture.installed || ((!host->folder || !*host->folder) && !host->times))
		return;
	memset(&capture, 0, sizeof(capture));
	capture.host = *host;
	snprintf(capture.folder, sizeof(capture.folder), "%s", host->folder ? host->folder : "");
	for (at = host->frames; *at && capture.window_count < WINDOWS;)
	{
		char *end;
		unsigned long first = strtoul(at, &end, 10), count = 1;

		if (end == at)
			break;
		if (*end == '+')
			count = strtoul(end + 1, &end, 10);
		if (count)
		{
			capture.windows[capture.window_count].first = (uint32_t)first;
			capture.windows[capture.window_count].count = (uint32_t)count;
			capture.window_count++;
		}
		at = *end == ',' ? end + 1 : end;
		if (*end && *end != ',')
			break;
	}
	if (!capture.window_count)
	{
		capture_log("render capture: \"%s\" names no frames (\"600+30,1200+30\"); nothing is captured", host->frames);
		return;
	}
	capture.backend = *table;
	/* times alone: only the presents are wrapped, so every other call of the run goes straight to the backend */
	if (host->times)
	{
		table->present = capture_present;
		table->present_stereo = capture_present_stereo;
		capture.installed = 1;
		window_open_if_due();
		capture_log("render capture: timing %u window%s (%s) into %s; nothing is captured", capture.window_count,
			capture.window_count == 1 ? "" : "s", host->frames, host->times);
		return;
	}
	capture.textures.size = sizeof(struct texture_entry);
	capture.buffers.size = sizeof(struct buffer_entry);
	capture.shaders.size = sizeof(struct shader_entry);
	capture.installed = 1;
	/* by class: a RECORDED, AT_ONCE or PRODUCER operation takes its capture_<name>, which must exist; the others
	the function made above that passes through */
#define INSTALL_RECORDED(name) capture_##name
#define INSTALL_AT_ONCE(name) capture_##name
#define INSTALL_PRODUCER(name) capture_##name
#define INSTALL_QUERY(name) capture_passed_##name
#define INSTALL_THREAD_SAFE(name) capture_passed_##name
#define INSTALL_OTHER_THREAD(name) capture_passed_##name
#define INSTALL_FUNCTION(type, name, parameters, arguments) table->name = GPU_OPERATION_BY_CLASS(INSTALL_, name)(name);
#define INSTALL_PROCEDURE(name, parameters, arguments) table->name = GPU_OPERATION_BY_CLASS(INSTALL_, name)(name);
	GPU_BACKEND_OPERATIONS(INSTALL_FUNCTION, INSTALL_PROCEDURE)
#undef INSTALL_FUNCTION
#undef INSTALL_PROCEDURE
	table->initialize = capture_initialize;
	/* the queries with a function of their own */
	table->visibility_result = capture_visibility_result;
	atexit(gpu_capture_finish);
	capture_log("render capture: %u window%s (%s) into %s", capture.window_count, capture.window_count == 1 ? "" : "s",
		host->frames, capture.folder);
}

#endif
