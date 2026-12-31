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
#include <SDL3/SDL.h>

/* the device's opens, some of which a test makes fail (the route is still changing) */
static atomic_int failing_opens;
static atomic_int device_opens;
static SDL_AudioStream *open_or_fail(SDL_AudioDeviceID device, const SDL_AudioSpec *spec,
	SDL_AudioStreamCallback callback, void *userdata)
{
	if (atomic_load(&failing_opens) > 0)
	{
		atomic_fetch_sub(&failing_opens, 1);
		SDL_SetError("the test's failure");
		return NULL;
	}
	atomic_fetch_add(&device_opens, 1);
	return SDL_OpenAudioDeviceStream(device, spec, callback, userdata);
}
#define SDL_OpenAudioDeviceStream open_or_fail
#include "../host/host_sdl.c"
#undef SDL_OpenAudioDeviceStream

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
static atomic_int releases;
/* fake: counts, there is no audio session here */
void host_audio_session_release(void) { atomic_fetch_add(&releases, 1); }
/* fake: there is no audio session here */
void host_audio_session_describe(char *text, size_t size) { if (size) text[0] = 0; }

static atomic_int interrupted;
/* fake: the system's notices come from the tests */
int host_external_audio_interrupted(void) { return atomic_load(&interrupted); }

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

static uint32_t playing_stream(void)
{
	const SDL_AudioSpec spec = { SDL_AUDIO_F32, 2, 48000 };
	uint32_t handle = host_sdl_open_audio_stream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, 1, 0);

	assert(handle && host_sdl_resume_audio_stream_device(handle));
	return handle;
}

static void expect(int right, const char *what)
{
	if (right) return;
	fprintf(stderr, "FAILED: %s\n", what);
	exit(1);
}

static int mixes_come(void)
{
	unsigned long before = atomic_load(&mixes);

	return TEST_WAIT_UNTIL(atomic_load(&mixes) != before);
}

/* A reopen the system refuses: the game still has its sound device, so whoever opens it again has to be told so.
   The class: a device the game holds counts as open until the game closes it, whatever the system did to it. */
static void test_failed_reopen(void)
{
	uint32_t handle = playing_stream(), other;
	int released;

	expect(mixes_come(), "the stream plays");
	atomic_store(&failing_opens, 1);
	host_sdl_audio_route_changed();
	expect(host_sdl_audio_any_open(), "a device whose reopen failed still counts as open");
	expect(host_sdl_audio_stalled(SDL_GetTicksNS()), "a failed reopen asks for another try");
	/* the app leaves and comes back meanwhile */
	host_sdl_audio_pause(1);
	expect(!host_sdl_audio_stalled(SDL_GetTicksNS()), "a paused device does not ask for a reopen");
	host_sdl_audio_pause(0);
	expect(host_sdl_audio_stalled(SDL_GetTicksNS()), "a resumed one asks again");
	host_sdl_audio_route_changed();
	expect(mixes_come(), "the second reopen plays");
	expect(!host_sdl_audio_stalled(SDL_GetTicksNS()), "and asks for nothing more");
	/* reopened while the app is away: silent until it is back */
	atomic_store(&failing_opens, 1);
	host_sdl_audio_route_changed();
	host_sdl_audio_pause(1);
	host_sdl_audio_route_changed();
	expect(audio_streams[0] && SDL_AudioStreamDevicePaused(audio_streams[0]), "a device paused after its reopen failed comes back paused");
	host_sdl_audio_pause(0);
	expect(mixes_come(), "and plays once resumed");
	/* one device closes while the other waits for its next try */
	other = playing_stream();
	atomic_store(&failing_opens, 1);
	host_sdl_audio_route_changed();
	released = atomic_load(&releases);
	host_sdl_destroy_audio_stream(other);
	/* and a new one opens meanwhile: it must not take the waiting one's place */
	other = playing_stream();
	host_sdl_destroy_audio_stream(other);
	expect(atomic_load(&releases) == released, "the session stays with the game while a device waits to reopen");
	host_sdl_destroy_audio_stream(handle);
	expect(atomic_load(&releases) == released + 1, "and is released with the last device");
	expect(!host_sdl_audio_any_open() && !host_sdl_audio_stalled(SDL_GetTicksNS()), "a closed device asks for nothing");
}

static atomic_int requested, activations, activated_after_request, reopens_done;

/* The system taking its time: the session is active only once the caller has gone on, or never (the wait's limit). */
static int slow_activation(const char *why)
{
	(void)why;
	atomic_store(&activated_after_request, TEST_WAIT_UNTIL(atomic_load(&requested)));
	atomic_fetch_add(&activations, 1);
	return 1;
}

static int quick_activation(const char *why)
{
	(void)why;
	atomic_fetch_add(&activations, 1);
	return 1;
}

/* a phone call that still holds the sound */
static int refused_activation(const char *why)
{
	(void)why;
	atomic_fetch_add(&activations, 1);
	return 0;
}

static atomic_int activating, poll_answered;

/* the system still busy with the session, for as long as the main thread's poll takes to ask everything it asks */
static int activation_during_poll(const char *why)
{
	(void)why;
	atomic_store(&activating, 1);
	expect(TEST_WAIT_UNTIL(atomic_load(&poll_answered)), "the poll gets its answers while the session is being made active");
	atomic_fetch_add(&activations, 1);
	return 1;
}

static void reopen_done(void)
{
	atomic_fetch_add(&reopens_done, 1);
}

/* The main thread asks for a reopen while the game waits for it. The class: a thread the game waits for never waits
   for the sound device. */
static void test_reopen_beside_the_caller(void)
{
	uint32_t handle = playing_stream();
	int reopening;

	expect(mixes_come(), "the stream plays");
	host_sdl_audio_reopen("a slow route", slow_activation, reopen_done);
	reopening = host_sdl_audio_reopening();
	atomic_store(&requested, 1);
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "the reopen ends");
	expect(atomic_load(&activated_after_request), "the caller goes on while the system makes the session active");
	expect(reopening, "a reopen counts from its request");
	expect(atomic_load(&activations) == 1 && atomic_load(&reopens_done) == 1, "the session is made active once, and its report made");
	expect(mixes_come(), "the reopened stream plays");
	/* asked during a call, and refused: the streams stay as they are, for the next time */
	int opens = atomic_load(&device_opens);
	host_sdl_audio_reopen("a call goes on", refused_activation, NULL);
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "a refused reopen ends");
	expect(atomic_load(&activations) == 2 && atomic_load(&device_opens) == opens, "a refusal leaves the stream open");
	host_sdl_destroy_audio_stream(handle);
	/* sound off: the session belongs to other apps */
	host_sdl_audio_reopen("sound off", quick_activation, reopen_done);
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "a reopen with no device ends");
	expect(atomic_load(&activations) == 2, "with no device open the session is left alone");
	expect(atomic_load(&reopens_done) == 2, "and the route is still reported");
}

/* The poll of the main thread runs every frame, so also inside a reopen that has just taken the streams. The class: the
   poll never waits for a holder of the streams, and one reopen at a time is enough. */
static void test_poll_beside_a_reopen(void)
{
	uint32_t handle = playing_stream();
	int before = atomic_load(&activations), dones = atomic_load(&reopens_done);

	expect(mixes_come(), "the stream plays");
	expect(host_sdl_audio_reopen("the first", activation_during_poll, reopen_done), "a reopen is taken");
	expect(TEST_WAIT_UNTIL(atomic_load(&activating)), "and starts");
	expect(host_sdl_audio_any_open() == -1, "whether a stream is open is not known during it");
	expect(host_sdl_audio_open_count() == -1, "nor how many");
	expect(host_sdl_audio_stalled(SDL_GetTicksNS()) == -1, "nor whether one stalled");
	host_sdl_audio_touch();
	expect(!host_sdl_audio_reopen("the second", quick_activation, reopen_done), "a second one is not queued behind it");
	atomic_store(&poll_answered, 1);
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "the reopen ends");
	expect(mixes_come(), "the reopened stream plays");
	expect(atomic_load(&activations) == before + 1 && atomic_load(&reopens_done) == dones + 1, "only one ran");
	expect(host_sdl_audio_any_open() == 1 && host_sdl_audio_open_count() == 1 && !host_sdl_audio_stalled(SDL_GetTicksNS()),
		"and the answers are back");
	expect(host_sdl_audio_reopen("the next", quick_activation, NULL), "the next one is taken");
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "and ends");
	host_sdl_destroy_audio_stream(handle);
}

/* A call is under way when the sound is turned on. The class: nothing opens the device while an interruption holds
   it, and what was refused then counts as a refused open, so the poll's rule for those says when to try again. */
static void test_open_during_an_interruption(void)
{
	const SDL_AudioSpec spec = { SDL_AUDIO_F32, 2, 48000 };
	int opens = atomic_load(&device_opens);

	atomic_store(&interrupted, 1);
	expect(!host_sdl_open_audio_stream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, 1, 0), "an open during a call is refused");
	expect(atomic_load(&device_opens) == opens, "the system is not asked for the device during a call");
	expect(host_sdl_audio_open_refused(), "the poll knows of the refused open");
	atomic_store(&interrupted, 0);
	host_sdl_destroy_audio_stream(playing_stream());
	expect(!host_sdl_audio_open_refused(), "an open after the call works");
}

int main(void)
{
	pthread_t game;

	alarm(TEST_WAIT_WATCHDOG_SECONDS);
	SDL_SetHint(SDL_HINT_AUDIO_DRIVER, "dummy");
	assert(SDL_Init(SDL_INIT_AUDIO));
	test_failed_reopen();
	test_reopen_beside_the_caller();
	test_poll_beside_a_reopen();
	test_open_during_an_interruption();
	assert(!pthread_create(&game, NULL, game_thread, &passes.passes[0]));
	thread_passes_start(&passes, 1);
	for (int step = 0; thread_passes_continue(&passes, step, 60); step++)
	{
		host_sdl_audio_pause(1);
		host_sdl_audio_pause(0);
		host_sdl_audio_touch();
		(void)host_sdl_audio_stalled(SDL_GetTicksNS());
		if (step % 20 == 0)
			host_sdl_audio_route_changed();
		else if (step % 10 == 0 && !host_sdl_audio_reopening())
			host_sdl_audio_reopen("beside the game", quick_activation, NULL);
		sched_yield();
	}
	atomic_store(&stop, 1);
	assert(!pthread_join(game, NULL));
	expect(TEST_WAIT_UNTIL(!host_sdl_audio_reopening()), "the last reopen ends");
	assert(!host_sdl_audio_any_open());
	printf("PASS: %ld sound toggles beside the app's pauses, stall checks and route changes, %lu mixes\n",
		thread_passes_finish(&passes), atomic_load(&mixes));
	SDL_Quit();
	return 0;
}
