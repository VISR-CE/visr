"""More channels playing one sound than its class allows must not end the game.

Bug class: an assertion on a limit that another path into the same state does not keep. Speech with a source picks its
channel without `sound_channel_summary_build`, so more channels than the class limit can play one definition. The next
sound of that definition without a source then built the summary, whose assertion on the class limit ended the game.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/sound/sound_manager.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define NUMBEROF(array) (sizeof(array)/sizeof((array)[0]))
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define MAXIMUM_SOUND_INSTANCES_PER_DEFINITION 16
#define MAXIMUM_SOUND_INSTANCES_PER_OBJECT_PER_DEFINITION 16
#define CHANNELS 40
typedef unsigned char boolean;
struct sound_class { short maximum_number_per_definition, maximum_number_per_object; };
struct sound_definition { short sound_class, compression, encoding, sample_rate; };
struct sound_source { short spatialization_mode; };
struct sound_datum { long definition_index, source_identifier; struct sound_source source; };
struct sound_channel_datum { long sound_index; unsigned long type_flags; };
static struct { short channel_count; } sound_manager_globals = { CHANNELS };
static struct sound_class the_class = { 4, 2 };
static struct sound_definition the_definition;
static struct sound_datum sounds[CHANNELS + 1];
static struct sound_channel_datum channels[CHANNELS];
static struct sound_class *sound_class_get(short index) { (void)index; return &the_class; }
static struct sound_definition *sound_definition_get(long index) { (void)index; return &the_definition; }
static struct sound_datum *sound_get(long index) { return &sounds[index]; }
static struct sound_channel_datum *channel_get(short index) { return &channels[index]; }
static boolean sound_valid_for_channel(short a, short b, short c, short d, unsigned long flags)
{ (void)a; (void)b; (void)c; (void)d; (void)flags; return TRUE; }
STRUCT
PRODUCTION
/* the first `playing` channels play the same definition from the same source as the new sound */
static struct sound_channel_summary summarize(int playing, long source)
{
	/* the guard words show a write past either list */
	struct { struct sound_channel_summary summary; long guard; } world = { .guard = 0x5afe };
	int index;
	for (index = 0; index < CHANNELS; index++)
	{
		channels[index].sound_index = index < playing ? index : NONE;
		sounds[index].definition_index = 7;
		sounds[index].source_identifier = source;
	}
	sounds[CHANNELS].definition_index = 7;
	sounds[CHANNELS].source_identifier = source;
	sound_channel_summary_build(&world.summary, CHANNELS);
	if (world.guard != 0x5afe || world.summary.maximum_source_instance_count != 2 || world.summary.maximum_instance_count != 4)
	{
		puts("wrote past a list");
		exit(1);
	}
	return world.summary;
}
int main(void)
{
	int playing;
	for (playing = 0; playing <= CHANNELS; playing++)
	{
		struct sound_channel_summary summary = summarize(playing, NONE);
		int index, listed = playing < 16 ? playing : 16;
		if (summary.like_definition_count != listed || summary.like_source_count != 0) { puts("wrong count without a source"); return 1; }
		summary = summarize(playing, 9);
		if (summary.like_definition_count != listed || summary.like_source_count != listed) { puts("wrong count with a source"); return 1; }
		for (index = 0; index < listed; index++)
		{
			if (summary.like_definition_channels[index] != index || summary.like_source_channels[index] != index) { puts("wrong channel"); return 1; }
		}
	}
	puts("ok");
	return 0;
}
"""


def test_more_like_channels_than_the_class_limit_do_not_halt():
    text = probe_source.text(SOURCE, errors="replace")
    struct = text[text.index("struct sound_channel_summary\n{"):]
    struct = struct[:struct.index("};") + 2]
    body = probe_source.function(SOURCE, "sound_channel_summary_build")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("STRUCT", struct).replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout
