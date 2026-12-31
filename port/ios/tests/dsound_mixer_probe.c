/*
DSOUND_MIXER_PROBE.C

The real mixer (port/linux/src/dsound_sdl.c, all of it) rendered to a buffer, with no audio device: streams made through
the DirectSound interface, mix() called as the device's callback calls it, and finished packets completed between
callbacks as the game's thread does. What must hold is that a sound's samples do not depend on when the game's thread
gets round to it.

	dsound_mixer_probe CASE...   (no arguments: every case)

MIXER_SOURCE names another copy of the mixer: tools/test_dsound_mixer.py builds broken ones, which must fail.
*/

/* the guest's headers declare these as functions, and natively clang has builtins of the same names */
#define _InterlockedIncrement probe_interlocked_increment
#define _InterlockedDecrement probe_interlocked_decrement
#define _InterlockedExchange probe_interlocked_exchange
#define _InterlockedExchangeAdd probe_interlocked_exchange_add
#define _InterlockedCompareExchange probe_interlocked_compare_exchange

#include <stdio.h>
#include <time.h>

/* the clock thread's time is the probe's own (case_clock) */
#ifndef TIMER_ABSTIME
#define TIMER_ABSTIME 1
#endif
static void probe_clock_now(struct timespec *now);
static void probe_clock_sleep_until(const struct timespec *until);
#define clock_gettime(clock, now) probe_clock_now(now)
#define clock_nanosleep(clock, flags, until, left) probe_clock_sleep_until(until)

/* the settings are the probe's own as well (case_open) */
#define config_boolean probe_config_boolean
#define config_changes probe_config_changes

#ifndef MIXER_SOURCE
#define MIXER_SOURCE "../../linux/src/dsound_sdl.c"
#endif
#include MIXER_SOURCE

/* fake: the packets queued here have no completion event */
BOOL WINAPI SetEvent(HANDLE event)
{
	return TRUE;
}

/* the per-voice path blends two of 256 filter phases where the bus has the exact one */
#define BUS_TOLERANCE 0.0001f
#define MAXIMUM_OUTPUT_FRAMES 48000
#define MAXIMUM_SOURCE_FRAMES 48000

static int failures;

#define CHECK(condition, ...) \
	do \
	{ \
		if (!(condition)) \
		{ \
			failures++; \
			printf("FAIL %s:%d: ", __func__, __LINE__); \
			printf(__VA_ARGS__); \
			printf("\n"); \
		} \
	} while (0)

struct voice_format
{
	unsigned long rate;      /* the sound's own */
	unsigned long frequency; /* and the one it is played at, 0 for its own */
	unsigned long channels;
};

static const struct voice_format formats[] =
{
	{ 22050, 0, 1 }, { 22050, 0, 2 }, { 44100, 0, 1 }, { 44100, 0, 2 }, { 22050, 25000, 1 }, { 44100, 88200, 2 },
};
static const unsigned long callbacks[] = { 256, 480, 512, 1024 };

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

static short source[MAXIMUM_SOURCE_FRAMES * 2];
static float rendered[MAXIMUM_OUTPUT_FRAMES * 2], reference[MAXIMUM_OUTPUT_FRAMES * 2];

/* loud to its last frame, as a sound cut to length is, and quiet enough that the limiter never turns it down */
static void make_source(void)
{
	unsigned long index;

	for (index = 0; index < MAXIMUM_SOURCE_FRAMES; index++)
	{
		source[index * 2] = (short)(9000.0 * cos(index * 0.11) + 2000.0 * sin(index * 0.71));
		source[index * 2 + 1] = (short)(7000.0 * cos(index * 0.05));
	}
}

static IDirectSoundStream *open_stream(const struct voice_format *format)
{
	WAVEFORMATEX wave = { 0 };
	DSSTREAMDESC description = { 0 };
	IDirectSoundStream *stream = NULL;

	wave.wFormatTag = WAVE_FORMAT_PCM;
	wave.nChannels = (WORD)format->channels;
	wave.nSamplesPerSec = format->rate;
	wave.wBitsPerSample = 16;
	wave.nBlockAlign = (WORD)(format->channels * 2);
	description.lpwfxFormat = &wave;
	IDirectSound_CreateSoundStream(NULL, &description, &stream, NULL);
	if (format->frequency)
		IDirectSoundStream_SetFrequency(stream, format->frequency);
	return stream;
}

