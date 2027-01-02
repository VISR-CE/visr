/*
CUSTOM_EDITION_MAPS.C

Lists Custom Edition maps for the menus (custom_edition_maps.h).

Whenever a map list opens, the custom_maps folder and then the Halo Custom
Edition install's maps folder are scanned for CE caches (.map; OpenSauce
caches are refused by the loader, so not listed). Multiplayer maps join the
level list after the Xbox levels, and the Map screen's MULTIPLAYER and
CUSTOM; campaign maps (solo scenarios) are its CAMPAIGN and CUSTOM, hosted
as network co-op. The stock campaign levels get display
indices here too, so the menus can show them the same way.

A map's level name is custom_maps\<name> (CUSTOM_EDITION_LEVEL_NAME_PREFIX),
which the cache loader reads from the custom maps folders alone: a map named
as one of the game's own levels (a30.map, bloodgulch.map) is listed and
played as itself. The game engine keeps 63 characters of a level name, so a
map whose name is longer than 51 is skipped. A map keeps its name: a network
game names it so, and says which version it is on by its hash (map_share.h).
A downloaded map of a name another version has is named <name>_<hash>.map;
the menus show it without the hash, with (2), (3) and so on after the first
of the name. A map a build of before named for its hash has its name given
back (map_share_map_found).

Each map can have, beside it in its folder:
- <name>.bmp, its picture (bmp_files.c; for a map named for its hash, a
  picture named without the hash also does). The middle is cropped to the
  menus' picture shape. It is read the first time it is drawn, and freed
  when the maps are rescanned. Without one, the unknown level's picture
  is shown.
- <name>.txt, its description, line by line (the Xbox descriptions use
  lines of about 20 characters).
*/

/* ---------- headers */

#include "cseries.h"
#include "errors.h"
#include "tag_files/files.h"
#include "tag_files/tag_files.h"
#include "bitmaps/bitmaps.h"
#include "bitmaps/bitmap_group.h"
#include "cache/cache_files.h"
#include "main/main.h"
#include "saved games/player_profile.h"
#include "text/unicode.h"
#include "bmp_files.h"
#include "custom_edition_cache.h"
#include "custom_edition_maps.h"
#include "../../runtime/include/halo_ui_display_indices.h"
#include "map_share.h"
#include "../../runtime/stock_maps.h"
#include "menu_geometry.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xtl.h>

/* ---------- constants */

/* Custom Edition campaign maps, for co-op (their display indices: halo_ui_display_indices.h, the one table of the
menus' reserved index ranges, with its checks that no two meet) */
#define MAXIMUM_CUSTOM_EDITION_CAMPAIGNS HALO_DISPLAY_CUSTOM_CAMPAIGN_COUNT
#define FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX HALO_DISPLAY_CUSTOM_CAMPAIGN_FIRST
/* room for the level list's Xbox levels (ui_widget_event_handler_functions.c has 13) */
#define MAXIMUM_XBOX_LEVELS 16

/* the longest map file name whose level name
(CUSTOM_EDITION_LEVEL_NAME_PREFIX and it) the game engine keeps whole */
#define MAXIMUM_MAP_NAME_LENGTH \
	(CUSTOM_EDITION_MAXIMUM_LEVEL_NAME_LENGTH - (NUMBEROF(CUSTOM_EDITION_LEVEL_NAME_PREFIX) - 1))

/* Display indices for CE multiplayer maps, clear of every string and frame
index in the menus' tags (halo_ui_display_indices.h) */
#define FIRST_DISPLAY_INDEX HALO_DISPLAY_CUSTOM_MULTIPLAYER_FIRST

/* The stock campaign levels, for co-op: their display indices, names, and
pictures (the campaign menu's, one frame per level in order). */
#define FIRST_CAMPAIGN_DISPLAY_INDEX HALO_DISPLAY_CAMPAIGN_LEVELS_FIRST
#define CAMPAIGN_LEVEL_PICTURES_TAG_NAME "ui\\shell\\bitmaps\\sp_levels"
#define CAMPAIGN_LEVEL_NAME_LENGTH 32
/* filled from the stock table's campaign rows (stock_maps.h) when first asked for */
static wchar_t campaign_level_names[NUMBER_OF_SINGLE_PLAYER_LEVELS][CAMPAIGN_LEVEL_NAME_LENGTH];
static wchar_t campaign_level_description[] = L"A campaign level, played co-op";

/* The level pictures tag, the picture shape (140x114 in the menus' 640x480;
the lobby's is 139x113), and the unknown level's frame
(ui_widget_game_data_input_functions.c). */
#define LEVEL_PICTURES_TAG_NAME "ui\\shell\\bitmaps\\mp_map_grafix"
#define LEVEL_PICTURE_SHAPE_WIDTH 140
#define LEVEL_PICTURE_SHAPE_HEIGHT 114
#define UNKNOWN_LEVEL_FRAME MENU_MAP_UNKNOWN_FRAME

