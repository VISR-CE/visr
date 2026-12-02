/* config.toml's repeated tables and keys, folded away before the file is parsed. Shared by the game
(port_config.c) and the host (port/ios/host/host_config.c) so both read the same file the same way: TOML
rejects a table or key defined twice, and tomlc17 would then ignore the whole file. Header-only, so each
side builds it without a source list. */
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct config_text
{
	char *buffer;
	size_t length, capacity;
};

static inline void config_append(struct config_text *text, const char *string)
{
	size_t length = strlen(string);

	if (text->length + length + 1 > text->capacity)
	{
		size_t capacity = (text->capacity ? text->capacity : 4096) * 2 + length;
		char *buffer = realloc(text->buffer, capacity);

		if (!buffer)
			return;
		text->buffer = buffer;
		text->capacity = capacity;
	}
	memcpy(text->buffer + text->length, string, length + 1);
	text->length += length;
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

/* the section the line opens, if it is "[section]" (after spaces) */
static inline int config_line_section(const char *line, const char *end, char *section, size_t size)
{
	const char *close;

	while (line < end && (*line == ' ' || *line == '\t'))
		line++;
	if (line >= end || *line != '[')
		return 0;
	close = memchr(line, ']', (size_t)(end - line));
	if (!close || (size_t)(close - line - 1) >= size)
		return 0;
	memcpy(section, line + 1, (size_t)(close - line - 1));
	section[close - line - 1] = 0;
	return 1;
}

/* text with its repeated tables and keys folded away, or NULL if it has
none: a table's later headers are dropped and their lines join its first,
and a key set again in the same table keeps its first value. TOML rejects
both, and without this the whole file would be ignored for one slip (an
older version of this file's writer repeated [display] and [input] on
iOS). Each repeat is logged with its line. Only "[table]" headers and
"key = value" lines are recognized, which is all the settings use */
static inline char *config_fold_repeats(const char *text, void (*log)(const char *format, ...))
{
	enum { MAXIMUM_TABLES = 32, MAXIMUM_KEYS = 512 };
	struct config_fold_line
	{
		const char *start;
		size_t length;
		/* -1 before the first table */
		int table;
	};
	char tables[MAXIMUM_TABLES][64];
	char keys[MAXIMUM_KEYS][64];
	int key_tables[MAXIMUM_KEYS];
	int table_count = 0, key_count = 0, table = -1, repeats = 0, line_number = 1, order;
	struct config_fold_line *lines = NULL;
	size_t line_count = 0, capacity = 0, index;
	struct config_text out = { NULL, 0, 0 };
	const char *line;

	for (line = text; *line; line_number++)
	{
		const char *end = line + strcspn(line, "\n");
		const char *next = *end ? end + 1 : end;
		const char *start = line;
		char name[64];
		int keep = 1;

		while (start < end && (*start == ' ' || *start == '\t'))
			start++;
		if (start + 1 < end && start[0] == '[' && start[1] != '[' &&
			config_line_section(start, end, name, sizeof(name)))
		{
			int found;

			for (found = 0; found < table_count && strcmp(tables[found], name); found++)
				;
			if (found < table_count)
			{
				if (log)
					log("config.toml line %d: [%s] is defined again; its settings join the first", line_number, name);
				repeats++;
				keep = 0;
			}
			else if (table_count < MAXIMUM_TABLES)
			{
				snprintf(tables[table_count], sizeof(tables[0]), "%s", name);
				table_count++;
			}
			table = found < table_count ? found : -1;
		}
		else if (table >= 0 && start < end && *start != '#')
		{
			size_t length = strcspn(start, " \t=\n");
			const char *equals = start + length;

			while (equals < end && (*equals == ' ' || *equals == '\t'))
				equals++;
			if (length && equals < end && *equals == '=' && length < sizeof(keys[0]))
			{
				int found;

				for (found = 0; found < key_count &&
					(key_tables[found] != table || strncmp(keys[found], start, length) || keys[found][length]); found++)
					;
				if (found < key_count)
				{
					if (log)
						log("config.toml line %d: %s.%.*s is set again; the first value stays", line_number,
						tables[table], (int)length, start);
					repeats++;
					keep = 0;
				}
				else if (key_count < MAXIMUM_KEYS)
				{
					memcpy(keys[key_count], start, length);
					keys[key_count][length] = 0;
					key_tables[key_count] = table;
					key_count++;
				}
			}
		}
		if (keep)
		{
			if (line_count == capacity)
			{
				size_t new_capacity = capacity ? capacity * 2 : 256;
				struct config_fold_line *grown = realloc(lines, new_capacity * sizeof(*grown));

				if (!grown)
				{
					free(lines);
					return NULL;
				}
				lines = grown;
				capacity = new_capacity;
			}
			lines[line_count].start = line;
			lines[line_count].length = (size_t)(next - line);
			lines[line_count].table = table;
			line_count++;
		}
		line = next;
	}
	if (!repeats)
	{
		free(lines);
		return NULL;
	}
	/* the lines before the first table, then each table's lines in order */
	for (order = -1; order < table_count; order++)
	{
		for (index = 0; index < line_count; index++)
		{
			char *copy;

			if (lines[index].table != order)
				continue;
			copy = config_copy(lines[index].start, lines[index].length);
			if (!copy)
				continue;
			/* (the file's last line may lack its newline) */
			if (out.length && out.buffer[out.length - 1] != '\n')
				config_append(&out, "\n");
			config_append(&out, copy);
			free(copy);
		}
	}
	free(lines);
	return out.buffer;
}
