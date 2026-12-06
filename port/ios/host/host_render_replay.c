/*
HOST_RENDER_REPLAY.C

A capture replayed in the app, with no game (builds configured with
HALO_RENDER_CAPTURE; gpu_capture.h): started with HALO_RENDER_REPLAY naming
a capture file, the host makes the window the game would, initializes the
backend the capture was made on, plays the file into it through the same
entry points the game calls (so a build with the validator checks every
call), saves each frame's picture or its times, and exits.

  HALO_RENDER_REPLAY        the capture file
  HALO_RENDER_REPLAY_OUT    the folder for the results (default render-replay, in the data folder):
                            frameNNNNN.png as debug.screenshot_every names them (-left and -right for a
                            stereo frame's eyes), frames.txt with each picture's size and hash, timing.csv,
                            result.txt
  HALO_RENDER_REPLAY_MODE   "step" (the default): fixed timestep, the backend's own pacing off, visibility answers
                            waited for, each frame's picture read back and hashed: for picture checks.
                            "serial": the same with no picture read back: the command buffers a fixed-timestep run
                            of the game commits, for GPU time compared frame by frame with such a run. Where the
                            game held a frame for its frame rate (a hold record), a serial replay waits as many of
                            the game's vertical blanks (vertical_blank_clock.h) before the present; result.txt's
                            holds and held_blanks count them. The
                            backend's pacing is off, not the display's: on an iPhone or iPad the layer still hands
                            out drawables at the display's refresh (an iPad Air 4 ran both a serial replay and a
                            fixed-timestep run of the game at one frame each 16.67 ms), so neither is unpaced there.
                            "paced": presents paced as the game's are, visibility answers not waited for, and each
                            frame started at the rate HALO_RENDER_REPLAY_RATE gives: GPU time as overlapped,
                            presented frames cost it.
  HALO_RENDER_REPLAY_PASSES how many times the window is played (default 1 for step, 3 otherwise). A timed mode's
                            first pass compiles every pipeline the window needs and is not for measuring.
  HALO_RENDER_REPLAY_RATE   paced: frames a second the frames start at (default the frame rate cap in force when
                            there is one, else 60; a rate other than that cap is refused)
  HALO_RENDER_REPLAY_FRAME_RATE  the frame rate cap the backend holds frames to (host_frame_rate_profile), as the
                            game's display.frame_rate or profile set it: "recorded" (the default: the capture's
                            frame_rate line, so a replay paces as the recorded run did), "display", "unlimited" or
                            1 to 1000; anything else is refused. A step replay asks for none. A run capped under the
                            display's rate leaves its GPU idle part of each frame, which changes what each frame
                            costs (an A10X iPad at 30 frames a second). result.txt's frame_rate and rate lines say
                            what the replay used.
  HALO_RENDER_REPLAY_SHOTS  "all" (the default), "last" (only the window's last frame), "hashes" (frames.txt and no
                            picture files) or "none"; step only
  HALO_RENDER_REPLAY_FORCE  1: play a capture made against another gpu.h
  HALO_RENDER_REPLAY_FUZZ   SEED:EVERY: one record in EVERY is replaced by a call that is always wrong
                            (gpu_replay_fuzz.h), each written to fuzz.log before it is played; with
                            HALO_RENDER_VALIDATION=reject the validator must keep every one from the backend

The exit status: 0 when the file played to its end (and, fuzzing, every
mutation was refused), 1 when it was refused or malformed, 2 when a mutation
reached the backend.
*/

#include "ios_host.h"
#include "host.h"
#include "renderer_build.h"

#include <TargetConditionals.h>

#if HALO_RENDER_CAPTURE

#include "gpu_capture.h"
#if HALO_RENDER_VALIDATION
#include "gpu_replay_fuzz.h"
#include "gpu_validate.h"
#endif
#include "host_config.h"
#include "capture_settings.h"
#include "../../linux/src/vertical_blank_clock.h"
#include "png_write.h"
#include "gpu_interface_hash.h"

#include <SDL3/SDL.h>
#include <mach/mach_time.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

void platform_log(const char *format, ...) __attribute__((format(printf, 1, 2)));
uint32_t host_sdl_create_window(const char *title, int width, int height, int64_t flags);
uint32_t host_sdl_gl_create_context(uint32_t window);
int host_sdl_gl_make_current(uint32_t window, uint32_t context);

static struct
{
	char out[1024];
	int shots;                  /* 0 none, 1 last, 2 all, 3 hashes alone */
	int metal;
	uint32_t last_frame;
	FILE *frames, *fuzz_log, *timing;
	enum { MODE_STEP, MODE_SERIAL, MODE_PACED } mode;
	uint32_t passes;
	double rate;
	/* the frame rate cap to hold frames to (capture_frame_rate), applied at the first frame */
	int frame_rate, frame_rate_applied;
	/* serial: the game's holds for its frame rate, on the game's own vertical blank clock (vertical_blank_clock.h):
	the clock starts at a pass's first hold, and each hold after waits as many blanks after the one before as the
	game did */
	struct vertical_blank_clock blank_clock;
	unsigned long blank_since, holds, held_blanks;
	int blank_started;
	/* paced: when the pass's first frame started (the uptime clock, nanoseconds) and that frame's number */
	uint64_t pass_started;
	uint32_t pass_first_frame, pass_now;
#if HALO_RENDER_VALIDATION
	struct gpu_replay_fuzz fuzz;
#endif
	int fuzzing;
	unsigned long failures_before, holes, refused_by_reader, mutated;
	unsigned char *pixels;
	size_t pixels_size;
} replay;

void host_render_replay(void) __attribute__((noreturn));

int host_render_replay_requested(void)
{
	const char *path = getenv("HALO_RENDER_REPLAY");

	return path && *path;
}

static void replay_log(const char *line)
{
	platform_log("%s", line);
}

static uint32_t replay_flags(void *context, uint32_t captured)
{
	uint32_t flags = captured & 0xffffu;

	(void)context;
	/* no worker compiles, no frame counter, no frame rate cap from the launch's flags, in every mode (the recorded
	run's cap is asked for at the first frame: capture_replay_pacing) */
	flags &= ~(uint32_t)(GPU_INITIALIZE_ASYNC_SHADERS | GPU_INITIALIZE_FRAME_COUNTER | GPU_INITIALIZE_PACING_ANY_RATE |
		GPU_INITIALIZE_METAL);
	flags |= replay.metal ? GPU_INITIALIZE_METAL : 0;
	/* step and serial: the backend's pacing off (an iPhone's or iPad's layer still holds presents to the display's
	refresh), and visibility answers wait for the GPU, as a deterministic run's do; paced: the backend paces its
	presents and answers visibility from what has completed */
	if (replay.mode == MODE_PACED)
		flags &= ~(uint32_t)(GPU_INITIALIZE_FIXED_TIMESTEP | GPU_INITIALIZE_PACING_OFF);
	else
		flags |= GPU_INITIALIZE_FIXED_TIMESTEP | GPU_INITIALIZE_PACING_OFF;
	return flags;
}

static uint64_t hash_pixels(const unsigned char *pixels, size_t size)
{
	uint64_t hash = 14695981039346656037ull;
	size_t index;

	for (index = 0; index < size; index++)
		hash = (hash ^ pixels[index]) * 1099511628211ull;
	return hash;
}

static void replay_frame(void *context, uint32_t frame, const gpu_texture *pictures, const uint32_t (*sizes)[2], uint32_t count)
{
	uint32_t index;

	(void)context;
	SDL_PumpEvents();
	/* pictures are read back in step mode alone (a readback commits and waits), and of the last pass */
	if (!replay.shots || replay.fuzzing || replay.mode != MODE_STEP || replay.pass_now + 1 != replay.passes)
		return;
	for (index = 0; index < count; index++)
	{
		size_t size = (size_t)sizes[index][0] * sizes[index][1] * 4;
		const char *suffix = count == 1 ? "" : index ? "-right" : "-left";

		if (!pictures[index] || !size || size > (1u << 28))
			continue;
		if (size > replay.pixels_size)
		{
			free(replay.pixels);
			replay.pixels = malloc(size);
			replay.pixels_size = replay.pixels ? size : 0;
		}
		if (!replay.pixels || !gpu_texture_read(pictures[index], replay.pixels, (uint32_t)size))
		{
			platform_log("render replay: frame %u's picture cannot be read", frame);
			continue;
		}
		if (replay.frames)
			fprintf(replay.frames, "frame%05u%s %ux%u %016llx\n", frame, suffix, sizes[index][0], sizes[index][1],
				(unsigned long long)hash_pixels(replay.pixels, size));
		if (replay.shots == 2 || (replay.shots == 1 && frame == replay.last_frame))
		{
			char path[1200];

			/* as d3d8_device.c's screenshot_file writes a frame */
			snprintf(path, sizeof(path), "%s/frame%05u%s.png", replay.out, frame, suffix);
			png_write_bgra(path, replay.pixels, sizes[index][0], sizes[index][1], (unsigned long)sizes[index][0] * 4);
		}
	}
}

