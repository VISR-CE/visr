"""A fading sound whose listener is gone must stop, not play on from a listener that does not exist.

Bug class: an index into the split-screen listeners kept after the listener it names stopped being valid. A sound no
listener can hear fades for two seconds and kept the listener it last played to. When that player's listener was gone,
`update_channels` halted on it. A sound whose stored listener is still valid fades as before.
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
#include <string.h>
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= (1 << (bit))) : ((flags) &= ~(1 << (bit))))
#define PIN(value, low, high) ((value)<(low) ? (low) : (value)>(high) ? (high) : (value))
typedef unsigned char boolean;
typedef unsigned short word;
typedef float real;
enum { _sound_spatialization_mode_none, _sound_spatialization_mode_relative, _sound_spatialization_mode_absolute };
enum { _sound_impulse, _sound_loop_track, _sound_stopping_track };
enum { _sound_inaudible_bit, _sound_fade_mode_linear };
enum { _sound_class_other, _sound_class_scripted_dialog_to_player, _sound_class_scripted_dialog_to_other,
	_sound_class_scripted_dialog_force_unspatialized };
struct sound_source { short spatialization_mode; };
struct sound_definition { short sound_class; };
struct sound_datum { long definition_index; short type, listener_index, playing_channel_index; word flags; struct sound_source source; };
struct sound_listener { boolean valid; };
static struct { real ticks_elapsed, nondialog_gain; } sound_manager_globals;
static real sound_gain_under_dialog, sound_inaudible_fade_out_time = 2.f, sound_inaudible_fade_back_in_time, sound_player_fade_out_time;
static struct sound_definition the_definition;
static struct sound_datum the_sound;
static struct sound_listener listeners[4];
static short heard_by;
static int stops, fades;
static boolean players_are_all_dead(void) { return FALSE; }
static void *sound_data;
static long data_next_index(void *data, long index) { (void)data; return index == NONE ? 0 : NONE; }
static struct sound_datum *sound_get(long index) { (void)index; return &the_sound; }
static struct sound_definition *sound_definition_get(long index) { (void)index; return &the_definition; }
static struct sound_listener *listener_get(short index)
{ if (index < 0 || index >= 4) { puts("halt: listener index"); exit(3); } return &listeners[index]; }
static boolean channel_get_state(short index) { (void)index; return TRUE; }
static boolean refresh_sound(long index) { (void)index; return TRUE; }
static real sound_definition_get_maximum_distance(long index) { (void)index; return 1.f; }
static short source_audible(struct sound_source *source, real distance) { (void)source; (void)distance; return heard_by; }
static void render_debug_sound(long index) { (void)index; }
static void sound_start_fade(int mode, real time, long in, long out) { (void)mode; (void)time; (void)in; (void)out; fades++; }
static void sound_stop(long index) { (void)index; stops++; }
PRODUCTION
static void run(short mode, short stored, short heard, boolean fading)
{
	stops = fades = 0;
	memset(&the_sound, 0, sizeof(the_sound));
	the_sound.source.spatialization_mode = mode;
	the_sound.listener_index = stored;
	heard_by = heard;
	SET_FLAG(the_sound.flags, _sound_inaudible_bit, fading);
	refresh_sounds();
}
#define CHECK(value) do { if (!(value)) { puts("failed: " #value); return 1; } } while (0)
int main(void)
{
	listeners[0].valid = TRUE;
	/* its listener is there: the sound fades once and is left alone */
	run(_sound_spatialization_mode_absolute, 0, NONE, FALSE);
	CHECK(fades == 1 && stops == 0);
	run(_sound_spatialization_mode_absolute, 0, NONE, TRUE);
	CHECK(fades == 0 && stops == 0);
	/* its listener is gone, before the fade or during it */
	run(_sound_spatialization_mode_absolute, 1, NONE, FALSE);
	CHECK(stops == 1);
	run(_sound_spatialization_mode_absolute, 1, NONE, TRUE);
	CHECK(stops == 1);
	/* another listener still hears it: it plays on to that one */
	run(_sound_spatialization_mode_absolute, 1, 0, FALSE);
	CHECK(stops == 0 && the_sound.listener_index == 0);
	/* a sound with no place in the world does not use the listener */
	run(_sound_spatialization_mode_relative, 1, NONE, FALSE);
	CHECK(fades == 1 && stops == 0);
	puts("ok");
	return 0;
}
"""


def test_a_fading_sound_stops_when_its_listener_is_gone():
    body = probe_source.function(SOURCE, "refresh_sounds")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout
