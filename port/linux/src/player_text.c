/*
PLAYER_TEXT.C

The text the code shows a player, in the player's language (halo_player_text.h).
*/

#include "../include/halo_player_text.h"
#include "translation.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const struct halo_menu_translation english[NUMBER_OF_PLAYER_TEXTS] =
{
#define PLAYER_TEXT_ENTRY(entry, id, text) { id, text },
	PLAYER_TEXT_LIST(PLAYER_TEXT_ENTRY)
#undef PLAYER_TEXT_ENTRY
};

static int language;
static const struct halo_menu_translation *translations;
static size_t translation_count;

/* made when first asked for and kept: a caller holds the pointer. The app asks from several threads, so an entry is
set once and a thread that lost the race frees its own copy. */
static char *pseudo_texts[NUMBER_OF_PLAYER_TEXTS];
static unsigned short *wide_texts[NUMBER_OF_PLAYER_TEXTS];

void player_text_use_language(const char *name, const struct halo_menu_translation *table, size_t count)
{
	language = _language_english;
	translations = NULL;
	translation_count = 0;
	if (!name || !*name || !strcmp(name, "en"))
		return;
	if (!strcmp(name, "en-XA"))
		language = _language_pseudo;
	else if (table && translations_valid(table, count))
	{
		language = _language_table;
		translations = table;
		translation_count = count;
	}
}

const char *player_text(enum player_text_entry entry)
{
	const char *text, *found;

	if ((unsigned int)entry >= NUMBER_OF_PLAYER_TEXTS)
		return "";
	text = english[entry].text;
	if (language == _language_table)
	{
		found = translation_find(translations, translation_count, english[entry].id);
		return found ? found : text;
	}
	if (language == _language_pseudo)
	{
		char *made = __atomic_load_n(&pseudo_texts[entry], __ATOMIC_ACQUIRE), *before = NULL;

		if (made)
			return made;
		made = pseudo_locale(text);
		if (!made)
			return text;
		if (!__atomic_compare_exchange_n(&pseudo_texts[entry], &before, made, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
		{
			free(made);
			made = before;
		}
		return made;
	}
	return text;
}

/* ---------- characters */

/* the next character of UTF-8 text, and past it; a byte that starts none is U+FFFD */
static unsigned long next_utf8(const char **text)
{
	const unsigned char *at = (const unsigned char *)*text;
	unsigned long character;
	int more, index;

	if (at[0] < 0x80)
		more = 0, character = at[0];
	else if (at[0] >= 0xc2 && at[0] < 0xe0)
		more = 1, character = at[0] & 0x1f;
	else if (at[0] >= 0xe0 && at[0] < 0xf0)
		more = 2, character = at[0] & 0x0f;
	else if (at[0] >= 0xf0 && at[0] < 0xf5)
		more = 3, character = at[0] & 0x07;
	else
		more = 0, character = 0xfffd;
	for (index = 1; index <= more; index++)
	{
		if ((at[index] & 0xc0) != 0x80)
		{
			*text += index;
			return 0xfffd;
		}
		character = character << 6 | (at[index] & 0x3f);
	}
	*text += more + 1;
	return character;
}

/* the next character of UTF-16 text, and past it; half a pair is U+FFFD */
static unsigned long next_utf16(const unsigned short **text)
{
	unsigned long first = *(*text)++;

	if (first < 0xd800 || first > 0xdfff)
		return first;
	if (first < 0xdc00 && **text >= 0xdc00 && **text <= 0xdfff)
		return 0x10000 + ((first - 0xd800) << 10) + (*(*text)++ - 0xdc00ul);
	return 0xfffd;
}

/* where a filled text goes: one of the two, or neither to measure it */
struct player_text_output
{
	char *narrow;
	unsigned short *wide;
	int utf16; /* count UTF-16 units, not UTF-8 bytes */
	size_t size;
	size_t length; /* of the whole text */
	size_t written;
	int full; /* a character did not fit: nothing after it is written */
};

static void put(struct player_text_output *out, unsigned long character)
{
	unsigned short units[4];
	size_t count = 0, index;

	if (out->utf16)
	{
		if (character >= 0x10000)
		{
			units[count++] = (unsigned short)(0xd800 + ((character - 0x10000) >> 10));
			units[count++] = (unsigned short)(0xdc00 + ((character - 0x10000) & 0x3ff));
		}
		else
			units[count++] = (unsigned short)character;
	}
	else if (character < 0x80)
		units[count++] = (unsigned short)character;
	else
	{
		int more = character < 0x800 ? 1 : character < 0x10000 ? 2 : 3;

		units[count++] = (unsigned short)((more == 1 ? 0xc0 : more == 2 ? 0xe0 : 0xf0) | character >> (6 * more));
		while (more--)
			units[count++] = (unsigned short)(0x80 | (character >> (6 * more) & 0x3f));
	}
	out->length += count;
	if (out->full || out->written + count >= out->size)
	{
		out->full = 1;
		return;
	}
	for (index = 0; index < count; index++)
	{
		if (out->wide)
			out->wide[out->written++] = units[index];
		else
			out->narrow[out->written++] = (char)units[index];
	}
}

static void put_string(struct player_text_output *out, const char *text)
{
	while (text && *text)
		put(out, next_utf8(&text));
}

static size_t fill(struct player_text_output *out, enum player_text_entry entry, const struct player_text_value *values,
	size_t count)
{
	const char *text = player_text(entry);

	while (*text)
	{
		const char *end = *text == '{' ? strchr(text, '}') : NULL;
		const struct player_text_value *value = NULL;
		size_t index;

		for (index = 0; end && !value && index < count; index++)
		{
			if (strlen(values[index].name) == (size_t)(end - text - 1) &&
				!memcmp(values[index].name, text + 1, (size_t)(end - text - 1)))
				value = &values[index];
		}
		if (!value)
		{
			put(out, next_utf8(&text));
			continue;
		}
		text = end + 1;
		if (value->kind == _player_text_string)
			put_string(out, value->string);
		else if (value->kind == _player_text_wide)
		{
			const unsigned short *wide = value->wide;

			while (wide && *wide)
				put(out, next_utf16(&wide));
		}
		else
		{
			char digits[24];

			snprintf(digits, sizeof(digits), "%ld", value->number);
			put_string(out, digits);
		}
	}
	if (out->size)
	{
		if (out->wide)
			out->wide[out->written] = 0;
		else
			out->narrow[out->written] = 0;
	}
	return out->length;
}

size_t player_text_fill_values(char *out, size_t size, enum player_text_entry entry,
	const struct player_text_value *values, size_t count)
{
	struct player_text_output output = { .narrow = out, .size = size };

	return fill(&output, entry, values, count);
}

size_t player_text_copy(char *out, size_t size, const char *id, const char *english_text)
{
	struct player_text_output output = { .narrow = out, .size = size };
	const char *found = language == _language_table ? translation_find(translations, translation_count, id) : NULL;
	char *made = language == _language_pseudo ? pseudo_locale(english_text) : NULL;

	put_string(&output, made ? made : found ? found : english_text);
	free(made);
	if (size)
		out[output.written] = 0;
	return output.length;
}

size_t player_text_fill_values_wide(unsigned short *out, size_t size, enum player_text_entry entry,
	const struct player_text_value *values, size_t count)
{
	struct player_text_output output = { .wide = out, .utf16 = 1, .size = size };

	return fill(&output, entry, values, count);
}

const unsigned short *player_text_wide(enum player_text_entry entry)
{
	static const unsigned short none[1];
	unsigned short *made, *before = NULL;
	size_t size;

	if ((unsigned int)entry >= NUMBER_OF_PLAYER_TEXTS)
		return none;
	made = __atomic_load_n(&wide_texts[entry], __ATOMIC_ACQUIRE);
	if (made)
		return made;
	size = strlen(player_text(entry)) + 1; /* no character has more UTF-16 units than UTF-8 bytes */
	made = malloc(size * sizeof(*made));
	if (!made)
		return none;
	player_text_fill_values_wide(made, size, entry, NULL, 0);
	if (!__atomic_compare_exchange_n(&wide_texts[entry], &before, made, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
	{
		free(made);
		made = before;
	}
	return made;
}
