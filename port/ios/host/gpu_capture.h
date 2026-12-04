/*
GPU_CAPTURE.H

Capture and replay at the backend table's boundary (builds configured with
HALO_RENDER_CAPTURE, which HALO_RENDER_VALIDATION includes): a window of
frames, as the calls the Direct3D front end and the host made into the GPU
backend, written to a file that a backend can be driven from again without
the game.

A capture file holds one window and everything its frames need, and nothing
else, in two sections. The preload section has what the window reaches back
for: each texture, shader and page of mirrored vertex memory made before the
window, written the first time a call in the window uses it, with the
contents it has then, and the state set before the window that still holds
(the upscaler, the anti-aliasing setup, the frame context). A replay plays
the whole preload before the first frame, as the game's map load did that
work before the window. The frames section has the window's calls in order;
what the game creates or uploads inside the window stays where it happened.

What a file does not hold is what earlier frames drew into render targets: a
replay's targets start empty, so the first frames of a window can differ
from the game's where a draw reads a target an earlier frame filled (the
water's ripples, a zoom's blur). tools/render_replay.py measures how many
frames that lasts (a stream's lead-in).

Every operation of the backend table is recorded, tracked as state, passed
(it changes nothing a replay needs) or counted: a window in which a call was
made that the file cannot hold says so in its end record
(GPU_CAPTURE_INCOMPLETE_*), and such a file is not used for a benchmark or a
picture check. gpu_capture.c's functions follow gpu_operation.h's classes: a
RECORDED, AT_ONCE or PRODUCER operation without a capture function of its own
does not compile.

A recording run has the encode queue off (debug.encode_thread = "off"): with
it on, the bytes a call points to are the queue's copy, not the game's
memory, and calls arrive from two threads.

A capture belongs to the backend it was made on: its shaders are in that
backend's language, and its draws were built for that backend's
capabilities (BGRA vertex colors, a base vertex, fans). A replay refuses a
capture whose capabilities differ from the backend's.

Captures contain the game's own data (its textures and models). They are
never kept in the repository.

Host only, 64-bit.
*/

#ifndef __HALO_GPU_CAPTURE_H
#define __HALO_GPU_CAPTURE_H

#include <stddef.h>
#include <stdint.h>
#include "gpu_backend.h"

#define GPU_CAPTURE_MAGIC "VISRCAP"
enum { GPU_CAPTURE_FORMAT = 2 };

/* a file: this header and its text, the preload section's records,
GPU_CAPTURE_FRAMES_BEGIN, the frames section's records, GPU_CAPTURE_END; gzip-compressed, as three members one after
another (the header, the preload, the frames), which zlib reads as one stream */
struct gpu_capture_header
{
	char magic[8];
	uint32_t format;
	/* tools/gpu_interface_hash.py: gpu.h and the headers it includes, and
	the front end's sources, as they were when the capture was made */
	uint32_t interface_hash, front_end_hash;
	/* the sizes of the structs the records hold, a second check on the same */
	uint32_t draw_size, uniforms_size, stereo_size, description_size, clear_size, capabilities_size;
	uint32_t initialize_flags;
	struct gpu_capabilities capabilities;
	/* the window: its first frame (presents before it) and how many */
	uint32_t first_frame, frame_count;
	char guest_sha256[68];
	char label[64];
	/* the bytes of text after the header, padded to a multiple of four: lines of "key=value" (gpu_capture_host's
	describe gives the build, the device, the output and the settings the backend reads itself; the capture adds
	"records=" and "incomplete=", the names of this build's record kinds and incomplete reasons in number order,
	separated by commas, so a tool can read a file without this header) */
	uint32_t text_size;
};

/* a record: its operation, the bytes of payload after it (a multiple of 4) */
struct gpu_capture_record
{
	uint32_t operation, size;
};

/* The operations whose arguments are all numbers and handles, each with a record of those arguments as words:
R(name, parameters, arguments, textures, kind, replayed).
- textures: bit i set when argument i is a texture handle, which the capture writes first and a replay maps;
- kind: GPU_CAPTURE_PLAIN, a call in the window; GPU_CAPTURE_GLOBAL, state that holds until it is set again, so the
  capture remembers the last call from the run's start and writes it into a window's preload; GPU_CAPTURE_TEXTURE,
  state of the texture that is its first argument, remembered with the texture and written after its create;
- replayed: the arguments a replay calls the operation with, T(i) for argument i as a mapped texture and W(i) as it is.
gpu_capture.c makes each PLAIN and GLOBAL one's capture function from the row, and gpu_replay.c each one's replay. */
enum { GPU_CAPTURE_PLAIN, GPU_CAPTURE_GLOBAL, GPU_CAPTURE_TEXTURE };
#define GPU_CAPTURE_SIMPLE_RECORDS(R) \
	R(texture_set_content, (gpu_texture texture, uint32_t width, uint32_t height), (texture, width, height), 1, \
		GPU_CAPTURE_TEXTURE, (T(0), W(1), W(2))) \
	R(texture_multisample, (gpu_texture texture, uint32_t samples), (texture, samples), 1, GPU_CAPTURE_TEXTURE, \
		(T(0), W(1))) \
	R(companion_set, (gpu_texture target), (target), 1, GPU_CAPTURE_GLOBAL, (T(0))) \
	R(frame_start, (void), (), 0, GPU_CAPTURE_PLAIN, ()) \
	R(soft_depth_finish, (void), (), 0, GPU_CAPTURE_PLAIN, ()) \
	R(ssao_warm, (void), (), 0, GPU_CAPTURE_GLOBAL, ()) \
	R(set_upscaler, (int metalfx), (metalfx), 0, GPU_CAPTURE_GLOBAL, ((int)W(0))) \
	R(set_crt, (int enabled), (enabled), 0, GPU_CAPTURE_GLOBAL, ((int)W(0))) \
	R(benchmark_realtime, (int on), (on), 0, GPU_CAPTURE_GLOBAL, ((int)W(0)))

/* each operation's payload: words (uint32_t), then a struct or bytes where named */
enum
{
	GPU_CAPTURE_END = 1,
	GPU_CAPTURE_TEXTURE_CREATE,      /* handle; struct gpu_texture_description */
	GPU_CAPTURE_TEXTURE_UPLOAD,      /* handle, face, level, size; bytes */
	GPU_CAPTURE_TEXTURE_COPY_LEVEL,  /* source, destination, level */
	GPU_CAPTURE_TEXTURE_MIPMAPS,     /* handle, base level */
	GPU_CAPTURE_TEXTURE_DESTROY,     /* handle */
	GPU_CAPTURE_BUFFER_CREATE,       /* handle, size */
	GPU_CAPTURE_BUFFER_WRITE,        /* handle, offset, size, flags; bytes */
	GPU_CAPTURE_STREAM_RESERVE,      /* vertex bytes, index bytes */
	GPU_CAPTURE_STREAM,              /* kind, size, the buffer and offset the backend gave; bytes */
	GPU_CAPTURE_SHADER_CREATE,       /* handle, stage, size; text without its terminator */
	GPU_CAPTURE_CONSTANTS,           /* count; count times: register, four floats */
	GPU_CAPTURE_UNIFORMS,            /* struct gpu_uniforms */
	GPU_CAPTURE_CLEAR,               /* count; struct gpu_clear; count struct gpu_rect */
	GPU_CAPTURE_DRAW,                /* the backend's result; struct gpu_draw */
	GPU_CAPTURE_VISIBILITY_BEGIN,
	GPU_CAPTURE_VISIBILITY_END,      /* slot */
	GPU_CAPTURE_VISIBILITY_RESULT,   /* slot */
	GPU_CAPTURE_FLUSH,
	GPU_CAPTURE_PRESENT,             /* back buffer */
	GPU_CAPTURE_PRESENT_STEREO,      /* struct gpu_stereo_present */
	GPU_CAPTURE_TEXTURE_COPY_RECTS,  /* source, count; count struct gpu_texture_copy */
	GPU_CAPTURE_FRAMES_BEGIN,        /* the preload section ends and the frames section starts */
	GPU_CAPTURE_FRAME,               /* a frame starts: its number, nanoseconds since the window opened (low, high) */
	GPU_CAPTURE_ANTI_ALIAS_PREPARE,  /* method, the backend's answer, text size, area size, search size; text, area, search */
	GPU_CAPTURE_UPSCALE,             /* source, destination, anti_alias, 1 with an area; struct gpu_rect */
	GPU_CAPTURE_ANTI_ALIAS,          /* method, target, 1 with a rectangle; struct gpu_rect */
	GPU_CAPTURE_SOFT_DEPTH_PREPARE,  /* depth, the backend's answer, count; count floats */
	GPU_CAPTURE_SSAO_APPLY,          /* color, depth, count; count floats */
	GPU_CAPTURE_FRAME_CONTEXT,       /* scene class, frame rate, size; the level's name without its terminator */
	GPU_CAPTURE_SOFT_DEPTH_WARM,     /* the backend's answer */
	/* GPU_CAPTURE_SIMPLE_RECORDS, one each: the operation's arguments as words */
	GPU_CAPTURE_SIMPLE_FIRST,
	GPU_CAPTURE_SIMPLE_BEFORE = GPU_CAPTURE_SIMPLE_FIRST - 1,
#define GPU_CAPTURE_SIMPLE_NUMBER(name, parameters, arguments, textures, kind, replayed) GPU_CAPTURE_SIMPLE_##name,
	GPU_CAPTURE_SIMPLE_RECORDS(GPU_CAPTURE_SIMPLE_NUMBER)
#undef GPU_CAPTURE_SIMPLE_NUMBER
	GPU_CAPTURE_OPERATION_COUNT
};

/* the record kinds' names in number order, for the header's text ("records=") */
#define GPU_CAPTURE_SIMPLE_NAME(name, parameters, arguments, textures, kind, replayed) "," #name
#define GPU_CAPTURE_RECORD_NAMES \
	",end,texture_create,texture_upload,texture_copy_level,texture_generate_mipmaps,texture_destroy,buffer_create," \
	"buffer_write,stream_reserve,stream,shader_create,constants,uniforms,clear,draw,visibility_begin,visibility_end," \
	"visibility_result,flush,present,present_stereo,texture_copy_rects,frames_begin,frame,anti_alias_prepare,upscale," \
	"anti_alias,soft_depth_prepare,ssao_apply,frame_context,soft_depth_warm" \
	GPU_CAPTURE_SIMPLE_RECORDS(GPU_CAPTURE_SIMPLE_NAME)

/* GPU_CAPTURE_END's payload: what the window held, and what it could not hold */
enum
{
	/* a call was made in the window that has no record yet (traced shadows) */
	GPU_CAPTURE_INCOMPLETE_UNSUPPORTED,
	/* a call was made in the window that a replay cannot follow (the output changed) */
	GPU_CAPTURE_INCOMPLETE_FAILS_WINDOW,
	/* a mirror segment's pages could not be read: its writes came from two places in the game's memory */
	GPU_CAPTURE_INCOMPLETE_SOURCE_UNKNOWN,
	/* a clear with too many rectangles, or without its arguments, was left out */
	GPU_CAPTURE_INCOMPLETE_CLEAR,
	/* a recorded call came from a thread other than the window's (the encode queue was on) */
	GPU_CAPTURE_INCOMPLETE_SECOND_THREAD,
	/* a render target's content size changed in the window: dynamic resolution was planning under the capture's cost */
	GPU_CAPTURE_INCOMPLETE_CONTENT_CHANGED,
	/* the file could not be written whole */
	GPU_CAPTURE_INCOMPLETE_WRITE,
	/* the run ended inside the window */
	GPU_CAPTURE_INCOMPLETE_CUT_SHORT,
	GPU_CAPTURE_INCOMPLETE_REASONS
};
#define GPU_CAPTURE_INCOMPLETE_NAMES \
	"unsupported-call,output-changed,segment-source-unknown,clear-left-out,second-thread,content-size-changed," \
	"write-failed,cut-short"

struct gpu_capture_end
{
	uint32_t frames, draws;
	/* records and their bytes by section (0 the preload, 1 the frames) */
	uint32_t records[2];
	uint64_t bytes[2];
	/* the stream's identity: the CRC-32 of the preload's records in the high half and of the frames' in the low */
	uint64_t stream;
	uint32_t incomplete[GPU_CAPTURE_INCOMPLETE_REASONS];
	/* the first operation (enum gpu_operation, plus one) counted as unsupported or as failing the window; 0 for none */
	uint32_t incomplete_operation;
	uint32_t pad;
};

/* a record's payload is at most this (a 2048x2048 level is 16 MB) */
enum { GPU_CAPTURE_RECORD_LIMIT = 1 << 28 };

/* ---------- capturing */

