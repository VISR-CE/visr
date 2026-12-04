/* The shared config.toml text code (port/linux/src/port_config_text.h): setting one key in a file leaves every other
value alone, in every way TOML lets a file be laid out. The test composes files from header spellings, key spellings,
where the key lives (in its table, in a repeat of it, as a top-level dotted key, nowhere), and what lies around it
(comments, multi-line strings, arrays that run over lines, arrays of tables, CRLF, no final newline), sets the key, and
compares the two parsed trees with an oracle of its own: the target holds the new value and every other value is
identical. The file side: saves are whole and keep the mode and a link, a rename that fails leaves nothing behind, and
two writers at once lose neither change nor show a reader half a file. */
#include <assert.h>
#include <pthread.h>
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
	puts("config text probe ok");
	return 0;
}
