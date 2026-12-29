#!/usr/bin/env python3
"""Runs the Microsoft C runtime stand-ins of `port/linux/src/msvc_crt.c` that handle text.

The port's `stdio.h` and `string.h` send the game's `sprintf`, `_snprintf` and `_stricmp` here. The kinds of bug it is for:

- a buffer one character too short: `_snprintf` has to say -1, which is how its callers notice that
  the text did not fit, and `snprintf` the length that was needed;
- untrusted text: a very long format, or one that ends inside a conversion, must stay inside the
  translation buffer;
- a wrong argument after a 64-bit one: `%I64d` read as 32 bits shifts everything behind it.

Buffers are allocated at their exact size, so the sanitizers see one character too many.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

pytestmark = pytest.mark.skipif(not cc.available(), reason="needs a C compiler")

CRT = "port/linux/src/msvc_crt.c"
FUNCTIONS = ("_stricmp", "_strnicmp", "_strlwr", "_strupr", "translate_format", "halo_linux_vsnprintf", "halo_linux_snprintf",
             "halo_linux_msvc_vsnprintf", "halo_linux_msvc_snprintf",
             "halo_linux_vsprintf", "halo_linux_sprintf")

HEAD = r"""
#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
"""

CHECKS = r"""
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL line %d: %s\n", __LINE__, #condition); return 1; } } while (0)
#define SAME(text, expected) (strcmp((text), (expected))==0)

static int test_formats(void)
{
	char *text= malloc(27);
	char *translated;
	char format[40];
	int offset;

	EXPECT(halo_linux_sprintf(text, "%I64d|%d|%s", 5000000000LL, 7, "end")==16 && SAME(text, "5000000000|7|end"));
	EXPECT(halo_linux_sprintf(text, "%-6I64x|%08I64X|%d", 0xabLL, 0xcdLL, 3)==17 && SAME(text, "ab    |000000CD|3"));
	EXPECT(halo_linux_sprintf(text, "%*I64d|%.2f", 5, 42LL, 1.5)==10 && SAME(text, "   42|1.50"));
	EXPECT(halo_linux_sprintf(text, "%I32d|%I32u|%d", 7, 4294967295u, 2)==14 && SAME(text, "7|4294967295|2"));
	/* only a conversion is translated, not text that looks like one */
	EXPECT(halo_linux_sprintf(text, "%%I64d I64 %I64d", 9LL)==11 && SAME(text, "%I64d I64 9"));
	free(text);
	/* `ll`, not `l`: a `long` has 32 bits on some of the port's targets */
	EXPECT(SAME(translate_format("%5I64u", format, sizeof(format)), "%5llu"));
	/* the conversion at each place around the end of a buffer of 16; it is cut, never written past the end */
	translated= malloc(16);
	for (offset= 0; offset<24; offset++)
	{
		memset(format, 'x', (size_t)offset);
		strcpy(format+offset, offset%2 ? "%I64d" : "%-08.3I64d");
		EXPECT(translate_format(format, translated, 16)==translated && strlen(translated)<16);
		EXPECT(strncmp(translated, format, offset<13 ? (size_t)offset : 13)==0);
	}
	free(translated);
	return 0;
}

static int test_bounds(void)
{
	char *four= malloc(4);

	/* what does not fit is cut, and the last character stays 0 */
	EXPECT(halo_linux_snprintf(four, 4, "%s", "abcdef")==6 && SAME(four, "abc"));
	EXPECT(halo_linux_msvc_snprintf(four, 4, "%s", "abc")==3 && SAME(four, "abc"));
	EXPECT(halo_linux_msvc_snprintf(four, 4, "%s", "abcd")==-1 && SAME(four, "abc"));
	EXPECT(halo_linux_msvc_snprintf(four, 4, "%s", "abcdef")==-1 && SAME(four, "abc"));
	EXPECT(halo_linux_msvc_snprintf(four, 4, "%s", "")==0 && SAME(four, ""));
	EXPECT(halo_linux_msvc_snprintf(NULL, 0, "%d", 12)==-1);
	free(four);
	return 0;
}

static int test_strings(void)
{
	char text[]= "Blood Gulch \xc9 [9]";

	EXPECT(_stricmp("Halo", "hALO")==0 && _stricmp("a", "B")<0 && _stricmp("b", "A")>0);
	EXPECT(_stricmp("map", "maps")<0 && _stricmp("maps", "map")>0 && _stricmp("", "")==0);
	EXPECT(_strnicmp("a10_x", "A10_y", 4)==0 && _strnicmp("a10_x", "A10_y", 5)<0 && _strnicmp("a", "b", 0)==0);
	EXPECT(_strnicmp("ab", "AB", 100)==0);
	EXPECT(_strlwr(text)==text && SAME(text, "blood gulch \xc9 [9]"));
	EXPECT(_strupr(text)==text && SAME(text, "BLOOD GULCH \xc9 [9]"));
	return 0;
}

int main(int argc, char **argv)
{
	char const *mode= argc>1 ? argv[1] : "";
	int result= !strcmp(mode, "formats") ? test_formats() : !strcmp(mode, "bounds") ? test_bounds() :
		!strcmp(mode, "strings") ? test_strings() : 2;

	if (!result) puts("ok");
	return result;
}
"""


def build(folder, before=None, after=None):
    """The probe; with `before` and `after`, one line of the real code changed for a negative control."""
    code = "\n\n".join(probe_source.function(CRT, name) for name in FUNCTIONS)
    if before is not None:
        code = probe_source.mutated(code, before, after)
    path = folder / "probe.c"
    path.write_text("\n".join([HEAD, code, CHECKS]))
    return cc.build([path], output=folder / "probe", std="gnu11", sanitize=True,
                    relaxed=["format-nonliteral", "format-security", "deprecated-declarations"])


def run(program, mode):
    result = subprocess.run([str(program), mode], capture_output=True, text=True, errors="replace")
    return result.returncode, result.stdout + result.stderr


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    return build(tmp_path_factory.mktemp("msvc_crt"))


@pytest.mark.parametrize("mode", ["formats", "bounds", "strings"])
def test_msvc_text_functions(probe, mode):
    assert run(probe, mode) == (0, "ok\n")


@pytest.mark.parametrize("mode, before, after", [
    ("formats", "*cursor && length + 3 < size", "*cursor"),
    ("bounds", "(size_t)result >= count", "(size_t)result > count"),
    ("strings", "for (; count;", "for (; count > 1;"),
])
def test_the_modes_can_fail(tmp_path, mode, before, after):
    code, output = run(build(tmp_path, before, after), mode)
    assert code != 0 and ("FAIL line" in output or "Sanitizer" in output), output