static void queue(IDirectSoundStream *stream, const struct voice_format *format, unsigned long first, unsigned long frames)
{
	static short data[MAXIMUM_SOURCE_FRAMES * 2];
	XMEDIAPACKET packet = { 0 };
	unsigned long index;

	for (index = 0; index < frames; index++)
	{
		if (format->channels == 2)
		{
			data[index * 2] = source[(first + index) * 2];
			data[index * 2 + 1] = source[(first + index) * 2 + 1];
		}
		else
		{
			data[index] = source[(first + index) * 2];
		}
	}
	packet.pvBuffer = data;
	packet.dwMaxSize = frames * format->channels * 2;
	stream->lpVtbl->Process(stream, &packet, NULL);
}

static void queue_silence(IDirectSoundStream *stream, const struct voice_format *format, unsigned long frames)
{
	static short data[MAXIMUM_SOURCE_FRAMES * 2];
	XMEDIAPACKET packet = { 0 };

	packet.pvBuffer = data;
	packet.dwMaxSize = frames * format->channels * 2;
	stream->lpVtbl->Process(stream, &packet, NULL);
}

/* the limiter and the bus as at launch */
static void start_over(void)
{
	audio_clock_stop(); /* the probe mixes in its place */
	memset(&limiter, 0, sizeof(limiter));
	memset(buses, 0, sizeof(buses));
	memset(cut_level, 0, sizeof(cut_level));
	bus_clock = 0;
	/* opening the device reads it from the settings, which are all 0 here */
	master_volume = 1.0f;
}

/* one sound of `frames` in packets of `packet`, rendered to `output`; `complete`: its finished packets are completed
between callbacks, otherwise not at all */
static void render_sound(const struct voice_format *format, unsigned long frames, unsigned long packet,
	unsigned long callback, BOOL complete, float *output, unsigned long output_frames)
{
	IDirectSoundStream *stream = open_stream(format);
	unsigned long first, done;

	start_over();
	for (first = 0; first < frames; first += packet)
		queue(stream, format, first, frames - first < packet ? frames - first : packet);
	for (done = 0; done + callback <= output_frames; done += callback)
	{
		mix(output + done * 2, callback);
		if (complete)
			streams_complete_finished();
	}
	stream->lpVtbl->Flush(stream);
	stream->lpVtbl->Release(stream);
}

static float largest_difference(const float *one, const float *other, unsigned long frames)
{
	float largest = 0.0f;
	unsigned long index;

	for (index = 0; index < frames * 2; index++)
		largest = fmaxf(largest, fabsf(one[index] - other[index]));
	return largest;
}

static float loudest(const float *output, unsigned long frames)
{
	static const float silence[MAXIMUM_OUTPUT_FRAMES * 2];

	return largest_difference(silence, output, frames);
}

/* whether anything plays after the moment the last of `frames` is heard (the limiter's look-ahead is not counted) */
static BOOL heard_after(const float *output, const struct voice_format *format, unsigned long frames,
	unsigned long output_frames)
{
	double rate = format->frequency ? format->frequency : format->rate;
	unsigned long index = (unsigned long)(frames * (OUTPUT_RATE / rate)) + 1;

	for (; index < output_frames; index++)
		if (output[index * 2] || output[index * 2 + 1])
			return TRUE;
	return FALSE;
}

/* a sound plays to its last sample whenever its last packet is completed */
static void case_tail(void)
{
	unsigned long format, callback, bus, frames;

	for (bus = 0; bus < 2; bus++)
	for (format = 0; format < COUNT(formats); format++)
	for (callback = 0; callback < COUNT(callbacks); callback++)
	for (frames = 1500; frames < 1500 + 97 * 12; frames += 97)
	{
		const unsigned long output_frames = 1024 * 8;
		float difference;

		rate_bus = (int)bus;
		render_sound(&formats[format], frames, 600, callbacks[callback], FALSE, reference, output_frames);
		render_sound(&formats[format], frames, 600, callbacks[callback], TRUE, rendered, output_frames);
		CHECK(heard_after(reference, &formats[format], frames, output_frames),
			"nothing is played past the last frame, so this case would miss a lost tail");
		difference = largest_difference(reference, rendered, output_frames);
		if (difference != 0.0f)
		{
			CHECK(0, "%lu Hz x%lu played at %lu, bus %lu, %lu frames, callback %lu: %.4f of the sound lost",
				formats[format].rate, formats[format].channels, formats[format].frequency, bus, frames,
				callbacks[callback], difference);
			break;
		}
	}
}

/* a channel whose sound ended plays its next one as a new channel would, with nothing of the last one's end, gain or
position left over */
static void case_reuse(void)
{
	unsigned long format, bus, gap;

	for (bus = 0; bus < 2; bus++)
	for (format = 0; format < COUNT(formats); format++)
	for (gap = 0; gap < 3; gap++)
	{
		const unsigned long callback = 960, output_frames = callback * 6;
		float difference;
		IDirectSoundStream *stream;
		unsigned long step;

		rate_bus = (int)bus;
		render_sound(&formats[format], 2000, 600, callback, TRUE, reference, output_frames);

		start_over();
		stream = open_stream(&formats[format]);
		IDirectSoundStream_SetVolume(stream, -600);
		/* it takes its last frame at the end of the second callback. Gap 0: the next sound comes at once, while the
		end of this one is still to be played */
		queue(stream, &formats[format], 5000, (unsigned long)(2 * callback * (formats[format].frequency
			? formats[format].frequency : formats[format].rate) / OUTPUT_RATE));
		for (step = 0; stream_from_interface(stream)->packet_count; step++)
		{
			mix(rendered, callback);
			streams_complete_finished();
		}
		for (step = 0; step < gap; step++)
			mix(rendered, callback);
		memset(&limiter, 0, sizeof(limiter));
		memset(buses, 0, sizeof(buses));
		bus_clock = 0;
		IDirectSoundStream_SetVolume(stream, 0);
		for (step = 0; step < 2000; step += 600)
			queue(stream, &formats[format], step, 2000 - step < 600 ? 2000 - step : 600);
		/* (the fade of the sound before, which case_dry checks, is not part of this one) */
		stream_from_interface(stream)->cut_left = stream_from_interface(stream)->cut_right = 0.0f;
		memset(cut_level, 0, sizeof(cut_level));
		for (step = 0; step < output_frames; step += callback)
		{
			mix(rendered + step * 2, callback);
			streams_complete_finished();
		}
		stream->lpVtbl->Flush(stream);
		stream->lpVtbl->Release(stream);
		difference = largest_difference(reference, rendered, output_frames);
		CHECK(difference == 0.0f, "%lu Hz x%lu, bus %lu, gap %lu: differs from a new channel by %.4f",
			formats[format].rate, formats[format].channels, bus, gap, difference);
	}
}

/* a sound the game stops is silent once its cut has faded: the end mix_voice plays out is for a sound that ended by
itself */
static void case_stop(void)
{
	unsigned long format, bus, index;

	for (bus = 0; bus < 2; bus++)
	for (format = 0; format < COUNT(formats); format++)
	{
		IDirectSoundStream *stream = open_stream(&formats[format]);
		BOOL fading = TRUE, silent = TRUE;

		rate_bus = (int)bus;
		start_over();
		queue(stream, &formats[format], 0, 20000);
		mix(rendered, 960);
		stream->lpVtbl->Flush(stream);
		mix(rendered, 960);
		/* once the limiter's held frames are out, only the fade: nothing left in the resampler is played over it */
		for (index = LIMITER_LOOKAHEAD * 2; index < 960 * 2; index++)
			fading &= fabsf(rendered[index]) <= fabsf(rendered[index - 2]);
		CHECK(fading, "%lu Hz x%lu, bus %lu: more than a fade after it was stopped", formats[format].rate,
			formats[format].channels, bus);
		/* past the fade */
		mix(rendered, 960);
		for (index = 0; index < 960 * 2; index++)
			silent &= rendered[index] == 0.0f;
		CHECK(silent, "%lu Hz x%lu, bus %lu: still heard after it was stopped", formats[format].rate,
			formats[format].channels, bus);
		stream->lpVtbl->Release(stream);
	}
}

/* what one voice of case_bus is told to do, in callbacks of 480 frames. On an even one both rates of the bus are
between no two of their frames, so a voice starts at the same moment on the bus and off it */
struct voice_script
{
	unsigned long format; /* in formats[] */
	unsigned long start, packets, packet; /* `packets` of `packet` frames queued at `start` */
	unsigned long again, again_packets; /* more of them at `again` (0: none) */
	unsigned long volume_at; long volume; /* millibels */
	unsigned long frequency_at, frequency;
	unsigned long pause_at, resume_at;
	unsigned long stop_at;
};

static const struct voice_script scripts[] =
{
	/* the packets end between two callbacks, on one, and far apart */
	{ 0, 0, 3, 700 }, { 2, 0, 2, 4410 }, { 1, 2, 9, 333 },
	/* runs dry, and gets more in the same callback, one later and long after */
	{ 0, 2, 2, 441, 6 }, { 3, 4, 2, 882, 8, 3 }, { 1, 0, 1, 600, 20, 4 }, { 2, 6, 5, 512, 14, 6 },
	/* leaves the bus for a frequency of its own, and never joins it */
	{ 0, 2, 9, 900, 0, 0, 0, 0, 10, 23000 }, { 4, 4, 5, 900 }, { 5, 8, 5, 2000 },
	/* turned down, turned off and back up */
	{ 2, 0, 8, 1500, 0, 0, 5, -900 }, { 1, 0, 8, 1500, 0, 0, 5, -10000 },
	/* stops for a while, and for good */
	{ 0, 4, 6, 800, 0, 0, 0, 0, 0, 0, 9, 16 }, { 3, 2, 9, 1200, 0, 0, 0, 0, 0, 0, 0, 0, 12 },
};

static void render_script(const struct voice_script *script, unsigned long count, int bus, float *output,
	unsigned long steps)
{
	IDirectSoundStream *voices[COUNT(scripts)];
	unsigned long queued[COUNT(scripts)] = { 0 };
	unsigned long step, voice, packet;

	rate_bus = bus;
	start_over();
	for (voice = 0; voice < count; voice++)
		voices[voice] = open_stream(&formats[script[voice].format]);
	for (step = 0; step < steps; step++)
	{
		for (voice = 0; voice < count; voice++)
		{
			const struct voice_script *of = &script[voice];
			unsigned long packets = step == of->start ? of->packets : of->again && step == of->again ? of->again_packets : 0;

			if (of->stop_at && step == of->stop_at)
				voices[voice]->lpVtbl->Flush(voices[voice]);
			if (of->volume_at && step == of->volume_at)
				IDirectSoundStream_SetVolume(voices[voice], of->volume);
			if (of->frequency_at && step == of->frequency_at)
				IDirectSoundStream_SetFrequency(voices[voice], of->frequency);
			if (of->resume_at && (step == of->pause_at || step == of->resume_at))
				IDirectSoundStream_Pause(voices[voice],
					step == of->pause_at ? DSSTREAMPAUSE_PAUSE : DSSTREAMPAUSE_RESUME);
			for (packet = 0; packet < packets; packet++, queued[voice] += of->packet)
				queue(voices[voice], &formats[of->format], queued[voice], of->packet);
		}
		mix(output + step * 480 * 2, 480);
		streams_complete_finished();
	}
	for (voice = 0; voice < count; voice++)
	{
		voices[voice]->lpVtbl->Flush(voices[voice]);
		voices[voice]->lpVtbl->Release(voices[voice]);
	}
}

/* the rate bus (audio.rate_bus) is a faster way to the same samples, whatever a voice goes through on it */
static void case_bus(void)
{
	const unsigned long steps = 60;
	unsigned long voice;

	for (voice = 0; voice < COUNT(scripts); voice++)
	{
		float difference;

		render_script(&scripts[voice], 1, 0, reference, steps);
		render_script(&scripts[voice], 1, 1, rendered, steps);
		difference = largest_difference(reference, rendered, steps * 480);
		CHECK(difference < BUS_TOLERANCE, "voice %lu differs by %.4f on the bus", voice, difference);
		CHECK(loudest(reference, steps * 480) > 0.05f, "voice %lu is silent, so this case would miss anything", voice);
		if (getenv("PROBE_VERBOSE"))
			printf("voice %lu: %.9f of %.3f\n", voice, difference, loudest(reference, steps * 480));
	}
	/* all at once, a bus's voices joining and leaving it while others play on */
	render_script(scripts, COUNT(scripts), 0, reference, steps);
	render_script(scripts, COUNT(scripts), 1, rendered, steps);
	CHECK(largest_difference(reference, rendered, steps * 480) < BUS_TOLERANCE, "together they differ by %.4f on the bus",
		largest_difference(reference, rendered, steps * 480));
}

/* the clock that mixes while no device is open, on a time of the probe's: it takes 10 ms of sound every 10 ms. The app
is suspended for an hour between two of its mixes, as the system does with an app in the background: CLOCK_MONOTONIC
goes on, and the hour is not to be mixed when the app is back */
#define CLOCK_TICKS 200
#define CLOCK_SUSPENDED_TICK 100

static long long clock_now, clock_begun; /* nanoseconds */
static unsigned long clock_sleeps, clock_late_mixes;

static long long game_now; /* the game thread's time: the clock thread moves its own as it runs */

static void probe_clock_now(struct timespec *now)
{
	long long at = pthread_main_np() ? game_now : clock_now;

	now->tv_sec = (time_t)(at / 1000000000LL);
	now->tv_nsec = (long)(at % 1000000000LL);
}

static void probe_clock_sleep_until(const struct timespec *until)
{
	long long at = until->tv_sec * 1000000000LL + until->tv_nsec;

	if (at > clock_now)
		clock_now = at;
	else
		clock_late_mixes++;
	clock_sleeps++;
	/* 35 ms late now and then, as a busy system makes it: that much is caught up */
	if (clock_sleeps % 20 == 0)
		clock_now += 35000000LL;
	if (clock_sleeps == CLOCK_SUSPENDED_TICK)
	{
		long long played = (long long)(clock_sleeps * 480) * 1000000000LL / OUTPUT_RATE;

		CHECK(llabs(clock_now - clock_begun - played) <= 50000000LL, "%lld ms of sound mixed in %lld ms", played / 1000000,
			(clock_now - clock_begun) / 1000000);
		clock_late_mixes = 0;
		clock_now += 3600LL * 1000000000LL;
	}
	if (clock_sleeps == CLOCK_TICKS)
		pthread_exit(NULL);
}

static void case_clock(void)
{
	pthread_t thread;
	void *result;

	start_over();
	clock_now = clock_begun = 5000000000LL;
	clock_sleeps = clock_late_mixes = 0;
	clock_run = TRUE;
	CHECK(!pthread_create(&thread, NULL, silent_clock_thread, NULL), "no thread");
	pthread_join(thread, &result);
	clock_run = FALSE;
	/* 4 mixes for each of the 35 ms waits, and no more than 100 ms of the hour */
	CHECK(clock_late_mixes <= 4 * 5 + 10, "%lu mixes back to back after the suspension", clock_late_mixes);
}

/* ---------- a launch with the music off, and the switches after it: the device is opened once for each category */

static BOOL config_music = TRUE, config_enabled;
static unsigned long config_changed, device_opens, device_closes;
static BOOL device_music, device_refuses;
static int device_chances, device_chance_in_open;

int probe_config_boolean(const char *name)
{
	return !strcmp(name, "audio.music_enabled") ? config_music : !strcmp(name, "audio.enabled") ? config_enabled : FALSE;
}

BOOL platform_sdl_initialize(void)
{
	return TRUE;
}

unsigned long probe_config_changes(void)
{
	return config_changed;
}

static SDL_AudioStream *probe_device_open(void)
{
	SDL_AudioSpec spec = { SDL_AUDIO_F32, OUTPUT_CHANNELS, OUTPUT_RATE };
	const char *hint;

	audio_apply_category();
	hint = SDL_GetHint("VISR_AUDIO_MIX_ONLY");
	device_music = !hint || !*hint;
	device_opens++;
	device_chances += device_chance_in_open;
	device_chance_in_open = 0;
	if (device_refuses)
		return NULL;
	return SDL_CreateAudioStream(&spec, &spec);
}

static int probe_device_chances(void)
{
	return device_chances;
}

static void probe_device_close(SDL_AudioStream *stream)
{
	device_closes++;
	SDL_DestroyAudioStream(stream);
}

static void open_check(const char *when, BOOL enabled, BOOL music, unsigned long opens, unsigned long closes)
{
	unsigned long was_open = device_opens, was_closed = device_closes;
	int pass;

	/* (a hold changes no setting, so it has to be noticed by itself) */
	if (config_enabled != enabled || config_music != music || !strcmp(when, "another setting"))
		config_changed++;
	config_enabled = enabled;
	config_music = music;
	for (pass = 0; pass < 3; pass++)
	{
		if (!audio_started)
			audio_start();
		DirectSoundDoWork();
	}
	CHECK(device_opens - was_open == opens && device_closes - was_closed == closes, "%s: %lu opens and %lu closes, not %lu and %lu",
		when, device_opens - was_open, device_closes - was_closed, opens, closes);
	CHECK(!enabled || capture_mute || device_music == music, "%s: the device has the other category", when);
	CHECK((audio_driver == AUDIO_DRIVER_SDL) == (enabled && !capture_mute), "%s: driver %d", when, audio_driver);
}

static void case_open(void)
{
	static const struct audio_backend devices = { probe_device_open, probe_device_close, probe_device_chances };

	start_over();
	audio_backend = devices;
	open_check("launch, music off", TRUE, FALSE, 1, 0);
	open_check("music on", TRUE, TRUE, 1, 1);
	open_check("another setting", TRUE, TRUE, 0, 0);
	open_check("music off", TRUE, FALSE, 1, 1);
	open_check("sound off", FALSE, FALSE, 0, 1);
	open_check("music on, sound off", FALSE, TRUE, 0, 0);
	open_check("sound on", TRUE, TRUE, 1, 0);
	/* the clock thread is left asleep */
}

