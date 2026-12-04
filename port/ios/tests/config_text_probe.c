/* The shared config.toml text code (port/linux/src/port_config_text.h): setting one key in a file leaves every other
value alone, in every way TOML lets a file be laid out. The test composes files from header spellings, key spellings,
where the key lives (in its table, in a repeat of it, as a top-level dotted key, nowhere), and what lies around it
(comments, multi-line strings, arrays that run over lines, arrays of tables, CRLF, no final newline), sets the key, and
compares the two parsed trees with an oracle of its own: the target holds the new value and every other value is
identical. The file side: saves are whole and keep the mode and a link, a rename that fails leaves nothing behind, and
two writers at once lose neither change nor show a reader half a file. */
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "port_config_text.h"
#include "test_tmpdir.h"

/* ---------- the oracle: a tree as sorted "path type value" lines, apart from one path */

struct lines
{
	char **text;
	size_t count, capacity;
};

static void add_line(struct lines *lines, const char *path, const char *kind, const char *value)
{
	char buffer[1024];

	if (lines->count == lines->capacity)
	{
		lines->capacity = lines->capacity ? lines->capacity * 2 : 32;
		lines->text = realloc(lines->text, lines->capacity * sizeof(char *));
	}
	snprintf(buffer, sizeof(buffer), "%s %s %s", path, kind, value);
	lines->text[lines->count++] = strdup(buffer);
}

static void dump(toml_datum_t datum, const char *path, struct lines *lines)
{
	char value[256], sub[512];
	int index;

	switch (datum.type)
	{
	case TOML_STRING:
		add_line(lines, path, "string", datum.u.s);
		break;
	case TOML_INT64:
		snprintf(value, sizeof(value), "%lld", (long long)datum.u.int64);
		add_line(lines, path, "int", value);
		break;
	case TOML_FP64:
		snprintf(value, sizeof(value), "%.17g", datum.u.fp64);
		add_line(lines, path, "real", value);
		break;
	case TOML_BOOLEAN:
		add_line(lines, path, "bool", datum.u.boolean ? "true" : "false");
		break;
	case TOML_ARRAY:
		snprintf(value, sizeof(value), "%d", datum.u.arr.size);
		add_line(lines, path, "array", value);
		for (index = 0; index < datum.u.arr.size; index++)
		{
			snprintf(sub, sizeof(sub), "%s[%d]", path, index);
			dump(datum.u.arr.elem[index], sub, lines);
		}
		break;
	case TOML_TABLE:
		add_line(lines, path, "table", "");
		for (index = 0; index < datum.u.tab.size; index++)
		{
			snprintf(sub, sizeof(sub), "%s%s%.*s", path, *path ? "." : "", datum.u.tab.len[index], datum.u.tab.key[index]);
			dump(datum.u.tab.value[index], sub, lines);
		}
		break;
	default:
		add_line(lines, path, "other", "");
		break;
	}
}

static int compare(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

static void free_lines(struct lines *lines)
{
	size_t index;

	for (index = 0; index < lines->count; index++)
		free(lines->text[index]);
	free(lines->text);
}

/* a table line of a table the target sits in: it may be created by the edit */
static int is_ancestor(const char *line, const char *skip)
{
	size_t length = strcspn(line, " ");

	return length && length < strlen(skip) && !strncmp(line, skip, length) && skip[length] == '.' &&
		!strncmp(line + length, " table", 6);
}

/* whether the trees of old and new text are the same apart from the path skip, and new holds skip as expected (a bool
false) */
static int trees_match(const char *old_text, const char *new_text, const char *skip, const char *expected)
{
	toml_result_t before, after;
	struct lines a = { 0 }, b = { 0 };
	size_t index, kept_a = 0, kept_b = 0;
	char prefix[600];
	int same = 1;
	toml_datum_t target;

	if (!config_text_parse(old_text, &before) || !config_text_parse(new_text, &after))
		return 0;
	target = toml_seek(after.toptab, skip);
	if (target.type != TOML_BOOLEAN || strcmp(target.u.boolean ? "true" : "false", expected))
		same = 0;
	dump(before.toptab, "", &a);
	dump(after.toptab, "", &b);
	snprintf(prefix, sizeof(prefix), "%s ", skip);
	/* (the target's own line and, in a table that gains it, nothing else differs; the tables around are the same) */
	for (index = 0; index < a.count; index++)
		if (strncmp(a.text[index], prefix, strlen(prefix)) && !is_ancestor(a.text[index], skip))
			a.text[kept_a++] = a.text[index];
	for (index = 0; index < b.count; index++)
		if (strncmp(b.text[index], prefix, strlen(prefix)) && !is_ancestor(b.text[index], skip))
			b.text[kept_b++] = b.text[index];
	qsort(a.text, kept_a, sizeof(char *), compare);
	qsort(b.text, kept_b, sizeof(char *), compare);
	if (kept_a != kept_b)
		same = 0;
	for (index = 0; same && index < kept_a; index++)
		same = !strcmp(a.text[index], b.text[index]);
	a.count = kept_a;
	b.count = kept_b;
	free_lines(&a);
	free_lines(&b);
	toml_free(before);
	toml_free(after);
	return same;
}

/* ---------- the files */

static const char *const headers[] = { "[test]", "[ test ]", "[\"test\"]", "[test] # the table", "[ \"test\" ]" };
static const char *const keys[] = { "flag = true", "\"flag\"=true", "'flag' =  true # note", "flag\t=\ttrue" };
/* what goes before the first table (it must stay at the top of the file) and after the last */
static const char *const prefixes[] = {
	"",
	"# a = [x]\n# [test]\n",
	"note = '''\ntest.flag = true\n[test]\nflag = true\n'''\n",
	"list = [\n  [1],\n  [test]\n]\n",
	"inline = { a = 1, b = [2, 3] } # [test]\nname = \"a # b\"\n",
};
static const char *const suffixes[] = {
	"",
	"[[servers]]\nflag = true\nname = 'a'\n[[servers]]\nflag = false\n",
	"[other.deep]\nflag = 1\ntest = \"x\"\n",
	/* valid TOML a line-reading fold would damage: sub-tables of array entries, and "a.b" beside a.b */
	"[[servers]]\nname = 'a'\n[servers.sub]\nx = 1\n[[servers]]\nname = 'b'\n[servers.sub]\nx = 2\n",
	"[tt]\n\"a.b\" = 1\na.b = 2\n",
};

enum location { IN_TABLE, IN_TABLE_AMONG, ABSENT_KEY, ABSENT_TABLE, DOTTED, DOTTED_SIBLING, REPEATED, ONLY_IN_REPEAT, EMPTY,
	INLINE_TABLE, LOCATIONS };

static void compose(char *out, size_t size, enum location where, const char *header, const char *key, const char *prefix,
	const char *suffix)
{
	char body[1024];

	switch (where)
	{
	case IN_TABLE:
		snprintf(body, sizeof(body), "%s\n%s\n", header, key);
		break;
	case IN_TABLE_AMONG:
		snprintf(body, sizeof(body), "%s\nother = 1\n%s\nlast = \"2\"\n", header, key);
		break;
	case ABSENT_KEY:
		snprintf(body, sizeof(body), "%s\nother = 1\n", header);
		break;
	case ABSENT_TABLE:
		snprintf(body, sizeof(body), "[x]\ny = 1\n");
		break;
	case DOTTED:
		snprintf(body, sizeof(body), "test . flag = true\nsib = 1\n[x]\ny = 1\n");
		break;
	case DOTTED_SIBLING:
		snprintf(body, sizeof(body), "\"test\".other = 1\n[x]\ny = 1\n");
		break;
	case REPEATED:
		snprintf(body, sizeof(body), "%s\n%s\n[x]\ny = 1\n%s\nmore = 3\n", header, key, header);
		break;
	case ONLY_IN_REPEAT:
		snprintf(body, sizeof(body), "%s\nother = 1\n[x]\ny = 1\n%s\n%s\n", header, header, key);
		break;
	case EMPTY:
		body[0] = 0;
		break;
	default:
		snprintf(body, sizeof(body), "test = { flag = true }\n");
		break;
	}
	snprintf(out, size, "%s%s%s", prefix, body, suffix);
}

static char *as_crlf(const char *text)
{
	struct config_text out = { 0 };
	const char *p;

	for (p = text; *p; p++)
	{
		if (*p == '\n')
			config_append(&out, "\r\n");
		else
			config_append_span(&out, p, 1);
	}
	return out.buffer ? out.buffer : strdup("");
}

/* ---------- a key with non-ASCII characters outside quotes (config_parse_leaving_out_unicode_keys) */

static char captured[4096];

/* fake: collects the log lines the reader writes */
static void capture_log(const char *format, ...) __attribute__((format(printf, 1, 2)));
static void capture_log(const char *format, ...)
{
	size_t length = strlen(captured);
	va_list arguments;

	va_start(arguments, format);
	vsnprintf(captured + length, sizeof(captured) - length, format, arguments);
	va_end(arguments);
}

#define UE "\xc3\xbc" "ber"

/* a line with a non-ASCII key put at every line start of a generated file (called from check_generated): the file reads
as the same tree with the line left out, or, where the line is not a line of its own (inside a value over several
lines), exactly as the parser reads it (a string takes it, an array rejects it, and so does the reader) */
static void check_left_out_line_everywhere(const char *text, int crlf, int ends_with_newline)
{
	toml_result_t base = toml_parse(text, (int)strlen(text));
	size_t length = strlen(text), position;
	int line = 0;

	if (!base.ok)
	{
		toml_free(base);
		return;
	}
	for (position = 0; position <= length; position++)
	{
		struct config_entry entry;
		char *inserted;
		toml_result_t strict, lenient;
		const char *ending = crlf ? "\r\n" : "\n";
		int own_line;

		if (position && text[position - 1] != '\n')
			continue;
		line++;
		if (position == length && !ends_with_newline)
			continue;
		inserted = malloc(length + 16);
		memcpy(inserted, text, position);
		snprintf(inserted + position, 16, UE " = 3%s", ending);
		strcpy(inserted + position + strlen(UE " = 3") + strlen(ending), text + position);
		strict = toml_parse(inserted, (int)strlen(inserted));
		lenient = config_parse_leaving_out_unicode_keys(inserted, strlen(inserted), NULL);
		own_line = position == length || config_entry_at_line(text, line, &entry);
		if (strict.ok)
			assert(lenient.ok && config_datum_same(strict.toptab, lenient.toptab, "", NULL));
		else if (own_line)
			assert(lenient.ok && config_datum_same(base.toptab, lenient.toptab, "", NULL));
		else
			assert(!lenient.ok);
		toml_free(strict);
		toml_free(lenient);
		free(inserted);
	}
	toml_free(base);
}

/* a text the reader leaves a line out of, or fails on as the parser says */
static void check_left_out_lines(void)
{
	static const struct { const char *text; int reads; } files[] = {
		{ "x = 1\n" UE " = 3\ny = 2\n", 1 },
		{ "x = 1\n  " UE "=\"laut\" # note\ny = 2\n", 1 },
		{ "x = 1\na." UE " = [1, 2]\ny = 2\n", 1 },
		{ "x = 1\n\xe6\x97\xa5\xe6\x9c\xac = { a = 1 }\r\ny = 2\r\n", 1 },
		/* (NBSP, curly quotes and bytes that are not UTF-8, all outside quotes) */
		{ "x = 1\n\xc2\xa0y = 3\ny = 2\n", 1 },
		{ "x = 1\n\xe2\x80\x9c" "foo\xe2\x80\x9d = 3\ny = 2\n", 1 },
		{ "x = 1\n\xff\xfe = 3\ny = 2\n", 1 },
		{ "x = 1\n\xc3 = 3\ny = 2\n", 1 },
		/* (in quotes it is an ordinary key, and in a string it is only text: nothing is left out) */
		{ "x = 1\n\"" UE "\" = 3\ny = 2\n", 1 },
		{ "x = 1\ns = '''\n" UE " = 3\n'''\ny = 2\n", 1 },
		/* (not left out: a value that does not end on the line, a header, an inline table, the middle of a value over
		several lines, a damaged line) */
		{ "x = 1\n" UE " = [\n1]\ny = 2\n", 0 },
		{ "x = 1\n[" UE "]\ny = 2\n", 0 },
		{ "x = 1\n[d." UE "]\ny = 2\n", 0 },
		{ "x = 1\nt = { " UE " = 1 }\ny = 2\n", 0 },
		{ "x = 1\na = [\n  " UE " = 3\n]\ny = 2\n", 0 },
		{ "x = 1\ns = \"\"\"\n" UE " = 3\n\ny = 2\n", 0 },
		{ "x = 1\n" UE " = 3 3\ny = 2\n", 0 },
		{ "x = 1\n" UE "\ny = 2\n", 0 },
		/* (one it leaves out and then one it cannot: the error is the last one, and names its line) */
		{ UE " = 3\n[z\n", 0 },
	};
	size_t index;
	char many[2048];
	int lines;

	for (index = 0; index < sizeof(files) / sizeof(files[0]); index++)
	{
		toml_result_t result;

		captured[0] = 0;
		result = config_parse_leaving_out_unicode_keys(files[index].text, strlen(files[index].text), capture_log);
		if (!!result.ok != files[index].reads)
		{
			fprintf(stderr, "file %zu: reads %d, expected %d:\n%s\n%s\n", index, result.ok, files[index].reads,
				files[index].text, result.ok ? "" : result.errmsg);
			exit(1);
		}
		if (result.ok)
		{
			int quoted_or_in_string = strstr(files[index].text, "\"" UE "\"") || strstr(files[index].text, "s = '''");

			/* (the other settings read, a string value stays as it is, and a log line names each line left out) */
			assert(toml_seek(result.toptab, "x").u.int64 == 1 && toml_seek(result.toptab, "y").u.int64 == 2);
			if (strstr(files[index].text, "s = '''"))
				assert(strstr(toml_seek(result.toptab, "s").u.s, UE " = 3"));
			assert(!!strstr(captured, "non-ASCII characters outside quotes is left out") == !quoted_or_in_string);
		}
		else
		{
			assert(!captured[0]);
			if (index == sizeof(files) / sizeof(files[0]) - 1)
				assert(strstr(result.errmsg, "(line 2)"));
		}
		toml_free(result);
	}
	/* a key of 256 bytes or more, which the scanner cannot read, so it cannot say where its value ends: a line after it
	   is not known to be a line of its own (an array it opens rejects the line, as the parser does; a string takes it) */
	{
		static char text[2048], key[401];
		size_t length = 0;
		toml_result_t result;
		int count;

		for (count = 0; count < 400; count++)
			text[length++] = key[count] = 'k';
		length += (size_t)snprintf(text + length, sizeof(text) - length, " = [\n" UE " = 1\n]\nx = 1\n");
		result = config_parse_leaving_out_unicode_keys(text, strlen(text), capture_log);
		assert(!result.ok);
		toml_free(result);
		length = 400;
		snprintf(text + length, sizeof(text) - length, " = \"\"\"\n" UE " = 1\n\"\"\"\nx = 1\n");
		captured[0] = 0;
		result = config_parse_leaving_out_unicode_keys(text, strlen(text), capture_log);
		assert(result.ok && toml_get(result.toptab, key).type == TOML_STRING);
		assert(strstr(toml_get(result.toptab, key).u.s, UE " = 1") && !captured[0]);
		toml_free(result);
	}
	/* sixteen lines it leaves out, and a seventeenth it does not: the file does not read, and says nothing of it */
	for (lines = 1; lines <= 17; lines++)
	{
		toml_result_t result;
		size_t length = 0;
		int count;

		for (count = 0; count < lines; count++)
			length += (size_t)snprintf(many + length, sizeof(many) - length, "\xc3\xbc%d = 1\n", count);
		snprintf(many + length, sizeof(many) - length, "x = 1\n");
		captured[0] = 0;
		result = config_parse_leaving_out_unicode_keys(many, strlen(many), capture_log);
		assert(!!result.ok == (lines <= 16));
		if (result.ok)
			assert(toml_seek(result.toptab, "x").u.int64 == 1);
		else
			assert(!captured[0]);
		toml_free(result);
	}
	/* the one reader: a file with a repeated table and a left-out line reads, and says both */
	{
		static const char text[] = "[a]\nx = 1\n" UE " = 3\n[b]\nz = 4\n[a]\ny = 5\n";
		toml_result_t result;
		char *folded = NULL;

		captured[0] = 0;
		assert(config_text_read(text, &result, &folded, capture_log));
		assert(folded && strstr(captured, "[a] is defined again") && strstr(captured, "outside quotes is left out"));
		assert(toml_seek(result.toptab, "a.y").u.int64 == 5 && toml_seek(result.toptab, "b.z").u.int64 == 4);
		assert(strstr(folded, UE " = 3\n"));
		toml_free(result);
		free(folded);
	}
}

/* what the helper does with damaged texts (this probe runs under the address and undefined-behavior sanitizers) */
static void check_damaged_texts(void)
{
	static const char *const texts[] = {
		"", "\xc3", "\xc3 = ", "= \xc3", "\xc3\xbc =", "\xc3\xbc = ", "\xc3\xbc", "(line 5)", "\n\n\n", "\r", "\r\n\xc3\xbc = 1",
		"\xef\xbb\xbf\xc3\xbc = 1\n", ("\xef\xbb\xbf" "x = 1\n\xc3\xbc = 2\n"), "\xc3\xbc = [", "\xc3\xbc = \"", "\xc3\xbc = '''",
		"\xc3\xbc = 1 # \xc3\xbc\n", "[\xc3\xbc\n", "\xc3\xbc.\xc3\xbc = 1\n\xc3\xbc\n", "\"\xc3\xbc = 1\n", "\xc3\xbc = 1",
		"\xc3\xbc = 1\r", "x = 1\n\xc3\xbc = 1\n\xc3\xbc = 2\n\xc3\xbc = 3",
	};
	size_t index, length;
	char *big;

	for (index = 0; index < sizeof(texts) / sizeof(texts[0]); index++)
	{
		toml_result_t result = config_parse_leaving_out_unicode_keys(texts[index], strlen(texts[index]), capture_log);
		char *folded = NULL;
		toml_result_t read;

		toml_free(result);
		config_text_read(texts[index], &read, &folded, NULL);
		toml_free(read);
		free(folded);
		/* (less of the text than the whole of it, the way a caller with a size would pass it) */
		for (length = 0; length <= strlen(texts[index]); length++)
		{
			char *part = strndup(texts[index], length);

			result = config_parse_leaving_out_unicode_keys(part, length, NULL);
			toml_free(result);
			free(part);
		}
	}
	/* a long line */
	big = malloc(1 << 20);
	assert(big);
	memset(big, 'a', (1 << 20) - 1);
	big[(1 << 20) - 1] = 0;
	memcpy(big, "\xc3\xbc = ", 5);
	{
		toml_result_t result = config_parse_leaving_out_unicode_keys(big, strlen(big), NULL);

		toml_free(result);
	}
	free(big);
}

static void check_generated(void)
{
	size_t header, key, prefix, suffix, shape, cases = 0, refused = 0;
	enum location where;

	for (where = 0; where < LOCATIONS; where++)
	for (header = 0; header < sizeof(headers) / sizeof(*headers); header++)
	for (key = 0; key < sizeof(keys) / sizeof(*keys); key++)
	for (prefix = 0; prefix < sizeof(prefixes) / sizeof(*prefixes); prefix++)
	for (suffix = 0; suffix < sizeof(suffixes) / sizeof(*suffixes); suffix++)
	for (shape = 0; shape < 3; shape++)
	{
		char text[4096], *shaped, *out;
		size_t length;

		compose(text, sizeof(text), where, headers[header], keys[key], prefixes[prefix], suffixes[suffix]);
		/* (as written, with CRLF line ends, or without the last newline) */
		shaped = shape == 1 ? as_crlf(text) : strdup(text);
		length = strlen(shaped);
		if (shape == 2 && length && shaped[length - 1] == '\n')
			shaped[length - 1] = 0;
		if (!config_text_parse(shaped, NULL))
		{
			/* (the case is not a file TOML reads: the writer writes it as it always did) */
			free(shaped);
			continue;
		}
		cases++;
		/* (TOML reads it as it is: nothing is folded away, so no value is lost) */
		{
			toml_result_t raw = toml_parse(shaped, (int)strlen(shaped));

			if (raw.ok)
				assert(!config_fold_repeats(shaped, NULL));
			toml_free(raw);
		}
		check_left_out_line_everywhere(shaped, shape == 1, shape != 2);
		out = config_text_set_checked(shaped, "test.flag", "false", NULL);
		if (!out)
		{
			/* (an inline table cannot take a key from outside it: refused, never written broken) */
			if (where != INLINE_TABLE)
			{
				fprintf(stderr, "refused where it must succeed (location %d header %zu key %zu prefix %zu suffix %zu shape %zu):\n%s\n",
					(int)where, header, key, prefix, suffix, shape, shaped);
				exit(1);
			}
			refused++;
		}
		else if (!trees_match(shaped, out, "test.flag", "false"))
		{
			fprintf(stderr, "the edit changed more than the key (location %d header %zu key %zu prefix %zu suffix %zu shape %zu):\n%s\n---\n%s\n",
				(int)where, header, key, prefix, suffix, shape, shaped, out);
			exit(1);
		}
		free(out);
		free(shaped);
	}
	assert(cases > 1000 && refused > 0);
	printf("generated %zu files, %zu refused\n", cases, refused);
}

/* a key that is added lands in its table, spelled the file's way; other values of the type work the same */
static void check_values(void)
{
	char *out = config_text_set_checked("[test]\nname = \"a\"\n", "test.name", "\"b # c\"", NULL);

	assert(out && strstr(out, "name = \"b # c\"\n"));
	free(out);
	out = config_text_set_checked("[test]\nn = 5 # five\n", "test.n", "7", NULL);
	assert(out && !strcmp(out, "[test]\nn = 7 # five\n"));
	free(out);
	out = config_text_set_checked("", "test.n", "1.5", NULL);
	assert(out && !strcmp(out, "\n[test]\nn = 1.5\n"));
	free(out);
	out = config_text_set_checked("test.a = 1\n", "test.b", "2", NULL);
	assert(out && !strcmp(out, "test.a = 1\ntest.b = 2\n"));
	free(out);
	/* a comment goes above a key this adds, in a table, among a table's dotted keys, or in a table of its own */
	out = config_text_set_checked_with("[test]\na = 1\n", "test.b", "2", "\n# about b\n", NULL);
	assert(out && !strcmp(out, "[test]\na = 1\n\n# about b\nb = 2\n"));
	free(out);
	out = config_text_set_checked_with("test.a = 1\n", "test.b", "2", "\n# about b\n", NULL);
	assert(out && !strcmp(out, "test.a = 1\n\n# about b\ntest.b = 2\n"));
	free(out);
	out = config_text_set_checked_with("", "test.b", "2", "\n# about b\n", NULL);
	assert(out && !strcmp(out, "\n[test]\n\n# about b\nb = 2\n"));
	free(out);
	/* a comment is not added where the key is already: only its value changes */
	out = config_text_set_checked_with("[test]\nb = 1\n", "test.b", "2", "\n# about b\n", NULL);
	assert(out && !strcmp(out, "[test]\nb = 2\n"));
	free(out);
	/* a value that is not TOML is refused */
	assert(!config_text_set_checked("[test]\na = 1\n", "test.a", "@@", NULL));
	/* a name with a character a key needs quoting for is refused */
	assert(!config_text_set_checked("", "test.a b", "1", NULL));
	/* dropping: a dotted key, a key in a table, a comment above it */
	out = config_text_drop("# c\n\n# about a\na = 1\nb = 2\n[t]\na = 3\n", "a", 1);
	assert(out && !strcmp(out, "# c\nb = 2\n[t]\na = 3\n"));
	free(out);
	out = config_text_drop("[t]\n\n# about a\na = 1\nb = 2\n", "t.a", 1);
	assert(out && !strcmp(out, "[t]\nb = 2\n"));
	free(out);
	out = config_text_drop("t.a = 1\nt.b = 2\n", "t.a", 0);
	assert(out && !strcmp(out, "t.b = 2\n"));
	free(out);
	out = config_text_drop("[t]\ns = '''\n[t]\na = 1\n'''\na = 2\n", "t.a", 0);
	assert(out && !strcmp(out, "[t]\ns = '''\n[t]\na = 1\n'''\n"));
	free(out);
	/* folding keeps arrays of tables and strings that run over lines whole */
	out = config_fold_repeats("[test]\nname = 1\n[[servers]]\nname = 'a'\n[[servers]]\nname = 'b'\n[test]\nmore = 2\n", NULL);
	assert(out && strstr(out, "name = 'a'") && strstr(out, "name = 'b'") && strstr(out, "more = 2"));
	free(out);
	out = config_fold_repeats("[t]\nnote = '''\n[t]\n'''\n\"a\" = 1\na = 2\n", NULL);
	assert(out && !strstr(out, "a = 2") && strstr(out, "[t]\n'''"));
	free(out);
	assert(!config_fold_repeats("[t]\na = 1\n[u]\na = 2\n", NULL));
}

/* ---------- saving */

static char directory[PATH_MAX];

static void write_text(const char *path, const char *text)
{
	FILE *file = fopen(path, "w");

	assert(file);
	fputs(text, file);
	fclose(file);
}

static int count_entries(const char *folder)
{
	char command[PATH_MAX + 32];
	FILE *list;
	int count = 0, c;

	snprintf(command, sizeof(command), "ls -A '%s'", folder);
	list = popen(command, "r");
	while (list && (c = fgetc(list)) != EOF)
		count += c == '\n';
	if (list)
		pclose(list);
	return count;
}

static void check_save(void)
{
	char path[PATH_MAX + 32], other[PATH_MAX + 64], *text;
	struct stat info;
	int before;

	snprintf(path, sizeof(path), "%s/config.toml", directory);
	assert(config_save_atomic(path, "[a]\nb = 1\n"));
	assert(config_save_atomic(path, "[a]\nb = 2\n"));
	text = config_read_text(path);
	assert(text && !strcmp(text, "[a]\nb = 2\n"));
	free(text);
	/* the mode stays */
	assert(!chmod(path, 0600));
	assert(config_save_atomic(path, "[a]\nb = 3\n"));
	assert(!stat(path, &info) && (info.st_mode & 0777) == 0600);
	/* a link is written through: it stays a link and its target has the text */
	snprintf(other, sizeof(other), "%s/real.toml", directory);
	write_text(other, "old\n");
	snprintf(path, sizeof(path), "%s/link.toml", directory);
	assert(!symlink(other, path));
	assert(config_save_atomic(path, "[l]\nk = 1\n"));
	assert(!lstat(path, &info) && S_ISLNK(info.st_mode));
	text = config_read_text(other);
	assert(text && !strcmp(text, "[l]\nk = 1\n"));
	free(text);
	/* a rename that fails (the path is a folder) leaves the folder as it was and no temporary file behind */
	snprintf(path, sizeof(path), "%s/folder.toml", directory);
	assert(!mkdir(path, 0755));
	before = count_entries(directory);
	assert(!config_save_atomic(path, "x"));
	assert(count_entries(directory) == before);
	/* a folder that is not there */
	snprintf(path, sizeof(path), "%s/missing/config.toml", directory);
	assert(!config_save_atomic(path, "x"));
	/* a refused setting is not saved: the file stays as it was */
	snprintf(path, sizeof(path), "%s/refused.toml", directory);
	write_text(path, "test = { flag = true }\n");
	assert(!config_update_setting(path, "test.flag", "false", NULL));
	text = config_read_text(path);
	assert(text && !strcmp(text, "test = { flag = true }\n"));
	free(text);
}

/* two writers changing different keys of one file, and a reader parsing it all the while */
static char shared_path[PATH_MAX + 32];
static volatile int stop_reading;
static int torn;

static void *write_keys(void *prefix)
{
	int round;
	char name[64];

	/* each round adds a key of this thread's own: a lost update (the other writer's file saved over this one's) shows as
	a missing key, whenever it happens, not only in the last round */
	for (round = 0; round < 300; round++)
	{
		snprintf(name, sizeof(name), "test.%s%d", (const char *)prefix, round);
		assert(config_update_setting(shared_path, name, "true", NULL));
	}
	return NULL;
}

static void *read_file(void *unused)
{
	(void)unused;
	while (!stop_reading)
	{
		char *text = config_read_text(shared_path);

		if (text && !config_text_parse(text, NULL))
			torn++;
		free(text);
	}
	return NULL;
}

static void check_two_writers(void)
{
	pthread_t one, two, reader;
	char *text;
	toml_result_t tree;

	snprintf(shared_path, sizeof(shared_path), "%s/shared.toml", directory);
	write_text(shared_path, "[test]\nx = 1\n");
	pthread_create(&reader, NULL, read_file, NULL);
	pthread_create(&one, NULL, write_keys, "a");
	pthread_create(&two, NULL, write_keys, "b");
	pthread_join(one, NULL);
	pthread_join(two, NULL);
	stop_reading = 1;
	pthread_join(reader, NULL);
	assert(torn == 0);
	text = config_read_text(shared_path);
	assert(text && config_text_parse(text, &tree));
	{
		int round, missing = 0;
		char name[64];

		for (round = 0; round < 300; round++)
		{
			snprintf(name, sizeof(name), "test.a%d", round);
			missing += toml_seek(tree.toptab, name).type != TOML_BOOLEAN;
			snprintf(name, sizeof(name), "test.b%d", round);
			missing += toml_seek(tree.toptab, name).type != TOML_BOOLEAN;
		}
		if (missing)
			fprintf(stderr, "two writers lost %d of 600 keys\n", missing);
		assert(missing == 0);
	}
	toml_free(tree);
	free(text);
}

int main(void)
{
	assert(test_mkdtemp(directory, sizeof(directory), "config-text"));
	check_generated();
	check_values();
	check_save();
	check_two_writers();
	check_left_out_lines();
	check_damaged_texts();
	puts("config text probe ok");
	return 0;
}
