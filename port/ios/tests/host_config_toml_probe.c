/* The host reads config.toml as the game does: the same files give the same values. Every case is a file and a
setting; the expected value is what tomlc17 gives the game (after the game's folding of repeated tables and keys,
port/linux/src/port_config_fold.h), checked against the table here and against the host's readers
(port/ios/host/host_config.c). The forms are the ones a hand-written line scanner got wrong: single-quoted strings,
escapes, multi-line literals, quoted keys, spaced headers, top-level dotted keys, quoted numbers, comments,
inline tables, repeated tables and keys, and files that do not parse. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "host_config.h"
#include "tomlc17.h"
#include "../../linux/src/port_config_fold.h"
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
	char *folded = config_fold_repeats(file, NULL);
	const char *source = folded ? folded : file;
	toml_result_t result = toml_parse(source, (int)strlen(source));
	toml_datum_t datum;
	char kind = 0;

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

static void write_file(const char *text)
{
	FILE *file = fopen("config.toml", "w");

	assert(file);
	fputs(text, file);
	fclose(file);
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
	printf("host config toml probe ok\n");
	return 0;
}
