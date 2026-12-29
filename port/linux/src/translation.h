/*
TRANSLATION.H

What the menus' text (menu_files.c) and the code's text (player_text.c) share:
a language's table of strings by ID, and the pseudo-locale en-XA. Inline, so
neither file nor its test probe needs another source file.
*/

#ifndef TRANSLATION_H
#define TRANSLATION_H

#include <stddef.h>
#include <stdlib.h>
#include <string.h>

/* a language's text by ID: sorted by ID with no duplicates */
struct halo_menu_translation
{
	const char *id;
	const char *text;
};

enum
{
	_language_english,
	_language_pseudo,
	_language_table,
};

static inline int translations_valid(const struct halo_menu_translation *table, size_t count)
{
	size_t index;

	if (!table && count)
		return 0;
	for (index = 0; index < count; index++)
	{
		if (!table[index].id || !table[index].text || (index && strcmp(table[index - 1].id, table[index].id) >= 0))
			return 0;
	}
	return 1;
}

/* the language's text for an ID, or NULL */
static inline const char *translation_find(const struct halo_menu_translation *table, size_t count, const char *id)
{
	size_t low = 0, high = count;

	while (low < high)
	{
		size_t middle = (low + high) / 2;
		int order = strcmp(id, table[middle].id);

		if (!order)
			return table[middle].text;
		if (order < 0)
			high = middle;
		else
			low = middle + 1;
	}
	return NULL;
}

/* en-XA: each string in brackets, its vowels doubled and hyphens added (ASCII the disc fonts certainly carry), about
a third longer; placeholders ({name}), backslash-n, newlines and the | codes (| and the character after it) are left
as they are. The caller frees it; NULL without memory. */
static inline char *pseudo_locale(const char *text)
{
	size_t length = strlen(text), size = length * 2 + 16, out = 0, letters = 0, index;
	char *result = malloc(size);
	int depth = 0;

	if (!result)
		return NULL;
	result[out++] = '[';
	for (index = 0; text[index]; index++)
	{
		char c = text[index];

		if (c == '{')
			depth++;
		if (depth || c == '|' || c == '\n' || (c == '\\' && text[index + 1] == 'n'))
		{
			result[out++] = c;
			if ((c == '|' || c == '\\') && text[index + 1])
				result[out++] = text[++index];
			if (c == '}')
				depth = 0;
			continue;
		}
		result[out++] = c;
		if (strchr("aeiouAEIOU", c))
			result[out++] = c;
		if (c != ' ')
			letters++;
	}
	for (index = 0; index < letters / 3 && out + 3 < size; index++)
		result[out++] = '-';
	result[out++] = ']';
	result[out] = 0;
	return result;
}

#endif