/* a frame starts. paced: at its place in the pass, 1 / rate after the frame before it; a frame that is late starts at
once, and the frames after it keep their places */
static void replay_frame_begin(void *context, uint32_t pass, uint32_t frame)
{
	(void)context;
	/* the recorded run's frame rate cap (capture_replay_pacing), once the backend is up: the capture's initialize
	carries the launch's flags, and a profile's cap came later, as it does here */
	capture_frame_rate_apply(&replay.frame_rate_applied, replay.frame_rate, host_frame_rate_profile);
	if (pass != replay.pass_now || !replay.pass_started)
	{
		replay.blank_started = 0;
		replay.pass_now = pass;
		replay.pass_started = gpu_capture_uptime_nanoseconds();
		replay.pass_first_frame = frame;
	}
	if (replay.mode == MODE_PACED && replay.rate > 0.0)
	{
		uint64_t due = replay.pass_started + (uint64_t)((double)(frame - replay.pass_first_frame) * 1e9 / replay.rate);
		uint64_t now = gpu_capture_uptime_nanoseconds();

		if (due > now)
		{
			struct timespec wait = { (time_t)((due - now) / 1000000000ull), (long)((due - now) % 1000000000ull) };

			nanosleep(&wait, NULL);
		}
	}
}

/* a hold record: serial waits the blanks the game waited, before the present (step and paced do not: step reads
every picture back, paced keeps its own rate) */
static void replay_hold(void *context, uint32_t blanks)
{
	(void)context;
	replay.holds++;
	if (replay.mode != MODE_SERIAL)
		return;
	if (!replay.blank_started)
	{
		replay.blank_started = 1;
		vertical_blank_clock_start(&replay.blank_clock);
		replay.blank_since = replay.blank_clock.count;
		return;
	}
	replay.held_blanks += blanks;
	replay.blank_since = vertical_blank_clock_hold(&replay.blank_clock, replay.blank_since, blanks);
}

static void replay_frame_end(void *context, uint32_t pass, const struct gpu_replay_frame *frame)
{
	(void)context;
	if (replay.timing)
		fprintf(replay.timing, "%u,%u,%llu,%llu,%llu,%llu,%u\n", pass, frame->frame, (unsigned long long)frame->began,
			(unsigned long long)frame->present_called, (unsigned long long)frame->ended,
			(unsigned long long)frame->cpu_nanoseconds, frame->draws);
}

#if HALO_RENDER_VALIDATION
static int replay_mutate(void *context, uint32_t operation, uint32_t *payload, uint32_t size)
{
	int changed = gpu_replay_fuzz_mutate(context, operation, payload, size);

	if (changed)
	{
		replay.failures_before = gpu_validation_failures();
		/* on disk before the call is made: a crash leaves its cause as the last line */
		if (replay.fuzz_log)
		{
			fprintf(replay.fuzz_log, "mutation %u: operation %u: %s\n", replay.fuzz.mutations, operation, replay.fuzz.last);
			fflush(replay.fuzz_log);
			fsync(fileno(replay.fuzz_log));
		}
	}
	return changed;
}

static void replay_mutated(void *context, uint32_t operation, int refused)
{
	(void)context;
	replay.mutated++;
	if (refused)
		replay.refused_by_reader++;
	else if (gpu_validation_failures() == replay.failures_before)
	{
		replay.holes++;
		platform_log("render replay: fuzz: NOT REFUSED: %s (operation %u) reached the backend", replay.fuzz.last, operation);
		if (replay.fuzz_log)
			fprintf(replay.fuzz_log, "  NOT REFUSED\n");
	}
}
#endif

static void config_read(void *context, const char *name, char *out, size_t size)
{
	(void)context;
	host_config_string(name, "", out, size);
}

static void settings_report(void *context, const char *name, const char *recorded, const char *now)
{
	(void)context;
	platform_log("render replay: %s was \"%s\" when the capture was made and is \"%s\" here", name, recorded, now);
}

/* the header's settings against this launch, as the backend uses each (capture_settings.h): how many differ, each
logged */
static unsigned settings_differ(const char *text)
{
	return capture_settings_differ(text, config_read, NULL, settings_report);
}

/* The window's drawable made the size the capture's was (the header's drawable=WIDTHxHEIGHT line), where the window
can be resized: the present pass fills the drawable, so a smaller one is less work than the game did. Answers whether
the two are equal at the end; a capture without the line passes. */
static int drawable_matched(const char *text)
{
	const char *line = strstr(text, "drawable=");
	float now[2] = { 0, 0 };
	int recorded[2], width, height, attempt;

	if (!line || sscanf(line, "drawable=%dx%d", &recorded[0], &recorded[1]) != 2 || recorded[0] <= 0 || recorded[1] <= 0)
		return 1;
	for (attempt = 0; attempt < 3; attempt++)
	{
		SDL_PumpEvents();
		host_picture_drawable(&now[0], &now[1]);
		if ((int)now[0] == recorded[0] && (int)now[1] == recorded[1])
			return 1;
		if (now[0] < 1 || now[1] < 1 || !SDL_GetWindowSize(host_sdl_window(), &width, &height))
			break;
		SDL_SetWindowSize(host_sdl_window(), (int)lroundf((float)width * (float)recorded[0] / now[0]),
			(int)lroundf((float)height * (float)recorded[1] / now[1]));
		SDL_SyncWindow(host_sdl_window());
	}
	platform_log("render replay: the drawable was %dx%d when the capture was made and is %dx%d here", recorded[0], recorded[1],
		(int)now[0], (int)now[1]);
	return 0;
}

#define REPLAY_FUNCTION(type, name, parameters, arguments) .name = gpu_##name,
#define REPLAY_PROCEDURE(name, parameters, arguments) .name = gpu_##name,
#define REPLAY_SIDE_DECLARED_F(type, name, parameters, arguments) type host_gpu_##name parameters;
#define REPLAY_SIDE_DECLARED_P(name, parameters, arguments) void host_gpu_##name parameters;
#define REPLAY_SIDE_FUNCTION(type, name, parameters, arguments) .name = host_gpu_##name,
#define REPLAY_SIDE_PROCEDURE(name, parameters, arguments) .name = host_gpu_##name,
GPU_HOST_SIDE_OPERATIONS(REPLAY_SIDE_DECLARED_F, REPLAY_SIDE_DECLARED_P)
/* gpu.h's entry points and the side operations' host_gpu_<name> (host_gpu_dispatch.c), as the guest's imports reach
them; stream_frame_end is the dispatch's own call before a present, so the replay never makes it */
static const struct gpu_backend entry_points = { GPU_ENTRY_POINTS(REPLAY_FUNCTION, REPLAY_PROCEDURE)
	GPU_HOST_SIDE_OPERATIONS(REPLAY_SIDE_FUNCTION, REPLAY_SIDE_PROCEDURE) };

