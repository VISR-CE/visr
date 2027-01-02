"""Emptying the sound cache must wait for the reads that are still filling it.

Bug class: a block freed while a read into it is under way. A sound being read has no references yet, so
`sound_cache_flush` freed its block, and the read then landed in the sound that took the block next.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/cache/xbox_sound_cache.c"

PROBE = r"""
#include <stdio.h>
#include <stddef.h>
struct sound { int index; };
struct xbox_cache_sound_datum { short software_reference_count, hardware_reference_count; struct sound *sound; int reading, deleted; };
struct data_iterator { int next; };
static struct { void *cache_sounds; } xbox_sound_cache_globals;
static struct sound names[3] = { { 0 }, { 1 }, { 2 } };
/* one being read, one idle, one playing */
static struct xbox_cache_sound_datum blocks[3] = { { 0, 0, &names[0], 1, 0 }, { 0, 0, &names[1], 0, 0 }, { 0, 1, &names[2], 0, 0 } };
static int freed_while_reading;
static void data_iterator_new(struct data_iterator *iterator, void *data) { (void)data; iterator->next = 0; }
static void *data_iterator_next(struct data_iterator *iterator) { return iterator->next < 3 ? &blocks[iterator->next++] : NULL; }
void cache_file_block_until_not_busy(void) { blocks[0].reading = 0; }
static void sound_cache_sound_delete(struct sound *sound)
{ freed_while_reading += blocks[sound->index].reading; blocks[sound->index].deleted = 1; }
PRODUCTION
int main(void)
{
	sound_cache_flush();
	if (freed_while_reading) { puts("freed a block that was being read"); return 1; }
	if (!blocks[0].deleted || !blocks[1].deleted || blocks[2].deleted) { puts("wrong blocks freed"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_flush_waits_for_reads():
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", probe_source.function(SOURCE, "sound_cache_flush")))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout
