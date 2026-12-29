"""A recorded animation's malformed time delta must stop the recording, not the game.

Bug class: an assertion on a value read from a map. A time delta written in a longer form than it needs, or a delta of
an unknown form, is damage in the stream, like the truncated stream and unknown event that already stop the recording.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/cutscene/recorded_animation_playback.c"

PROBE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef float real;
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define match_vassert(file, line, value, message) match_assert(file, line, value)
#define UNSIGNED_CHAR_MAX 255
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define match_warn(file, line, value)
#define _error_silent 0
struct animation_playback_controller { int unused; };
struct recorded_unit_control { int unused; };
static int applied;
static void error(int priority, char const *message, ...) { (void)priority; (void)message; }
EVENTS
DELTAS
HEADER
typedef void (*recorded_animation_apply_proc)(struct animation_playback_controller *, struct recorded_unit_control *,
	struct animation_event_header const *, byte const **);
static void apply_one(struct animation_playback_controller *state, struct recorded_unit_control *control,
	struct animation_event_header const *header, byte const **stream)
{ (void)state; (void)control; (void)header; (*stream)++; applied++; }
static recorded_animation_apply_proc apply_funcs[4] = { 0, 0, apply_one, apply_one };
static byte const event_data_sizes[4] = { 0, 0, 1, 1 };
DAMAGED
PRODUCTION

static int play(byte const *stream, int size, long ticks)
{
	struct animation_playback_controller state;
	struct recorded_unit_control control;
	byte const *position = stream;

	applied = 0;
	return recorded_animation_apply_event_stream(&state, &control, &ticks, &position, stream + size);
}

static byte header(int delta, int event)
{
	struct animation_event_header value;
	byte result;

	value.time_delta = delta;
	value.event_type = event;
	memcpy(&result, &value, 1);
	return result;
}

int main(void)
{
	int delta;
	int set = _playback_animation_state_set;

	for (delta = 0; delta < 256; delta++)
	{
		byte as_byte[] = { header(_time_delta_byte, set), delta, 7, header(_time_delta_zero, _playback_end) };
		byte as_word[] = { header(_time_delta_word, set), delta, 0, 7, header(_time_delta_zero, _playback_end) };
		int damaged = delta <= 1;

		play(as_byte, sizeof(as_byte), delta);
		if (applied != !damaged) { printf("byte delta %d applied %d\n", delta, applied); return 1; }
		if (play(as_word, sizeof(as_word), delta) || applied) { printf("word delta %d played\n", delta); return 1; }
	}
	{
		byte good[] = { header(_time_delta_word, set), 0, 1, 7, header(_time_delta_one, set), 7,
			header(_time_delta_zero, _playback_end) };

		if (!play(good, sizeof(good), 255) || applied != 0) { puts("early"); return 1; }
		if (!play(good, sizeof(good), 256) || applied != 1) { puts("first event"); return 1; }
		if (play(good, sizeof(good), 257) || applied != 2) { puts("end"); return 1; }
	}
	puts("ok");
	return 0;
}
"""


def run(**parts):
    program = PROBE
    for name, text in parts.items():
        assert program.count(name) == 1
        program = program.replace(name, text)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(program)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout


def test_a_malformed_time_delta_stops_the_recording():
    run(EVENTS=probe_source.enumeration(SOURCE, "_playback_end"),
        DELTAS=probe_source.enumeration(SOURCE, "_time_delta_zero"),
        HEADER=probe_source.structure(SOURCE, "animation_event_header"),
        DAMAGED=probe_source.function(SOURCE, "recorded_animation_stream_damaged"),
        PRODUCTION=probe_source.function(SOURCE, "recorded_animation_apply_event_stream"))
