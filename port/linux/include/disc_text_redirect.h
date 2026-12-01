/* Original string-list text that names an Xbox console (or its TV, memory card or disc) is read from the string catalog
   instead: this maps each such disc string (its list and index) to the catalog's string (the Xbox-look list it is built
   as, under the tag name menu_tags.c gives it, and its index). The catalog is the one place the wording lives. Without
   the menus built (no catalog tag) the disc's own text stands.
   tools/test_disc_text_redirect_table.py checks the table against the disc's string lists and the catalog. */
#ifndef DISC_TEXT_REDIRECT_H
#define DISC_TEXT_REDIRECT_H
#include <stddef.h>
#include <string.h>

struct disc_text_source
{
	char const *disc_tag; /* the disc's list */
	short disc_index;
	unsigned long disc_hash; /* disc_text_hash of the disc's original text: another ui.map (Custom Edition, a mod) is left alone */
	char const *catalog_tag; /* the catalog's list, as the menu builder names its tag */
	short catalog_index;
};

#define DISC_TEXT_ERRORS "ui\\shell\\strings\\displayed_error_messages"
/* (menu_tags.c names its tags "pc\\" plus the list name, slashes as backslashes: what tag_loaded finds) */
#define DISC_TEXT_ERRORS_CATALOG "pc\\xbox\\strings\\displayed_error_messages"
#define DISC_TEXT_DISC_CATALOG "pc\\xbox\\strings\\disc_text"

static struct disc_text_source const disc_text_sources[] =
{
	{DISC_TEXT_ERRORS, 5, 0xf47d2681UL, DISC_TEXT_ERRORS_CATALOG, 5},
	{DISC_TEXT_ERRORS, 6, 0xf939900cUL, DISC_TEXT_ERRORS_CATALOG, 6},
	{DISC_TEXT_ERRORS, 8, 0xbc32c6d6UL, DISC_TEXT_ERRORS_CATALOG, 8},
	{DISC_TEXT_ERRORS, 9, 0x3531c411UL, DISC_TEXT_ERRORS_CATALOG, 9},
	{DISC_TEXT_ERRORS, 14, 0x0ba49deaUL, DISC_TEXT_ERRORS_CATALOG, 14},
	{DISC_TEXT_ERRORS, 15, 0xc8070b0aUL, DISC_TEXT_ERRORS_CATALOG, 15},
	{DISC_TEXT_ERRORS, 16, 0x84d2528dUL, DISC_TEXT_ERRORS_CATALOG, 16},
	{DISC_TEXT_ERRORS, 17, 0x301b2dc0UL, DISC_TEXT_ERRORS_CATALOG, 17},
	{DISC_TEXT_ERRORS, 27, 0x30c339f9UL, DISC_TEXT_ERRORS_CATALOG, 27},
	{DISC_TEXT_ERRORS, 30, 0xd9b78d82UL, DISC_TEXT_ERRORS_CATALOG, 30},
	{DISC_TEXT_ERRORS, 33, 0x28737e3eUL, DISC_TEXT_ERRORS_CATALOG, 33},
	{DISC_TEXT_ERRORS, 34, 0x8bbe81cfUL, DISC_TEXT_ERRORS_CATALOG, 34},
	{DISC_TEXT_ERRORS, 35, 0x857e7dedUL, DISC_TEXT_ERRORS_CATALOG, 35},
	{"ui\\multiplayer_game_text", 34, 0x439bdf84UL, DISC_TEXT_DISC_CATALOG, 0},
	{"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_option_descriptions", 1, 0xfdf8c015UL, DISC_TEXT_DISC_CATALOG, 1},
	{"ui\\shell\\main_menu\\multiplayer_type_select\\multiplayer_option_descriptions", 2, 0xfb5b2cf4UL, DISC_TEXT_DISC_CATALOG, 2},
};

/* FNV-1a over the characters (16-bit units as the disc stores them), not including the terminator */
static inline unsigned long disc_text_hash(wchar_t const *text)
{
	unsigned long hash = 2166136261UL;
	for (; *text; text++)
		hash = ((hash ^ (unsigned long)(unsigned short)*text) * 16777619UL) & 0xffffffffUL;
	return hash;
}

/* the catalog source for string `index` of the disc list `tag_name`, or NULL */
static inline struct disc_text_source const *disc_text_source_for(char const *tag_name, short index, wchar_t const *disc_text)
{
	size_t i;
	for (i = 0; tag_name && i < sizeof(disc_text_sources) / sizeof(disc_text_sources[0]); i++)
		if (disc_text_sources[i].disc_index == index && !strcmp(disc_text_sources[i].disc_tag, tag_name) &&
			disc_text_hash(disc_text) == disc_text_sources[i].disc_hash)
			return &disc_text_sources[i];
	return NULL;
}
#endif