/* a silent map picture render closes the device: an open one keeps the audio session, which stops other apps' music */
static void case_hold(void)
{
	static const struct audio_backend devices = { probe_device_open, probe_device_close, probe_device_chances };

	start_over();
	audio_backend = devices;
	audio_set_device(FALSE);
	audio_started = FALSE;
	dsound_set_capture_mute(1);
	open_check("launch into a render", TRUE, TRUE, 0, 0);
	dsound_set_capture_mute(0);
	open_check("the render ends", TRUE, TRUE, 1, 0);
	dsound_set_capture_mute(1);
	open_check("another render", TRUE, TRUE, 0, 1);
	open_check("music off in a render", TRUE, FALSE, 0, 0);
	open_check("sound off in a render", FALSE, FALSE, 0, 0);
	dsound_set_capture_mute(0);
	open_check("a render ends with sound off", FALSE, FALSE, 0, 0);
	open_check("sound on after a render", TRUE, FALSE, 1, 0);
	/* (as case_open leaves it) */
}

static void play_seconds(int seconds)
{
	while (seconds-- > 0)
	{
		game_now += 1000000000LL;
		DirectSoundDoWork();
	}
}

/* a device that refuses to open, as in a phone call, is tried again when the platform has a reason to (chances), and
not before: a try can take the output from another app */
static void case_refused(void)
{
	static const struct audio_backend devices = { probe_device_open, probe_device_close, probe_device_chances };
	unsigned long was_open;

	start_over();
	audio_backend = devices;
	audio_set_device(FALSE);
	audio_started = FALSE;
	config_enabled = config_music = TRUE;
	config_changed++;
	device_refuses = TRUE;
	was_open = device_opens;
	audio_start();
	play_seconds(1); /* (the first look at the settings) */
	was_open = device_opens;
	play_seconds(600);
	CHECK(device_opens == was_open, "%lu tries with nothing changed", device_opens - was_open);
	CHECK(audio_driver == AUDIO_DRIVER_CLOCK, "driver %d with the device refused", audio_driver);
	device_chances++;
	play_seconds(60);
	CHECK(device_opens - was_open == 1, "%lu tries for one chance", device_opens - was_open);
	/* a chance that comes while a try is failing (a call ends) is not lost */
	device_chance_in_open = 1;
	device_chances++;
	play_seconds(60);
	CHECK(device_opens - was_open == 3, "%lu tries for three chances", device_opens - was_open);
	device_refuses = FALSE;
	play_seconds(60);
	CHECK(audio_driver == AUDIO_DRIVER_CLOCK, "opened without a chance");
	device_chances++;
	play_seconds(1);
	CHECK(audio_driver == AUDIO_DRIVER_SDL, "still silent after the device could be opened");
	was_open = device_opens;
	device_chances++;
	play_seconds(60);
	CHECK(device_opens == was_open, "%lu more opens of a device that plays", device_opens - was_open);
	/* with no platform to say so, one try a minute */
	audio_backend.chances = audio_open_chances;
	device_refuses = TRUE;
	open_check("sound off before a refusal", FALSE, TRUE, 0, 1);
	config_enabled = TRUE;
	config_changed++;
	DirectSoundDoWork();
	was_open = device_opens;
	play_seconds(300);
	CHECK(device_opens - was_open == 5, "%lu tries in five minutes, not 5", device_opens - was_open);
	audio_backend = devices;
	device_refuses = FALSE;
	config_changed++; /* (any setting: the player may have just mended it) */
	open_check("sound changed after a refusal", TRUE, TRUE, 1, 0);
	/* refused again, then the sound is turned off: there is nothing to open */
	device_refuses = TRUE;
	open_check("sound off after a refusal", FALSE, TRUE, 0, 1);
	config_enabled = TRUE;
	config_changed++;
	DirectSoundDoWork();
	config_enabled = FALSE;
	config_changed++;
	DirectSoundDoWork();
	was_open = device_opens;
	device_chances++;
	play_seconds(60);
	CHECK(device_opens == was_open, "%lu tries with the sound off", device_opens - was_open);
	device_refuses = FALSE;
	open_check("sound on", TRUE, TRUE, 1, 0);
	/* (as case_open leaves it) */
}

/* the largest step from one frame to the next in either speaker */
static float largest_step(const float *output, unsigned long frames)
{
	return largest_difference(output, output + 2, frames - 1);
}

