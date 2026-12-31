/* The host reads config.toml as the game does: the same files give the same values. Every case is a file and a
setting; the expected value is what tomlc17 gives the game (after the game's folding of repeated tables and keys,
port/linux/src/port_config_text.h), checked against the table here and against the host's readers
(port/ios/host/host_config.c). The forms are the ones a hand-written line scanner got wrong: single-quoted strings,
escapes, multi-line literals, quoted keys, spaced headers, top-level dotted keys, quoted numbers, comments,
inline tables, repeated tables and keys, and files that do not parse. */
#include <assert.h>
#include <locale.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include "host_config.h"
#include "tomlc17.h"
#include "../../linux/src/port_config_text.h"
#include "../../linux/src/port_graphics_modes.h"
#include "test_tmpdir.h"

/* a setting's text (a string unquoted) by the game's rules: S a string, N a number, B true or false,
and 0 where the game has nothing (a missing key, a file that does not parse, another type) */
struct row
{
	const char *file, *name;
	char kind;
	const char *text;
};

static const struct row rows[] = {
	{ "[test]\nvalue = \"plain\"\n", "test.value", 'S', "plain" },
	{ "[test]\nvalue = 'single'\n", "test.value", 'S', "single" },
	{ "[test]\nvalue = \"a\\\"b\"\n", "test.value", 'S', "a\"b" },
	{ "[test]\nvalue = \"a\\\\b\"\n", "test.value", 'S', "a\\b" },
	{ "[test]\nvalue = \"a\\u0041\\t\"\n", "test.value", 'S', "aA\t" },
	{ "[test]\nvalue = 'a\\b'\n", "test.value", 'S', "a\\b" },
	{ "[test]\nvalue = '''x'''\n", "test.value", 'S', "x" },
	{ "[test]\nvalue = '''\nx\ny'''\n", "test.value", 'S', "x\ny" },
	{ "[test]\nvalue = \"\"\"x\"\"\"\n", "test.value", 'S', "x" },
	{ "[test]\nvalue = \"a#b\" # c\n", "test.value", 'S', "a#b" },
	{ "[test]\nvalue = 'a#b' # c\n", "test.value", 'S', "a#b" },
	{ "[test]\nvalue = \"\"\n", "test.value", 'S', "" },
	{ "[test]\n\"value\" = 'quoted key'\n", "test.value", 'S', "quoted key" },
	{ "[test]\n'value' = 'quoted key'\n", "test.value", 'S', "quoted key" },
	{ "[ test ]\nvalue = 'spaced header'\n", "test.value", 'S', "spaced header" },
	{ "[\"test\"]\nvalue = 'quoted header'\n", "test.value", 'S', "quoted header" },
	{ "test.value = 'dotted'\n", "test.value", 'S', "dotted" },
	{ "test = { value = 'inline' }\n", "test.value", 'S', "inline" },
	{ "[test.sub]\nvalue = 'nested'\n", "test.sub.value", 'S', "nested" },
	{ "[test]\nvalue = 'kept' # note\n", "test.value", 'S', "kept" },
	{ "[test]\nvalue   =   'spaces'   \n", "test.value", 'S', "spaces" },
	{ "[test]\r\nvalue = 'crlf'\r\n", "test.value", 'S', "crlf" },
	{ "[test]\nother = 1\n[test2]\nvalue = 'else'\n", "test.value", 0, NULL },
	{ "[test]\nvalue = 'a'\n[test]\nother = 'b'\n", "test.other", 'S', "b" },
	{ "[test]\nvalue = 'first'\nvalue = 'second'\n", "test.value", 'S', "first" },
	{ "[test]\nvalue = 'first'\n[other]\nx = 1\n[test]\nvalue = 'second'\nmore = 1\n", "test.value", 'S', "first" },
	{ "[test]\nvalue = 'x'\n", "test.missing", 0, NULL },
	{ "[test]\nvalue = true\n", "test.value", 'B', "true" },
	{ "[test]\nvalue = false # off\n", "test.value", 'B', "false" },
	{ "[test]\nvalue = 2\n", "test.value", 'N', "2" },
	{ "[test]\nvalue = 2.5\n", "test.value", 'N', "2.5" },
	{ "[test]\nvalue = -3\n", "test.value", 'N', "-3" },
	{ "[test]\nvalue = 1_000\n", "test.value", 'N', "1000" },
	{ "[test]\nvalue = 0x10\n", "test.value", 'N', "16" },
	{ "[test]\nvalue = 1e2\n", "test.value", 'N', "100" },
	{ "[test]\nvalue = \"2.5\"\n", "test.value", 'S', "2.5" },
	{ "[test]\nvalue = [1, 2]\n", "test.value", 0, NULL },
	/* a file TOML rejects is the game's defaults */
	{ "[test\nvalue = 'x'\n", "test.value", 0, NULL },
	{ "[test]\nvalue = 'unterminated\n", "test.value", 0, NULL },
	{ "[test]\nvalue = \n", "test.value", 0, NULL },
	{ "[test]\nvalue = 'x'\nother = @\n", "test.value", 0, NULL },
	{ "", "test.value", 0, NULL },
};

