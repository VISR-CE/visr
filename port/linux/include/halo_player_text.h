/*
HALO_PLAYER_TEXT.H

The text the C and Objective-C code shows a player, by its entry in
port/assets/strings/code.toml (halo_player_text_list.h is written from it by
tools/player_text.py). The game and the app each compile player_text.c.

A sentence is one entry with named values in it, "Couldn't reach {host}.",
filled in by name, so that a translation can move them:

	player_text_fill(message, sizeof(message), _text_link_unreachable,
		PLAYER_TEXT_STRING("host", name));

A sentence that depends on a count is two entries, _one and _many. Lines for
the log are not a player's text and stay in the code.
*/

#ifndef HALO_PLAYER_TEXT_H
#define HALO_PLAYER_TEXT_H

#include "halo_player_text_list.h"

#include <stddef.h>

struct halo_menu_translation;

enum player_text_entry
{
#define PLAYER_TEXT_ENTRY(entry, id, english) entry,
	PLAYER_TEXT_LIST(PLAYER_TEXT_ENTRY)
#undef PLAYER_TEXT_ENTRY
	NUMBER_OF_PLAYER_TEXTS
};

enum player_text_kind
{
	_player_text_string,
	_player_text_wide,
	_player_text_number
};

/* what replaces {name} */
struct player_text_value
{
	const char *name;
	int kind; /* enum player_text_kind */
	const char *string; /* UTF-8; NULL is no text */
	const unsigned short *wide; /* UTF-16, the game's wchar_t; NULL is no text */
	long number;
};

#define PLAYER_TEXT_STRING(name, value) { name, _player_text_string, value, NULL, 0 }
#define PLAYER_TEXT_WIDE(name, value) { name, _player_text_wide, NULL, value, 0 }
#define PLAYER_TEXT_NUMBER(name, value) { name, _player_text_number, NULL, NULL, (long)(value) }

/* The language, as halo_menus_use_language takes it (NULL, "" or "en" is English, "en-XA" the pseudo-locale, else
the table, sorted by ID). Called once at startup, before any text is shown; without it the text is English. */
void player_text_use_language(const char *name, const struct halo_menu_translation *table, size_t count);

/* The entry's text, for as long as the program runs: UTF-8, and UTF-16. */
const char *player_text(enum player_text_entry entry);
const unsigned short *player_text_wide(enum player_text_entry entry);

/* The entry's text with its values, always ended and never cut inside a character. They return the whole text's
length, as snprintf does: out holds all of it if that is less than size, which counts out's elements. */
size_t player_text_fill_values(char *out, size_t size, enum player_text_entry entry,
	const struct player_text_value *values, size_t count);
size_t player_text_fill_values_wide(unsigned short *out, size_t size, enum player_text_entry entry,
	const struct player_text_value *values, size_t count);

/* A catalog text that player_text_list does not hold, by its ID (halo_code_text.h's are the menus' too), with its
English, which is what shows when the language has no such text. It needs no menu tags. Ended, cut and counted as
above. */
size_t player_text_copy(char *out, size_t size, const char *id, const char *english);

#define PLAYER_TEXT_VALUES(...) (const struct player_text_value[]){ __VA_ARGS__ }, \
	sizeof((const struct player_text_value[]){ __VA_ARGS__ }) / sizeof(struct player_text_value)
#define player_text_fill(out, size, entry, ...) \
	player_text_fill_values(out, size, entry, PLAYER_TEXT_VALUES(__VA_ARGS__))
#define player_text_fill_wide(out, size, entry, ...) \
	player_text_fill_values_wide(out, size, entry, PLAYER_TEXT_VALUES(__VA_ARGS__))

#endif