/* fake: a tone the pool's buffers would hold decoded (SetBufferData takes only the console's ADPCM) */
static LPDIRECTSOUNDBUFFER open_buffer(void)
{
	WAVEFORMATEX wave = { 0 };
	DSBUFFERDESC description = { 0 };
	LPDIRECTSOUNDBUFFER buffer = NULL;
	struct sound_buffer *record;
	unsigned long index;

	wave.nChannels = 1;
	wave.nSamplesPerSec = 22050;
	description.lpwfxFormat = &wave;
	DirectSoundCreateBuffer(&description, &buffer);
	record = (struct sound_buffer *)buffer;
	record->frames = 20000;
	record->samples = malloc(record->frames * sizeof(*record->samples));
	for (index = 0; index < record->frames; index++)
		record->samples[index] = (short)(9000.0 * cos(index * 0.11));
	IDirectSoundBuffer_Play(buffer, 0, 0, 0);
	return buffer;
}

/* a sound cut between two callbacks does not step the output: no frame is farther from the one before than the sound's
own frames are from each other */
static void case_cut(void)
{
	enum { CUT_FLUSH, CUT_RELEASE, CUT_PAUSE, NUMBER_OF_CUTS };
	static const char *const cut_names[] = { "stopped", "released", "paused and resumed" };
	const unsigned long callback = 960, frames = callback * 6;
	unsigned long format, bus, cut, before, step;

	/* (the end of the sound comes later in the tone each time) */
	for (bus = 0; bus < 2; bus++)
	for (format = 0; format < COUNT(formats); format++)
	for (cut = 0; cut < NUMBER_OF_CUTS; cut++)
	for (before = 0; before < 8; before++)
	{
		IDirectSoundStream *stream = open_stream(&formats[format]);
		float own, whole;

		rate_bus = (int)bus;
		start_over();
		queue(stream, &formats[format], before * 7, 40000);
		mix(rendered, callback);
		for (step = 0; step < 6; step++)
		{
			if (step == 2)
			{
				if (cut == CUT_FLUSH)
					stream->lpVtbl->Flush(stream);
				else if (cut == CUT_RELEASE)
					stream->lpVtbl->Release(stream);
				else
					IDirectSoundStream_Pause(stream, DSSTREAMPAUSE_PAUSE);
			}
			if (step == 4 && cut == CUT_PAUSE)
				IDirectSoundStream_Pause(stream, DSSTREAMPAUSE_RESUME);
			mix(rendered + step * callback * 2, callback);
		}
		own = largest_step(rendered, callback * 2 - LIMITER_LOOKAHEAD);
		whole = largest_step(rendered, frames);
		CHECK(own > 0.0f && whole < own * 1.5f, "%lu Hz x%lu played at %lu, bus %lu, %s: a step of %.4f, its own are %.4f",
			formats[format].rate, formats[format].channels, formats[format].frequency, bus, cut_names[cut], whole, own);
		CHECK(cut == CUT_PAUSE || loudest(rendered + callback * 5 * 2, callback) == 0.0f, "still heard after it was %s",
			cut_names[cut]);
		if (cut != CUT_RELEASE)
			stream->lpVtbl->Release(stream);
	}
	for (cut = 0; cut < 3; cut++)
	for (before = 0; before < 8; before++)
	{
		LPDIRECTSOUNDBUFFER buffer = open_buffer();
		float own, whole;

		start_over();
		((struct sound_buffer *)buffer)->position = (double)(before * 7);
		mix(rendered, callback);
		for (step = 0; step < 6; step++)
		{
			if (step == 2 && cut == 0)
				IDirectSoundBuffer_Release(buffer);
			else if (step == 2 && cut == 1)
				IDirectSoundBuffer_SetBufferData(buffer, NULL, 0);
			else if (step == 2)
			{
				/* stopped first, so that only the position's own jump is left to hear */
				IDirectSoundBuffer_Stop(buffer);
				IDirectSoundBuffer_SetCurrentPosition(buffer, 0);
			}
			mix(rendered + step * callback * 2, callback);
		}
		own = largest_step(rendered, callback * 2 - LIMITER_LOOKAHEAD);
		whole = largest_step(rendered, frames);
		CHECK(own > 0.0f && whole < own * 1.5f, "a buffer, cut %lu: a step of %.4f, its own are %.4f", cut, whole, own);
		if (cut)
			IDirectSoundBuffer_Release(buffer);
	}
	/* a sound that was never heard leaves nothing */
	{
		IDirectSoundStream *stream = open_stream(&formats[0]);

		start_over();
		queue(stream, &formats[0], 0, 20000);
		stream->lpVtbl->Flush(stream);
		stream->lpVtbl->Release(stream);
		mix(rendered, callback);
		CHECK(loudest(rendered, callback) == 0.0f, "a sound stopped before it was mixed is heard");
	}
}