/* The server browser's picture is the map's whole 2:1 picture (the rendered one is 512x256), not the 140x114 crop
of the other menus: a texture of that shape (menu_geometry.h) */
#define WIDE_PICTURE_TEXTURE_WIDTH MENU_BROWSER_PICTURE_WIDTH
#define WIDE_PICTURE_TEXTURE_HEIGHT MENU_BROWSER_PICTURE_HEIGHT
#define BROWSER_MAP_PICTURES_TAG_NAME "pc\\xbox\\browser\\preview_mp"
#define BROWSER_LEVEL_PICTURES_TAG_NAME "pc\\xbox\\browser\\preview_sp"
/* the lobby strip's aliases: the same whole 2:1 pictures, at the strip's size (tools/xbox_menus.py) */
#define LOBBY_MAP_PICTURES_TAG_NAME "pc\\xbox\\lobby\\preview_mp"
#define LOBBY_LEVEL_PICTURES_TAG_NAME "pc\\xbox\\lobby\\preview_sp"

#define PICTURE_EXTENSION ".bmp"
/* a 4K screenshot is 25 MB as a bmp file */
#define MAXIMUM_PICTURE_FILE_BYTES 0x04000000L
/* picture textures are square, about twice the menus' picture size */
#define PICTURE_TEXTURE_SIZE 256

#define DESCRIPTION_EXTENSION ".txt"
/* descriptions are a few short lines */
#define MAXIMUM_DESCRIPTION_FILE_BYTES 1024
#define MAXIMUM_DESCRIPTION_LENGTH 127

/* bitmaps.c's format of 32-bit color with alpha */
enum
{
	_bitmap_format_a8r8g8b8 = 11,
};

/* (the stock levels fit their range; the ranges themselves are checked apart in halo_ui_display_indices.h) */
typedef char verify_campaign_level_display_indices[
	NUMBER_OF_SINGLE_PLAYER_LEVELS <= HALO_DISPLAY_CAMPAIGN_LEVELS_COUNT ? 1 : -1];

/* ---------- structures */

struct custom_edition_map
{
	/* file name without extension, and the folder it was found in */
	char name[MAXIMUM_MAP_NAME_LENGTH + 1];
	char folder[32];
	/* saved_game_file_remember_last_used_multiplayer_map writes
	MAXIMUM_FILENAME_LENGTH+1 characters of a level name */
	char level_name[MAXIMUM_FILENAME_LENGTH + 1];
	/* (and room for a version's number, " (2)") */
	wchar_t display_name[MAXIMUM_MAP_NAME_LENGTH + 8];
	wchar_t description[MAXIMUM_DESCRIPTION_LENGTH + 1];
	boolean picture_read, wide_picture_read;
	struct bitmap_data *picture, *wide_picture;
};

struct custom_edition_maps_globals
{
	boolean looked_for;
	short map_count;
	struct custom_edition_map maps[CUSTOM_EDITION_MAPS_MAXIMUM];
	/* campaign maps, kept out of the level list */
	short campaign_count;
	struct custom_edition_map campaigns[MAXIMUM_CUSTOM_EDITION_CAMPAIGNS];
	/* the latest level list: the Xbox levels, then the CE maps */
	short xbox_level_count;
	char *levels[MAXIMUM_XBOX_LEVELS + CUSTOM_EDITION_MAPS_MAXIMUM];
};

/* ---------- globals */

static struct custom_edition_maps_globals custom_edition_maps_globals;

/* for a map without a description file */
/* probe-region: default description */
static wchar_t const default_description[] = L"Halo Custom\r\nEdition map";
/* probe-region-end: default description */

/* ---------- private code */

static void custom_edition_maps_forget(
	void)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	short map_index;

	for (map_index = 0; map_index < globals->map_count; map_index++)
	{
		if (globals->maps[map_index].picture)
			bitmap_delete(globals->maps[map_index].picture);
		if (globals->maps[map_index].wide_picture)
			bitmap_delete(globals->maps[map_index].wide_picture);
	}
	for (map_index = 0; map_index < globals->campaign_count; map_index++)
	{
		if (globals->campaigns[map_index].picture)
			bitmap_delete(globals->campaigns[map_index].picture);
		if (globals->campaigns[map_index].wide_picture)
			bitmap_delete(globals->campaigns[map_index].wide_picture);
	}
	globals->map_count = 0;
	globals->campaign_count = 0;

	return;
}

/* Halo PC's own multiplayer map (not on the Xbox) of this name, without its
hash (stock_maps.h), or NULL: listed as VANILLA, by its menu name from
ui.map's mp_map_list */
static struct stock_map const *stock_map_find(
	char const *name)
{
	struct stock_map const *map = stock_map_named(name, (size_t)map_share_name_base_length(name));

	return map && (map->flags & STOCK_MAP_PC_MULTIPLAYER) ? map : NULL;
}

/* a stock map's menu name (ASCII) as a wide string of at most `size` characters with its terminator */
static void stock_display_name_widen(
	struct stock_map const *stock,
	wchar_t *display_name,
	int size)
{
	int index;

	for (index = 0; index < size - 1 && stock->display_name[index]; index++)
		display_name[index] = (wchar_t)(unsigned char)stock->display_name[index];
	display_name[index] = 0;
}

