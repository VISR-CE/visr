"""A cloud state file that lost a part on its way to the disk must not replace the whole one."""
from pathlib import Path
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc

ROOT = Path(__file__).resolve().parent.parent

PROBE = r'''
#include <stdio.h>
#include <string.h>
#include <unistd.h>

/* the stream's real descriptor, with one write in the middle that the disk refuses */
static int real, writes, refuse, refuse_close;
static int probe_write(void *cookie, const char *data, int size)
{
	(void)cookie;
	if (++writes == refuse)
		return -1;
	return (int)write(real, data, size);
}
static int probe_close(void *cookie)
{
	(void)cookie;
	close(real);
	return refuse_close ? -1 : 0;
}
static FILE *probe_open(const char *path, const char *mode)
{
	FILE *file = fopen(path, mode);

	if (mode[0] != 'w')
		return file;
	real = dup(fileno(file));
	fclose(file);
	file = funopen(NULL, NULL, probe_write, NULL, probe_close);
	setvbuf(file, NULL, _IOFBF, 256);
	return file;
}
#define fopen probe_open
#define fileno(file) real
#include "cloud_saves.c"
#undef fopen

static struct cloud_engine engine;

static int holds_new(const char *path)
{
	static char text[65536];
	FILE *file = fopen(path, "r");

	text[fread(text, 1, sizeof(text) - 1, file)] = 0;
	fclose(file);
	return strcmp(text, "old\n") != 0;
}

int main(int count, char **arguments)
{
	FILE *file = fopen(arguments[1], "w");
	char temp[1100];
	int i;

	(void)count;
	fputs("old\n", file);
	fclose(file);
	snprintf(temp, sizeof(temp), "%s.tmp", arguments[1]);
	engine.state_path = arguments[1];
	for (i = 0; i < 40; i++)
	{
		snprintf(engine.bases[i].unit, sizeof(engine.bases[i].unit), "slot-%012d", i);
		memset(engine.bases[i].hash, 'a', 64);
	}
	engine.base_count = 40;
	engine.dirty = 1;
	refuse = 3;
	state_save(&engine);
	printf("refused writes>3=%d new=%d dirty=%d temp=%d\n", writes > 3, holds_new(arguments[1]), engine.dirty,
		access(temp, F_OK) == 0);
	engine.dirty = 1;
	refuse = 0;
	refuse_close = 1;
	state_save(&engine);
	printf("close new=%d dirty=%d temp=%d\n", holds_new(arguments[1]), engine.dirty, access(temp, F_OK) == 0);
	refuse_close = 0;
	state_save(&engine);
	printf("whole new=%d dirty=%d temp=%d\n", holds_new(arguments[1]), engine.dirty, access(temp, F_OK) == 0);
	return 0;
}
'''


@pytest.mark.skipif(not cc.available(apple=True), reason="needs funopen from Apple's C library")
def test_a_state_file_with_a_hole_is_not_kept(tmp_path):
    path, binary = tmp_path / "probe.c", tmp_path / "probe"
    path.write_text(PROBE)
    cc.build([path, "port/runtime/save_writer.c"], output=binary, apple=True,
             includes=[str(ROOT / "port/runtime")], libs=["z"])
    result = subprocess.run([binary, tmp_path / "state"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "refused writes>3=1 new=0 dirty=1 temp=0",
        "close new=0 dirty=1 temp=0",
        "whole new=1 dirty=0 temp=0",
    ]