struct gpu_capture_host
{
	void (*log)(const char *line);
	/* where the files go: FOLDER/frames-NNNNN.capture, NNNNN the window's first frame */
	const char *folder;
	/* the windows: "600+30,1200+30" is 30 frames from frame 600 and 30 from 1200 */
	const char *frames;
	uint32_t interface_hash, front_end_hash;
	const char *guest_sha256, *label;
	/* a window opens: the header's text ("key=value" lines), written into text; NULL for none */
	void (*describe)(char *text, size_t size);
	/* a file's path: nothing is captured, and each frame of the windows gets a row there instead, as
	host_render_replay.c's timing.csv has them (pass 0; frame; when it began, when its present was called and when
	the present returned, the uptime clock's nanoseconds; 0; 0): the times of a run of the game, to set beside a
	replay's. NULL to capture */
	const char *times;
};

/* replaces every function of table with one that records the call while a
window is open and then calls the function it replaced; does nothing without
a folder and a window */
void gpu_capture_install(struct gpu_backend *table, const struct gpu_capture_host *host);
/* closes an open window's file (the process is exiting) */
void gpu_capture_finish(void);

/* ---------- replaying */

/* what a replay is asked to change in the stream (the fuzzer): called with
each record before it is played; it may change the payload in place (never
its size). Returns nonzero if it changed anything */
typedef int gpu_replay_mutate(void *context, uint32_t operation, uint32_t *payload, uint32_t size);

/* one replayed frame, for a host that times it */
struct gpu_replay_frame
{
	uint32_t frame, draws;
	/* the uptime clock (nanoseconds) when the frame's first record was played, when its present was called and when
	the present returned */
	uint64_t began, present_called, ended;
	/* the calling thread's CPU time from began to present_called, the host's frame callback left out: the backend's
	work for the frame's calls */
	uint64_t cpu_nanoseconds;
};

struct gpu_replay_host
{
	void (*log)(const char *line);
	void *context;
	/* the flags the backend is initialized with, from the capture's */
	uint32_t (*initialize_flags)(void *context, uint32_t captured);
	/* before each present: the frame's number and its pictures (one, or a
	stereo frame's two eyes), with their sizes */
	void (*frame)(void *context, uint32_t frame, const gpu_texture *pictures, const uint32_t (*sizes)[2], uint32_t count);
	/* a frame starts (its GPU_CAPTURE_FRAME record), and its present has returned; pass counts the times the frames
	section has been played, from 0. NULL for none */
	void (*frame_begin)(void *context, uint32_t pass, uint32_t frame);
	void (*frame_end)(void *context, uint32_t pass, const struct gpu_replay_frame *frame);
	/* how many times the frames section is played (0: once). Before each pass after the first, what the window
	changed of the preload's resources is put back: a texture or buffer the window destroyed is made again, and one
	it wrote to gets the preload's contents again. Render targets keep what the last pass drew. */
	uint32_t passes;
	gpu_replay_mutate *mutate;
	/* after each mutated record was played, or refused by the reader
	(refused nonzero): the fuzzer asks the validator whether it objected */
	void (*mutated)(void *context, uint32_t operation, int refused);
	/* this build's hashes; a capture with another interface hash is refused
	unless force, one with another front end hash is played with a warning */
	uint32_t interface_hash, front_end_hash;
	int force;
};

struct gpu_replay_result
{
	uint32_t frames, records, draws, draws_skipped, mutated;
	/* handles and streamed ranges the file used and never made, draws the backend answered otherwise than in the
	recording run, and prepare calls answered otherwise: each should be 0 */
	uint32_t unmapped, draw_results_differ, answers_differ;
	/* the file's end record (zeros when it has none) */
	struct gpu_capture_end end;
	/* 1: the front end's sources have changed since the capture was made */
	int stale_front_end;
	char error[256];
};

/* reads a file's header: 0, or -1 with why in error. text (may be NULL) gets the header's text, cut to text_size
with its terminator */
int gpu_replay_header(const char *path, struct gpu_capture_header *header, char *text, size_t text_size, char *error,
	size_t size);
/* initializes backend and plays the file into it: 0 when the whole file
played, -1 (with result->error) when it was refused or is malformed; a
malformed record stops the replay without being played */
int gpu_replay_run(const char *path, const struct gpu_backend *backend, const struct gpu_replay_host *host,
	struct gpu_replay_result *result);

#endif