/* A map's menu name: Halo PC's name for its own maps, otherwise the file
name (without a hash it ends in) with underscores as spaces and words
capitalized ("the_bay_of_pigs" becomes "The Bay Of Pigs"). */
static void display_name_make(
	char const *name,
	wchar_t *display_name)
{
	boolean word_start = TRUE;
	struct stock_map const *stock = stock_map_find(name);
	short length = map_share_name_base_length(name);
	short index;

	if (stock)
	{
		stock_display_name_widen(stock, display_name, MAXIMUM_MAP_NAME_LENGTH + 8);
		return;
	}

	for (index = 0; index < length; index++)
	{
		unsigned char character = (unsigned char)name[index];

		if (character == '_')
		{
			character = ' ';
		}
		else if (word_start && character >= 'a' && character <= 'z')
		{
			character = (unsigned char)(character - 'a' + 'A');
		}
		word_start = character == ' ';
		display_name[index] = (wchar_t)character;
	}
	display_name[index] = 0;

	return;
}

/* Reads <name>.txt into map->description: line ends become \r\n (as in the
menus' strings), tabs become spaces, and non-ASCII characters become '?'.
A missing or empty file gives the default description. */
static void custom_edition_map_description_read(
	struct custom_edition_map *map)
{
	char path[MAXIMUM_FILENAME_LENGTH + 1];
	byte text[MAXIMUM_DESCRIPTION_FILE_BYTES];
	FILE *stream;
	long text_size = 0;
	long text_index = 0;
	short length = 0;

	csprintf(path, "%s%s%s", map->folder, map->name, DESCRIPTION_EXTENSION);
	stream = fopen(path, "rb");
	/* (a map named for its hash: its description named without it too) */
	if (!stream && map_share_name_hashed(map->name))
	{
		csprintf(path, "%s%.*s%s", map->folder, (int)map_share_name_base_length(map->name), map->name,
			DESCRIPTION_EXTENSION);
		stream = fopen(path, "rb");
	}
	if (stream)
	{
		text_size = (long)fread(text, 1, sizeof(text), stream);
		fclose(stream);
	}
	/* the byte order mark of UTF-8 text */
	if (text_size >= 3 && text[0] == 0xEF && text[1] == 0xBB && text[2] == 0xBF)
	{
		text_index = 3;
	}
	for (; text_index < text_size && length < MAXIMUM_DESCRIPTION_LENGTH; text_index++)
	{
		byte character = text[text_index];

		if (character == '\n')
		{
			if (length + 2 > MAXIMUM_DESCRIPTION_LENGTH)
			{
				break;
			}
			map->description[length++] = '\r';
			map->description[length++] = '\n';
		}
		else if (character == '\t')
		{
			map->description[length++] = ' ';
		}
		else if (character >= ' ' && character < 0x7F)
		{
			map->description[length++] = character;
		}
		else if (character >= 0xC0)
		{
			/* the lead byte of a multi-byte UTF-8 character */
			map->description[length++] = '?';
		}
	}
	while (length > 0 &&
		(map->description[length - 1] == ' ' ||
			map->description[length - 1] == '\r' ||
			map->description[length - 1] == '\n'))
	{
		length--;
	}
	map->description[length] = 0;

	if (!length)
	{
		csmemcpy(map->description, default_description, sizeof(default_description));
	}

	return;
}

/* Adds the file `name`.`extension` from `folder` if it is a CE map that
isn't listed yet. */
static void custom_edition_map_add(
	char const *folder,
	char const *name,
	char const *extension)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	struct custom_edition_map *map;
	boolean campaign;
	short map_index;

	if (csstrcasecmp(extension, "map"))
	{
		return;
	}
	for (map_index = 0; map_index < globals->map_count; map_index++)
	{
		if (!csstrcasecmp(globals->maps[map_index].name, name))
		{
			return;
		}
	}
	for (map_index = 0; map_index < globals->campaign_count; map_index++)
	{
		if (!csstrcasecmp(globals->campaigns[map_index].name, name))
		{
			return;
		}
	}
	/* campaign maps go to co-op; anything that isn't multiplayer either is skipped */
	campaign = custom_edition_cache_campaign(name);
	if (!campaign && !custom_edition_cache_multiplayer(name))
	{
		return;
	}
	if (campaign)
	{
		if (globals->campaign_count == MAXIMUM_CUSTOM_EDITION_CAMPAIGNS || csstrlen(name) > MAXIMUM_MAP_NAME_LENGTH)
		{
			error(_error_silent, "custom edition: the campaign map '" HOST_LOG_PRIVATE "' is not listed (too many, or too long a name)",
				name);
			return;
		}
		map = &globals->campaigns[globals->campaign_count++];
	}
	else if (csstrlen(name) > MAXIMUM_MAP_NAME_LENGTH)
	{
		error(
			_error_silent,
			"custom edition: the map '" HOST_LOG_PRIVATE "' is not in the level list: its name is longer than %d characters",
			name,
			MAXIMUM_MAP_NAME_LENGTH);
		return;
	}
	else if (globals->map_count == CUSTOM_EDITION_MAPS_MAXIMUM)
	{
		error(
			_error_silent,
			"custom edition: the map '" HOST_LOG_PRIVATE "' is not in the level list, which holds %d of them",
			name,
			CUSTOM_EDITION_MAPS_MAXIMUM);
		return;
	}
	else
	{
		map = &globals->maps[globals->map_count++];
	}
	csmemset(map, 0, sizeof(*map));
	csstrcpy(map->name, name);
	csstrncpy(map->folder, folder, sizeof(map->folder) - 1);
	csprintf(map->level_name, "%s%s", CUSTOM_EDITION_LEVEL_NAME_PREFIX, name);
	display_name_make(name, map->display_name);
	custom_edition_map_description_read(map);
	/* (named for its hash by a build of before: its name given back,
	map_share_files.c) */
	map_share_map_found(folder, name);

	return;
}

static int custom_edition_map_compare(
	void const *first,
	void const *second)
{
	return (int)csstrcasecmp(
		((struct custom_edition_map const *)first)->name,
		((struct custom_edition_map const *)second)->name);
}

/* Versions of a map listed (its name the same but for the hash a version's
file name ends in, a download's beside another of its name): the first in
the order the maps are sorted by name (the one of the name alone, which
sorts before them) shown by its name, the others with (2), (3) and so on. */
static void custom_edition_maps_tell_versions_apart(
	struct custom_edition_map *maps,
	short count)
{
	short index;

	for (index = 0; index < count; index++)
	{
		struct custom_edition_map *map = &maps[index];
		short length = map_share_name_base_length(map->name);
		short number = 1;
		short other;

		if (!map_share_name_hashed(map->name))
			continue;
		for (other = 0; other < count; other++)
		{
			struct custom_edition_map const *version = &maps[other];

			if (other == index || map_share_name_base_length(version->name) != length ||
				_strnicmp(version->name, map->name, length))
			{
				continue;
			}
			if (other < index)
				number++;
		}
		if (number > 1)
		{
			char suffix[8];
			short end = 0;
			short character;

			while (map->display_name[end])
				end++;
			csprintf(suffix, " (%d)", (int)MIN(number, 999));
			for (character = 0; suffix[character] && end + 1 < NUMBEROF(map->display_name); character++)
				map->display_name[end++] = (wchar_t)suffix[character];
			map->display_name[end] = 0;
		}
	}
}

static void custom_edition_maps_look_for(
	void)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	char const *folders[] = { CUSTOM_EDITION_MAP_DIRECTORY, CUSTOM_EDITION_INSTALL_MAP_DIRECTORY };
	short folder_index;

	custom_edition_maps_forget();
	globals->looked_for = TRUE;
	if (!halo_custom_edition_tag_cache())
	{
		return;
	}

	/* the game's custom_maps first, so its copy wins */
	for (folder_index = 0; folder_index < NUMBEROF(folders); folder_index++)
	{
		char pattern[MAXIMUM_FILENAME_LENGTH + 1];
		WIN32_FIND_DATAA data;
		HANDLE find;

		/* (the install's only when there is one) */
		if (folder_index && !custom_edition_install_present())
			continue;
		/* A folder is listed through a handle of its own, never with
		find_files_start and find_files_next: those keep their place in one
		global, and as the game starts a thread of the menus' deletes the
		files of folders with them (perform_filesystem_initialization in
		ui_widget.c, directory_create_or_delete_contents). A listing here at
		the same time takes that one's place, and the thread then deletes
		the files of this folder: the maps. */
		csprintf(pattern, "%s*.*", folders[folder_index]);
		find = FindFirstFileA(pattern, &data);
		if (find == INVALID_HANDLE_VALUE)
			continue;
		do
		{
			char name[sizeof(data.cFileName) + 1];
			char *extension;

			if (data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
				continue;
			csmemcpy(name, data.cFileName, sizeof(data.cFileName));
			name[sizeof(data.cFileName)] = 0;
			extension = strrchr(name, '.');
			if (extension)
			{
				*extension++ = 0;
				custom_edition_map_add(folders[folder_index], name, extension);
#ifdef HALO_IOS
				/* port: the game thread only publishes paths; disk work stays on the host worker. */
				if (!csstrcasecmp(extension, "map"))
				{
					char path[MAXIMUM_FILENAME_LENGTH + 1];
					extern void host_astc_map_arrived(char const *path);
					snprintf(path, sizeof(path), "%s%s.map", folders[folder_index], name);
					host_astc_map_arrived(path);
				}
#endif
			}
		} while (FindNextFileA(find, &data));
		CloseHandle(find);
	}
	qsort(globals->maps, globals->map_count, sizeof(globals->maps[0]), custom_edition_map_compare);
	qsort(globals->campaigns, globals->campaign_count, sizeof(globals->campaigns[0]), custom_edition_map_compare);
	custom_edition_maps_tell_versions_apart(globals->maps, globals->map_count);
	custom_edition_maps_tell_versions_apart(globals->campaigns, globals->campaign_count);
	error(_error_silent, "custom edition: %d multiplayer maps for the level list, %d campaign maps", globals->map_count,
		globals->campaign_count);

	return;
}

/* A bmp file in memory as a menu picture texture, fit to the picture shape.
Returns NULL if it can't be shown (logged, naming it by label). */
static struct bitmap_data *custom_edition_picture_new(
	uint8_t const *file,
	uint32_t size,
	char const *label,
	boolean wide)
{
	struct bmp_file_picture picture;
	enum bmp_file_status status = bmp_file_open(file, size, &picture);
	struct bitmap_data *bitmap = NULL;

	if (status != _bmp_file_status_ok)
	{
		error(_error_silent, "custom edition: the picture '" HOST_LOG_PRIVATE "' cannot be shown: %s", label, bmp_file_status_describe(status));
		return NULL;
	}
	/* (the browser's: the whole picture's own shape, from the middle of a file of another one) */
	bitmap = bitmap_2d_new(wide ? WIDE_PICTURE_TEXTURE_WIDTH : PICTURE_TEXTURE_SIZE,
		wide ? WIDE_PICTURE_TEXTURE_HEIGHT : PICTURE_TEXTURE_SIZE, 0, _bitmap_format_a8r8g8b8);
	if (bitmap && bitmap->base_address)
	{
		bmp_file_fit(
			file,
			&picture,
			wide ? WIDE_PICTURE_TEXTURE_WIDTH : LEVEL_PICTURE_SHAPE_WIDTH,
			wide ? WIDE_PICTURE_TEXTURE_HEIGHT : LEVEL_PICTURE_SHAPE_HEIGHT,
			wide ? WIDE_PICTURE_TEXTURE_WIDTH : PICTURE_TEXTURE_SIZE,
			wide ? WIDE_PICTURE_TEXTURE_HEIGHT : PICTURE_TEXTURE_SIZE,
			XBOX_POINTER(uint32_t, bitmap->base_address));
		bitmap_rebuild(bitmap);
	}
	if (bitmap && !bitmap->hardware_format)
	{
		bitmap_delete(bitmap);
		bitmap = NULL;
	}

	return bitmap;
}

/* Loads the map's picture as a texture. Returns NULL if it has none, or if
it can't be shown (logged). */
static struct bitmap_data *custom_edition_map_picture_read(
	struct custom_edition_map const *map,
	boolean wide)
{
	char path[MAXIMUM_FILENAME_LENGTH + 1];
	struct bitmap_data *bitmap = NULL;
	uint8_t *file = NULL;
	FILE *stream;
	long size = 0;

	csprintf(path, "%s%s%s", map->folder, map->name, PICTURE_EXTENSION);
	stream = fopen(path, "rb");
	/* (a map named for its hash: its picture named without it too) */
	if (!stream && map_share_name_hashed(map->name))
	{
		csprintf(path, "%s%.*s%s", map->folder, (int)map_share_name_base_length(map->name), map->name,
			PICTURE_EXTENSION);
		stream = fopen(path, "rb");
	}
	if (!stream)
	{
		return NULL;
	}
	if (fseek(stream, 0, SEEK_END) == 0 &&
		(size = ftell(stream)) >= 0 &&
		size <= MAXIMUM_PICTURE_FILE_BYTES &&
		fseek(stream, 0, SEEK_SET) == 0)
	{
		/* +1 so an empty file doesn't look like a failed allocation */
		file = malloc((size_t)size + 1);
		if (file && fread(file, 1, (size_t)size, stream) != (size_t)size)
		{
			free(file);
			file = NULL;
		}
	}
	fclose(stream);
	if (!file)
	{
		error(_error_silent, "custom edition: the picture '" HOST_LOG_PRIVATE "' could not be read", path);
		return NULL;
	}

	bitmap = custom_edition_picture_new(file, (uint32_t)size, path, wide);
	free(file);

	return bitmap;
}

/* the CE map with this display index, or NULL */
static struct custom_edition_map *custom_edition_map_get(
	short display_index)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	short map_index = display_index - FIRST_DISPLAY_INDEX;
	short campaign_index = display_index - FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX;

	if (campaign_index >= 0 && campaign_index < globals->campaign_count)
		return &globals->campaigns[campaign_index];
	return map_index >= 0 && map_index < globals->map_count ? &globals->maps[map_index] : NULL;
}

/* the stock campaign level with this display index, or NONE */
static short campaign_level_get(
	short display_index)
{
	short level = display_index - FIRST_CAMPAIGN_DISPLAY_INDEX;

	return level >= 0 && level < NUMBER_OF_SINGLE_PLAYER_LEVELS ? level : NONE;
}

/* the stock campaign level a level name refers to (levels\a10\a10 is the
first), or NONE */
static short campaign_level_from_name(
	char const *level_name)
{
	char const *name = tag_name_strip_path(level_name);
	short level;

	for (level = 0; level < NUMBER_OF_SINGLE_PLAYER_LEVELS; level++)
	{
		if (!csstrcasecmp(tag_name_strip_path(main_get_solo_level_name(level)), name))
			return level;
	}

	return NONE;
}

/* the menu name of the stock campaign level `level` (0 is a10), from the stock table */
static wchar_t *campaign_level_name(
	short level)
{
	int count, row, campaign = 0;
	struct stock_map const *maps = stock_maps(&count);

	if (!campaign_level_names[level][0])
	{
		for (row = 0; row < count; row++)
		{
			if (!(maps[row].flags & STOCK_MAP_CAMPAIGN)) continue;
			if (campaign++ == level)
			{
				stock_display_name_widen(&maps[row], campaign_level_names[level], CAMPAIGN_LEVEL_NAME_LENGTH);
				break;
			}
		}
	}

	return campaign_level_names[level];
}

/* ---------- public code */

char **custom_edition_maps_level_list(
	char **xbox_levels,
	short xbox_level_count,
	short *level_count)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	short level_index;
	short map_index;

	globals->xbox_level_count = MIN(xbox_level_count, MAXIMUM_XBOX_LEVELS);
	for (level_index = 0; level_index < globals->xbox_level_count; level_index++)
	{
		globals->levels[level_index] = xbox_levels[level_index];
	}
	/* (the menus ask for the list every tick, so the folders are scanned
	once, and again when a map list opens: custom_edition_maps_look_again) */
	if (!globals->looked_for)
	{
		custom_edition_maps_look_for();
	}
	for (map_index = 0; map_index < globals->map_count; map_index++)
	{
		globals->levels[globals->xbox_level_count + map_index] = globals->maps[map_index].level_name;
	}
	*level_count = globals->xbox_level_count + globals->map_count;

	return globals->levels;
}

boolean custom_edition_maps_have(
	char const *name)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	short length = (short)csstrlen(name);
	short map_index;

	if (!globals->looked_for)
	{
		custom_edition_maps_look_for();
	}
	for (map_index = 0; length > 0 && map_index < globals->map_count + globals->campaign_count; map_index++)
	{
		char const *file = map_index < globals->map_count ? globals->maps[map_index].name :
			globals->campaigns[map_index - globals->map_count].name;

		if (map_share_name_base_length(file) == length && !_strnicmp(file, name, length))
			return TRUE;
	}

	return FALSE;
}

void custom_edition_maps_look_again(
	void)
{
	custom_edition_maps_globals.looked_for = FALSE;
	/* (a network game's map's file, found again) */
	custom_edition_map_paths_forget();

	return;
}

short custom_edition_maps_display_index(
	char const *level_name)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;
	char const *name = tag_name_strip_path(level_name);
	char path[MAP_SHARE_PATH_SIZE];
	short map_index;

	/* (only a custom_maps\ name is a CE map's; any other is the game's own,
	a stock campaign level or none of these) */
	if (!custom_edition_level_name(level_name))
	{
		short level = campaign_level_from_name(level_name);

		return level != NONE ? FIRST_CAMPAIGN_DISPLAY_INDEX + level : NONE;
	}
	if (!globals->looked_for)
	{
		custom_edition_maps_look_for();
	}
	/* (the map by its file: a network game's of its version, which may be
	one of another name, <name>_<hash>.map, shown with its number) */
	if (custom_edition_map_file_path(level_name, path))
	{
		char const *file_name = tag_name_strip_path(path);
		short length = (short)csstrlen(file_name) - (short)(sizeof(".map") - 1);

		for (map_index = 0; length > 0 && map_index < globals->map_count; map_index++)
		{
			if ((short)csstrlen(globals->maps[map_index].name) == length &&
				!_strnicmp(globals->maps[map_index].name, file_name, length))
			{
				return FIRST_DISPLAY_INDEX + map_index;
			}
		}
		for (map_index = 0; length > 0 && map_index < globals->campaign_count; map_index++)
		{
			if ((short)csstrlen(globals->campaigns[map_index].name) == length &&
				!_strnicmp(globals->campaigns[map_index].name, file_name, length))
			{
				return FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX + map_index;
			}
		}
	}
	for (map_index = 0; map_index < globals->map_count; map_index++)
	{
		if (!csstrcasecmp(globals->maps[map_index].name, name))
		{
			return FIRST_DISPLAY_INDEX + map_index;
		}
	}
	for (map_index = 0; map_index < globals->campaign_count; map_index++)
	{
		if (!csstrcasecmp(globals->campaigns[map_index].name, name))
		{
			return FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX + map_index;
		}
	}

	return NONE;
}

boolean custom_edition_maps_campaign(
	short display_index)
{
	return campaign_level_get(display_index) != NONE ||
		(display_index >= FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX && custom_edition_map_get(display_index));
}

short custom_edition_maps_campaign_level(
	short display_index)
{
	return campaign_level_get(display_index);
}

boolean custom_edition_maps_level_campaign(
	char const *level_name)
{
	return level_name && custom_edition_maps_campaign(custom_edition_maps_display_index(level_name));
}

short custom_edition_maps_count(
	boolean campaign)
{
	struct custom_edition_maps_globals *globals = &custom_edition_maps_globals;

	if (!globals->looked_for)
	{
		custom_edition_maps_look_for();
	}

	return campaign ? globals->campaign_count : globals->map_count;
}

short custom_edition_maps_display_index_of(
	boolean campaign,
	short index)
{
	return index < 0 || index >= custom_edition_maps_count(campaign) ? NONE :
		(campaign ? FIRST_CUSTOM_CAMPAIGN_DISPLAY_INDEX : FIRST_DISPLAY_INDEX) + index;
}

char const *custom_edition_maps_level_name(
	short display_index)
{
	struct custom_edition_map *map = custom_edition_map_get(display_index);
	short level = campaign_level_get(display_index);

	if (level != NONE)
	{
		return main_get_solo_level_name(level);
	}

	return map ? map->level_name : NULL;
}

boolean custom_edition_maps_stock(
	short display_index)
{
	struct custom_edition_map *map = custom_edition_map_get(display_index);

	return map && stock_map_find(map->name) != NULL;
}

wchar_t *custom_edition_maps_name(
	short display_index)
{
	struct custom_edition_map *map = custom_edition_map_get(display_index);
	short level = campaign_level_get(display_index);

	if (level != NONE)
	{
		return campaign_level_name(level);
	}

	return map ? map->display_name : NULL;
}

wchar_t *custom_edition_maps_description(
	short display_index)
{
	struct custom_edition_map *map = custom_edition_map_get(display_index);

	if (campaign_level_get(display_index) != NONE)
	{
		return campaign_level_description;
	}

	return map ? map->description : NULL;
}

/* a custom map's own description (its <name>.txt), or NULL when it has none: never the default words a map
without a file gets, nor the words of a campaign level listed as a co-op map */
wchar_t *custom_edition_maps_own_description(
	short display_index)
{
	struct custom_edition_map *map = custom_edition_map_get(display_index);

	if (!map || campaign_level_get(display_index) != NONE ||
		!csmemcmp(map->description, default_description, sizeof(default_description)))
	{
		return NULL;
	}

	return map->description;
}

/* the wide aliases of the map pictures (the browser's detail, the lobby strip);
every build uses it, so it stays outside the HALO_IOS block */
static boolean wide_map_pictures_tag(
	char const *tag_name)
{
	return !csstrcasecmp(tag_name, BROWSER_MAP_PICTURES_TAG_NAME) || !csstrcasecmp(tag_name, LOBBY_MAP_PICTURES_TAG_NAME);
}

#ifdef HALO_IOS
void platform_log(char const *format, ...);
/* map_pictures_render.c: the stock map's persistent rendered picture, a BMP file */
extern int map_pictures_render_picture_read(const char *base_name, uint8_t **data, uint32_t *size);
extern void map_pictures_render_picture_free(uint8_t *data);

/* Room for every stock map's picture in both shapes (30 maps in stock_maps.h, the tiles' square texture and the
browser's and lobby's wide one: 60), so a session that shows them all still reads each file once. All 60 are 22.5 MiB
of pixels (256 KiB square, 512 KiB wide), and as much again once each is a texture: 45 MiB at the most, about 1.5%
of a 3 GB device's memory. A table that is full gives up the picture used longest ago, and the system's memory
warning empties it (rendered_pictures_trim): a picture still shown is read again, once. */
#define RENDERED_PICTURES_MAXIMUM 64
static struct
{
	char name[32];
	boolean wide;
	struct bitmap_data *picture;
	/* rendered_picture_uses when it was last asked for */
	unsigned long used;
} rendered_pictures[RENDERED_PICTURES_MAXIMUM];
static short rendered_picture_count;
static unsigned long rendered_picture_uses;
static unsigned long rendered_picture_trims;
extern unsigned long halo_texture_memory_trims(void); /* port/linux/src/xbox_textures.c */

/* Gives every cached picture back once the textures have been trimmed for memory since the last look. The trim
runs between frames, so nothing drawn this frame holds one of them. */
static void rendered_pictures_trim(
	void)
{
	unsigned long trims = halo_texture_memory_trims();
	short index;

	if (trims == rendered_picture_trims)
	{
		return;
	}
	rendered_picture_trims = trims;
	for (index = 0; index < rendered_picture_count; index++)
	{
		if (rendered_pictures[index].picture)
			bitmap_delete(rendered_pictures[index].picture);
		rendered_pictures[index].picture = NULL;
	}
	rendered_picture_count = 0;
}

/* The stock map's cached picture (by its base name) as a texture; NULL without
one, so the stock frame shows. Missing pictures are checked again next time. */
static struct bitmap_data *rendered_picture_get(
	char const *name,
	boolean wide)
{
	uint8_t *file = NULL;
	uint32_t size = 0;
	short index;

	if (!name || !*name || strlen(name) >= sizeof(rendered_pictures[0].name))
	{
		return NULL;
	}
	rendered_pictures_trim();
	for (index = 0; index < rendered_picture_count; index++)
	{
		if (!csstrcasecmp(rendered_pictures[index].name, name) && rendered_pictures[index].wide == wide)
		{
			rendered_pictures[index].used = ++rendered_picture_uses;
			return rendered_pictures[index].picture;
		}
	}
	/* The import pass may produce a missing picture later in this launch. */
	if (!map_pictures_render_picture_read(name, &file, &size))
	{
		return NULL;
	}
	if (rendered_picture_count < RENDERED_PICTURES_MAXIMUM)
	{
		index = rendered_picture_count++;
	}
	else
	{
		short other;

		/* (full: the one used longest ago goes, never one asked for since) */
		index = 0;
		for (other = 1; other < rendered_picture_count; other++)
		{
			if (rendered_pictures[other].used < rendered_pictures[index].used)
				index = other;
		}
		if (rendered_pictures[index].picture)
			bitmap_delete(rendered_pictures[index].picture);
	}
	strcpy(rendered_pictures[index].name, name);
	rendered_pictures[index].wide = wide;
	rendered_pictures[index].used = ++rendered_picture_uses;
	rendered_pictures[index].picture = custom_edition_picture_new(file, size, name, wide);
	map_pictures_render_picture_free(file);
	return rendered_pictures[index].picture;
}

/* The rendered picture standing in for a stock frame of the level pictures
(mp_map_grafix's maps, sp_levels' levels, or a co-op level's display index),
or NULL to show the frame as it is. */
/* the wide alias of the campaign levels' pictures (the browser's detail, the lobby strip) */
static boolean wide_level_pictures_tag(
	char const *tag_name)
{
	return !csstrcasecmp(tag_name, BROWSER_LEVEL_PICTURES_TAG_NAME) || !csstrcasecmp(tag_name, LOBBY_LEVEL_PICTURES_TAG_NAME);
}

static struct bitmap_data *rendered_picture_for_frame(
	long bitmap_tag_index,
	short frame_index)
{
	char const *tag_name;
	short level = campaign_level_get(frame_index);
	boolean map_pictures, level_pictures, wide;

	if (bitmap_tag_index == NONE)
	{
		return NULL;
	}
	tag_name = tag_get_name(bitmap_tag_index);
	/* (the server browser's and the lobby's own aliases of the two: the same pictures, whole and 2:1) */
	wide = wide_map_pictures_tag(tag_name) || wide_level_pictures_tag(tag_name);
	map_pictures = wide ? wide_map_pictures_tag(tag_name) : !csstrcasecmp(tag_name, LEVEL_PICTURES_TAG_NAME);
	level_pictures = wide ? wide_level_pictures_tag(tag_name) : !csstrcasecmp(tag_name, CAMPAIGN_LEVEL_PICTURES_TAG_NAME);
	if (map_pictures && level != NONE)
	{
		return rendered_picture_get(tag_name_strip_path(main_get_solo_level_name(level)), wide);
	}
	if (map_pictures && stock_map_with_picture(frame_index))
	{
		struct bitmap_data *picture = rendered_picture_get(stock_map_with_picture(frame_index)->file, wide);
		static unsigned short logged_found, logged_missing;
		unsigned short bit = (unsigned short)(1u << (frame_index & 15));

		/* (once per frame and outcome: whether a stock frame's rendered picture was found) */
		if (frame_index < 16 && !((picture ? logged_found : logged_missing) & bit))
		{
			if (picture)
				logged_found |= bit;
			else
				logged_missing |= bit;
			platform_log("menus: level picture frame %d (%s): %s", frame_index, stock_map_with_picture(frame_index)->file,
				picture ? "rendered picture" : "the stock frame");
		}
		return picture;
	}
	if (level_pictures && frame_index >= 0 && frame_index < NUMBER_OF_SINGLE_PLAYER_LEVELS)
	{
		return rendered_picture_get(tag_name_strip_path(main_get_solo_level_name(frame_index)), wide);
	}

	return NULL;
}
#endif

boolean custom_edition_maps_picture_rendered(
	struct bitmap_data const *picture)
{
#ifdef HALO_IOS
	short index;

	for (index = 0; picture && index < rendered_picture_count; index++)
	{
		if (rendered_pictures[index].picture == picture)
		{
			return TRUE;
		}
	}
#endif
	(void)picture;

	return FALSE;
}

struct bitmap_data *custom_edition_maps_picture(
	long bitmap_tag_index,
	short *frame_index)
{
	struct custom_edition_map *map;
	short level = campaign_level_get(*frame_index);
	/* Layout C aliases need the same installed custom-map pictures as the lobby. */
	char const *name = bitmap_tag_index != NONE ? tag_get_name(bitmap_tag_index) : NULL;
	boolean wide = name && wide_map_pictures_tag(name);
	boolean level_pictures = name && (!csstrcasecmp(name, LEVEL_PICTURES_TAG_NAME) || wide);

#ifdef HALO_IOS
	{
		struct bitmap_data *rendered = rendered_picture_for_frame(bitmap_tag_index, *frame_index);

		if (rendered)
		{
			*frame_index = UNKNOWN_LEVEL_FRAME;
			return rendered;
		}
	}
#endif

	if (level != NONE &&
		level_pictures)
	{
		long pictures = tag_loaded('bitm', CAMPAIGN_LEVEL_PICTURES_TAG_NAME);

		*frame_index = UNKNOWN_LEVEL_FRAME;
		return pictures != NONE ? bitmap_group_get_bitmap_from_sequence(pictures, 0, level) : NULL;
	}
	if (!level_pictures)
	{
		return NULL;
	}
	/* a stock map's frame (0 through the unknown level's) keeps its picture; any other frame of the level pictures is a
	custom map's display index or none, and shows the unknown level's when no picture of ours is found:
	bitmap_group_get_bitmap_from_sequence wraps a frame past the group's end back to its start, which is Battle
	Creek's picture beside any other map's name */
	if (*frame_index >= 0 && *frame_index <= UNKNOWN_LEVEL_FRAME)
	{
		return NULL;
	}
	map = custom_edition_map_get(*frame_index);
	*frame_index = UNKNOWN_LEVEL_FRAME;
	if (!map)
	{
		return NULL;
	}
	/* (the browser's picture is its own texture, whole and 2:1) */
	if (wide)
	{
		if (!map->wide_picture_read)
		{
			map->wide_picture = custom_edition_map_picture_read(map, TRUE);
			map->wide_picture_read = TRUE;
		}
		return map->wide_picture;
	}
	if (!map->picture_read)
	{
		map->picture = custom_edition_map_picture_read(map, FALSE);
		map->picture_read = TRUE;
	}

	return map->picture;
}
