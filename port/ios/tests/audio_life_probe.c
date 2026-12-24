/* The audio stream table (host_sdl.c's audio_streams and audio_bindings) shared between the game thread and main,
   with the real host_sdl.c and SDL's dummy audio device, under the thread sanitizer. The game thread turns the
   sound on and off, as AUDIO SETUP does; main does what the app's lifecycle and the sound route do meanwhile:
   pauses, resumes, restarts the stall clocks, asks whether a stream has stalled and opens the device again. The
   class: state two threads share is read under the lock it is written under. The sanitizer also checks the order
   of the locks, down to the mixer's own lock that the audio worker and the game thread both take. */
#include "test_wait.h"
#include "thread_passes.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "../host/host_sdl.c"

static pthread_mutex_t mixer_lock = PTHREAD_MUTEX_INITIALIZER;
static atomic_ulong mixes;
/* fake: a mix takes the guest mixer's lock and stages silence, as dsound_sdl.c's does */
uint32_t host_call_guest(uint32_t callback, uint32_t userdata, uint32_t stream, uint32_t additional, uint32_t total)
{
	static const float silence[256];

	(void)callback; (void)userdata; (void)total;
	pthread_mutex_lock(&mixer_lock);
	while (additional)
	{
		uint32_t bytes = SDL_min(additional, (uint32_t)sizeof(silence));

		assert(host_sdl_put_audio_stream_data(stream, silence, (int)bytes));
		additional -= bytes;
	}
	pthread_mutex_unlock(&mixer_lock);
	atomic_fetch_add(&mixes, 1);
	return 0;
}

/* fake: a plain thread, as the host makes */
int host_native_thread_create(void *(*function)(void *), void *arg, size_t size)
{
	pthread_t thread;
	int error = pthread_create(&thread, NULL, function, arg);

	(void)size;
	if (!error) pthread_detach(thread);
	return error;
}
/* fake: every setting at its default */
void host_config_string(const char *name, const char *fallback, char *out, size_t size)
{ (void)name; snprintf(out, size, "%s", fallback); }
/* fake: no log lines, thousands otherwise */
void host_logf(int priority, const char *format, ...) { (void)priority; (void)format; }
/* fake: the worker's thread class is not under test */
int host_thread_interactive(void) { return 0; }
/* fake: there is no audio session here */
void host_audio_session_apply(void) {}
/* fake: there is no audio session here */
void host_audio_session_release(void) {}
/* fake: there is no audio session here */
void host_audio_session_describe(char *text, size_t size) { if (size) text[0] = 0; }

static atomic_int stop;
static struct thread_passes passes;

static void *game_thread(void *context)
{
	const SDL_AudioSpec spec = { SDL_AUDIO_F32, 2, 48000 };

	while (!atomic_load(&stop))
	{
		uint32_t handle = host_sdl_open_audio_stream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, 1, 0);

		assert(handle);
		assert(host_sdl_resume_audio_stream_device(handle));
		pthread_mutex_lock(&mixer_lock);
		pthread_mutex_unlock(&mixer_lock);
		/* (now and then the stream lives until it has played: main resumes it whenever it pauses it) */
		if (atomic_load((atomic_long *)context) % 8 == 0)
		{
			unsigned long before = atomic_load(&mixes);

			assert(TEST_WAIT_UNTIL(atomic_load(&mixes) != before));
		}
		host_sdl_destroy_audio_stream(handle);
		atomic_fetch_add((atomic_long *)context, 1);
	}
	return NULL;
}

int main(void)
{
	pthread_t game;

	alarm(TEST_WAIT_WATCHDOG_SECONDS);
	SDL_SetHint(SDL_HINT_AUDIO_DRIVER, "dummy");
	assert(SDL_Init(SDL_INIT_AUDIO));
	assert(!pthread_create(&game, NULL, game_thread, &passes.passes[0]));
	thread_passes_start(&passes, 1);
	for (int step = 0; thread_passes_continue(&passes, step, 60); step++)
	{
		host_sdl_audio_pause(1);
		host_sdl_audio_pause(0);
		host_sdl_audio_touch();
		(void)host_sdl_audio_stalled(SDL_GetTicksNS());
		if (step % 10 == 0)
			host_sdl_audio_route_changed();
		sched_yield();
	}
	atomic_store(&stop, 1);
	assert(!pthread_join(game, NULL));
	assert(!host_sdl_audio_any_open());
	printf("PASS: %ld sound toggles beside the app's pauses, stall checks and route changes, %lu mixes\n",
		thread_passes_finish(&passes), atomic_load(&mixes));
	SDL_Quit();
	return 0;
}
