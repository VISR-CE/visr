"""Runs the 16-bit wide string and printf layer (`port/linux/src/msvc_wide.c`).

Every menu line, HUD message, player name and text file of the game goes through this file: the
host C library's wide functions take 32-bit characters, so the game's are replaced by these. The
whole file is compiled here with a 16-bit `wchar_t`, as the game is. The kinds of bug it is for:

- untrusted text: a format may come from a map, so any number of flags and digits, `%n`, or a
  format that ends in the middle of a conversion must neither write outside the buffer nor read a
  wrong argument for the conversions after it;
- a buffer one character too short: the output is cut, always ends in 0, and the caller is told;
- a character cut in half where text becomes UTF-8.

Buffers are allocated at their exact size, so the sanitizers see one character too many.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

pytestmark = pytest.mark.skipif(not cc.available(), reason="needs a C compiler")

SUBJECT = "port/linux/src/msvc_wide.c"

PLATFORM = """
/* fake: the host platform header; the wide layer takes only the Windows truth type from it */
#pragma once
typedef int BOOL;
#define TRUE 1
#define FALSE 0
"""

PROBE = r"""
#include "msvc_wide.c"

static int failures;

#define CHECK(condition) \
	do { if (!(condition)) { printf("line %d: %s\n", __LINE__, #condition); failures++; } } while (0)

/* fake: files opened and removed by path, which nothing here reaches */
int halo_linux_remove(const char *path)
{
	printf("HALT: removed %s\n", path);
	exit(3);
}

/* fake: as above */
FILE *halo_linux_fopen(const char *path, const char *mode)
{
	printf("HALT: opened %s as %s\n", path, mode);
	exit(3);
}

/* fake: as above */
FILE *halo_linux_freopen(const char *path, const char *mode, FILE *stream)
{
	printf("HALT: opened %s as %s over %p\n", path, mode, (void *)stream);
	exit(3);
}

static void show(const char *label, const wchar_t *string)
{
	printf("  %s", label);
	for (; *string; string++)
		printf(*string >= 0x20 && *string < 0x7f ? "%c" : "<%04x>", *string);
	printf("\n");
}

/* formats into a buffer of exactly `capacity` characters, no byte more */
static void expect(int line, size_t capacity, int result, const wchar_t *text, const wchar_t *format, ...)
{
	wchar_t *buffer = malloc(capacity ? capacity * sizeof(wchar_t) : 1);
	va_list arguments;
	int actual;

	if (capacity)
		msvc_wmemset(buffer, 0x7e7e, capacity);
	va_start(arguments, format);
	actual = msvc_vsnwprintf(buffer, capacity, format, arguments);
	va_end(arguments);
	if (actual != result || (capacity && (!msvc_wmemchr(buffer, 0, capacity) || msvc_wcscmp(buffer, text))))
	{
		printf("line %d: returned %d, wanted %d\n", line, actual, result);
		if (capacity && msvc_wmemchr(buffer, 0, capacity))
		{
			show("got    ", buffer);
			show("wanted ", text);
		}
		failures++;
	}
	free(buffer);
}

#define FORMATS(text, ...) expect(__LINE__, 64, (int)(sizeof(text) / sizeof(wchar_t)) - 1, text, __VA_ARGS__)

static void check_conversions(void)
{
	FORMATS(L"kills 7 of -12", L"kills %d of %i", 7, -12);
	FORMATS(L"[   42|42   |00042|+42| 42]", L"[%5d|%-5d|%05d|%+d|% d]", 42, 42, 42, 42, 42);
	FORMATS(L"[   42|42   ]", L"[%*d|%*d]", 5, 42, -5, 42);
	FORMATS(L"1:05.25", L"%d:%05.2f", 1, 5.25);
	FORMATS(L"0x1f 1F 17", L"%#x %X %o", 31, 31, 15);
	FORMATS(L"100%", L"%d%%", 100);
	/* sizes: a short is cut to its 16 bits, a 64-bit number takes all of its argument */
	FORMATS(L"-1 65535", L"%hd %hu", 0x1ffff, 0x1ffff);
	FORMATS(L"5000000000 -5000000000 3", L"%I64d %lld %ld", 5000000000LL, -5000000000LL, 3);
	FORMATS(L"0000BEEF", L"%p", (void *)0xbeef);
	/* strings: s is wide and S is narrow, unless a size says otherwise */
	FORMATS(L"wide narrow", L"%s %S", L"wide", "narrow");
	FORMATS(L"narrow narrow wide wide wide", L"%hs %hS %ls %ws %lS", "narrow", "narrow", L"wide", L"wide", L"wide");
	FORMATS(L"[  abc|abc  |ab|  ab]", L"[%5s|%-5s|%.2s|%4.*s]", L"abc", L"abc", L"abc", 2, L"abc");
	FORMATS(L"[  abc|abc  |ab]", L"[%5S|%-5S|%.2S]", "abc", "abc", "abc");
	FORMATS(L"(null) (null)", L"%s %S", NULL, NULL);
	FORMATS(L"[\x2603| \x00e9|\x00e9]", L"[%c|%2hc|%C]", 0x2603, 0xffe9, 0xffe9);
	/* narrow text is UTF-8 where it can be, and Latin-1 where it cannot */
	FORMATS(L"\x00e9 \x20ac \x00e9!", L"%S %S %S", "\xc3\xa9", "\xe2\x82\xac", "\xe9!");
}

static void check_short_buffers(void)
{
	expect(__LINE__, 6, 5, L"abcde", L"%s", L"abcde");
	expect(__LINE__, 5, -1, L"abcd", L"%s", L"abcde");
	expect(__LINE__, 5, -1, L"1234", L"%d", 12345);
	expect(__LINE__, 4, -1, L"   ", L"%40d", 1);
	expect(__LINE__, 1, -1, L"", L"%s", L"a");
	expect(__LINE__, 1, 0, L"", L"");
	expect(__LINE__, 0, -1, L"", L"abc");
}

static void check_formats_from_a_map(void)
{
	static wchar_t digits[600];
	wchar_t *cursor;

	/* never written, and the argument after it is still the right one */
	int untouched = 1234;

	FORMATS(L"a b 5", L"a %nb %d", &untouched, 5);
	CHECK(untouched == 1234);
	/* one that ends inside a conversion prints what came before it */
	FORMATS(L"end ", L"end %");
	FORMATS(L"end ", L"end %-08");
	FORMATS(L"end ", L"end %.3l");
	FORMATS(L"q 5", L"%q %d", 5);
	/* more flags than any conversion has, and all of them read */
	FORMATS(L"7    |", L"%--------------------5d|", 7);
	/* a width and a precision beyond any screen are held to 4096 */
	expect(__LINE__, 4100, 4096 + 1, NULL_PADDED, L"%99999999999999999999s|", L"");
	expect(__LINE__, 4100, 4096 + 1, NULL_PADDED, L"%*s|", INT_MAX, L"");
	expect(__LINE__, 5, -1, L"|   ", L"|%*s", INT_MIN, L"");
	expect(__LINE__, 5, -1, L"0000", L"%.99999999999999999999d", 1);
	expect(__LINE__, 5, -1, L"0000", L"%.*d", INT_MAX, 1);
	expect(__LINE__, 5, 2, L"ab", L"%.99999999999999999999s", L"ab");
	expect(__LINE__, 5, 2, L"ab", L"%.*s", -1, L"ab");
	/* hundreds of digits in both */
	cursor = digits;
	*cursor++ = '%';
	while (cursor < digits + 290)
		*cursor++ = '9';
	*cursor++ = '.';
	while (cursor < digits + 580)
		*cursor++ = '9';
	*cursor++ = 'd';
	expect(__LINE__, 3, -1, L"00", digits, 1);
	/* the longest a number is printed (`narrow`): it is cut, not overrun */
	expect(__LINE__, 5, -1, L"1000", L"%f", 1e308);
	expect(__LINE__, 5, -1, L"1000", L"%.4000f", 1e308);
}

static void check_copies(void)
{
	wchar_t *four = malloc(4 * sizeof(wchar_t));
	wchar_t text[16];

	/* a shorter source fills the rest with zeros; a longer one leaves no terminator */
	msvc_wmemset(four, 'x', 4);
	msvc_wcsncpy(four, L"a", 4);
	CHECK(four[0] == 'a' && !four[1] && !four[2] && !four[3]);
	msvc_wcsncpy(four, L"abcdef", 4);
	CHECK(four[0] == 'a' && four[3] == 'd');
	/* the count is of characters added, and a terminator always follows them */
	msvc_wcscpy(four, L"a");
	msvc_wcsncat(four, L"bcdef", 2);
	CHECK(!msvc_wcscmp(four, L"abc"));
	msvc_wcsncat(four, L"", 9);
	CHECK(!msvc_wcscmp(four, L"abc"));
	CHECK(msvc_wcsnlen(four, 2) == 2 && msvc_wcsnlen(four, 9) == 3);
	free(four);

	/* characters compare as unsigned, by at most the count, and without case where asked */
	CHECK(msvc_wcscmp(L"\xff21", L"a") > 0 && msvc_wcscmp(L"ab", L"abc") < 0);
	CHECK(!msvc_wcsncmp(L"abX", L"abY", 2) && msvc_wcsncmp(L"abX", L"abY", 3) < 0);
	CHECK(!msvc_wcsicmp(L"BLOOD Gulch \x00c9", L"blood gULCH \x00e9") && msvc_wcsicmp(L"a", L"B") < 0);
	CHECK(!msvc_wcsnicmp(L"ABx", L"aby", 2) && msvc_wcsnicmp(L"ABx", L"aby", 3) < 0);
	/* the multiplication and division signs lie among the letters, and have no case */
	CHECK(msvc_towlower(0xd7) == 0xd7 && msvc_towupper(0xf7) == 0xf7 && msvc_towupper(0xe9) == 0xc9);

	msvc_wcscpy(text, L"map/a30/a30");
	CHECK(msvc_wcschr(text, '/') == text + 3 && msvc_wcsrchr(text, '/') == text + 7);
	CHECK(msvc_wcschr(text, 0) == text + 11 && !msvc_wcschr(text, 'z'));
	CHECK(msvc_wcsstr(text, L"a30") == text + 4 && !msvc_wcsstr(text, L"a30/a31") && msvc_wcsstr(text, L"") == text);
	CHECK(msvc_wcsspn(text, L"pam") == 3 && msvc_wcscspn(text, L"0/") == 3);
	CHECK(msvc_wcspbrk(text, L"03") == text + 5 && !msvc_wcspbrk(text, L"xyz"));
}

static void check_tokens(void)
{
	wchar_t text[] = L",,red, blue,,";
	wchar_t empty[] = L",,";

	CHECK(!msvc_wcscmp(msvc_wcstok(text, L", "), L"red"));
	CHECK(!msvc_wcscmp(msvc_wcstok(NULL, L", "), L"blue"));
	CHECK(!msvc_wcstok(NULL, L", "));
	/* and it stays at the end */
	CHECK(!msvc_wcstok(NULL, L", "));
	CHECK(!msvc_wcstok(empty, L","));
}

static void check_numbers(void)
{
	const wchar_t *text = L"  -42nd";
	wchar_t *end;

	CHECK(msvc_wcstol(text, &end, 10) == -42 && end == text + 5);
	CHECK(msvc_wcstoul(L"ff", &end, 16) == 255 && !*end);
	text = L"none";
	CHECK(msvc_wcstol(text, &end, 10) == 0 && end == text);
	text = L"0.5\x00d7";
	CHECK(msvc_wcstod(text, &end) == 0.5 && end == text + 3);
	CHECK(msvc_wtoi(L"17\x0661") == 17);
}

/* `size` bytes hold `length` bytes of the text in UTF-8, and their terminator */
static void expect_utf8(int line, const wchar_t *text, size_t count, size_t size, const char *wanted)
{
	char *narrow = malloc(size ? size : 1);
	size_t length = wide_to_utf8(text, count, narrow, size);

	if (length != strlen(wanted) || (size && strcmp(narrow, wanted)))
	{
		printf("line %d: wrong UTF-8, %d bytes\n", line, (int)length);
		failures++;
	}
	free(narrow);
}

static void check_utf8(void)
{
	static const wchar_t rocket[] = { 'a', 0xd83d, 0xde80, 0 };
	static const wchar_t lone[] = { 0xd83d, 'a', 0 };

	expect_utf8(__LINE__, L"a\x00e9\x20ac", 9, 16, "a\xc3\xa9\xe2\x82\xac");
	expect_utf8(__LINE__, rocket, 9, 16, "a\xf0\x9f\x9a\x80");
	expect_utf8(__LINE__, lone, 9, 16, "\xed\xa0\xbd" "a");
	/* only whole characters are written, with room for the terminator */
	expect_utf8(__LINE__, rocket, 9, 6, "a\xf0\x9f\x9a\x80");
	expect_utf8(__LINE__, rocket, 9, 5, "a");
	expect_utf8(__LINE__, L"\x00e9", 9, 2, "");
	expect_utf8(__LINE__, L"a", 9, 1, "");
	expect_utf8(__LINE__, L"a", 9, 0, "");
	/* a count that ends between the halves of a pair does not read past it */
	expect_utf8(__LINE__, rocket, 2, 16, "a\xed\xa0\xbd");
	expect_utf8(__LINE__, L"abc", 2, 16, "ab");
}

static void check_streams(void)
{
	FILE *stream = tmpfile();
	wchar_t *line = malloc(4 * sizeof(wchar_t));

	CHECK(!msvc_fputws(L"ab\n\x20ac" L"defg", stream));
	CHECK(ftell(stream) == 16);
	rewind(stream);
	CHECK(fgetc(stream) == 'a' && fgetc(stream) == 0);
	rewind(stream);
	CHECK(msvc_fgetws(line, 4, stream) == line && !msvc_wcscmp(line, L"ab\n"));
	CHECK(msvc_fgetwc(stream) == 0x20ac && msvc_ungetwc(0x20ac, stream) == 0x20ac);
	/* a line longer than the buffer comes in pieces, and the end is not another line */
	CHECK(msvc_fgetws(line, 4, stream) == line && !msvc_wcscmp(line, L"\x20ac" L"de"));
	CHECK(msvc_fgetws(line, 4, stream) == line && !msvc_wcscmp(line, L"fg"));
	CHECK(!msvc_fgetws(line, 4, stream) && !msvc_fgetws(line, 0, stream));
	/* half a character at the end of the file is no character */
	fputc('z', stream);
	fseek(stream, -1, SEEK_CUR);
	CHECK(msvc_fgetwc(stream) == WEOF);
	fclose(stream);
	free(line);
}

int main(void)
{
	check_conversions();
	check_short_buffers();
	check_formats_from_a_map();
	check_copies();
	check_tokens();
	check_numbers();
	check_utf8();
	check_streams();
	printf("%d failures\n", failures);
	return failures != 0;
}
"""


def run_with(subject):
    """Compiles the wide layer from the text `subject`, and runs every check over it."""
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "platform.h").write_text(PLATFORM)
        # (only this header: the folder's others replace the host's own)
        (folder / "wchar.h").write_text((ROOT / "port/linux/include/wchar.h").read_text())
        (folder / "msvc_wide.c").write_text(subject)
        probe = PROBE.replace("NULL_PADDED", 'L"%s|"' % (" " * 4096))
        (folder / "probe.c").write_text(probe)
        binary = cc.build([folder / "probe.c"], output=folder / "probe", includes=[folder], sanitize=True,
                          options=["-fshort-wchar"],
                          relaxed=["format-nonliteral", "format-security", "deprecated-declarations"])
        result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
        return result.returncode, result.stdout + result.stderr


def subject():
    return (ROOT / SUBJECT).read_text()


def test_the_wide_string_layer_keeps_its_promises():
    code, output = run_with(subject())
    assert code == 0, output[-3000:]


@pytest.mark.parametrize("before, after", [
    # one character past the end of the buffer
    ("if (output->length + 1 < output->capacity)", "if (output->length < output->capacity + 1)"),
    # `%n` leaves its argument for the next conversion
    ("(void)va_arg(arguments, int *);", ""),
    # half a UTF-8 character is kept
    ("if (written + length + 1 > size)", "if (written + 1 + 1 > size)"),
])
def test_the_probe_sees_a_broken_layer(before, after):
    code, output = run_with(probe_source.mutated(subject(), before, after))
    assert code != 0, output[-3000:]