/* the game's reading of a setting: the expected kind and text, from tomlc17 (after the folding) */
static char reference(const char *file, const char *name, char *text, size_t size)
{
	char *folded = NULL;
	toml_result_t result;
	toml_datum_t datum;
	char kind = 0;

	config_text_read(file, &result, &folded, NULL);
	if (result.ok)
	{
		datum = toml_seek(result.toptab, name);
		if (datum.type == TOML_STRING)
			kind = 'S', snprintf(text, size, "%s", datum.u.s);
		else if (datum.type == TOML_BOOLEAN)
			kind = 'B', snprintf(text, size, "%s", datum.u.boolean ? "true" : "false");
		else if (datum.type == TOML_INT64)
			kind = 'N', snprintf(text, size, "%lld", (long long)datum.u.int64);
		else if (datum.type == TOML_FP64)
			kind = 'N', snprintf(text, size, "%g", datum.u.fp64);
	}
	toml_free(result);
	free(folded);
	return kind;
}

static int cut_warnings;
static char cut_warning[512];
/* fake: counts and keeps the reader's warnings */
void host_logf(int priority, const char *format, ...)
{
	va_list arguments;

	(void)priority;
	va_start(arguments, format);
	vsnprintf(cut_warning, sizeof(cut_warning), format, arguments);
	va_end(arguments);
	cut_warnings++;
}

static void write_file(const char *text)
{
	FILE *file = fopen("config.toml", "w");

	assert(file);
	fputs(text, file);
	fclose(file);
}

static volatile int reader_stop;
static int reader_misses, reader_reads;

static void *read_during_writes(void *unused)
{
	(void)unused;
	while (!reader_stop)
	{
		char text[16];

		host_config_string("test.flag", "<none>", text, sizeof(text));
		if (strcmp(text, "true") && strcmp(text, "false"))
			reader_misses++;
		if (host_config_integer("test.other", -1) != 12345)
			reader_misses++;
		reader_reads++;
	}
	return NULL;
}