void host_render_replay(void)
{
	const char *path = getenv("HALO_RENDER_REPLAY"), *out = getenv("HALO_RENDER_REPLAY_OUT"), *shots = getenv("HALO_RENDER_REPLAY_SHOTS");
	const char *fuzz = getenv("HALO_RENDER_REPLAY_FUZZ"), *force = getenv("HALO_RENDER_REPLAY_FORCE");
	const char *mode = getenv("HALO_RENDER_REPLAY_MODE"), *passes = getenv("HALO_RENDER_REPLAY_PASSES");
	const char *rate = getenv("HALO_RENDER_REPLAY_RATE");
	struct gpu_replay_host host = { .log = replay_log, .initialize_flags = replay_flags, .frame = replay_frame,
		.frame_begin = replay_frame_begin, .frame_end = replay_frame_end, .hold = replay_hold, .interface_hash = GPU_INTERFACE_HASH,
		.front_end_hash = GPU_FRONT_END_HASH, .force = force && *force == '1' };
	static char text[16384];
	unsigned differ = 0;
	float drawable[2] = { 0, 0 };
	struct gpu_replay_result result;
	struct gpu_capture_header header;
	mach_timebase_info_data_t timebase;
	uint64_t started;
	char error[256], name[1200];
	uint32_t window;
	double seconds;
	int status;
	FILE *file;

	snprintf(replay.out, sizeof(replay.out), "%s", out && *out ? out : "render-replay");
	mkdir(replay.out, 0755);
	replay.shots = !shots || !strcmp(shots, "all") ? 2 : !strcmp(shots, "last") ? 1 : !strcmp(shots, "hashes") ? 3 : 0;
	memset(&result, 0, sizeof(result));
	replay.mode = mode && !strcmp(mode, "serial") ? MODE_SERIAL : mode && !strcmp(mode, "paced") ? MODE_PACED : MODE_STEP;
	replay.passes = passes && atoi(passes) > 0 ? (uint32_t)atoi(passes) : replay.mode == MODE_STEP ? 1 : 3;
	replay.frame_rate = CAPTURE_NO_FRAME_RATE;
	replay.rate = 60.0;
	host.passes = replay.passes;
	status = gpu_replay_header(path, &header, text, sizeof(text), error, sizeof(error));
	if (status)
	{
		snprintf(result.error, sizeof(result.error), "%s", error);
		goto report;
	}
	replay.metal = header.capabilities.shader_language == GPU_SHADER_LANGUAGE_MSL;
	{
		struct capture_replay_pacing pacing;
		const char *pacing_error = capture_replay_pacing(text, getenv("HALO_RENDER_REPLAY_FRAME_RATE"), rate,
			replay.mode == MODE_STEP ? CAPTURE_REPLAY_STEP : replay.mode == MODE_SERIAL ? CAPTURE_REPLAY_SERIAL :
			CAPTURE_REPLAY_PACED, &pacing);

		replay.frame_rate = pacing.cap;
		replay.rate = pacing.rate;
		if (pacing_error)
		{
			snprintf(result.error, sizeof(result.error), "%s", pacing_error);
			status = -1;
			goto report;
		}
		platform_log("render replay: frame rate cap %d (0: the display's pace, -1: unlimited, -2: none asked)",
			replay.frame_rate);
		if (replay.mode == MODE_PACED)
			platform_log("render replay: paced at %.3f frames a second", replay.rate);
	}
	replay.last_frame = header.first_frame + header.frame_count - 1;
	platform_log("render replay: %s (%s, frames %u to %u, made on %s) with %s", path, header.label, header.first_frame,
		replay.last_frame, header.guest_sha256, replay.metal ? "Metal" : "OpenGL ES");
	{
		const char *renderer_error = host_render_replay_rejection(replay.metal, TARGET_OS_VISION);
		if (renderer_error)
		{
			snprintf(result.error, sizeof(result.error), "%s", renderer_error);
			status = -1;
			goto report;
		}
	}
	/* the window, and for OpenGL ES the context, as sdl_platform.c makes them */
	if (replay.metal)
	{
		window = host_sdl_create_window("Halo", 640, 480, SDL_WINDOW_METAL | SDL_WINDOW_FULLSCREEN | SDL_WINDOW_HIGH_PIXEL_DENSITY);
	}
	else
	{
		uint32_t context;

		SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
		SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 3);
		SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);
		SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
		SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 0);
		SDL_GL_SetAttribute(SDL_GL_STENCIL_SIZE, 0);
		window = host_sdl_create_window("Halo", 640, 480, SDL_WINDOW_OPENGL | SDL_WINDOW_FULLSCREEN | SDL_WINDOW_HIGH_PIXEL_DENSITY);
		context = window ? host_sdl_gl_create_context(window) : 0;
		if (!context || !host_sdl_gl_make_current(window, context))
		{
			snprintf(result.error, sizeof(result.error), "cannot create an OpenGL ES context: %s", SDL_GetError());
			status = -1;
			goto report;
		}
		SDL_GL_SetSwapInterval(0);
	}
	if (!host_sdl_window())
	{
		snprintf(result.error, sizeof(result.error), "cannot create the window: %s", SDL_GetError());
		status = -1;
		goto report;
	}
	differ = settings_differ(text);
	differ += !drawable_matched(text);
	snprintf(name, sizeof(name), "%s/frames.txt", replay.out);
	replay.frames = fopen(name, "w");
	snprintf(name, sizeof(name), "%s/timing.csv", replay.out);
	replay.timing = fopen(name, "w");
	if (replay.timing)
		fprintf(replay.timing, "pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n");
	(void)fuzz;
