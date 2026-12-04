/* config.toml as text: the one scanner the game (port_config.c) and the host (port/ios/host/host_config.c) share.
It reads the file as TOML lays it out (tables, keys in any spelling, values that run over lines: multi-line strings,
arrays, inline tables) and builds on that: folding a repeated table or key away (TOML rejects both, and tomlc17 would
then ignore the whole file), setting or dropping one key with the rest of the file kept as it is, and saving the file
whole. An edit is checked by parsing both texts and comparing their trees, so a scanner that mistook a line cannot
write a file that reads differently. Header-only, so each side builds it without a source list. */
#pragma once
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* four builds read and write config.toml with this header: the host and desktop-on-Apple builds (POSIX), the iOS
guest (the game's own ILP32 libc, which has stdio and rename but no stat, flock, mkstemp or fsync), the Linux game
(compiled against ISO C with port/linux/include's sys/stat.h standing in for glibc's: it declares no stat, umask or
fchmod, and the POSIX names are hidden), and Windows. Only the first takes the POSIX calls. */
#if defined(HALO_ILP32)
#define CONFIG_TEXT_GUEST 1
#elif !defined(_WIN32)
#include <sys/stat.h>
#ifdef __HALO_LINUX_SYS_STAT_H   /* (the game's own sys/stat.h: port/linux/include/sys/stat.h) */
#define CONFIG_TEXT_GAME_LIBC 1
#else
#define CONFIG_TEXT_POSIX 1
#endif
#endif
#ifdef CONFIG_TEXT_POSIX
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#elif defined(_WIN32)
/* (Windows is not a VISR target: this branch, and the Windows half of config_save_atomic, have not been compiled or
run. They are here so the source stays buildable in principle.) */
#include <windows.h>
#endif

#ifdef CONFIG_TEXT_GUEST
int host_save_replace_file(const char *session_path, const char *target_path, const void *data, unsigned int size);
/* the host's file lock (host_config.c, which takes it with config_file_lock below): the guest's libc has no flock */
int host_config_file_lock(const char *path);
void host_config_file_unlock(int descriptor);
#endif

#include "tomlc17.h"

/* the longest dotted table or key path the scanner keeps (every buffer below is this size) */
#define CONFIG_PATH_SIZE 256

struct config_text
{
	char *buffer;
	size_t length, capacity;
};

static inline void config_append_span(struct config_text *text, const char *string, size_t length)
{
	if (text->length + length + 1 > text->capacity)
	{
		size_t capacity = (text->capacity ? text->capacity : 4096) * 2 + length;
		char *buffer = realloc(text->buffer, capacity);

		if (!buffer)
			return;
		text->buffer = buffer;
		text->capacity = capacity;
	}
	memcpy(text->buffer + text->length, string, length);
	text->length += length;
	text->buffer[text->length] = 0;
}

static inline void config_append(struct config_text *text, const char *string)
{
	config_append_span(text, string, strlen(string));
}

/* the first length characters of text, as a string of their own */
static inline char *config_copy(const char *text, size_t length)
{
	char *copy = malloc(length + 1);

	if (copy)
	{
		memcpy(copy, text, length);
		copy[length] = 0;
	}
	return copy;
}

/* a boolean's text as the game reads one from the environment or a setting's text: false, 0, no and off (any case)
are false, anything else is true */
static inline int config_text_is_false(const char *text)
{
	char lower[8];
	size_t index;

	for (index = 0; index + 1 < sizeof(lower) && text[index]; index++)
		lower[index] = (text[index] >= 'A' && text[index] <= 'Z') ? (char)(text[index] + 32) : text[index];
	lower[index] = 0;
	return !strcmp(lower, "0") || !strcmp(lower, "false") || !strcmp(lower, "no") || !strcmp(lower, "off");
}

/* ---------- keys and tables */

/* one key as TOML spells it at text: bare (letters, digits, - and _) or in quotes ("a" or 'a'; no setting's name
needs an escape). Its text goes to part; the return is where the key ends, or NULL when text does not start a key */
static inline const char *config_key_part(const char *text, const char *end, char *part, size_t size)
{
	size_t length = 0;

	if (text < end && (*text == '"' || *text == '\''))
	{
		char quote = *text++;

		while (text < end && *text != quote)
		{
			if (length + 1 >= size)
				return NULL;
			part[length++] = *text++;
		}
		if (text >= end)
			return NULL;
		text++;
	}
	else
	{
		while (text < end && (*text == '-' || *text == '_' || (*text >= '0' && *text <= '9') ||
			(*text >= 'a' && *text <= 'z') || (*text >= 'A' && *text <= 'Z')))
		{
			if (length + 1 >= size)
				return NULL;
			part[length++] = *text++;
		}
		if (!length)
			return NULL;
	}
	part[length] = 0;
	return text;
}

/* a dotted key (a.b."c d", spaces allowed around the dots) at text, as its parts joined by dots in path; the return
is where it ends (spaces after it skipped), or NULL */
static inline const char *config_key_path(const char *text, const char *end, char *path, size_t size)
{
	size_t length = 0;

	for (;;)
	{
		char part[CONFIG_PATH_SIZE];
		size_t part_length;

		while (text < end && (*text == ' ' || *text == '\t'))
			text++;
		text = config_key_part(text, end, part, sizeof(part));
		if (!text)
			return NULL;
		part_length = strlen(part);
		if (length + part_length + 2 > size)
			return NULL;
		memcpy(path + length, part, part_length);
		length += part_length;
		while (text < end && (*text == ' ' || *text == '\t'))
			text++;
		if (text < end && *text == '.')
		{
			path[length++] = '.';
			text++;
			continue;
		}
		path[length] = 0;
		return text;
	}
}

/* ---------- the scanner */

enum config_entry_kind
{
	CONFIG_ENTRY_BLANK,         /* a blank line or a comment line */
	CONFIG_ENTRY_TABLE,         /* [table]: path is its dotted name */
	CONFIG_ENTRY_OTHER_HEADER,  /* [[array of tables]] or a header the scanner does not read: it ends the table */
	CONFIG_ENTRY_KEY,           /* key = value, the value over as many lines as it takes: path is the key's */
	CONFIG_ENTRY_OTHER          /* a line that is none of these (a damaged one) */
};

/* one thing in the file: its lines (start to end, newline included), and for a key where the key and the value are */
struct config_entry
{
	enum config_entry_kind kind;
	int is_comment;
	const char *start, *end;
	char path[CONFIG_PATH_SIZE];
	const char *key_start, *key_end, *value_start, *value_end;
};

/* where a value ends: p is at its first character; the return is at the comment, the newline or the end of the text
after it. Strings (basic, literal, and the triple-quoted ones that run over lines), arrays and inline tables are
followed, so a [ or a # inside one is not a header or a comment */
static inline const char *config_value_end(const char *p)
{
	int depth = 0;

	while (*p)
	{
		char c = *p;

		if (c == '"' || c == '\'')
		{
			int multi = p[1] == c && p[2] == c;

			if (multi)
			{
				p += 3;
				while (*p)
				{
					if (c == '"' && *p == '\\' && p[1])
					{
						p += 2;
						continue;
					}
					if (p[0] == c && p[1] == c && p[2] == c)
					{
						/* (up to two more quotes can end the string) */
						p += 3;
						while (*p == c)
							p++;
						break;
					}
					p++;
				}
				continue;
			}
			p++;
			while (*p && *p != c && *p != '\n')
			{
				if (c == '"' && *p == '\\' && p[1] && p[1] != '\n')
					p++;
				p++;
			}
			if (*p == c)
				p++;
			continue;
		}
		if (c == '[' || c == '{')
			depth++;
		else if ((c == ']' || c == '}') && depth > 0)
			depth--;
		else if (c == '#')
		{
			if (!depth)
				break;
			while (*p && *p != '\n')
				p++;
			continue;
		}
		else if (c == '\n' && !depth)
			break;
		p++;
	}
	return p;
}

/* the next entry at *cursor (NUL terminated text), or 0 at its end; *cursor moves past it */
static inline int config_scan_next(const char **cursor, struct config_entry *entry)
{
	const char *line = *cursor, *eol, *s;

	if (!*line)
		return 0;
	memset(entry, 0, sizeof(*entry));
	entry->start = line;
	eol = line + strcspn(line, "\n");
	s = line;
	/* (a byte order mark and spaces before the first character) */
	if ((unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF)
		s += 3;
	while (s < eol && (*s == ' ' || *s == '\t'))
		s++;
	entry->kind = CONFIG_ENTRY_OTHER;
	entry->end = *eol ? eol + 1 : eol;
	if (s >= eol || (*s == '\r' && s + 1 == eol))
		entry->kind = CONFIG_ENTRY_BLANK;
	else if (*s == '#')
	{
		entry->kind = CONFIG_ENTRY_BLANK;
		entry->is_comment = 1;
	}
	else if (*s == '[')
	{
		const char *close = NULL;

		entry->kind = CONFIG_ENTRY_OTHER_HEADER;
		if (s[1] != '[')
			close = config_key_path(s + 1, eol, entry->path, sizeof(entry->path));
		if (close && close < eol && *close == ']')
			entry->kind = CONFIG_ENTRY_TABLE;
		else
			entry->path[0] = 0;
	}
	else
	{
		char path[CONFIG_PATH_SIZE];
		const char *after = config_key_path(s, eol, path, sizeof(path));

		if (after && after < eol && *after == '=')
		{
			const char *value = after + 1, *value_end, *end;

			while (value < eol && (*value == ' ' || *value == '\t'))
				value++;
			end = value_end = config_value_end(value);
			/* (the rest of the line after the value: a comment) */
			while (*end && *end != '\n')
				end++;
			entry->kind = CONFIG_ENTRY_KEY;
			memcpy(entry->path, path, strlen(path) + 1);
			entry->key_start = s;
			entry->key_end = after;
			while (entry->key_end > s && (entry->key_end[-1] == ' ' || entry->key_end[-1] == '\t'))
				entry->key_end--;
			entry->value_start = value;
			while (value_end > value && (value_end[-1] == ' ' || value_end[-1] == '\t' || value_end[-1] == '\r'))
				value_end--;
			entry->value_end = value_end;
			entry->end = *end ? end + 1 : end;
		}
	}
	*cursor = entry->end;
	return 1;
}

/* a key's full path: the table it is in (none before the first table), then its own */
static inline void config_full_path(const char *table, const char *key, char *path, size_t size)
{
	snprintf(path, size, "%s%s%s", table, *table ? "." : "", key);
}

/* the table a header entry puts the next entries in: its path, or a mark that matches no path (an array of tables
or a header the scanner does not read ends the table before it, and its keys are nobody's) */
static inline void config_scan_table(const struct config_entry *entry, char *table, size_t size)
{
	if (entry->kind == CONFIG_ENTRY_TABLE)
		snprintf(table, size, "%s", entry->path);
	else if (entry->kind == CONFIG_ENTRY_OTHER_HEADER)
		snprintf(table, size, "[]");
}

/* ---------- folding repeats */

static inline void *config_grow(void *array, size_t *capacity, size_t count, size_t size)
{
	if (count < *capacity)
		return array;
	{
		size_t grown = *capacity ? *capacity * 2 : 64;
		void *larger = realloc(array, grown * size);

		if (!larger)
			return NULL;
		*capacity = grown;
		return larger;
	}
}

/* The line a tomlc17 error message names ("(line 12) ..."), or 0 when it names none. */
static inline int config_error_line(const char *message)
{
	int line = 0;

	if (!message || strncmp(message, "(line ", 6))
		return 0;
	for (message += 6; *message >= '0' && *message <= '9' && line < 100000000; message++)
		line = line * 10 + (*message - '0');
	return line;
}

/* The entry of text that starts at line number wanted (1 based), or 0 when that line is inside an entry that began
earlier (the middle of a value over several lines) or past the end, or when an earlier line is one the scanner could not
read (CONFIG_ENTRY_OTHER, which it counts as one line: a key of 256 bytes or more, say, whose value goes on over the
lines after it, so a line that looks like an entry of its own may not be). text is NUL terminated. */
static inline int config_entry_at_line(const char *text, int wanted, struct config_entry *entry)
{
	const char *cursor = text;
	int line = 1;

	while (config_scan_next(&cursor, entry))
	{
		const char *scan;
		int lines = 0;

		if (line == wanted)
			return 1;
		if (line > wanted || entry->kind == CONFIG_ENTRY_OTHER)
			return 0;
		for (scan = entry->start; scan < entry->end; scan++)
			lines += *scan == '\n';
		line += lines ? lines : 1;
	}
	return 0;
}

/* Whether the entry is a line of its own, "key = value", whose key has a byte of 0x80 or more outside quotes (the
scanner reads only ASCII bare keys and quoted ones, so such a line is an entry of kind CONFIG_ENTRY_OTHER) and whose
value is whole on the line. tomlc17 R260821 read a Unicode letter in a bare key; R261116 and later read ASCII ones only
(a quoted key may hold anything), so a file somebody keyed that way, which loaded with an "unknown setting" note, would
otherwise be ignored whole. Every setting's name is ASCII. A table header ([über], [d.über]) or a key that holds an
inline table ({ über = 1 }) is not such a line, and neither is a line in the middle of a value over several lines. */
static inline int config_unicode_key_entry(const struct config_entry *entry)
{
	const char *line = entry->start;
	size_t length = (size_t)(entry->end - entry->start), equals = 0, index, value_end;
	int wide = 0, complete;
	char *probe;
	toml_result_t value;

	if (entry->kind != CONFIG_ENTRY_OTHER)
		return 0;
	while (equals < length && line[equals] != '=' && line[equals] != '#')
		equals++;
	if (equals >= length || line[equals] != '=')
		return 0;
	for (index = 0; index < equals; index++)
	{
		if (line[index] == '"' || line[index] == '\'' || line[index] == '[')
			return 0;
		if ((unsigned char)line[index] >= 0x80)
			wide = 1;
	}
	if (!wide)
		return 0;
	/* (the value must read on its own) */
	value_end = length;
	while (value_end > equals + 1 && (line[value_end - 1] == '\r' || line[value_end - 1] == '\n'))
		value_end--;
	probe = malloc(value_end - equals + 8);
	if (!probe)
		return 0;
	snprintf(probe, value_end - equals + 8, "k =%.*s\n", (int)(value_end - equals - 1), line + equals + 1);
	value = toml_parse(probe, (int)strlen(probe));
	free(probe);
	complete = value.ok;
	toml_free(value);
	return complete;
}

/* the most lines config_parse_leaving_out_unicode_keys leaves out of one file; one more is a file it does not read */
#define CONFIG_LEFT_OUT_MAX 16

/* toml_parse(text, size), except that a line the parser rejects only for a key with non-ASCII characters outside
quotes (config_unicode_key_entry) is read as if it were not there: the file's other settings load, the line is logged
(if there is a log; its number is a line of text, which config_text_read passes after folding repeats away), and text is not changed, so a file written back from it keeps the line. A parse that still fails
returns the last error, which names a line of text (left-out lines are blanked, not removed). Free the result with
toml_free. */
static inline toml_result_t config_parse_leaving_out_unicode_keys(const char *text, size_t size,
	void (*log)(const char *format, ...))
{
	toml_result_t result = toml_parse(text, (int)size);
	char *copy = NULL;
	int lines[CONFIG_LEFT_OUT_MAX], count = 0;

	while (!result.ok && count < CONFIG_LEFT_OUT_MAX)
	{
		int wanted = config_error_line(result.errmsg);
		struct config_entry entry;
		toml_result_t next;
		size_t start, end;

		if (!wanted)
			break;
		if (!copy)
		{
			copy = malloc(size + 1);
			if (!copy)
				break;
			memcpy(copy, text, size);
			copy[size] = 0;
		}
		if (!config_entry_at_line(copy, wanted, &entry) || !config_unicode_key_entry(&entry))
			break;
		/* (the line's bytes blanked, its line end kept: the next error still names the right line) */
		start = (size_t)(entry.start - copy);
		end = (size_t)(entry.end - copy);
		while (end > start && (copy[end - 1] == '\n' || copy[end - 1] == '\r'))
			end--;
		memset(copy + start, ' ', end - start);
		lines[count++] = wanted;
		next = toml_parse(copy, (int)size);
		toml_free(result);
		result = next;
	}
	if (result.ok)
	{
		int index;

		for (index = 0; log && index < count; index++)
			log("config.toml line %d: a key with non-ASCII characters outside quotes is left out", lines[index]);
	}
	free(copy);
	return result;
}

/* text with its repeated tables and keys folded away, or NULL if it has none (or if TOML reads it as it is): a table's later headers are dropped and
their lines join its first, and a key set again in the same table keeps its first value. TOML rejects both, and without
this the whole file would be ignored for one slip (an older version of this file's writer repeated [display] and
[input] on iOS). Each repeat is logged with its line through log (if there is one). Arrays of tables and values over
several lines are kept whole. */
static inline char *config_fold_repeats(const char *text, void (*log)(const char *format, ...))
{
	struct fold_entry
	{
		const char *start;
		size_t length;
		int table;
	} *entries = NULL;
	struct fold_table
	{
		char path[CONFIG_PATH_SIZE];
		int unique;
	} *tables = NULL;
	struct fold_key
	{
		int table;
		char path[CONFIG_PATH_SIZE];
	} *keys = NULL;
	size_t entry_count = 0, entry_capacity = 0, table_count = 0, table_capacity = 0, key_count = 0, key_capacity = 0;
	int table = -1, repeats = 0, line_number = 1, order;
	struct config_entry entry;
	struct config_text out = { NULL, 0, 0 };
	const char *cursor = text;
	toml_result_t raw = config_parse_leaving_out_unicode_keys(text, strlen(text), NULL);

	/* (a file TOML reads is left as it is: the scanner joins key parts with dots and cannot tell a.b from "a.b", nor
	the repeated sub-tables of two array-of-tables entries from a repeat) */
	if (raw.ok)
	{
		toml_free(raw);
		return NULL;
	}
	toml_free(raw);
	size_t index;

	while (config_scan_next(&cursor, &entry))
	{
		int keep = 1, lines = 1;
		const char *scan;

		for (scan = entry.start; scan < entry.end - 1; scan++)
			lines += *scan == '\n';
		if (entry.kind == CONFIG_ENTRY_TABLE || entry.kind == CONFIG_ENTRY_OTHER_HEADER)
		{
			size_t found;

			for (found = 0; found < table_count; found++)
			{
				if (entry.kind == CONFIG_ENTRY_TABLE && !tables[found].unique && !strcmp(tables[found].path, entry.path))
					break;
			}
			if (found < table_count)
			{
				if (log)
					log("config.toml line %d: [%s] is defined again; its settings join the first", line_number, entry.path);
				repeats++;
				keep = 0;
			}
			else
			{
				struct fold_table *grown = config_grow(tables, &table_capacity, table_count, sizeof(*tables));

				if (!grown)
					goto failed;
				tables = grown;
				snprintf(tables[table_count].path, sizeof(tables[0].path), "%s", entry.path);
				tables[table_count].unique = entry.kind != CONFIG_ENTRY_TABLE;
				table_count++;
			}
			table = keep ? (int)table_count - 1 : (int)found;
		}
		else if (entry.kind == CONFIG_ENTRY_KEY)
		{
			size_t found;

			for (found = 0; found < key_count; found++)
			{
				if (keys[found].table == table && !strcmp(keys[found].path, entry.path))
					break;
			}
			if (found < key_count)
			{
				if (log)
					log("config.toml line %d: %s%s%s is set again; the first value stays", line_number,
						table >= 0 ? tables[table].path : "", table >= 0 ? "." : "", entry.path);
				repeats++;
				keep = 0;
			}
			else
			{
				struct fold_key *grown = config_grow(keys, &key_capacity, key_count, sizeof(*keys));

				if (!grown)
					goto failed;
				keys = grown;
				keys[key_count].table = table;
				snprintf(keys[key_count].path, sizeof(keys[0].path), "%s", entry.path);
				key_count++;
			}
		}
		if (keep)
		{
			struct fold_entry *grown = config_grow(entries, &entry_capacity, entry_count, sizeof(*entries));

			if (!grown)
				goto failed;
			entries = grown;
			entries[entry_count].start = entry.start;
			entries[entry_count].length = (size_t)(entry.end - entry.start);
			entries[entry_count].table = table;
			entry_count++;
		}
		line_number += lines;
	}
	if (!repeats)
		goto failed;
	/* the lines before the first table, then each table's lines in order */
	for (order = -1; order < (int)table_count; order++)
	{
		for (index = 0; index < entry_count; index++)
		{
			if (entries[index].table != order)
				continue;
			/* (the file's last line may lack its newline) */
			if (out.length && out.buffer[out.length - 1] != '\n')
				config_append(&out, "\n");
			config_append_span(&out, entries[index].start, entries[index].length);
		}
	}
	free(entries);
	free(tables);
	free(keys);
	return out.buffer;
failed:
	free(entries);
	free(tables);
	free(keys);
	free(out.buffer);
	return NULL;
}

/* ---------- editing a setting */

/* The way the game reads a config.toml, in one place: text with its repeats folded away (config_fold_repeats, logged
through log if there is one), then parsed, leaving out a line with a non-ASCII key outside quotes
(config_parse_leaving_out_unicode_keys, logged the same way). The result is in *tree, which the caller frees with
toml_free; *folded, when not NULL, gets the folded text (to write back, or read from) or NULL when nothing was folded,
and the caller frees it. The return is whether the text read. */
static inline int config_text_read(const char *text, toml_result_t *tree, char **folded, void (*log)(const char *format, ...))
{
	char *folded_text = config_fold_repeats(text, log);
	const char *source = folded_text ? folded_text : text;
	toml_result_t result = config_parse_leaving_out_unicode_keys(source, strlen(source), log);
	int ok = result.ok;

	if (tree)
		*tree = result;
	else
		toml_free(result);
	if (folded)
		*folded = folded_text;
	else
		free(folded_text);
	return ok;
}

/* whether text reads (config_text_read); tree, when not NULL, gets the parsed result, which the caller frees with
toml_free */
static inline int config_text_parse(const char *text, toml_result_t *tree)
{
	return config_text_read(text, tree, NULL, NULL);
}

/* the entry's line ending, so a line added next to it ends the same way */
static inline const char *config_line_ending(const struct config_entry *entry)
{
	return entry->end - entry->start >= 2 && entry->end[-1] == '\n' && entry->end[-2] == '\r' ? "\r\n" : "\n";
}

/* (comment: lines, each ending in a newline and the first after a blank one, put above a line this adds; NULL for none)
text (config.toml's) with name's value set to literal ("true", "60", "\"all\""), the rest kept as it is: the
value in place where the key is (in whatever spelling it has, a table's or a top-level dotted one), or a new line
at the end of its table, among the top-level dotted keys of its table, or in a new table at the end. NULL without
memory, or for a name no setting has. The edit is not checked: see config_text_set_checked */
static inline char *config_text_set_with(const char *text, const char *name, const char *literal, const char *comment)
{
	struct config_entry entry, target;
	struct config_text out = { NULL, 0, 0 };
	const char *cursor = text ? text : "";
	char table[CONFIG_PATH_SIZE] = "", full[CONFIG_PATH_SIZE];
	size_t name_length = strlen(name), table_length = 0, top_length = 0, index;
	/* where a new line goes: after the last entry of the name's table (its longest proper prefix as a header), or
	after the last top-level key of that table's dotted keys */
	const char *table_insert = NULL, *top_insert = NULL, *table_ending = "\n", *top_ending = "\n";
	int before_tables = 1, in_table = 0, found = 0;

	if (!strchr(name, '.') || name_length >= sizeof(full))
		return NULL;
	for (index = 0; index < name_length; index++)
	{
		char c = name[index];

		if (!(c == '.' || c == '-' || c == '_' || (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')))
			return NULL;
	}
	while (config_scan_next(&cursor, &entry))
	{
		if (entry.kind == CONFIG_ENTRY_TABLE || entry.kind == CONFIG_ENTRY_OTHER_HEADER)
		{
			size_t length = strlen(entry.path);

			before_tables = 0;
			in_table = 0;
			config_scan_table(&entry, table, sizeof(table));
			if (entry.kind == CONFIG_ENTRY_TABLE && length < name_length && length > table_length &&
				!strncmp(name, entry.path, length) && name[length] == '.')
			{
				table_length = length;
				table_insert = entry.end;
				table_ending = config_line_ending(&entry);
				in_table = 1;
			}
			continue;
		}
		if (entry.kind == CONFIG_ENTRY_BLANK)
			continue;
		if (entry.kind == CONFIG_ENTRY_KEY)
		{
			config_full_path(table, entry.path, full, sizeof(full));
			if (!found && !strcmp(full, name))
			{
				target = entry;
				found = 1;
			}
			if (before_tables)
			{
				const char *dot;
				size_t length = 0;

				/* (the longest table the key shares with the name: display.graphics under display.x = 1) */
				for (dot = strchr(name, '.'); dot; dot = strchr(dot + 1, '.'))
				{
					size_t prefix = (size_t)(dot - name);

					if (!strncmp(full, name, prefix) && full[prefix] == '.')
						length = prefix;
				}
				if (length && length >= top_length)
				{
					top_length = length;
					top_insert = entry.end;
					top_ending = config_line_ending(&entry);
				}
			}
		}
		if (in_table)
		{
			table_insert = entry.end;
			table_ending = config_line_ending(&entry);
		}
	}
	if (found)
	{
		/* (the value in place: the key's spelling and what follows the value, a comment too, stay) */
		config_append_span(&out, text, (size_t)(target.value_start - text));
		config_append(&out, literal);
		config_append(&out, target.value_end);
		return out.buffer;
	}
	if (table_insert || top_insert)
	{
		const char *insert = table_insert ? table_insert : top_insert;
		const char *ending = table_insert ? table_ending : top_ending;

		config_append_span(&out, text, (size_t)(insert - text));
		if (out.length && out.buffer[out.length - 1] != '\n')
			config_append(&out, ending);
		if (comment)
			config_append(&out, comment);
		config_append(&out, table_insert ? name + table_length + 1 : name);
		config_append(&out, " = ");
		config_append(&out, literal);
		config_append(&out, ending);
		config_append(&out, insert);
		return out.buffer;
	}
	/* a table of its own at the end: the name up to its last dot, and the last part as the key */
	{
		const char *dot = strrchr(name, '.');

		if (text)
			config_append(&out, text);
		if (out.length && out.buffer[out.length - 1] != '\n')
			config_append(&out, "\n");
		config_append(&out, "\n[");
		config_append_span(&out, name, (size_t)(dot - name));
		config_append(&out, "]\n");
		if (comment)
			config_append(&out, comment);
		config_append(&out, dot + 1);
		config_append(&out, " = ");
		config_append(&out, literal);
		config_append(&out, "\n");
		return out.buffer;
	}
}

static inline char *config_text_set(const char *text, const char *name, const char *literal)
{
	return config_text_set_with(text, name, literal, NULL);
}

/* text without name's line, the rest kept as it is; with comment, also without the comment lines right above it and
the blank line before them (which config_append_setting writes with a default). NULL without memory, or when the text
has no such line */
static inline char *config_text_drop(const char *text, const char *name, int comment)
{
	struct config_entry entry;
	struct config_text out = { NULL, 0, 0 };
	const char *cursor = text, *held = NULL;
	char table[CONFIG_PATH_SIZE] = "", full[CONFIG_PATH_SIZE];
	int dropped = 0;

	while (config_scan_next(&cursor, &entry))
	{
		int blank = entry.kind == CONFIG_ENTRY_BLANK && !entry.is_comment;

		if (comment && entry.kind == CONFIG_ENTRY_BLANK)
		{
			/* (a blank line starts a new block: what came before it stays) */
			if (blank && held)
			{
				config_append_span(&out, held, (size_t)(entry.start - held));
				held = NULL;
			}
			if (!held)
				held = entry.start;
			continue;
		}
		if (entry.kind == CONFIG_ENTRY_TABLE || entry.kind == CONFIG_ENTRY_OTHER_HEADER)
			config_scan_table(&entry, table, sizeof(table));
		else if (entry.kind == CONFIG_ENTRY_KEY)
		{
			config_full_path(table, entry.path, full, sizeof(full));
			if (!strcmp(full, name))
			{
				held = NULL;
				dropped = 1;
				continue;
			}
		}
		config_append_span(&out, held ? held : entry.start, (size_t)(entry.end - (held ? held : entry.start)));
		held = NULL;
	}
	if (held)
		config_append_span(&out, held, strlen(held));
	if (!dropped)
	{
		free(out.buffer);
		return NULL;
	}
	return out.buffer;
}

/* ---------- checking an edit */

/* two parsed values are the same, apart from the one at skip (a dotted path, or NULL): the oracle for an edit */
static inline int config_datum_same(toml_datum_t a, toml_datum_t b, const char *path, const char *skip)
{
	int index;

	if (a.type != b.type)
		return 0;
	switch (a.type)
	{
	case TOML_STRING:
		return a.u.str.len == b.u.str.len && !memcmp(a.u.str.ptr, b.u.str.ptr, (size_t)a.u.str.len);
	case TOML_INT64:
		return a.u.int64 == b.u.int64;
	case TOML_FP64:
		return !memcmp(&a.u.fp64, &b.u.fp64, sizeof(double));
	case TOML_BOOLEAN:
		return a.u.boolean == b.u.boolean;
	case TOML_ARRAY:
		if (a.u.arr.size != b.u.arr.size)
			return 0;
		for (index = 0; index < a.u.arr.size; index++)
		{
			if (!config_datum_same(a.u.arr.elem[index], b.u.arr.elem[index], NULL, NULL))
				return 0;
		}
		return 1;
	case TOML_TABLE:
	{
		int counted_a = 0, counted_b = 0;

		for (index = 0; index < a.u.tab.size; index++)
		{
			char key[CONFIG_PATH_SIZE], sub[CONFIG_PATH_SIZE * 2];
			toml_datum_t other;

			if (a.u.tab.len[index] >= (int)sizeof(key))
				return 0;
			memcpy(key, a.u.tab.key[index], (size_t)a.u.tab.len[index]);
			key[a.u.tab.len[index]] = 0;
			if (path)
				config_full_path(path, key, sub, sizeof(sub));
			if (path && skip && !strcmp(sub, skip))
				continue;
			counted_a++;
			other = toml_get(b, key);
			if (other.type == TOML_UNKNOWN || !config_datum_same(a.u.tab.value[index], other, path ? sub : NULL, skip))
				return 0;
		}
		for (index = 0; index < b.u.tab.size; index++)
		{
			char key[CONFIG_PATH_SIZE], sub[CONFIG_PATH_SIZE * 2];

			if (b.u.tab.len[index] >= (int)sizeof(key))
				return 0;
			memcpy(key, b.u.tab.key[index], (size_t)b.u.tab.len[index]);
			key[b.u.tab.len[index]] = 0;
			if (path)
				config_full_path(path, key, sub, sizeof(sub));
			if (path && skip && !strcmp(sub, skip))
				continue;
			/* (a table the edit created on the way to its key is not another value) */
			if (path && skip && !strncmp(sub, skip, strlen(sub)) && skip[strlen(sub)] == '.' &&
				toml_get(a, key).type == TOML_UNKNOWN)
				continue;
			counted_b++;
		}
		return counted_a == counted_b;
	}
	default:
		/* (dates and times: the same fields) */
		return !memcmp(&a.u.ts, &b.u.ts, sizeof(a.u.ts));
	}
}

/* config_text_set, refused (NULL, and logged through log if there is one) unless the result reads as the text did
with name set to literal and nothing else changed: both texts are parsed the way the game reads them and their trees
compared. A text that did not parse is written as it always was (nothing reads it either way) */
static inline char *config_text_set_checked_with(const char *text, const char *name, const char *literal,
	const char *comment, void (*log)(const char *format, ...))
{
	char *out = config_text_set_with(text, name, literal, comment);
	char probe[CONFIG_PATH_SIZE + 64];
	toml_result_t before, after, value;
	int same;

	if (!out)
		return NULL;
	if (!text)
		text = "";
	if (!config_text_parse(text, &before))
		return out;
	if (!config_text_parse(out, &after))
	{
		if (log)
			log("config.toml: not changing %s: the edited file would not parse", name);
		toml_free(before);
		free(out);
		return NULL;
	}
	snprintf(probe, sizeof(probe), "v = %s", literal);
	value = toml_parse(probe, (int)strlen(probe));
	same = value.ok && config_datum_same(toml_seek(after.toptab, name), toml_get(value.toptab, "v"), NULL, NULL) &&
		config_datum_same(before.toptab, after.toptab, "", name);
	toml_free(value);
	toml_free(after);
	toml_free(before);
	if (!same)
	{
		if (log)
			log("config.toml: not changing %s: the edit would not read as the new value alone", name);
		free(out);
		return NULL;
	}
	return out;
}

static inline char *config_text_set_checked(const char *text, const char *name, const char *literal,
	void (*log)(const char *format, ...))
{
	return config_text_set_checked_with(text, name, literal, NULL, log);
}

/* ---------- saving the file */

/* the file's text, NUL terminated, or NULL when it cannot be read; free() it */
static inline char *config_read_text(const char *path)
{
	FILE *file = fopen(path, "rb");
	struct config_text text = { NULL, 0, 0 };
	char block[4096];
	size_t count;

	if (!file)
		return NULL;
	while ((count = fread(block, 1, sizeof(block), file)) > 0)
		config_append_span(&text, block, count);
	fclose(file);
	if (!text.buffer)
		text.buffer = config_copy("", 0);
	return text.buffer;
}

/* an exclusive lock on the file for a read-modify-write, held by whoever calls this until config_file_unlock: the
game and the host both change config.toml, and without it one's change can land over the other's. A lock file beside
the file, so it holds across threads and processes; -1 when there is none to take (it does not stop the write) */
static inline int config_file_lock(const char *path)
{
#ifdef CONFIG_TEXT_POSIX
	char lock_path[PATH_MAX + 8];
	int descriptor;

	if (snprintf(lock_path, sizeof(lock_path), "%s.lock", path) >= (int)sizeof(lock_path))
		return -1;
	descriptor = open(lock_path, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
	if (descriptor >= 0 && flock(descriptor, LOCK_EX) != 0)
	{
		close(descriptor);
		return -1;
	}
	return descriptor;
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	return host_config_file_lock(path);
#else
	(void)path;
	return -1;
#endif
}

static inline void config_file_unlock(int descriptor)
{
#ifdef CONFIG_TEXT_POSIX
	if (descriptor >= 0)
	{
		flock(descriptor, LOCK_UN);
		close(descriptor);
	}
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	host_config_file_unlock(descriptor);
#else
	(void)descriptor;
#endif
}

/* text saved at path whole or not at all: written to a temporary file of its own in the same folder, made durable,
and renamed over the file, so a reader (the host reads config.toml while the game writes it) sees the old file or the
new one, never half of one. A link is written through to its target, and the file keeps its mode. 1 on success */
static inline int config_save_atomic(const char *path, const char *text)
{
	size_t length = strlen(text);
#ifdef CONFIG_TEXT_POSIX
	char target[PATH_MAX], temporary[PATH_MAX + 16], folder[PATH_MAX];
	struct stat info;
	mode_t mode;
	int descriptor, written = 0, directory;
	const char *slash;
	size_t offset = 0;

	if (!realpath(path, target) && snprintf(target, sizeof(target), "%s", path) >= (int)sizeof(target))
		return 0;
	if (snprintf(temporary, sizeof(temporary), "%s.XXXXXX", target) >= (int)sizeof(temporary))
		return 0;
	if (!stat(target, &info))
		mode = info.st_mode & 07777;
	else
	{
		mode_t mask = umask(0);

		umask(mask);
		mode = 0666 & ~mask;
	}
	descriptor = mkstemp(temporary);
	if (descriptor < 0)
		return 0;
	while (offset < length)
	{
		ssize_t count = write(descriptor, text + offset, length - offset);

		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			break;
		offset += (size_t)count;
	}
	written = offset == length && fchmod(descriptor, mode) == 0 && fsync(descriptor) == 0;
	written = close(descriptor) == 0 && written;
	if (!written || rename(temporary, target))
	{
		unlink(temporary);
		return 0;
	}
	/* (the rename made durable too: the folder's entry) */
	slash = strrchr(target, '/');
	snprintf(folder, sizeof(folder), "%.*s", slash ? (int)(slash - target) : 1, slash ? target : ".");
	directory = open(slash == target ? "/" : folder, O_RDONLY);
	if (directory >= 0)
	{
		fsync(directory);
		close(directory);
	}
	return 1;
#elif defined(HALO_ILP32)   /* (CONFIG_TEXT_GUEST) */
	/* the game's own libc has no stat, mkstemp or fsync: the file goes through the host's replacement of a save-root file
	(port/runtime/save_writer.c, the one the game's profile and game-type saves use): a temporary file in the target's
	folder, synced, renamed over it, and the folder synced. The caller's file lock (config_file_lock, the host's) is held around it. */
	return host_save_replace_file(path, path, text, (unsigned int)length);
#elif defined(CONFIG_TEXT_GAME_LIBC)
	/* the Linux game: a temporary file beside the file, renamed over it. No lock, no flush of the data, no mode kept
	and no link followed (the game's libc declares none of what those need) */
	char temporary[1024];
	FILE *file;
	int written;

	if (snprintf(temporary, sizeof(temporary), "%s.tmp", path) >= (int)sizeof(temporary))
		return 0;
	file = fopen(temporary, "wb");
	if (!file)
		return 0;
	written = fwrite(text, 1, length, file) == length && fflush(file) == 0;
	written = fclose(file) == 0 && written;
	if (!written || rename(temporary, path))
	{
		remove(temporary);
		return 0;
	}
	return 1;
#else
	/* (untested: no lock, no flush of the data, and ANSI paths: a non-ASCII install path is not handled) */
	char temporary[MAX_PATH + 16];
	FILE *file;
	int written;

	if (snprintf(temporary, sizeof(temporary), "%s.%lu.tmp", path, (unsigned long)GetCurrentProcessId()) >=
		(int)sizeof(temporary))
		return 0;
	file = fopen(temporary, "wb");
	if (!file)
		return 0;
	written = fwrite(text, 1, length, file) == length && fflush(file) == 0;
	written = fclose(file) == 0 && written;
	/* (a rename that replaces: C's rename fails when the file is there) */
	if (!written || !MoveFileExA(temporary, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
	{
		remove(temporary);
		return 0;
	}
	return 1;
#endif
}

/* one setting's value (a literal: "true", "60", "\"all\"") put into the file at path, under the file lock, checked
and saved whole: the read-modify-write both the game and the host use. 1 on success; a refusal is logged */
static inline int config_update_setting(const char *path, const char *name, const char *literal,
	void (*log)(const char *format, ...))
{
	int lock = config_file_lock(path), saved = 0;
	char *text = config_read_text(path);
	char *out = config_text_set_checked(text, name, literal, log);

	if (out)
		saved = config_save_atomic(path, out);
	free(out);
	free(text);
	config_file_unlock(lock);
	return saved;
}
