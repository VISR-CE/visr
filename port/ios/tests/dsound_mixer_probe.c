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

/* the clock thread's sleep, which macOS does not have (no case starts that thread) */
#ifndef TIMER_ABSTIME
#define TIMER_ABSTIME 1
#define clock_nanosleep(clock, flags, until, left) ((void)(until), 0)
#endif

#ifndef MIXER_SOURCE
#define MIXER_SOURCE "../../linux/src/dsound_sdl.c"
#endif
#include MIXER_SOURCE

/* fake: the packets queued here have no completion event */
BOOL WINAPI SetEvent(HANDLE event)
{
	return TRUE;
}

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

/* the limiter as at launch */
static void start_over(void)
{
	memset(&limiter, 0, sizeof(limiter));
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
	unsigned long format, callback, frames;

	for (format = 0; format < COUNT(formats); format++)
	for (callback = 0; callback < COUNT(callbacks); callback++)
	for (frames = 1500; frames < 1500 + 97 * 12; frames += 97)
	{
		const unsigned long output_frames = 1024 * 8;
		float difference;

		render_sound(&formats[format], frames, 600, callbacks[callback], FALSE, reference, output_frames);
		render_sound(&formats[format], frames, 600, callbacks[callback], TRUE, rendered, output_frames);
		CHECK(heard_after(reference, &formats[format], frames, output_frames),
			"nothing is played past the last frame, so this case would miss a lost tail");
		difference = largest_difference(reference, rendered, output_frames);
		if (difference != 0.0f)
		{
			CHECK(0, "%lu Hz x%lu played at %lu, %lu frames, callback %lu: %.4f of the sound lost",
				formats[format].rate, formats[format].channels, formats[format].frequency, frames,
				callbacks[callback], difference);
			break;
		}
	}
}

/* a channel whose sound ended plays its next one as a new channel would, with nothing of the last one's end, gain or
position left over */
static void case_reuse(void)
{
	unsigned long format, gap;

	for (format = 0; format < COUNT(formats); format++)
	for (gap = 0; gap < 3; gap++)
	{
		const unsigned long callback = 960, output_frames = callback * 6;
		float difference;
		IDirectSoundStream *stream;
		unsigned long step;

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
		IDirectSoundStream_SetVolume(stream, 0);
		for (step = 0; step < 2000; step += 600)
			queue(stream, &formats[format], step, 2000 - step < 600 ? 2000 - step : 600);
		for (step = 0; step < output_frames; step += callback)
		{
			mix(rendered + step * 2, callback);
			streams_complete_finished();
		}
		stream->lpVtbl->Flush(stream);
		stream->lpVtbl->Release(stream);
		difference = largest_difference(reference, rendered, output_frames);
		CHECK(difference == 0.0f, "%lu Hz x%lu, gap %lu: differs from a new channel by %.4f",
			formats[format].rate, formats[format].channels, gap, difference);
	}
}

/* a sound the game stops is silent from then on: the end mix_voice plays out is for a sound that ended by itself */
static void case_stop(void)
{
	unsigned long format, index;

	for (format = 0; format < COUNT(formats); format++)
	{
		IDirectSoundStream *stream = open_stream(&formats[format]);
		BOOL silent = TRUE;

		start_over();
		queue(stream, &formats[format], 0, 20000);
		mix(rendered, 960);
		stream->lpVtbl->Flush(stream);
		mix(rendered, 960);
		/* past the frames the limiter still holds */
		for (index = LIMITER_LOOKAHEAD * 2; index < 960 * 2; index++)
			silent &= rendered[index] == 0.0f;
		CHECK(silent, "%lu Hz x%lu: still heard after it was stopped", formats[format].rate,
			formats[format].channels);
		stream->lpVtbl->Release(stream);
	}
}

static const struct { const char *name; void (*run)(void); } cases[] =
{
	{ "tail", case_tail }, { "reuse", case_reuse }, { "stop", case_stop },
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