int main(void)
{
	char directory[PATH_MAX];
	size_t index;

	assert(test_mkdtemp(directory, sizeof(directory), "host-config-toml") && chdir(directory) == 0);
	unsetenv("HALO_BENCHMARK_SUITE");
	for (index = 0; index < sizeof(rows) / sizeof(rows[0]); index++)
	{
		const struct row *row = &rows[index];
		char expected[256] = "", got[256];
		char kind = reference(row->file, row->name, expected, sizeof(expected));
		double real;

		/* the table itself: the reference is what the row says */
		if (kind != row->kind || (kind && strcmp(expected, row->text)))
		{
			fprintf(stderr, "row %zu: the table says %c %s, tomlc17 gives %c %s\n", index, row->kind, row->text ? row->text : "",
				kind ? kind : '0', expected);
			return 1;
		}
		write_file(row->file);
		/* every scalar reads as text (the callers read settings the game holds as booleans and numbers as strings) */
		host_config_string(row->name, "<none>", got, sizeof(got));
		if (strcmp(got, kind ? expected : "<none>"))
		{
			fprintf(stderr, "row %zu: host_config_string(%s) of %s gives \"%s\", not \"%s\"\n", index, row->name, row->file, got,
				kind ? expected : "<none>");
			return 1;
		}
		/* a number reads only from a number: a string or true/false is the wrong type, and the fallback answers */
		real = host_config_real(row->name, -999.0);
		if (kind == 'N' ? real != atof(expected) : real != -999.0)
		{
			fprintf(stderr, "row %zu: host_config_real(%s) of %s gives %g\n", index, row->name, row->file, real);
			return 1;
		}
	}

	/* display.graphics through the host's reader, as the game parses it */
	{
		static const struct { const char *file; int mode; } graphics[] = {
			{ "[display]\ngraphics = \"hardcore\"\n", GRAPHICS_MODE_HARDCORE },
			{ "[display]\ngraphics = 'hardcore'\n", GRAPHICS_MODE_HARDCORE },
			{ "[display]\ngraphics = '''classic'''\n", GRAPHICS_MODE_CLASSIC },
			{ "[ display ]\ngraphics = 'classic'\n", GRAPHICS_MODE_CLASSIC },
			{ "display.graphics = 'classic'\n", GRAPHICS_MODE_CLASSIC },
			{ "[display]\n\"graphics\" = 'hardcore'\n", GRAPHICS_MODE_HARDCORE },
			{ "[display]\ngraphics = 'hardcore' # old\n", GRAPHICS_MODE_HARDCORE },
			{ "[display]\ngraphics = 'bogus'\n", GRAPHICS_MODE_ENHANCED },
			{ "[display]\ngraphics = 1\n", GRAPHICS_MODE_ENHANCED },
			{ "[display\ngraphics = 'hardcore'\n", GRAPHICS_MODE_ENHANCED },
			{ "[display]\ngraphics = 'classic'\n[display]\ngraphics = 'hardcore'\n", GRAPHICS_MODE_CLASSIC },
			{ "", GRAPHICS_MODE_ENHANCED },
		};

		for (index = 0; index < sizeof(graphics) / sizeof(graphics[0]); index++)
		{
			write_file(graphics[index].file);
			if (host_config_graphics_mode() != graphics[index].mode)
			{
				fprintf(stderr, "graphics row %zu: %s gives mode %d, not %d\n", index, graphics[index].file,
					host_config_graphics_mode(), graphics[index].mode);
				return 1;
			}
		}
	}

	/* a changed file is read again, even one of the same size written in the same second; a removed file reads as absent */
	{
		char text[32];

		write_file("[test]\nvalue = 'aaaa'\n");
		host_config_string("test.value", "none", text, sizeof(text));
		assert(!strcmp(text, "aaaa"));
		write_file("[test]\nvalue = 'bbbb'\n");
		host_config_string("test.value", "none", text, sizeof(text));
		assert(!strcmp(text, "bbbb"));
		assert(host_config_write_boolean("test.flag", 1) == 1);
		host_config_string("test.flag", "none", text, sizeof(text));
		assert(!strcmp(text, "true"));
		unlink("config.toml");
		host_config_string("test.value", "none", text, sizeof(text));
		assert(!strcmp(text, "none"));
	}

	/* typed readers: only the TOML type counts, as in the game (a wrong type is the fallback) */
	{
		char number[32];

		write_file("[test]\nflag = true\nno = false\ntext = \"true\"\nwhole = 7\nreal = 7.5\nneg = -3\n");
		assert(host_config_boolean("test.flag", 0) == 1);
		assert(host_config_boolean("test.no", 1) == 0);
		assert(host_config_boolean("test.text", 0) == 0 && host_config_boolean("test.text", 1) == 1);   /* a string is not a boolean */
		assert(host_config_boolean("test.whole", 0) == 0 && host_config_boolean("test.whole", 1) == 1);
		assert(host_config_boolean("test.missing", 1) == 1);
		assert(host_config_integer("test.whole", 0) == 7);
		assert(host_config_integer("test.neg", 0) == -3);
		assert(host_config_integer("test.real", 99) == 99);                                              /* a real is not a whole number */
		assert(host_config_integer("test.text", 99) == 99 && host_config_integer("test.flag", 99) == 99);
		assert(host_config_real("test.whole", 0) == 7.0 && host_config_real("test.real", 0) == 7.5);
		/* ... and the region's decimal comma changes nothing, whoever set the locale */
		assert(setlocale(LC_NUMERIC, "fr_FR.UTF-8") && strtod("7,5", NULL) == 7.5);
		assert(host_config_real("test.real", 0) == 7.5);
		host_config_string("test.real", "none", number, sizeof(number));
		assert(!strcmp(number, "7.5"));
		assert(setlocale(LC_NUMERIC, "C"));
		unlink("config.toml");
		assert(host_config_integer("test.whole", 5) == 5 && host_config_boolean("test.flag", 1) == 1);
	}

	/* the writer sets the key as TOML spells it (never a second one), keeps the rest, and refuses to break a file */
	{
		static const struct { const char *file, *name; int value; } writes[] = {
			{ "[test]\nflag = true\nother = 1\n", "test.flag", 0 },
			{ "[ test ]\nflag = true\n", "test.flag", 0 },
			{ "[\"test\"]\nflag = true\n", "test.flag", 0 },
			{ "[test]\n\"flag\" = true\n", "test.flag", 0 },
			{ "[test]\n'flag' = true\n", "test.flag", 0 },
			{ "[test]\nflag=true # on\n", "test.flag", 0 },
			{ "test.flag = true\n", "test.flag", 0 },
			{ "[test]\nother = 1\n", "test.flag", 1 },
			{ "[other]\nx = 1\n", "test.flag", 1 },
			{ "", "test.flag", 1 },
			{ "[test]\nflag = true\n[test]\nflag = false\n", "test.flag", 0 },   /* the game's repeated-table fold */
			{ "[a.b]\nflag = false\n", "a.b.flag", 1 },
		};

		for (index = 0; index < sizeof(writes) / sizeof(writes[0]); index++)
		{
			char text[8];
			char expected[8];

			write_file(writes[index].file);
			if (host_config_write_boolean(writes[index].name, writes[index].value) != 1)
			{
				fprintf(stderr, "writer row %zu: %s refused\n", index, writes[index].file);
				return 1;
			}
			/* the file parses, holds the setting once, and reads back as written */
			snprintf(expected, sizeof(expected), "%s", writes[index].value ? "true" : "false");
			host_config_string(writes[index].name, "<none>", text, sizeof(text));
			if (strcmp(text, expected) || host_config_boolean(writes[index].name, !writes[index].value) != writes[index].value)
			{
				fprintf(stderr, "writer row %zu: %s reads %s after the write\n", index, writes[index].file, text);
				return 1;
			}
			assert(access("config.toml.tmp", F_OK) != 0);
		}
		/* a line elsewhere in the file survives */
		write_file("# mine\n[test]\nflag = true\nother = 1\n[x]\ny = 2\n");
		assert(host_config_write_boolean("test.flag", 0) == 1);
		assert(host_config_integer("test.other", 0) == 1 && host_config_integer("x.y", 0) == 2);
		{
			FILE *file = fopen("config.toml", "r");
			char text[256];
			size_t length = fread(text, 1, sizeof(text) - 1, file);

			fclose(file);
			text[length] = 0;
			assert(!strncmp(text, "# mine\n", 7));
		}
		/* a value that would not parse is never written over a file that parses: an inline table over the table */
		write_file("test = { flag = true }\n");
		{
			int refused = host_config_write_boolean("test.flag", 0);
			char text[8];

			host_config_string("test.flag", "<none>", text, sizeof(text));
			assert(refused == 1 ? !strcmp(text, "false") : !strcmp(text, "true"));   /* written whole, or untouched */
		}
	}

	/* a truncated file (the game or an editor cut mid-line) reads as the defaults, and a write into it is a file again */
	{
		char text[32];

		write_file("[test]\nvalue = 'abc\nother = 1\n");
		host_config_string("test.value", "none", text, sizeof(text));
		assert(!strcmp(text, "none"));
		assert(host_config_integer("test.other", 4) == 4 && host_config_boolean("test.flag", 1) == 1);
		write_file("[test]\nvalue = 'abc'\nflag = tr");
		assert(host_config_boolean("test.flag", 1) == 1);
		write_file("[test]\nvalue = 'abc'\n[te");
		host_config_string("test.value", "none", text, sizeof(text));
		assert(!strcmp(text, "none"));
	}

	/* a read during a rewrite: the host's own writer and a reader on another thread, a thousand rewrites; the reader
	only ever sees a whole file, so the value is true or false, never the fallback */
	{
		pthread_t reader;
		int rewrites;

		write_file("[test]\nflag = true\nother = 12345\n");
		reader_stop = 0;
		pthread_create(&reader, NULL, read_during_writes, NULL);
		for (rewrites = 0; rewrites < 1000; rewrites++)
			assert(host_config_write_boolean("test.flag", rewrites & 1) == 1);
		reader_stop = 1;
		pthread_join(reader, NULL);
		assert(reader_misses == 0 && reader_reads > 0);
		unlink("config.toml");
	}

	/* a key with a non-ASCII bare name, which tomlc17 R260821 read and R261116 does not: the file's other settings still
	   read, and the file is not touched by reading it */
	{
		static const char *const text = "[test]\nwhole = 8 # 8\n\xc3\xbc" "berschrift = 3\nflag = true\n";
		FILE *file;
		char after[256] = "";

		write_file(text);
		assert(host_config_integer("test.whole", -1) == 8 && host_config_boolean("test.flag", 0) == 1);
		file = fopen("config.toml", "r");
		assert(file);
		assert(fread(after, 1, sizeof(after) - 1, file) == strlen(text) && !strcmp(after, text));
		fclose(file);
		/* (a key in quotes is an ordinary key, and a line that goes on is a file TOML rejects whole) */
		write_file("[test]\nwhole = 8\n\"\xc3\xbc" "berschrift\" = 3\n");
		assert(host_config_integer("test.whole", -1) == 8);
		unlink("config.toml");
	}
	/* bug class: a value cut short without a word. The caller's buffer is the only limit, from the file and from the
	launch alike, and a value that does not fit is warned of once */
	{
		char path[601], file[700], whole[1024], small[64];

		memset(path, 'p', sizeof(path) - 1);
		path[0] = '/';
		path[sizeof(path) - 1] = 0;
		snprintf(file, sizeof(file), "[test]\nlong_path = \"%s\"\n", path);
		write_file(file);
		cut_warnings = 0;
		host_config_string("test.long_path", "", whole, sizeof(whole));
		assert(!strcmp(whole, path) && !cut_warnings);
		host_config_string("test.long_path", "", small, sizeof(small));
		assert(strlen(small) == sizeof(small) - 1 && !strncmp(small, path, sizeof(small) - 1));
		assert(cut_warnings == 1 && strstr(cut_warning, "test.long_path"));
		host_config_string("test.long_path", "", small, sizeof(small));
		assert(cut_warnings == 1);
		snprintf(file, sizeof(file), "\"%s\"", path);
		setenv("HALO_SCREENSHOT_DIR", file, 1);
		host_config_string("debug.screenshot_directory", "", whole, sizeof(whole));
		assert(!strcmp(whole, path) && cut_warnings == 1);
		host_config_string("debug.screenshot_directory", "", small, sizeof(small));
		assert(!strncmp(small, path, sizeof(small) - 1) && cut_warnings == 2 && strstr(cut_warning, "debug.screenshot_directory"));
		unsetenv("HALO_SCREENSHOT_DIR");
		unlink("config.toml");
	}
	printf("host config toml probe ok\n");
	return 0;
}