#if HALO_RENDER_VALIDATION
	if (fuzz && *fuzz)
	{
		unsigned long seed = 1, every = 8;

		sscanf(fuzz, "%lu:%lu", &seed, &every);
		replay.fuzzing = 1;
		replay.fuzz.state = (uint64_t)seed * 2654435761u + 1;
		replay.fuzz.every = (uint32_t)(every ? every : 1);
		host.mutate = replay_mutate;
		host.mutated = replay_mutated;
		snprintf(name, sizeof(name), "%s/fuzz.log", replay.out);
		replay.fuzz_log = fopen(name, "w");
		platform_log("render replay: fuzzing, seed %lu, one record in %lu", seed, every);
		host.context = &replay.fuzz;
		host.passes = replay.passes = 1;
	}
#endif
	platform_log("render replay: mode %s, %u pass%s", replay.mode == MODE_STEP ? "step" : replay.mode == MODE_SERIAL ? "serial" :
		"paced", replay.passes, replay.passes == 1 ? "" : "es");
	started = mach_absolute_time();
	status = gpu_replay_run(path, &entry_points, &host, &result);
	gpu_flush();
	host_picture_drawable(&drawable[0], &drawable[1]);
	mach_timebase_info(&timebase);
	seconds = (double)(mach_absolute_time() - started) * (double)timebase.numer / (double)timebase.denom / 1e9;
	platform_log("render replay: %s: %u frames, %u records, %u draws (%u skipped by the backend) in %.2f s%s%s", status ? "FAILED" :
		"done", result.frames, result.records, result.draws, result.draws_skipped, seconds, status ? ": " : "", result.error);
	if (replay.fuzzing)
		platform_log("render replay: fuzz: %lu mutations, %lu refused by the reader, %lu refused by the validator, %lu NOT refused",
			replay.mutated, replay.refused_by_reader, replay.mutated - replay.refused_by_reader - replay.holes, replay.holes);
	if (replay.frames)
		fclose(replay.frames);
	if (replay.timing)
		fclose(replay.timing);
	if (replay.fuzz_log)
	{
		fprintf(replay.fuzz_log, "finished: %lu mutations, %lu not refused\n", replay.mutated, replay.holes);
		fclose(replay.fuzz_log);
	}
report:
	if (status)
		platform_log("render replay: FAILED: %s", result.error);
	snprintf(name, sizeof(name), "%s/result.txt", replay.out);
	file = fopen(name, "w");
	if (file)
	{
		unsigned reason, incomplete = 0;

		for (reason = 0; reason < GPU_CAPTURE_INCOMPLETE_REASONS; reason++)
			incomplete += result.end.incomplete[reason];
#if HALO_RENDER_VALIDATION
		fprintf(file, "validation_failures %lu\nvalidation_rejected %lu\n", gpu_validation_failures(), gpu_validation_rejected());
#endif
		fprintf(file, "status %d\nerror %s\nframes %u\nrecords %u\ndraws %u\ndraws_skipped %u\nstale_front_end %d\n"
			"fuzz_mutations %lu\nfuzz_not_refused %lu\nmode %s\npasses %u\nrate %.3f\nunmapped %u\ndraw_results_differ %u\n"
			"answers_differ %u\nincomplete %u\nsettings_differ %u\nstream %016llx\ndrawable %dx%d\nframe_rate %d\nholds %lu\n"
			"held_blanks %lu\n", status, result.error,
			result.frames, result.records, result.draws, result.draws_skipped, result.stale_front_end, replay.mutated,
			replay.holes, replay.mode == MODE_STEP ? "step" : replay.mode == MODE_SERIAL ? "serial" : "paced", replay.passes,
			replay.rate, result.unmapped, result.draw_results_differ, result.answers_differ, incomplete, differ,
			(unsigned long long)result.end.stream, (int)drawable[0], (int)drawable[1], replay.frame_rate, replay.holds,
			replay.held_blanks);
		/* what the capture was made by (a render validation build's stream is not for benchmarks or picture checks),
		and who replayed it */
		fprintf(file, "validation %d\n", strstr(text, "validation=1\n") != NULL);
		{
			char identity[512] = "", *at;

			host_render_identity(identity, sizeof(identity));
			for (at = identity; *at;)
			{
				char *end = strchr(at, '\n'), *equals = strchr(at, '=');

				if (!end)
					break;
				if (equals && equals < end)
					fprintf(file, "%.*s %.*s\n", (int)(equals - at), at, (int)(end - equals - 1), equals + 1);
				at = end + 1;
			}
		}
		fclose(file);
	}
#if HALO_RENDER_VALIDATION
	gpu_validation_summary();
#endif
	host_exit(status ? 1 : replay.holes ? 2 : 0);
}

#endif
