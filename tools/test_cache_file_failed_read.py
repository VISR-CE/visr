"""A map read that fails or comes up short must complete as failed, not end the game.

Bug class: an assertion ahead of the code that recovers from the same failure. A map's own offsets choose where a
texture or sound is read, and a file can be cut short, so the read can reach past the end. What was not read is
cleared: textures and sounds use their memory whatever the outcome.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

SOURCE = "source/cache/cache_files_windows.c"

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define CALLBACK
#define ERROR_SUCCESS 0
#define ERROR_HANDLE_EOF 38
typedef unsigned char boolean;
typedef unsigned char byte;
#define match_assert(file, line, value) do { if (!(value)) { puts("halt: " #value); exit(3); } } while (0)
#define match_warn(file, line, value) do { if (!(value)) puts("warning: " #value); } while (0)
enum { _cache_file_read_failed = 2 };
typedef struct { unsigned long Offset; void *hEvent; } OVERLAPPED;
STRUCT
PRODUCTION
static int check(unsigned long error_code, unsigned long transferred, boolean flag)
{
	byte buffer[20];
	volatile boolean done = FALSE;
	struct cache_file_request request;
	int index;

	memset(buffer, 0xAA, sizeof buffer);
	memset(&request, 0, sizeof request);
	request.size = 16;
	request.buffer = buffer;
	request.overlapped.hEvent = (void *)&done;
	request.pending = request.running = TRUE;
	cache_file_read_io_completion_routine(error_code, transferred, &request.overlapped);
	if (done != flag || request.pending || request.running)
		return 0;
	for (index = 0; index < 20; index++)
		if (buffer[index] != (index >= (int)transferred && index < 16 ? 0 : 0xAA))
			return 0;
	return 1;
}
int main(void)
{
	if (!(CHECK)) { puts("wrong"); return 1; }
	puts("ok");
	return 0;
}
"""


def run(check):
    text = (PROBE.replace("STRUCT", probe_source.structure(SOURCE, "cache_file_request"))
            .replace("PRODUCTION", probe_source.function(SOURCE, "cache_file_read_io_completion_routine"))
            .replace("CHECK", check))
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(text)
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout
    return out.stdout


def test_a_full_read_succeeds_untouched():
    assert "warning" not in run("check(ERROR_SUCCESS, 16, TRUE)")


def test_a_short_read_fails_and_clears_the_rest():
    run("check(ERROR_SUCCESS, 6, _cache_file_read_failed)")


def test_a_read_past_the_end_fails_and_clears_it_all():
    run("check(ERROR_HANDLE_EOF, 0, _cache_file_read_failed)")