/* sounds that ended while no device was open, or before the device's first callback, are not heard when it opens: their
fades began at a level that only the clock's mix reached */
static void case_forget(void)
{
	static const struct audio_backend devices = { probe_device_open, probe_device_close, probe_device_chances };
	enum { CUT_CLOSED, CUT_OPENED, NUMBER_OF_TIMES };
	const unsigned long callback = 960;
	unsigned long bus, time;

	audio_backend = devices;
	config_enabled = config_music = TRUE;
	config_changed++;
	device_refuses = FALSE;
	for (bus = 0; bus < 2; bus++)
	for (time = 0; time < NUMBER_OF_TIMES; time++)
	{
		IDirectSoundStream *stream;
		LPDIRECTSOUNDBUFFER buffer;

		audio_set_device(FALSE);
		rate_bus = (int)bus;
		start_over();
		stream = open_stream(&formats[0]);
		queue(stream, &formats[0], 0, 40000);
		buffer = open_buffer();
		mix(rendered, callback);
		mix(rendered, callback);
		CHECK(loudest(rendered, callback) > 0.0f, "the clock mixed nothing");
		if (time == CUT_OPENED)
			audio_set_device(TRUE);
		stream->lpVtbl->Flush(stream);
		IDirectSoundBuffer_Release(buffer);
		if (time == CUT_CLOSED)
			audio_set_device(TRUE);
		CHECK(audio_driver == AUDIO_DRIVER_SDL, "the device did not open");
		mix(rendered, callback);
		CHECK(loudest(rendered, callback) == 0.0f, "bus %lu: sounds stopped %s the device opened are heard at %.4f", bus,
			time == CUT_CLOSED ? "before" : "after", loudest(rendered, callback));
		stream->lpVtbl->Release(stream);
	}
	audio_set_device(FALSE);
}

/* a channel whose sound has run out starts its next one while the last frames of the first are still to be played: they
fade, too, and do not step the output */
static void case_dry(void)
{
	const unsigned long callback = 960, frames = callback * 6;
	unsigned long format, bus, before, step;

	for (bus = 0; bus < 2; bus++)
	for (format = 0; format < COUNT(formats); format++)
	for (before = 0; before < 8; before++)
	{
		IDirectSoundStream *stream;
		unsigned long first = before * 7;
		float own, whole;

		rate_bus = (int)bus;
		start_over();
		stream = open_stream(&formats[format]);
		/* the second callback takes its last frame but does not reach it: the filter looks further ahead than 4 frames */
		queue(stream, &formats[format], first, (unsigned long)(2 * callback * (formats[format].frequency
			? formats[format].frequency : formats[format].rate) / OUTPUT_RATE) + 4);
		for (step = 0; step < 6; step++)
		{
			if (step == 2)
			{
				streams_complete_finished();
				CHECK(!stream_from_interface(stream)->packet_count, "the sound has not run out");
				queue_silence(stream, &formats[format], 600);
			}
			mix(rendered + step * callback * 2, callback);
		}
		own = largest_step(rendered, callback * 2 - LIMITER_LOOKAHEAD);
		whole = largest_step(rendered, frames);
		CHECK(own > 0.0f && whole < own * 1.5f, "%lu Hz x%lu played at %lu, bus %lu, %lu: a step of %.4f, its own are %.4f",
			formats[format].rate, formats[format].channels, formats[format].frequency, bus, before, whole, own);
		stream->lpVtbl->Release(stream);
	}
}

static const struct { const char *name; void (*run)(void); } cases[] =
{
	{ "tail", case_tail }, { "reuse", case_reuse }, { "stop", case_stop }, { "bus", case_bus },
	{ "clock", case_clock }, { "open", case_open }, { "hold", case_hold }, { "cut", case_cut },
	{ "refused", case_refused }, { "forget", case_forget },
	{ "dry", case_dry },
};

int main(int count, char **arguments)
{
	unsigned long index;
	int argument;

	make_source();
	resampler_initialize();
	resampler_phases_initialize();
	for (index = 0; index < COUNT(cases); index++)
	{
		BOOL wanted = count < 2;

		for (argument = 1; argument < count; argument++)
			wanted |= !strcmp(arguments[argument], cases[index].name);
		if (wanted)
			cases[index].run();
	}
	printf("dsound-mixer-probe: %s\n", failures ? "FAILED" : "passed");
	return failures ? 1 : 0;
}
