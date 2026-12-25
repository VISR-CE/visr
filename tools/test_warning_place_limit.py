"""A warning that fails every frame does not write a line every frame, in any build.

Bug class: a check that notes its failure and carries on sits in a path that
runs every frame or tick, so one bad value in a map floods the debug file.
`release_assert_failed` limits each place to its 1st, 10th, 100th failure and
so on; the checked build's `display_assert` wrote every one. Both now ask
`failed_check_place_count`, and a halt is still noted every time.
"""
from pathlib import Path
import subprocess
import tempfile

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source/cseries/cseries.c"

PROBE = r"""
#include <stdio.h>
#include <stddef.h>
#define TRUE 1
#define FALSE 0
#define NUMBEROF(array) (sizeof(array)/sizeof((array)[0]))
typedef unsigned char boolean;
enum { _error_silent, _error_log };
static int lines, walks;
static void error(int priority, char const *format, ...) { (void)priority; (void)format; lines++; }
static void stack_walk(int levels) { (void)levels; walks++; }
static int halts;
static char const *failed_check_expression;
static void failed_check(char const *file, long line, char const *expression, char const *message)
{
	(void)file; (void)line; (void)expression; (void)message;
	halts++;
}
PRODUCTION
int main(void)
{
	static char here[] = "here.c", there[] = "there.c";
	int count;

	/* 1,000 failures of one warning: the 1st, 10th, 100th and 1,000th are noted */
	for (count = 0; count < 1000; count++) display_assert("warned", here, 5, FALSE);
	if (lines != 4) { printf("one place wrote %d lines\n", lines); return 1; }
	/* another place, and another line of the same file, each start their own count */
	display_assert("warned", there, 5, FALSE);
	display_assert("warned", here, 6, FALSE);
	if (lines != 6) { puts("a new place was not noted"); return 1; }
	/* the journal of failed checks is for halts */
	if (halts) { puts("a warning reached the journal"); return 1; }
	/* a halt is noted every time, with its stack */
	lines = 0;
	for (count = 0; count < 3; count++) display_assert("halted", here, 5, TRUE);
	if (lines != 3 || walks != 3 || halts != 3) { puts("a halt was not noted"); return 1; }
	puts("ok");
	return 0;
}
"""


def test_checked_build_limits_a_warning_per_place():
    body = probe_source.function(SOURCE, "failed_check_place_count") + "\n" + \
        probe_source.function(SOURCE, "failed_check_place_reports") + "\n" + probe_source.function(SOURCE, "display_assert")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "p.c", Path(tmp) / "p"
        src.write_text(PROBE.replace("PRODUCTION", body))
        cc.build([src], output=exe, port_stubs=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and "ok" in out.stdout, out.stdout
